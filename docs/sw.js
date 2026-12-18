'use strict';
/* Service worker: cache do app shell + motor/modelo para funcionar
   offline após o primeiro acesso. Caminhos relativos (subpasta do
   GitHub Pages: /louvor-midi-automation/). */
const CACHE = 'midi-pelo-celular-v2';
const ASSETS = [
  './',
  'index.html',
  'app.js',
  'basic-pitch.bundle.js',
  'model.js',
  'manifest.webmanifest',
  'icon.svg',
];

self.addEventListener('install', (event) => {
  event.waitUntil(
    caches.open(CACHE).then((cache) => cache.addAll(ASSETS)).then(() => self.skipWaiting())
  );
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k))))
      .then(() => self.clients.claim())
  );
});

self.addEventListener('fetch', (event) => {
  const url = new URL(event.request.url);
  if (event.request.method !== 'GET' || url.origin !== self.location.origin) return;
  // Página e app.js: rede primeiro (pra receber correções), cache de reserva.
  // Motor/modelo (grandes, mudam raramente): cache primeiro.
  const networkFirst = event.request.mode === 'navigate' ||
    url.pathname.endsWith('/app.js') || url.pathname.endsWith('/index.html') ||
    url.pathname.endsWith('/');
  if (networkFirst) {
    event.respondWith(
      fetch(event.request).then((response) => {
        if (response.ok) {
          const copy = response.clone();
          caches.open(CACHE).then((cache) => cache.put(event.request, copy));
        }
        return response;
      }).catch(() => caches.match(event.request, { ignoreSearch: true })
        .then((cached) => cached || caches.match('index.html')))
    );
    return;
  }
  event.respondWith(
    caches.match(event.request, { ignoreSearch: true }).then((cached) => {
      if (cached) return cached;
      return fetch(event.request).then((response) => {
        if (response.ok) {
          const copy = response.clone();
          caches.open(CACHE).then((cache) => cache.put(event.request, copy));
        }
        return response;
      }).catch(() => {
        if (event.request.mode === 'navigate') return caches.match('index.html');
        throw new Error('offline e sem cache: ' + event.request.url);
      });
    })
  );
});
