(() => {
    let deferredPrompt = null;
    let installButton = null;
    let installInProgress = false;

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

    function showAlreadyInstalled() {
        if (!installButton) return;
        installButton.disabled = true;
        installButton.innerHTML = "<span>Already installed</span>";
        installButton.setAttribute("aria-label", "Misuki is already installed");
    }

    function bindInstallButton() {
        installButton = document.getElementById("misukiInstallButton");
        if (!installButton || installButton.dataset.bound === "true") return;
        installButton.dataset.bound = "true";

        installButton.addEventListener("click", async () => {
            if (isStandalone() || wasInstalled()) {
                showAlreadyInstalled();
                return;
            }
            if (!deferredPrompt || installInProgress) return;

            installInProgress = true;
            installButton.disabled = true;

            try {
                const promptEvent = deferredPrompt;
                deferredPrompt = null;
                await promptEvent.prompt();
                const choice = await promptEvent.userChoice;
                if (choice && choice.outcome === "accepted") {
                    markInstalled();
                    showAlreadyInstalled();
                }
            } catch (error) {
                console.warn("Misuki PWA installation failed:", error);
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
        bindInstallButton();
    });

    window.addEventListener("appinstalled", () => {
        deferredPrompt = null;
        markInstalled();
        showAlreadyInstalled();
    });

    window.addEventListener("load", async () => {
        bindInstallButton();

        if ("serviceWorker" in navigator) {
            try {
                const registration = await navigator.serviceWorker.register(
                    "/service-worker.js?v=28",
                    { scope: "/" }
                );
                await registration.update();
            } catch (error) {
                console.warn("Misuki service worker registration failed:", error);
            }
        }

        bindInstallButton();
    });
})();