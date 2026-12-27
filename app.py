"""Flask app: routes, login, and page rendering. Data lives in data.py, charts in charts.py."""
import hmac, os, secrets, time
from flask import Flask, Response, abort, flash, jsonify, redirect, render_template, request, send_from_directory, session, url_for
import charts, data, fetcher, notify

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
            "PRESETS": data.PRESETS, "login_on": bool(PASSWORD), "due_n": data.due_count() if (session.get("auth") or not PASSWORD) else 0}


@app.before_request
def guard():
    if request.endpoint in ("static", "manifest", "service_worker"):
        return  # public files the browser fetches without your login cookie
    if PASSWORD and not session.get("auth") and request.endpoint != "login":
        return redirect(url_for("login"))
    if request.method == "POST":
        tok = session.get("csrf", "")
        sent = request.form.get("csrf") or request.headers.get("X-CSRF-Token", "")
        if not tok or not hmac.compare_digest(tok, sent):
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
    rems = data.reminders()
    return render_template("dashboard.html", s=s, upcoming=data.upcoming(df), latest=data.latest(df),
                           rem_due=[r for r in rems if r["state"] == "due"], rem_next=[r for r in rems if r["state"] == "upcoming"][:3],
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
    return render_template("form.html", rec=rec, err=err, mode="edit", app_id=app_id, rems=data.reminders(app_id))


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


# ---------- reminders ----------
def _back(default="reminders_page"):
    return redirect(url_for("edit", app_id=request.form["back_to"]) if request.form.get("back_to") else url_for(default))


@app.get("/reminders")
def reminders_page():
    rows = data.reminders()
    return render_template("reminders.html", due=[r for r in rows if r["state"] == "due"],
                           upcoming=[r for r in rows if r["state"] == "upcoming"],
                           done=[r for r in rows if r["state"] == "done"][:10],
                           apps=data.load()[["id", "title", "org"]].to_dict("records"), tz=str(data.TZ),
                           pushing=notify.subscription_count() > 0)


@app.post("/reminders/add")
def reminder_add():
    try:
        data.add_reminder(request.form.get("app_id", ""), request.form.get("when", "").strip(),
                          request.form.get("preset", ""), request.form.get("note", ""))
        flash("Reminder set.", "ok")
    except ValueError as e:
        flash(str(e), "error")
    return _back()


@app.post("/reminders/<rem_id>/<action>")
def reminder_action(rem_id, action):
    try:
        if action == "done":
            data.mark_done(rem_id)
        elif action == "snooze":
            data.snooze(rem_id, request.form.get("preset", "tomorrow"))
            flash("Snoozed.", "ok")
        elif action == "delete":
            data.delete_reminder(rem_id)
        else:
            abort(404)
    except KeyError:
        abort(404)
    except ValueError as e:
        flash(str(e), "error")
    return _back()


# ---------- push notifications ----------
@app.get("/notifications")
def notifications():
    return render_template("notifications.html", key=notify.public_key(), count=notify.subscription_count(), tz=str(data.TZ))


@app.post("/push/subscribe")
def push_subscribe():
    try:
        notify.add_subscription(request.get_json(silent=True) or {}, request.headers.get("User-Agent", ""))
    except ValueError as e:
        return jsonify(ok=False, error=str(e)), 400
    return jsonify(ok=True)


@app.post("/push/unsubscribe")
def push_unsubscribe():
    notify.remove_subscription((request.get_json(silent=True) or {}).get("endpoint", ""))
    return jsonify(ok=True)


_last_test = [0.0]


@app.post("/push/test")
def push_test():
    if not notify.subscription_count():
        return jsonify(ok=False, error="No device is subscribed yet."), 400
    if time.time() - _last_test[0] < 5:
        return jsonify(ok=False, error="Wait a few seconds between tests."), 429
    _last_test[0] = time.time()
    sent, failed = notify.send({"title": "Test notification", "body": "Push notifications are working.", "url": "/reminders", "tag": "test"})
    return jsonify(ok=sent > 0, sent=sent, failed=failed, error="" if sent else "The notification service didn't accept it.")


@app.get("/sw.js")
def service_worker():
    resp = send_from_directory(os.path.join(BASE, "static"), "sw.js", mimetype="application/javascript")
    resp.headers["Cache-Control"] = "no-cache"
    return resp


@app.get("/manifest.webmanifest")
def manifest():
    return send_from_directory(os.path.join(BASE, "static"), "manifest.webmanifest", mimetype="application/manifest+json")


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


if os.environ.get("TRACKER_SCHEDULER", "1") != "0":
    notify.start_scheduler()  # checks for due reminders every 30 seconds while the server runs

if __name__ == "__main__":
    host = os.environ.get("HOST", "127.0.0.1")
    if not PASSWORD and host != "127.0.0.1":
        raise SystemExit("Refusing to listen on a public address without APP_PASSWORD set.")
    print(f"Pursuit is using this data folder: {os.path.dirname(data.DATA_PATH)}")
    app.run(host=host, port=int(os.environ.get("PORT", 5000)))
