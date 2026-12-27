/* Notifications page: turn push on or off for this browser, and send a test. */
(function () {
  const root = document.getElementById("push-root");
  if (!root) return;
  const csrf = document.querySelector('meta[name="csrf"]').content;
  const key = root.dataset.key;
  const el = id => document.getElementById(id);
  const say = (t, bad) => { const s = el("push-status"); s.textContent = t; s.className = "flash" + (bad ? " error" : ""); };

  const supported = "serviceWorker" in navigator && "PushManager" in window && "Notification" in window;
  const b64ToBytes = s => {
    const b = atob((s + "=".repeat((4 - s.length % 4) % 4)).replace(/-/g, "+").replace(/_/g, "/"));
    return Uint8Array.from(b, c => c.charCodeAt(0));
  };
  async function post(url, body) {
    const r = await fetch(url, {method: "POST", credentials: "same-origin",
      headers: {"Content-Type": "application/json", "X-CSRF-Token": csrf}, body: JSON.stringify(body || {})});
    const j = await r.json().catch(() => ({}));
    if (!r.ok || j.ok === false) throw new Error(j.error || "The server said no (" + r.status + ").");
    return j;
  }
  async function current() {
    const reg = await navigator.serviceWorker.getRegistration("/");
    return reg ? reg.pushManager.getSubscription() : null;
  }
  async function refresh() {
    if (!supported) {
      say("This browser can't receive push notifications. On iPhone or iPad, add this site to your Home Screen first (Share, then Add to Home Screen) and open it from there.", true);
      el("enable").hidden = el("test").hidden = el("disable").hidden = true;
      return;
    }
    const sub = await current();
    el("enable").hidden = !!sub;
    el("test").hidden = el("disable").hidden = !sub;
    if (Notification.permission === "denied") say("Notifications are blocked for this site. Allow them in your browser's site settings, then reload.", true);
    else say(sub ? "Notifications are on for this browser." : "Notifications are off for this browser.");
  }
  el("enable").onclick = async () => {
    try {
      const reg = await navigator.serviceWorker.register("/sw.js");
      await navigator.serviceWorker.ready;
      let sub = await reg.pushManager.getSubscription();
      if (!sub) {
        if ((await Notification.requestPermission()) !== "granted") return say("Permission wasn't granted, so notifications stay off.", true);
        sub = await reg.pushManager.subscribe({userVisibleOnly: true, applicationServerKey: b64ToBytes(key)});
      }
      await post("/push/subscribe", sub.toJSON());
      await refresh();
    } catch (e) { say("Couldn't turn on notifications: " + e.message, true); }
  };
  el("disable").onclick = async () => {
    try {
      const sub = await current();
      if (sub) { const ep = sub.endpoint; await sub.unsubscribe(); await post("/push/unsubscribe", {endpoint: ep}); }
      await refresh();
    } catch (e) { say("Couldn't turn off notifications: " + e.message, true); }
  };
  el("test").onclick = async () => {
    try { const j = await post("/push/test"); say("Test sent to " + j.sent + " device(s). It should appear in a few seconds."); }
    catch (e) { say("Test failed: " + e.message, true); }
  };
  refresh();
})();
