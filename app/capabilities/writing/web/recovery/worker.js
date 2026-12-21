// The recovery worker publishes the reader as ONE self-contained document.
// Its whole generation lives in this script's bytes: no Cache Storage
// entries, no install-time network requests, and no partial generation can
// ever be served — a script the browser did not fully read and check never
// activates. A new release changes these bytes, which is what makes the
// browser replace the worker atomically; the previous reader keeps serving
// until the new generation has activated.
const reader = /* document */ "";
if (!reader?.endsWith("</html>\n")) throw new Error("Incomplete recovery document");
const HEADERS = { "Content-Type": "text/html; charset=utf-8", "Cache-Control": "no-store" };

self.addEventListener("install", () => {
  // activate immediately: nothing to fetch, nothing to copy.
  self.skipWaiting();
});

self.addEventListener("activate", (event) => {
  event.waitUntil(self.clients.claim());
});

// The fixed rescue address, navigations only. Every other shape — API
// calls, the editor shell, subresources — passes through untouched and
// fails offline, which is the honest answer for the app.
self.addEventListener("fetch", (event) => {
  const request = event.request;
  if (request.method !== "GET" || request.mode !== "navigate") return;
  if (request.url !== self.registration.scope) return;
  event.respondWith(new Response(reader, { headers: HEADERS }));
});
