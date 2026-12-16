// OushodhSathi medicine-time reminders (Web Push). The server's message never names a medicine or a dose.
// "Taken" sends back the token the server signed for this household, slot and day; nothing else is stored here.

self.addEventListener("push", (event) => {
  let d = {};
  try { d = event.data ? event.data.json() : {}; } catch { d = {}; }
  event.waitUntil(self.registration.showNotification(d.title || "ওষুধসাথী · OushodhSathi", {
    body: d.body || "ওষুধের সময় হয়েছে। · Medicine time.",
    icon: "/icon-192.png",
    badge: "/icon-192.png",
    tag: d.pid && d.slot ? `dose-${d.pid}-${d.slot}-${d.day}` : "dose",
    data: d,
    actions: d.token ? [{ action: "taken", title: "খেয়েছি · Taken" }] : [],
  }));
});

self.addEventListener("notificationclick", (event) => {
  const d = event.notification.data || {};
  event.notification.close();
  if (event.action === "taken" && d.token) {
    event.waitUntil(fetch("/api/push/taken", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ pid: d.pid, slot: d.slot, day: d.day, token: d.token }),
    }).catch(() => undefined));
    return;
  }
  event.waitUntil(self.clients.openWindow(d.url || "/"));
});
