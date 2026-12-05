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
    e.respondWith(fetch(req).catch(() => caches.match("/offline/")));
  }
});
