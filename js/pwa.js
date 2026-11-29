(() => {
    let deferredPrompt = null;
    let installButton = null;
    let statusElement = null;
    let reloadingForServiceWorker = false;

    const isStandalone = () =>
        window.matchMedia("(display-mode: standalone)").matches ||
        window.navigator.standalone === true;

    const supportsWebInstall = () =>
        typeof navigator !== "undefined" &&
        typeof navigator.install === "function";

    function setStatus(message) {
        if (statusElement) statusElement.textContent = message;
    }

    function ensureInstallUi() {
        if (isStandalone()) return;

        installButton = document.getElementById("misukiInstallButton");
        statusElement = document.getElementById("misukiPwaInstallStatus");

        if (!installButton && (location.pathname === "/" || location.pathname === "/app")) {
            const wrap = document.createElement("div");
            wrap.id = "misukiPwaInstallUi";
            wrap.innerHTML = `
                <button id="misukiInstallButton" type="button" aria-label="Instalar Misuki">
                    Instalar Misuki
                </button>
                <div id="misukiPwaInstallStatus" role="status"></div>
            `;
            Object.assign(wrap.style, {
                position: "fixed",
                left: "50%",
                bottom: "18px",
                transform: "translateX(-50%)",
                zIndex: "2147483647",
                display: "flex",
                flexDirection: "column",
                alignItems: "center",
                gap: "8px",
                width: "min(92vw, 360px)"
            });

            const button = wrap.querySelector("button");
            Object.assign(button.style, {
                border: "0",
                borderRadius: "12px",
                padding: "12px 20px",
                background: "#5865f2",
                color: "#fff",
                font: "600 15px system-ui, sans-serif",
                boxShadow: "0 8px 24px rgba(0,0,0,.25)",
                cursor: "pointer"
            });

            const status = wrap.querySelector("[role='status']");
            Object.assign(status.style, {
                display: "none",
                maxWidth: "100%",
                padding: "9px 12px",
                borderRadius: "10px",
                background: "rgba(11,13,18,.94)",
                color: "rgba(245,247,251,.9)",
                font: "13px/1.45 system-ui, sans-serif",
                textAlign: "center"
            });

            document.body.appendChild(wrap);
            installButton = button;
            statusElement = status;
        }
    }

    function bindInstallUi() {
        ensureInstallUi();
        if (!installButton || installButton.dataset.bound === "true") return;

        installButton.dataset.bound = "true";

        installButton.addEventListener("click", async () => {
            installButton.disabled = true;

            try {
                if (supportsWebInstall()) {
                    try {
                        await navigator.install();
                        setStatus("O Chrome abriu o pedido de instalação.");
                        return;
                    } catch (error) {
                        console.warn("Web Install API failed, trying fallback:", error);
                    }
                }

                if (deferredPrompt) {
                    const promptEvent = deferredPrompt;
                    deferredPrompt = null;
                    await promptEvent.prompt();
                    const choice = await promptEvent.userChoice;

                    if (choice?.outcome === "accepted") {
                        setStatus("Misuki foi instalado.");
                    } else {
                        setStatus("Instalação cancelada.");
                    }
                    return;
                }

                setStatus(
                    "No Chrome, abre ⋮ → «Instalar app» (ou «Adicionar ao ecrã principal»)."
                );
                if (statusElement) statusElement.style.display = "block";
            } catch (error) {
                console.warn("Misuki app installation failed:", error);
                setStatus("Abre ⋮ no Chrome e escolhe «Instalar app».");
                if (statusElement) statusElement.style.display = "block";
            } finally {
                installButton.disabled = false;
            }
        });
    }

    async function runDiagnostics() {
        const result = {
            https: location.protocol === "https:",
            standalone: isStandalone(),
            serviceWorkerSupported: "serviceWorker" in navigator,
            serviceWorkerRegistered: false,
            serviceWorkerActive: false,
            manifest: false,
            manifestContentType: "",
            manifestFields: false,
            icons: [],
            beforeInstallPrompt: !!deferredPrompt,
            webInstallApi: supportsWebInstall()
        };

        try {
            const response = await fetch("/manifest.json", {
                cache: "no-store",
                credentials: "same-origin"
            });

            result.manifest = response.ok;
            result.manifestContentType = response.headers.get("content-type") || "";

            if (response.ok) {
                const manifest = await response.json();

                result.manifestFields =
                    manifest.id === "/app" &&
                    typeof manifest.name === "string" &&
                    typeof manifest.short_name === "string" &&
                    manifest.start_url === "/app" &&
                    manifest.scope === "/" &&
                    manifest.display === "standalone" &&
                    manifest.prefer_related_applications === false;

                for (const requiredSize of ["192x192", "512x512"]) {
                    const icon = (manifest.icons || []).find(item => item.sizes === requiredSize);

                    if (!icon) {
                        result.icons.push(requiredSize + ":missing");
                        continue;
                    }

                    const iconResponse = await fetch(new URL(icon.src, location.origin), {
                        cache: "no-store",
                        credentials: "same-origin"
                    });

                    result.icons.push(
                        requiredSize + ":" +
                        (iconResponse.ok ? "ok" : "http-" + iconResponse.status) + ":" +
                        (iconResponse.headers.get("content-type") || "unknown")
                    );
                }
            }
        } catch (error) {
            result.manifestError = String(error);
        }

        if (result.serviceWorkerSupported) {
            try {
                const registration = await navigator.serviceWorker.getRegistration("/");
                result.serviceWorkerRegistered = !!registration;
                result.serviceWorkerActive = !!registration?.active;
            } catch (error) {
                result.serviceWorkerError = String(error);
            }
        }

        result.installabilityCore =
            result.https &&
            result.manifest &&
            result.manifestContentType.includes("manifest+json") &&
            result.manifestFields &&
            result.icons.length === 2 &&
            result.icons.every(item => item.includes(":ok:image/png"));

        window.__misukiPwaDiagnostics = result;
        console.info("Misuki PWA diagnostics:", result);

        if (isStandalone()) {
            if (installButton) installButton.style.display = "none";
        } else if (result.installabilityCore && (result.beforeInstallPrompt || result.webInstallApi)) {
            setStatus("Pronto para instalar.");
            if (statusElement) statusElement.style.display = "block";
        }

        return result;
    }

    window.addEventListener("beforeinstallprompt", event => {
        event.preventDefault();
        deferredPrompt = event;
        bindInstallUi();
        setStatus("Pronto para instalar.");
        if (statusElement) statusElement.style.display = "block";
    });

    window.addEventListener("appinstalled", () => {
        deferredPrompt = null;
        if (installButton) installButton.style.display = "none";
        setStatus("Misuki foi instalado.");
    });

    navigator.serviceWorker?.addEventListener("controllerchange", () => {
        if (reloadingForServiceWorker) return;
        reloadingForServiceWorker = true;
        window.location.reload();
    });

    window.addEventListener("load", async () => {
        bindInstallUi();

        if ("serviceWorker" in navigator) {
            try {
                const registration = await navigator.serviceWorker.register(
                    "/service-worker.js?v=5",
                    { scope: "/" }
                );
                await registration.update();
                await navigator.serviceWorker.ready;

                // Check for a newer service worker whenever the installed app opens.
                // This makes server-side Misuki updates propagate without reinstalling.
                setTimeout(() => registration.update().catch(() => {}), 1000);

                // Keep checking while the app remains open.
                setInterval(() => {
                    registration.update().catch(() => {});
                }, 15 * 60 * 1000);
            } catch (error) {
                console.warn("Misuki service worker registration failed:", error);
            }
        }

        bindInstallUi();
        await runDiagnostics();
    });
})();