const CACHE_NAME = "misuki-pwa-v40";
const APP_SHELL = [
    "/manifest.json?v=33",
    "/assets/images/pwa-icon-192.png?v=5",
    "/assets/images/pwa-icon-512.png?v=5",
    "/assets/images/favicon.png?v=17",
    "/assets/images/festive-christmas.svg?v=14",
    "/assets/images/festive-halloween.svg?v=14",
    "/assets/images/festive-carnival.svg?v=14",
    "/assets/images/festive-easter.svg?v=14",
    "/assets/images/festive-newyear.svg?v=14",
    "/assets/images/festive-saojoao.svg?v=14",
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

    // The normal Misuki website must always come from the live server.
    // In particular, never serve an old HTML/CSS/JS page from the PWA cache.
    // The service worker remains responsible for installability/notifications,
    // but it must not become a second website cache layer.
    if (
        url.pathname === "/" ||
        url.pathname.startsWith("/css/") ||
        url.pathname.startsWith("/js/") ||
        url.pathname.startsWith("/static/") ||
        url.pathname.startsWith("/assets/") ||
        url.pathname === "/favicon.ico"
    ) {
        event.respondWith(fetch(event.request));
        return;
    }

    event.respondWith(
        fetch(event.request)
            .then((response) => {
                if (response.ok && url.pathname === "/manifest.json") {
                    const copy = response.clone();
                    caches.open(CACHE_NAME).then((cache) => cache.put(event.request, copy));
                }
                return response;
            })
            .catch(() =>
                caches.match(event.request).then((cached) => cached || Response.error())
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
        tag: data.tag || "misuki-notification",
        renotify: true,
        requireInteraction: true,
        silent: false,
        vibrate: [200, 100, 200],
        timestamp: Date.now(),
        icon: "/assets/images/favicon.png?v=17",
        data: {
            url: data.url || "/app"
        }
    };

    event.waitUntil(
        self.registration.showNotification(title, options)
            .catch((error) => console.error("Misuki push notification display failed:", error))
    );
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