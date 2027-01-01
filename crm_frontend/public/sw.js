// public/sw.js
/**
 * The app shell, kept for when the network is not there.
 *
 * What this is for and what it is not. It makes the product open like an app on
 * a phone: the shell comes from the cache when the connection is poor, instead of
 * a blank page and a browser error. It is NOT an offline product - nothing is
 * queued, nothing syncs, and a page that needs the server still says so when the
 * server cannot be reached. Writes are never cached or replayed.
 *
 * Two rules:
 *   - A navigation (a page load) goes to the network first, so a person always
 *     sees current data when they can; if that fails, the cached shell answers.
 *   - A static asset is cache-first, and added to the cache as it is fetched, so
 *     the second visit does not need the network for the same file.
 *
 * The version is in the cache name: a new deploy changes the constant, the old
 * cache is dropped on activate, and nobody keeps a shell from last month.
 */

const CACHE = 'lyxa-shell-v1'
//: The smallest shell that is useful on its own: the page and the mark. The
//: hashed bundles are cached as they are requested rather than listed here,
//: because their names change every build and a stale list is a stale app.
const SHELL = ['/', '/index.html', '/manifest.webmanifest', '/icons/icon-192.png']

self.addEventListener('install', (event) => {
  event.waitUntil(
    caches.open(CACHE).then((cache) => cache.addAll(SHELL)).then(() => self.skipWaiting()),
  )
})

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches
      .keys()
      .then((names) => Promise.all(names.filter((name) => name !== CACHE).map((name) => caches.delete(name))))
      .then(() => self.clients.claim()),
  )
})

self.addEventListener('fetch', (event) => {
  const request = event.request
  if (request.method !== 'GET') return

  const url = new URL(request.url)
  if (url.origin !== self.location.origin) return
  // The API is data, never the shell: it must not be answered from a cache.
  if (url.pathname.startsWith('/v1/')) return

  if (request.mode === 'navigate') {
    event.respondWith(
      fetch(request)
        .then((response) => {
          const copy = response.clone()
          caches.open(CACHE).then((cache) => cache.put('/index.html', copy))
          return response
        })
        .catch(() => caches.match('/index.html').then((cached) => cached || caches.match('/'))),
    )
    return
  }

  event.respondWith(
    caches.match(request).then(
      (cached) =>
        cached ||
        fetch(request).then((response) => {
          if (response.ok) {
            const copy = response.clone()
            caches.open(CACHE).then((cache) => cache.put(request, copy))
          }
          return response
        }),
    ),
  )
})
