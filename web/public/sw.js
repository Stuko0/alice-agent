/*
 * Alice dashboard service worker (PWA).
 *
 * Strategy:
 *  - Navigations: network-first, never cached (the server injects a
 *    per-process session token into index.html; a cached copy would go stale
 *    and break every API call).
 *  - API / WebSocket / streaming: never intercepted.
 *  - Static assets (hashed JS/CSS, icons, fonts): cache-first with a
 *    background refresh so the installed app opens fast on mobile.
 */

const CACHE = "alice-shell-v1";
const CORE = ["/manifest.webmanifest", "/icons/icon-192.png", "/icons/icon-512.png"];

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches
      .open(CACHE)
      .then((cache) => cache.addAll(CORE).catch(() => undefined))
      .then(() => self.skipWaiting()),
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches
      .keys()
      .then((keys) =>
        Promise.all(keys.filter((key) => key !== CACHE).map((key) => caches.delete(key))),
      )
      .then(() => self.clients.claim()),
  );
});

self.addEventListener("fetch", (event) => {
  const { request } = event;
  if (request.method !== "GET") return;

  const url = new URL(request.url);
  if (url.origin !== self.location.origin) return;

  // Never intercept API, auth, plugins or PTY traffic.
  if (
    url.pathname.startsWith("/api/") ||
    url.pathname.startsWith("/dashboard-plugins/") ||
    url.pathname.startsWith("/ws")
  ) {
    return;
  }

  // Navigations: network-first, fall back to cached app shell if offline.
  if (request.mode === "navigate") {
    event.respondWith(
      fetch(request).catch(() =>
        caches
          .match(request)
          .then((hit) => hit || caches.match("/"))
          .then((hit) => hit || Response.error()),
      ),
    );
    return;
  }

  // Static assets: cache-first, refresh in the background.
  if (
    url.pathname.startsWith("/assets/") ||
    url.pathname.startsWith("/icons/") ||
    url.pathname.startsWith("/fonts") ||
    url.pathname === "/manifest.webmanifest"
  ) {
    event.respondWith(
      caches.match(request).then((hit) => {
        const network = fetch(request)
          .then((res) => {
            if (res && res.ok) {
              const copy = res.clone();
              caches.open(CACHE).then((cache) => cache.put(request, copy));
            }
            return res;
          })
          .catch(() => hit);
        return hit || network;
      }),
    );
  }
});
