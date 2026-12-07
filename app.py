"""Flask app: routes, login, and page rendering. Data lives in data.py, charts in charts.py."""
import hmac, os, secrets, time
from flask import Flask, Response, abort, flash, redirect, render_template, request, session, url_for
import charts, data, fetcher

BASE = os.path.dirname(os.path.abspath(__file__))


def _secret():
    if os.environ.get("TRACKER_SECRET"):
        return os.environ["TRACKER_SECRET"]
    path = os.path.join(os.path.dirname(data.DATA_PATH), ".secret")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if not os.path.exists(path):
        fd = os.open(path, os.O_WRONLY | os.O_CREAT, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(secrets.token_hex(32))
    with open(path) as f:
        return f.read().strip()


app = Flask(__name__)
app.secret_key = _secret()
app.config.update(MAX_CONTENT_LENGTH=2 * 1024 * 1024, SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax",
                  SESSION_COOKIE_SECURE=os.environ.get("TRACKER_HTTPS") == "1")
PASSWORD = os.environ.get("APP_PASSWORD", "")
_fails = {}  # ip -> (count, locked_until)


@app.context_processor
def inject():
    if "csrf" not in session:
        session["csrf"] = secrets.token_urlsafe(32)
    return {"csrf": session["csrf"], "STAGES": data.STAGES, "TYPES": data.TYPES, "LABELS": dict(data.STAGES),
            "login_on": bool(PASSWORD)}


@app.before_request
def guard():
    if request.endpoint == "static":
        return
    if PASSWORD and not session.get("auth") and request.endpoint != "login":
        return redirect(url_for("login"))
    if request.method == "POST":
        tok = session.get("csrf", "")
        if not tok or not hmac.compare_digest(tok, request.form.get("csrf", "")):
            abort(400)


@app.after_request
def headers(resp):
    resp.headers["Content-Security-Policy"] = "default-src 'self'; img-src 'self' data:; style-src 'self'; form-action 'self'; frame-ancestors 'none'"
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["Referrer-Policy"] = "no-referrer"
    return resp


# ---------- auth ----------
@app.route("/login", methods=["GET", "POST"])
def login():
    if not PASSWORD:
        return redirect(url_for("index"))
    if request.method == "POST":
        ip = request.remote_addr or "?"
        count, until = _fails.get(ip, (0, 0))
        if until > time.time():
            flash("Too many attempts. Wait a minute and try again.", "error")
        elif hmac.compare_digest(request.form.get("password", ""), PASSWORD):
            _fails.pop(ip, None)
            session["auth"] = True
            return redirect(url_for("index"))
        else:
            count += 1
            _fails[ip] = (count, time.time() + 60 if count >= 5 else 0)
            flash("Wrong password.", "error")
    return render_template("login.html")


@app.post("/logout")
def logout():
    session.clear()
    return redirect(url_for("login") if PASSWORD else url_for("index"))


# ---------- pages ----------
@app.get("/")
def index():
    df = data.load()
    s = data.stats(df)
    return render_template("dashboard.html", s=s, upcoming=data.upcoming(df), latest=data.latest(df),
                           c_pipe=charts.pipeline(s["stage_counts"]), c_type=charts.type_donut(s["type_counts"]),
                           c_month=charts.monthly(s["monthly"]))


@app.get("/applications")
def applications():
    f = {k: request.args.get(k, "").strip() for k in ("q", "stage", "type")}
    sort, desc = request.args.get("sort", "deadline"), request.args.get("dir") == "desc"
    df = data.load()
    rows = data.decorate(data.query(df, f["q"], f["stage"], f["type"], sort, desc))
    return render_template("applications.html", rows=rows, f=f, sort=sort, desc=desc, total=len(df))


def _form():
    return {k: request.form.get(k, "").strip() for k in data.FORM_COLS}


@app.route("/add", methods=["GET", "POST"])
def add():
    rec, err = {"stage": "saved", "type": "Job", "priority": "1"}, None
    if request.method == "POST":
        rec = _form()
        if request.form.get("action") == "autofill":
            try:
                found = fetcher.autofill(rec["link"])
                for k in ("title", "org", "deadline"):
                    rec[k] = rec[k] or found[k]
                rec["link"] = found["link"]
                flash("Details filled in. Check them, then save.", "ok")
            except ValueError as e:
                err = str(e)
        else:
            try:
                data.add(rec)
                flash("Application added.", "ok")
                return redirect(url_for("applications"))
            except ValueError as e:
                err = str(e)
    return render_template("form.html", rec=rec, err=err, mode="add")


@app.route("/edit/<app_id>", methods=["GET", "POST"])
def edit(app_id):
    rec = data.get(app_id)
    if rec is None:
        abort(404)
    err = None
    if request.method == "POST":
        rec = {**rec, **_form()}
        try:
            data.update(app_id, rec)
            flash("Saved.", "ok")
            return redirect(url_for("applications"))
        except ValueError as e:
            err = str(e)
    return render_template("form.html", rec=rec, err=err, mode="edit", app_id=app_id)


@app.post("/stage/<app_id>")
def stage(app_id):
    try:
        data.set_stage(app_id, request.form.get("stage", ""))
    except (KeyError, ValueError):
        abort(404)
    return redirect(url_for("applications"))


@app.post("/delete/<app_id>")
def delete(app_id):
    data.delete(app_id)
    flash("Deleted.", "ok")
    return redirect(url_for("applications"))


@app.post("/import")
def import_():
    f = request.files.get("file")
    if not f or not f.filename:
        flash("Choose a CSV or JSON file first.", "error")
    else:
        try:
            n = data.merge(data.parse_upload(f.filename, f.read()))
            flash(f"Imported {n} new application{'s' if n != 1 else ''}. Duplicates were skipped.", "ok")
        except Exception:
            flash("Couldn't read that file. Use a CSV or JSON backup.", "error")
    return redirect(url_for("applications"))


@app.get("/export.csv")
def export():
    return Response(data.export_csv(), mimetype="text/csv",
                    headers={"Content-Disposition": "attachment; filename=applications.csv"})


@app.cli.command("seed")
def seed():
    """Load sample data (only into an empty tracker)."""
    from datetime import date, timedelta
    if len(data.load()):
        print("Tracker already has data; not seeding.")
        return
    d = lambda n: (date.today() + timedelta(days=n)).isoformat() if n is not None else ""
    for t, o, ty, st, a, dl in [("Product Designer", "Northwind", "Job", "interview", -20, 3), ("Frontend Engineer", "Lumen Labs", "Job", "applied", -9, 9),
        ("Chevening Scholarship", "FCDO", "Scholarship", "saved", None, 18), ("Research Grant", "Horizon Fund", "Grant", "applied", -5, -2),
        ("MSc Data Science", "University of Cape Town", "School", "applied", -35, 25), ("Senior UX Researcher", "Brightpath", "Job", "offer", -40, 5),
        ("Critical Skills Visa", "DHA", "Visa", "saved", None, 40), ("Marketing Lead", "Zephyr", "Job", "closed", -50, None)]:
        data.add({"title": t, "org": o, "type": ty, "stage": st, "applied": d(a), "deadline": d(dl), "notes": "Sample entry"}, source="sample")
    print("Sample data added.")


if __name__ == "__main__":
    host = os.environ.get("HOST", "127.0.0.1")
    if not PASSWORD and host != "127.0.0.1":
        raise SystemExit("Refusing to listen on a public address without APP_PASSWORD set.")
    app.run(host=host, port=int(os.environ.get("PORT", 5000)))
