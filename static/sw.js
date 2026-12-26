/**
 * Versioned PWA Service Worker for Taranga.
 *
 * - Uses network-first (with offline cache fallback) for navigation (/), /static/js/*, and /static/css/*.
 * - Uses stale-while-revalidate for immutable assets (/static/icons/*, /static/vendor/*, /manifest.webmanifest).
 * - Strictly bypasses /api/*, /data/*, /archive/* HTTP Range audio streams, and cross-origin HLS streams.
 */

const CACHE_NAME = "taranga-shell-v17";
const PRECACHE_URLS = [
  "/",
  "/manifest.webmanifest",
  "/static/css/base.css",
  "/static/css/carousel.css",
  "/static/css/mobile.css",
  "/static/icons/taranga-icon.svg?v=4",
  "/static/icons/taranga-180.png?v=4",
  "/static/icons/taranga-192.png?v=4",
  "/static/icons/taranga-512.png?v=4",
  "/static/icons/taranga-artwork.png?v=1",
];

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches
      .open(CACHE_NAME)
      .then((cache) => cache.addAll(PRECACHE_URLS))
      .catch(() => undefined)
      .then(() => self.skipWaiting()),
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches
      .keys()
      .then((keys) =>
        Promise.all(keys.filter((k) => k !== CACHE_NAME).map((k) => caches.delete(k))),
      )
      .then(() => self.clients.claim()),
  );
});

self.addEventListener("fetch", (event) => {
  const { request } = event;
  if (request.method !== "GET") return;

  const url = new URL(request.url);
  if (url.origin !== self.location.origin) return;

  // Never intercept Range requests, API calls, schedule JSON data, or audio streams.
  if (
    request.headers.has("range") ||
    url.pathname.startsWith("/api/") ||
    url.pathname.startsWith("/archive/") ||
    url.pathname.startsWith("/data/")
  ) {
    return;
  }

  if (request.mode === "navigate" || url.pathname === "/") {
    event.respondWith(
      fetch(request)
        .then((response) => {
          if (response.ok) {
            const copy = response.clone();
            caches.open(CACHE_NAME).then((cache) => cache.put(request, copy)).catch(() => {});
          }
          return response;
        })
        .catch(() => caches.match(request).then((cached) => cached || caches.match("/"))),
    );
    return;
  }

  // Network-first for JS/CSS so deployed fixes land immediately while keeping offline fallback.
  if (url.pathname.startsWith("/static/js/") || url.pathname.startsWith("/static/css/")) {
    event.respondWith(
      fetch(request)
        .then((response) => {
          if (response.ok) {
            const copy = response.clone();
            caches.open(CACHE_NAME).then((cache) => cache.put(request, copy)).catch(() => {});
          }
          return response;
        })
        .catch(() => caches.match(request)),
    );
    return;
  }

  if (url.pathname.startsWith("/static/") || url.pathname === "/manifest.webmanifest") {
    event.respondWith(
      caches.open(CACHE_NAME).then((cache) =>
        cache.match(request).then((cached) => {
          const networkPromise = fetch(request)
            .then((response) => {
              if (response.ok) cache.put(request, response.clone()).catch(() => {});
              return response;
            })
            .catch(() => cached);
          return cached || networkPromise;
        }),
      ),
    );
  }
});
