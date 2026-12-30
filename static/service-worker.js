const CACHE_NAME = 'els-store-v1';
const urlsToCache = [
    '/',
    '/static/css/style.css',
    '/static/css/shops.css',
    '/static/css/auth.css',
    '/static/css/footer.css',
    '/static/images/logo_els.png'
];

self.addEventListener('install', event => {
    event.waitUntil(
        caches.open(CACHE_NAME).then(cache => cache.addAll(urlsToCache))
    );
    self.skipWaiting();
});

self.addEventListener('activate', event => {
    event.waitUntil(
        caches.keys().then(keys =>
            Promise.all(keys.filter(k => k !== CACHE_NAME).map(k => caches.delete(k)))
        )
    );
    self.clients.claim();
});

self.addEventListener('fetch', event => {
    event.respondWith(
        caches.match(event.request).then(response => {
            if (response) return response;
            return fetch(event.request).catch(() => caches.match('/'));
        })
    );
});
