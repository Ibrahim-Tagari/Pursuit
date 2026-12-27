"""Data layer: every read, write, filter and statistic goes through pandas here."""
import io, json, os, threading, uuid
from datetime import datetime
from zoneinfo import ZoneInfo
from urllib.parse import urlparse
import pandas as pd

STAGES = [("saved", "Saved"), ("applied", "Applied"), ("interview", "Interviewing"), ("offer", "Offer"), ("closed", "Closed")]
STAGE_IDS = [s[0] for s in STAGES]
TYPES = ["Job", "Scholarship", "Grant", "Visa", "School", "Other"]
COLUMNS = ["id", "title", "org", "type", "stage", "priority", "applied", "deadline", "contact", "link", "notes", "source", "created"]
FORM_COLS = ["title", "org", "type", "stage", "priority", "applied", "deadline", "contact", "link", "notes"]
LIMITS = {"title": 200, "org": 200, "contact": 200, "link": 2000, "notes": 5000}
ALIASES = {"role": "title", "position": "title", "organization": "org", "organisation": "org", "company": "org",
           "url": "link", "date applied": "applied", "applied date": "applied"}
DATA_PATH = os.environ.get("TRACKER_DATA", os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "applications.csv"))
_lock = threading.Lock()


def _today():
    return pd.Timestamp.today().normalize()


def _iso(ts):
    return ts.strftime("%Y-%m-%d")


# ---------- storage ----------
def load():
    if not os.path.exists(DATA_PATH):
        return pd.DataFrame(columns=COLUMNS)
    df = pd.read_csv(DATA_PATH, dtype=str, keep_default_na=False)  # strings only: no surprise NaN or number coercion
    for c in COLUMNS:
        if c not in df:
            df[c] = ""
    return df[COLUMNS]


def save(df):
    os.makedirs(os.path.dirname(DATA_PATH), exist_ok=True)
    tmp = DATA_PATH + ".tmp"
    df.to_csv(tmp, index=False)
    os.replace(tmp, DATA_PATH)  # atomic: a crash can't leave a half-written file


# ---------- validation ----------
def _date(s, strict):
    s = (s or "").strip()
    if not s:
        return ""
    try:
        return _iso(pd.to_datetime(s, format="%Y-%m-%d"))
    except (ValueError, TypeError):
        if strict:
            raise ValueError("Dates must look like 2026-12-31.")
        t = pd.to_datetime(s, errors="coerce")
        return "" if pd.isna(t) else _iso(t)


def clean(rec, strict=True):
    out = {c: str(rec.get(c, "") if rec.get(c) is not None else "").strip() for c in COLUMNS}
    for k, v in out.items():  # undo the spreadsheet-safety apostrophe added on export
        if v[:1] == "'" and v[1:2] in ("=", "+", "-", "@"):
            out[k] = v[1:]
    for k, n in LIMITS.items():
        out[k] = out[k][:n]
    if not out["title"] or not out["org"]:
        if strict:
            raise ValueError("Role or program and organization are both required.")
    stage = out["stage"].lower()
    if stage not in STAGE_IDS:
        if strict and out["stage"]:
            raise ValueError("Unknown stage.")
        stage = "saved"
    out["stage"] = stage
    out["type"] = next((t for t in TYPES if t.lower() == out["type"].lower()), "Other" if out["type"] else "Job")
    out["priority"] = "2" if out["priority"].lower() in ("2", "high") else "1"
    out["applied"] = _date(out["applied"], strict)
    out["deadline"] = _date(out["deadline"], strict)
    link = out["link"]
    if link and "://" not in link:
        link = "https://" + link
    p = urlparse(link)
    out["link"] = link if p.scheme in ("http", "https") and p.hostname else ""
    return out


# ---------- create / update / delete ----------
def add(rec, source="manual"):
    r = clean(rec)
    r.update(id=uuid.uuid4().hex[:8], source=source, created=_iso(_today()))
    if r["stage"] == "applied" and not r["applied"]:
        r["applied"] = _iso(_today())
    with _lock:
        df = load()
        new = pd.DataFrame([r], columns=COLUMNS)
        save(new if df.empty else pd.concat([df, new], ignore_index=True))
    return r["id"]


def get(app_id):
    df = load()
    hit = df[df["id"] == app_id]
    return None if hit.empty else hit.iloc[0].to_dict()


def update(app_id, rec):
    r = clean(rec)
    with _lock:
        df = load()
        idx = df.index[df["id"] == app_id]
        if idx.empty:
            raise KeyError(app_id)
        for c in FORM_COLS:
            df.loc[idx, c] = r[c]
        save(df)


def set_stage(app_id, stage):
    if stage not in STAGE_IDS:
        raise ValueError("Unknown stage.")
    with _lock:
        df = load()
        idx = df.index[df["id"] == app_id]
        if idx.empty:
            raise KeyError(app_id)
        df.loc[idx, "stage"] = stage
        if stage == "applied":
            blank = idx[df.loc[idx, "applied"] == ""]
            df.loc[blank, "applied"] = _iso(_today())
        save(df)


def delete(app_id):
    with _lock:
        df = load()
        save(df[df["id"] != app_id])
        rem = load_reminders()
        if not rem.empty:
            _save_rem(rem[rem["app_id"] != app_id])  # reminders for a deleted application go with it


# ---------- import / export ----------
def parse_upload(name, raw):
    if name.lower().endswith(".json"):
        obj = json.loads(raw.decode("utf-8-sig"))
        rows = obj if isinstance(obj, list) else (obj.get("apps") or obj.get("items") or [])
        df = pd.DataFrame(rows)
    else:
        df = pd.read_csv(io.BytesIO(raw), dtype=str, keep_default_na=False, encoding="utf-8-sig")
    df.columns = [ALIASES.get(str(c).strip().lower(), str(c).strip().lower()) for c in df.columns]
    if len(df) > 5000:
        raise ValueError("Too many rows (limit 5000).")
    rows = [clean(r, strict=False) for r in df.to_dict("records")]
    return pd.DataFrame([r for r in rows if r["title"] and r["org"]], columns=COLUMNS)


def merge(new):
    """Add uploaded rows, skipping duplicates by link or by title + organization."""
    if new.empty:
        return 0
    with _lock:
        df = load()
        key = lambda d: d["title"].str.lower() + "|" + d["org"].str.lower()
        new = new.assign(_k=key(new)).drop_duplicates("_k")
        new = new[~new["_k"].isin(key(df))]
        new = new[~(new["link"].ne("") & new["link"].isin(df["link"]))].drop(columns="_k")
        if new.empty:
            return 0
        new = new.assign(id=[uuid.uuid4().hex[:8] for _ in range(len(new))], source="import", created=_iso(_today()))
        save(new[COLUMNS] if df.empty else pd.concat([df, new[COLUMNS]], ignore_index=True))
        return len(new)


def export_csv():
    safe = lambda v: "'" + v if isinstance(v, str) and v[:1] in ("=", "+", "-", "@", "\t", "\r") else v
    return load().map(safe).to_csv(index=False)  # stops spreadsheet formula injection


# ---------- querying ----------
def query(df, q="", stage="", type_="", sort="deadline", desc=False):
    mask = pd.Series(True, index=df.index)
    if stage in STAGE_IDS:
        mask &= df["stage"] == stage
    if type_ in TYPES:
        mask &= df["type"] == type_
    if q:
        hay = df[["title", "org", "notes", "contact"]].agg(" ".join, axis=1).str.lower()
        mask &= hay.str.contains(q.lower(), regex=False)
    out = df[mask]
    if sort not in ("title", "org", "type", "stage", "applied", "deadline"):
        sort = "deadline"
    key = pd.Categorical(out["stage"], categories=STAGE_IDS, ordered=True) if sort == "stage" else out[sort].str.lower()
    out = out.assign(_k=key, _blank=out[sort] == "")
    return out.sort_values(["_blank", "_k"], ascending=[True, not desc], kind="stable").drop(columns=["_k", "_blank"])


def _due(stage, d):
    if stage == "closed" or pd.isna(d):
        return "", ""
    d = int(d)
    if d < 0:
        return f"Overdue {-d}d", "over"
    if d == 0:
        return "Due today", "soon"
    if d <= 7:
        return f"In {d}d", "soon"
    return "", ""


def decorate(df):
    """Rows as dicts with a ready-made due label for the templates."""
    days = (pd.to_datetime(df["deadline"], format="%Y-%m-%d", errors="coerce") - _today()).dt.days
    rows = df.to_dict("records")
    for r, d in zip(rows, days):
        r["due"], r["due_class"] = _due(r["stage"], d)
    return rows


def upcoming(df, n=6):
    open_ = df[(df["stage"] != "closed") & (df["deadline"] != "")]
    return decorate(open_.sort_values("deadline").head(n))


def latest(df, n=5):
    return decorate(df[df["applied"] != ""].sort_values("applied", ascending=False).head(n))


def stats(df):
    counts = df["stage"].value_counts().reindex(STAGE_IDS, fill_value=0)
    types = df["type"].value_counts()
    applied = pd.to_datetime(df["applied"], format="%Y-%m-%d", errors="coerce").dropna()
    months = pd.period_range(end=_today().to_period("M"), periods=6, freq="M")
    monthly = applied.dt.to_period("M").value_counts().reindex(months, fill_value=0).sort_index()
    days = (pd.to_datetime(df["deadline"], format="%Y-%m-%d", errors="coerce") - _today()).dt.days
    open_ = df["stage"] != "closed"
    return {
        "total": len(df),
        "active": int(counts[["applied", "interview", "offer"]].sum()),
        "interviewing": int(counts["interview"]),
        "offers": int(counts["offer"]),
        "due_soon": int(((days >= 0) & (days <= 7) & open_).sum()),
        "overdue": int(((days < 0) & open_).sum()),
        "stage_counts": [(label, int(counts[sid]), sid) for sid, label in STAGES],
        "type_counts": [(t, int(n)) for t, n in types.items()],
        "monthly": [(p.strftime("%b"), int(n)) for p, n in monthly.items()],
    }


# ---------- reminders ----------
TZ = ZoneInfo(os.environ.get("TRACKER_TZ", "Africa/Johannesburg"))  # times you type are read in this zone
REM_COLUMNS = ["id", "app_id", "due", "note", "status", "sent", "attempts", "created"]
PRESETS = [("tomorrow", "Tomorrow, 09:00"), ("3d", "In 3 days, 09:00"), ("1w", "In 1 week, 09:00"), ("2w", "In 2 weeks, 09:00")]
MAX_ATTEMPTS = 5


def _rem_path():
    return os.path.join(os.path.dirname(DATA_PATH), "reminders.csv")


def load_reminders():
    p = _rem_path()
    if not os.path.exists(p):
        return pd.DataFrame(columns=REM_COLUMNS)
    df = pd.read_csv(p, dtype=str, keep_default_na=False)
    for c in REM_COLUMNS:
        if c not in df:
            df[c] = ""
    return df[REM_COLUMNS]


def _save_rem(df):
    os.makedirs(os.path.dirname(_rem_path()), exist_ok=True)
    tmp = _rem_path() + ".tmp"
    df.to_csv(tmp, index=False)
    os.replace(tmp, _rem_path())


def _now():
    return pd.Timestamp.now(tz="UTC")


def _utc(ts):
    return ts.tz_convert("UTC").strftime("%Y-%m-%dT%H:%M:%SZ")


def local_to_utc(s):
    try:
        dt = datetime.strptime((s or "").strip(), "%Y-%m-%dT%H:%M")
    except ValueError:
        raise ValueError("Pick a valid date and time.")
    return pd.Timestamp(dt.replace(tzinfo=TZ)).tz_convert("UTC")


def preset_due(p):
    days = {"tomorrow": 1, "3d": 3, "1w": 7, "2w": 14}.get(p)
    if days is None:
        raise ValueError("Choose when to be reminded.")
    return (pd.Timestamp.now(tz=TZ).normalize() + pd.DateOffset(days=days, hours=9)).tz_convert("UTC")


def add_reminder(app_id, when="", preset="", note=""):
    if get(app_id) is None:
        raise ValueError("That application no longer exists.")
    due = local_to_utc(when) if when else preset_due(preset)
    if due < _now() - pd.Timedelta(minutes=1):
        raise ValueError("That time has already passed.")
    if due > _now() + pd.DateOffset(years=2):
        raise ValueError("Reminders can be at most two years ahead.")
    with _lock:
        rem = load_reminders()
        if len(rem) >= 1000 or (rem["app_id"] == app_id).sum() >= 50:
            raise ValueError("Too many reminders. Delete some first.")
        r = {"id": uuid.uuid4().hex[:8], "app_id": app_id, "due": _utc(due), "note": (note or "").strip()[:300],
             "status": "pending", "sent": "", "attempts": "0", "created": _utc(_now())}
        new = pd.DataFrame([r], columns=REM_COLUMNS)
        _save_rem(new if rem.empty else pd.concat([rem, new], ignore_index=True))
    return r["id"]


def _edit_rem(rem_id, **vals):
    with _lock:
        rem = load_reminders()
        idx = rem.index[rem["id"] == rem_id]
        if idx.empty:
            raise KeyError(rem_id)
        for k, v in vals.items():
            rem.loc[idx, k] = v
        _save_rem(rem)


def mark_done(rem_id):
    _edit_rem(rem_id, status="done")


def snooze(rem_id, preset="tomorrow"):
    _edit_rem(rem_id, due=_utc(preset_due(preset)), sent="", attempts="0", status="pending")


def delete_reminder(rem_id):
    with _lock:
        rem = load_reminders()
        _save_rem(rem[rem["id"] != rem_id])


def mark_sent(rem_id):
    _edit_rem(rem_id, sent=_utc(_now()))


def bump_attempt(rem_id):
    with _lock:
        rem = load_reminders()
        idx = rem.index[rem["id"] == rem_id]
        if not idx.empty:
            rem.loc[idx, "attempts"] = (pd.to_numeric(rem.loc[idx, "attempts"], errors="coerce").fillna(0).astype(int) + 1).astype(str)
            _save_rem(rem)


def _joined(app_id=None):
    rem = load_reminders()
    if app_id:
        rem = rem[rem["app_id"] == app_id]
    apps = load()[["id", "title", "org"]].rename(columns={"id": "app_id"})
    df = rem.merge(apps, on="app_id", how="inner")  # reminders whose application is gone are dropped
    df["due_ts"] = pd.to_datetime(df["due"], utc=True, errors="coerce")
    return df.dropna(subset=["due_ts"])


def due_unsent():
    df = _joined()
    attempts = pd.to_numeric(df["attempts"], errors="coerce").fillna(0)
    m = (df["status"] == "pending") & (df["sent"] == "") & (attempts < MAX_ATTEMPTS) & (df["due_ts"] <= _now())
    return df[m].sort_values("due_ts").to_dict("records")


def _rel(delta):
    secs = abs(int(delta.total_seconds()))
    n, unit = (secs // 86400, "d") if secs >= 86400 else (secs // 3600, "h") if secs >= 3600 else (max(secs // 60, 1), "m")
    return f"{n}{unit}"


def reminders(app_id=None):
    """Reminder rows for the pages: due now first, then upcoming, then recently done."""
    df = _joined(app_id)
    now, rows = _now(), []
    for r in df.sort_values("due_ts").to_dict("records"):
        delta = r["due_ts"] - now
        done = r["status"] == "done"
        state = "done" if done else ("due" if delta <= pd.Timedelta(0) else "upcoming")
        r["state"] = state
        r["due_local"] = r["due_ts"].tz_convert(TZ).strftime("%a %d %b, %H:%M")
        r["rel"] = "" if done else (f"Overdue {_rel(delta)}" if state == "due" else f"In {_rel(delta)}")
        r["pushed"] = bool(r["sent"])
        rows.append(r)
    order = {"due": 0, "upcoming": 1, "done": 2}
    rows.sort(key=lambda r: (order[r["state"]], r["due_ts"] if r["state"] != "done" else -r["due_ts"].timestamp()))
    return rows


def due_count():
    rem = load_reminders()
    if rem.empty:
        return 0
    due = pd.to_datetime(rem["due"], utc=True, errors="coerce")
    return int(((rem["status"] == "pending") & (due <= _now())).sum())
