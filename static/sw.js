/* Service worker: shows push notifications and opens the app when one is clicked. */
self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", e => e.waitUntil(self.clients.claim()));

self.addEventListener("push", event => {
  let d = {};
  try { d = event.data ? event.data.json() : {}; } catch (e) { d = {body: event.data ? event.data.text() : ""}; }
  event.waitUntil(self.registration.showNotification(String(d.title || "Pursuit").slice(0, 120), {
    body: String(d.body || "").slice(0, 200),
    icon: "/static/icons/icon-192.png",
    badge: "/static/icons/badge-96.png",
    tag: d.tag || undefined,
    data: {url: typeof d.url === "string" ? d.url : "/reminders"}
  }));
});

self.addEventListener("notificationclick", event => {
  event.notification.close();
  const target = new URL((event.notification.data && event.notification.data.url) || "/reminders", self.location.origin);
  if (target.origin !== self.location.origin) return; // only ever open pages on this site
  event.waitUntil(self.clients.matchAll({type: "window", includeUncontrolled: true}).then(list => {
    for (const c of list) {
      if (new URL(c.url).origin === self.location.origin && "focus" in c) { c.navigate(target.href); return c.focus(); }
    }
    return self.clients.openWindow(target.href);
  }));
});
