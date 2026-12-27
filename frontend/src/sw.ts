/// <reference lib="webworker" />
import { cleanupOutdatedCaches, precacheAndRoute } from "workbox-precaching";

declare const self: ServiceWorkerGlobalScope & {
  __WB_MANIFEST: Array<{ url: string; revision: string | null }>;
};

const RUNTIME_CACHE = "taranga-runtime-v1";

self.addEventListener("install", () => {
  void self.skipWaiting();
});

self.addEventListener("activate", (event) => {
  event.waitUntil(self.clients.claim());
});

// Register network-first navigation/assets handler BEFORE precacheAndRoute so fresh builds
// load immediately on reload while keeping Workbox precache as offline fallback.
self.addEventListener("fetch", (event) => {
  const { request } = event;
  if (request.method !== "GET") return;

  const url = new URL(request.url);
  if (url.origin !== self.location.origin) return;

  // Strictly bypass Range requests, API calls, schedule JSON data, feeds, and archive audio streams.
  if (
    request.headers.has("range") ||
    url.pathname.startsWith("/api/") ||
    url.pathname.startsWith("/archive/") ||
    url.pathname.startsWith("/data/") ||
    url.pathname.startsWith("/feeds/")
  ) {
    return;
  }

  // Network-first for navigation and hashed /assets/* so updates land promptly with offline fallback.
  if (request.mode === "navigate" || url.pathname === "/" || url.pathname.startsWith("/assets/")) {
    event.respondWith(
      fetch(request)
        .then((response) => {
          if (response.ok) {
            const copy = response.clone();
            void caches.open(RUNTIME_CACHE).then((cache) => cache.put(request, copy));
          }
          return response;
        })
        .catch(async () => {
          const cached = await caches.match(request);
          return cached || (await caches.match("/")) || Response.error();
        }),
    );
    return;
  }

  // Stale-while-revalidate for icons and manifest.
  if (url.pathname.startsWith("/static/icons/") || url.pathname === "/manifest.webmanifest") {
    event.respondWith(
      caches.open(RUNTIME_CACHE).then(async (cache) => {
        const cached = await cache.match(request);
        const networkPromise = fetch(request)
          .then((response) => {
            if (response.ok) void cache.put(request, response.clone());
            return response;
          })
          .catch(() => cached || Response.error());
        return cached || networkPromise;
      }),
    );
  }
});

precacheAndRoute(self.__WB_MANIFEST || []);
cleanupOutdatedCaches();
