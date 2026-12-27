// UniMate service worker: makes the site work like an app and shows push alerts.
const CACHE = "unimate-v6";
const FILES = ["/static/img/logo.svg", "/static/img/icon-192.png", "/offline"];

self.addEventListener("install", (event) => {
  event.waitUntil(caches.open(CACHE).then((cache) => cache.addAll(FILES)).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k))))
      .then(() => self.clients.claim())
  );
});

self.addEventListener("fetch", (event) => {
  const request = event.request;
  if (request.method !== "GET") return;
  const url = new URL(request.url);
  if (url.origin !== self.location.origin) return;

  // Pages: always try the network first. If the phone is offline, show the offline page.
  if (request.mode === "navigate") {
    event.respondWith(fetch(request).catch(() => caches.match("/offline")));
    return;
  }

  // Pictures: show the saved copy fast, then refresh it quietly.
  if (url.pathname.startsWith("/static/img/")) {
    event.respondWith(
      caches.match(request).then((saved) => {
        const fresh = fetch(request).then((response) => {
          const copy = response.clone();
          caches.open(CACHE).then((cache) => cache.put(request, copy));
          return response;
        }).catch(() => saved);
        return saved || fresh;
      })
    );
  }
  // Style and script files always come from the network, so updates show at once.
});

// A push message arrived from the server.
self.addEventListener("push", (event) => {
  let data = { title: "UniMate", body: "You have a new update.", url: "/notifications" };
  try { if (event.data) data = Object.assign(data, event.data.json()); } catch (e) {}
  event.waitUntil(
    self.registration.showNotification(data.title, {
      body: data.body,
      icon: "/static/img/icon-192.png",
      badge: "/static/img/icon-192.png",
      data: { url: data.url },
      vibrate: [120, 60, 120],
    })
  );
});

// The student taps the notification: open UniMate on the right page.
self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  const target = (event.notification.data && event.notification.data.url) || "/";
  event.waitUntil(
    self.clients.matchAll({ type: "window", includeUncontrolled: true }).then((windows) => {
      for (const win of windows) {
        if ("focus" in win) { win.navigate(target); return win.focus(); }
      }
      return self.clients.openWindow(target);
    })
  );
});
