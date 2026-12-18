{% load static %}/* TOKLAK service worker.
 * Privacy first: pages are NEVER stored (shared phones are common); only the
 * app's own static files (styles, scripts, icons) are cached, so pages load
 * with less data. If the network is down, a simple offline page is shown. */
const VERSION = "toklak-{{ version }}";
const ASSETS = ["{% static 'css/toklak.css' %}", "{% static 'vendor/alpine-3.14.1.min.js' %}",
                "{% static 'js/ai-agent.js' %}", "{% static 'js/pwa.js' %}", "{% static 'icons/icon-192.png' %}",
                "/offline/"];

self.addEventListener("install", (e) => {
  e.waitUntil(caches.open(VERSION).then((c) => c.addAll(ASSETS)).then(() => self.skipWaiting()));
});
self.addEventListener("activate", (e) => {
  e.waitUntil(caches.keys().then((keys) => Promise.all(keys.filter((k) => k !== VERSION).map((k) => caches.delete(k))))
    .then(() => self.clients.claim()));
});
function fetchWithRetry(req, tries) {
  return fetch(req).catch((err) => {
    if (tries <= 0) throw err;
    return new Promise((r) => setTimeout(r, 2000)).then(() => fetchWithRetry(req, tries - 1));
  });
}

self.addEventListener("fetch", (e) => {
  const req = e.request;
  if (req.method !== "GET") return;
  const url = new URL(req.url);
  if (url.origin !== location.origin) return;
  if (url.pathname.startsWith("/static/")) {
    e.respondWith(caches.match(req).then((hit) => hit || fetch(req).then((res) => {
      if (res.ok) { const copy = res.clone(); caches.open(VERSION).then((c) => c.put(req, copy)); }
      return res;
    })));
    return;
  }
  if (req.mode === "navigate") {
    // Retry before giving up: a single dropped connection (a server restart after a deploy, a weak signal,
    // a server waking up) must not leave people stuck on the offline page.
    e.respondWith(fetchWithRetry(req, 3).catch(() => caches.match("/offline/").then((r) => r || Response.error())));
  }
});

/* Push notifications (Firebase data messages: {title, body, url}). */
self.addEventListener("push", (e) => {
  let p = {};
  try { p = e.data ? e.data.json() : {}; } catch (err) { p = {}; }
  const d = p.data || (p.notification ? { title: p.notification.title, body: p.notification.body } : {});
  const url = (d.url && d.url.startsWith("/") && !d.url.startsWith("//")) ? d.url : "/app/";
  e.waitUntil(self.registration.showNotification(d.title || "TOKLAK PORTALS", {
    body: d.body || "", icon: "{% static 'icons/icon-192.png' %}", badge: "{% static 'icons/favicon-48.png' %}",
    data: { url: url }, tag: url }));
});
self.addEventListener("notificationclick", (e) => {
  e.notification.close();
  const url = (e.notification.data && e.notification.data.url) || "/app/";
  e.waitUntil(clients.matchAll({ type: "window", includeUncontrolled: true }).then((list) => {
    for (const c of list) { if ("focus" in c) { c.navigate(url); return c.focus(); } }
    return clients.openWindow(url);
  }));
});
