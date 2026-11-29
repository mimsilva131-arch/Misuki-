const CACHE_NAME = "misuki-pwa-v5";
const APP_SHELL = [
    "/app",
    "/manifest.json",
    "/assets/images/pwa-192.png?v=2",
    "/assets/images/pwa-512.png?v=2",
    "/assets/images/favicon.png?v=7"
];

self.addEventListener("install", (event) => {
    event.waitUntil(
        caches.open(CACHE_NAME)
            .then((cache) =>
                Promise.allSettled(
                    APP_SHELL.map((url) => cache.add(url))
                )
            )
            .then(() => self.skipWaiting())
    );
});

self.addEventListener("activate", (event) => {
    event.waitUntil(
        caches.keys().then((keys) =>
            Promise.all(
                keys
                    .filter((key) => key !== CACHE_NAME)
                    .map((key) => caches.delete(key))
            )
        ).then(() => self.clients.claim())
    );
});

self.addEventListener("fetch", (event) => {
    if (event.request.method !== "GET") return;

    const url = new URL(event.request.url);
    if (url.origin !== self.location.origin) return;

    event.respondWith(
        fetch(event.request)
            .then((response) => {
                if (response.ok && (
                    event.request.mode === "navigate" ||
                    url.pathname === "/manifest.json"
                )) {
                    const copy = response.clone();
                    caches.open(CACHE_NAME).then((cache) => cache.put(event.request, copy));
                }
                return response;
            })
            .catch(() =>
                caches.match(event.request).then((cached) =>
                    cached || caches.match("/app")
                )
            )
    );
});

self.addEventListener("push", function (event) {
    let data = {};

    try {
        data = event.data ? event.data.json() : {};
    } catch (error) {
        data = {
            title: "Misuki",
            body: event.data ? event.data.text() : "You have a new notification."
        };
    }

    const title = data.title || "Misuki";
    const options = {
        body: data.body || "",
        icon: data.icon || "/assets/images/favicon.png?v=7",
        badge: data.badge || "/assets/images/favicon.png?v=7",
        tag: data.tag || "misuki-notification",
        renotify: true,
        data: {
            url: data.url || "/app"
        }
    };

    event.waitUntil(self.registration.showNotification(title, options));
});

self.addEventListener("notificationclick", function (event) {
    event.notification.close();

    const targetUrl = event.notification.data && event.notification.data.url
        ? event.notification.data.url
        : "/app";

    event.waitUntil(
        clients.matchAll({ type: "window", includeUncontrolled: true }).then(function (clientList) {
            for (const client of clientList) {
                if ("focus" in client) {
                    client.navigate(targetUrl);
                    return client.focus();
                }
            }

            if (clients.openWindow) {
                return clients.openWindow(targetUrl);
            }
        })
    );
});