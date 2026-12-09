(() => {
    let deferredPrompt = null;
    let installButton = null;
    let reasonElement = null;
    let installInProgress = false;
    let installabilityChecked = false;

    const INSTALL_STATE_KEY = "misuki_pwa_installed_v3";

    const isStandalone = () =>
        window.matchMedia("(display-mode: standalone)").matches ||
        window.navigator.standalone === true;

    const wasInstalled = () => {
        try {
            return localStorage.getItem(INSTALL_STATE_KEY) === "true";
        } catch {
            return false;
        }
    };

    const markInstalled = () => {
        try { localStorage.setItem(INSTALL_STATE_KEY, "true"); } catch {}
    };

    function showReason(message) {
        if (!reasonElement) return;
        reasonElement.textContent = message;
        reasonElement.style.display = message ? "block" : "none";
    }

    function showAlreadyInstalled() {
        if (!installButton) return;
        installButton.disabled = true;
        installButton.innerHTML = "<span>Already installed</span>";
        installButton.setAttribute("aria-label", "Misuki is already installed");
        showReason("");
    }

    async function checkInstallability() {
        if (installabilityChecked || isStandalone() || wasInstalled()) return;
        installabilityChecked = true;

        if (location.protocol !== "https:" && location.hostname !== "localhost") {
            showReason("Misuki cannot be installed because this page is not using a secure HTTPS connection.");
            return;
        }

        if (!("serviceWorker" in navigator)) {
            showReason("Misuki cannot be installed because this browser does not support service workers.");
            return;
        }

        try {
            const manifestResponse = await fetch("/manifest.json", {
                cache: "no-store",
                credentials: "same-origin"
            });
            if (!manifestResponse.ok) {
                showReason("Misuki cannot be installed because the app manifest could not be loaded.");
                return;
            }

            const manifest = await manifestResponse.json();
            if (!manifest || manifest.id !== "/app" || manifest.start_url !== "/app" || manifest.display !== "standalone") {
                showReason("Misuki cannot be installed because its app manifest is not configured correctly.");
                return;
            }

            const registration = await navigator.serviceWorker.getRegistration("/");
            if (!registration) {
                showReason("Misuki cannot be installed because its app service has not become active yet. Please wait a moment and try again.");
                return;
            }

            if (!navigator.serviceWorker.controller && !registration.active) {
                showReason("Misuki cannot be installed because its app service has not become active yet. Please reload the page and try again.");
                return;
            }

            if (!deferredPrompt) {
                showReason("Chrome has not offered the native Misuki installation prompt yet. This can happen when Chrome has not marked the site as installable on this device.");
            }
        } catch (error) {
            console.warn("Misuki installability check failed:", error);
            showReason("Misuki could not verify whether this browser currently supports installation.");
        }
    }

    function bindInstallButton() {
        installButton = document.getElementById("misukiInstallButton");
        reasonElement = document.getElementById("misukiInstallReason");
        if (!installButton || installButton.dataset.bound === "true") return;
        installButton.dataset.bound = "true";

        installButton.addEventListener("click", async () => {
            if (isStandalone() || wasInstalled()) {
                showAlreadyInstalled();
                return;
            }

            if (!deferredPrompt) {
                await checkInstallability();
                return;
            }

            if (installInProgress) return;

            installInProgress = true;
            installButton.disabled = true;
            showReason("");

            try {
                const promptEvent = deferredPrompt;
                deferredPrompt = null;
                await promptEvent.prompt();
                const choice = await promptEvent.userChoice;

                if (choice && choice.outcome === "accepted") {
                    markInstalled();
                    showAlreadyInstalled();
                } else {
                    showReason("Installation was cancelled. Tap Install Misuki to try again.");
                }
            } catch (error) {
                console.warn("Misuki PWA installation failed:", error);
                showReason("Misuki could not be installed because the browser rejected the installation request.");
            } finally {
                installInProgress = false;
                if (!wasInstalled() && !isStandalone() && installButton) {
                    installButton.disabled = false;
                }
            }
        });

        if (isStandalone() || wasInstalled()) showAlreadyInstalled();
    }

    window.addEventListener("beforeinstallprompt", event => {
        if (isStandalone() || wasInstalled()) return;
        event.preventDefault();
        deferredPrompt = event;
        showReason("");
        bindInstallButton();
    });

    window.addEventListener("appinstalled", () => {
        deferredPrompt = null;
        markInstalled();
        showAlreadyInstalled();
    });

    const serviceWorkerReady = ("serviceWorker" in navigator)
        ? navigator.serviceWorker.register(
            "/service-worker.js?v=30",
            { scope: "/" }
        ).then(async registration => {
            await registration.update();
            await navigator.serviceWorker.ready;
            return registration;
        }).catch(error => {
            console.warn("Misuki service worker registration failed:", error);
            return null;
        })
        : Promise.resolve(null);

    window.addEventListener("load", async () => {
        bindInstallButton();

        if (isStandalone() || wasInstalled()) {
            showAlreadyInstalled();
            return;
        }

        if (!("serviceWorker" in navigator)) {
            showReason("This browser does not support the service required to install Misuki.");
            return;
        }

        const registration = await serviceWorkerReady;
        if (!registration) {
            showReason("Misuki cannot be installed because its app service could not be started.");
        }
    });
})();