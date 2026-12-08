(() => {
    let deferredPrompt = null;
    let installButton = null;
    let reasonElement = null;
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
                showReason(
                    location.protocol !== "https:" && location.hostname !== "localhost"
                        ? "Misuki can only be installed over a secure HTTPS connection."
                        : "Your browser has not made the Misuki install option available yet."
                );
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

    window.addEventListener("load", async () => {
        bindInstallButton();

        if (isStandalone() || wasInstalled()) {
            showAlreadyInstalled();
            return;
        }

        if (location.protocol !== "https:" && location.hostname !== "localhost") {
            showReason("Misuki can only be installed over a secure HTTPS connection.");
        }

        if ("serviceWorker" in navigator) {
            try {
                const registration = await navigator.serviceWorker.register(
                    "/service-worker.js?v=28",
                    { scope: "/" }
                );
                await registration.update();
            } catch (error) {
                console.warn("Misuki service worker registration failed:", error);
                showReason("Misuki cannot be installed because its background app service could not be started.");
            }
        } else {
            showReason("This browser does not support the service required to install Misuki.");
        }
    });
})();