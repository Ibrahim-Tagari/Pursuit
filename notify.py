"""Web Push: VAPID keys, device subscriptions, sending, and the background reminder checker."""
import json, logging, os, threading, time
from datetime import datetime, timezone
from urllib.parse import urlparse
from cryptography.hazmat.primitives import serialization as ser
from py_vapid import Vapid, b64urlencode
from pywebpush import WebPushException, webpush
import data

log = logging.getLogger("tracker.push")
# Only the browsers' own push services are accepted, so a subscription can't point the server at anything else.
ALLOWED_SUFFIXES = (".googleapis.com", ".push.services.mozilla.com", ".push.apple.com", ".notify.windows.com")
MAX_SUBS = 10
_lock = threading.Lock()
_vapid = None
_started = False


def _dir():
    return os.path.dirname(data.DATA_PATH)


def _vapid_obj():
    """Load (or create on first run) the server's signing key. It lives in data/, which Git ignores."""
    global _vapid
    path = os.path.join(_dir(), "vapid_private.pem")
    if _vapid is None or not os.path.exists(path):
        os.makedirs(_dir(), exist_ok=True)
        if not os.path.exists(path):
            v = Vapid()
            v.generate_keys()
            v.save_key(path)
            try:
                os.chmod(path, 0o600)
            except OSError:
                pass
        _vapid = Vapid.from_file(path)
    return _vapid


def public_key():
    raw = _vapid_obj().public_key.public_bytes(ser.Encoding.X962, ser.PublicFormat.UncompressedPoint)
    return b64urlencode(raw)


def _subs_path():
    return os.path.join(_dir(), "push_subscriptions.json")


def _load_subs():
    try:
        with open(_subs_path()) as f:
            return json.load(f)
    except (OSError, ValueError):
        return []


def _save_subs(subs):
    os.makedirs(_dir(), exist_ok=True)
    tmp = _subs_path() + ".tmp"
    with open(tmp, "w") as f:
        json.dump(subs, f)
    os.replace(tmp, _subs_path())


def valid_endpoint(url):
    p = urlparse(url if isinstance(url, str) else "")
    host = (p.hostname or "").lower()
    return p.scheme == "https" and bool(host) and any(host.endswith(s) for s in ALLOWED_SUFFIXES)


def add_subscription(sub, user_agent=""):
    keys = sub.get("keys") if isinstance(sub, dict) else None
    ep = sub.get("endpoint") if isinstance(sub, dict) else None
    if not isinstance(keys, dict) or not valid_endpoint(ep) or len(ep) > 1000:
        raise ValueError("That browser's notification service isn't supported.")
    p256dh, auth = keys.get("p256dh"), keys.get("auth")
    if not all(isinstance(k, str) and 0 < len(k) < 200 for k in (p256dh, auth)):
        raise ValueError("Invalid subscription.")
    with _lock:
        subs = [s for s in _load_subs() if s["endpoint"] != ep]
        subs.append({"endpoint": ep, "keys": {"p256dh": p256dh, "auth": auth},
                     "created": datetime.now(timezone.utc).isoformat(timespec="seconds"), "ua": user_agent[:120]})
        _save_subs(subs[-MAX_SUBS:])


def remove_subscription(endpoint):
    with _lock:
        _save_subs([s for s in _load_subs() if s["endpoint"] != endpoint])


def subscription_count():
    return len(_load_subs())


def send(payload):
    """Push to every subscribed device. Returns (delivered, failed)."""
    body = json.dumps(payload)[:3000]
    ok = failed = 0
    for s in _load_subs():
        try:
            webpush({"endpoint": s["endpoint"], "keys": s["keys"]}, data=body, vapid_private_key=_vapid_obj(),
                    vapid_claims={"sub": os.environ.get("VAPID_SUBJECT", "mailto:admin@example.com")}, ttl=86400, timeout=10)
            ok += 1
        except WebPushException as e:
            code = getattr(e.response, "status_code", None)
            if code in (404, 410):  # the browser revoked this subscription
                remove_subscription(s["endpoint"])
            failed += 1
            log.warning("push failed (%s)", code)
        except Exception:
            failed += 1
            log.exception("push error")
    return ok, failed


def check_due():
    """Send every reminder that has come due and hasn't been sent. Returns how many were delivered."""
    rows = data.due_unsent()
    if not rows or not subscription_count():
        return 0  # nothing to do, or no device yet: they stay visible in the app and send once a device subscribes
    sent = 0
    for r in rows:
        title = f"Reminder: {r['title']}"[:120]
        body = (r["note"] or f"Check on your application at {r['org']}")[:200]
        ok, _ = send({"title": title, "body": body, "url": "/reminders", "tag": "rem-" + r["id"]})
        if ok:
            data.mark_sent(r["id"])
            sent += 1
        else:
            data.bump_attempt(r["id"])
    return sent


def start_scheduler(interval=30):
    global _started
    if _started:
        return
    _started = True

    def loop():
        while True:
            try:
                check_due()
            except Exception:
                log.exception("reminder check failed")
            time.sleep(interval)

    threading.Thread(target=loop, daemon=True, name="reminders").start()
