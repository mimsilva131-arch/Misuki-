(() => {
    let deferredPrompt = null;
    let installButton = null;
    let statusElement = null;
    let reloadingForServiceWorker = false;
    let installInProgress = false;

    const INSTALL_STATE_KEY = "misuki_pwa_installed_v3";
    const PWA_BUILD = "v10";

    const isStandalone = () =>
        window.matchMedia("(display-mode: standalone)").matches ||
        window.navigator.standalone === true;

    const supportsWebInstall = () =>
        typeof navigator !== "undefined" &&
        typeof navigator.install === "function";

    const wasInstalled = () => {
        try {
            return localStorage.getItem(INSTALL_STATE_KEY) === "true";
        } catch {
            return false;
        }
    };

    const markInstalled = () => {
        try {
            localStorage.setItem(INSTALL_STATE_KEY, "true");
        } catch {
            // Installation state can still be detected through standalone mode.
        }
    };

    function setStatus(message) {
        if (statusElement) {
            statusElement.textContent = message;
            statusElement.style.display = "block";
        }
    }

    function showAlreadyInstalled() {
        if (installButton) {
            installButton.disabled = true;
            installButton.textContent = "Already installed";
            installButton.setAttribute("aria-label", "Misuki is already installed");
        }
        setStatus("Misuki is already installed. Open the installed app instead.");
    }

    function ensureInstallUi() {
        if (isStandalone()) return;

        installButton = document.getElementById("misukiInstallButton");
        statusElement = document.getElementById("misukiPwaInstallStatus");

        if (!installButton && (location.pathname === "/" || location.pathname === "/app")) {
            const wrap = document.createElement("div");
            wrap.id = "misukiPwaInstallUi";
            wrap.innerHTML = `
                <button id="misukiInstallButton" type="button" aria-label="Install Misuki">
                    Install Misuki
                </button>
                <div id="misukiPwaInstallStatus" role="status" aria-live="polite"></div>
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

        if (wasInstalled()) {
            showAlreadyInstalled();
        }
    }

    function bindInstallUi() {
        ensureInstallUi();
        if (!installButton || installButton.dataset.bound === "true") return;

        installButton.dataset.bound = "true";

        installButton.addEventListener("click", async () => {
            if (isStandalone() || wasInstalled() || installInProgress) {
                showAlreadyInstalled();
                return;
            }

            installInProgress = true;
            installButton.disabled = true;

            try {
                if (supportsWebInstall()) {
                    try {
                        await navigator.install();
                        markInstalled();
                        showAlreadyInstalled();
                        return;
                    } catch (error) {
                        if (error?.name === "AbortError") {
                            setStatus("Installation was cancelled.");
                            return;
                        }
                        console.warn("Web Install API failed, trying fallback:", error);
                    }
                }

                if (deferredPrompt) {
                    const promptEvent = deferredPrompt;
                    deferredPrompt = null;

                    await promptEvent.prompt();
                    const choice = await promptEvent.userChoice;

                    if (choice?.outcome === "accepted") {
                        markInstalled();
                        showAlreadyInstalled();
                    } else {
                        setStatus("Installation was cancelled.");
                    }
                    return;
                }

                setStatus("Use Chrome's menu to choose “Install app” or “Add to home screen”.");
            } catch (error) {
                console.warn("Misuki app installation failed:", error);
                setStatus("Use Chrome's menu to choose “Install app” or “Add to home screen”.");
            } finally {
                installInProgress = false;

                if (!wasInstalled() && !isStandalone() && installButton) {
                    installButton.disabled = false;
                }
            }
        });
    }

    async function runDiagnostics() {
        const result = {
            https: location.protocol === "https:",
            standalone: isStandalone(),
            rememberedInstalled: wasInstalled(),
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
                    manifest.id === "/installed-app" &&
                    typeof manifest.name === "string" &&
                    typeof manifest.short_name === "string" &&
                    manifest.start_url === "/installed-app" &&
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

        if (isStandalone() || wasInstalled()) {
            showAlreadyInstalled();
        } else if (result.installabilityCore && (result.beforeInstallPrompt || result.webInstallApi)) {
            setStatus("Install Misuki from Chrome’s menu.");
        }

        return result;
    }

    window.addEventListener("beforeinstallprompt", event => {
        if (isStandalone() || wasInstalled()) {
            return;
        }

        event.preventDefault();
        deferredPrompt = event;
        bindInstallUi();
        setStatus("Ready to install.");
    });

    window.addEventListener("appinstalled", () => {
        deferredPrompt = null;
        markInstalled();
        showAlreadyInstalled();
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
                // One-time migration: remove stale Misuki registrations/caches so Chrome cannot keep an older PWA shell.
                const registrations = await navigator.serviceWorker.getRegistrations();
                await Promise.all(registrations.map(registration => registration.unregister()));
                const cacheNames = await caches.keys();
                await Promise.all(cacheNames.filter(name => name.startsWith("misuki-pwa-")).map(name => caches.delete(name)));

                const registration = await navigator.serviceWorker.register(
                    "/service-worker.js?v=10",
                    { scope: "/" }
                );
                await Promise.race([registration.update(), new Promise(resolve => setTimeout(resolve, 3000))]);
                await Promise.race([navigator.serviceWorker.ready, new Promise(resolve => setTimeout(resolve, 3000))]);
                setTimeout(() => registration.update().catch(() => {}), 1000);
                setInterval(() => registration.update().catch(() => {}), 15 * 60 * 1000);
            } catch (error) {
                console.warn("Misuki service worker registration failed:", error);
            }
        }

        bindInstallUi();
        setStatus(`Misuki PWA build ${PWA_BUILD} is active.`);
        runDiagnostics().catch(error => console.warn("Misuki PWA diagnostics failed:", error));
    });
})();