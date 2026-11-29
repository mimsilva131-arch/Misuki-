(() => {
    let deferredPrompt = null;
    let installButton = null;

    function isStandalone() {
        return window.matchMedia("(display-mode: standalone)").matches ||
            window.navigator.standalone === true;
    }

    function supportsWebInstall() {
        return typeof Navigator.prototype.install === "function";
    }

    function removeInstallButton() {
        installButton?.remove();
        installButton = null;
    }

    function createInstallButton() {
        if (installButton || isStandalone()) {
            return;
        }

        installButton = document.createElement("button");
        installButton.id = "misukiInstallApp";
        installButton.type = "button";
        installButton.textContent = "Install Misuki";
        installButton.setAttribute("aria-label", "Install Misuki app");

        Object.assign(installButton.style, {
            position: "fixed",
            right: "18px",
            bottom: "18px",
            zIndex: "9999",
            border: "1px solid rgba(88, 166, 255, .45)",
            borderRadius: "14px",
            padding: "11px 16px",
            background: "#111722",
            color: "#fff",
            font: "600 14px system-ui, sans-serif",
            boxShadow: "0 10px 30px rgba(0,0,0,.35)",
            cursor: "pointer"
        });

        installButton.addEventListener("click", async () => {
            installButton.setAttribute("aria-disabled", "true");

            try {
                if (supportsWebInstall()) {
                    await navigator.install();
                    removeInstallButton();
                    return;
                }

                if (deferredPrompt) {
                    const promptEvent = deferredPrompt;
                    deferredPrompt = null;
                    await promptEvent.prompt();
                    const choice = await promptEvent.userChoice;

                    if (choice?.outcome === "accepted") {
                        removeInstallButton();
                    } else if (!deferredPrompt) {
                        removeInstallButton();
                    }
                }
            } catch (error) {
                console.warn("Misuki app installation failed:", error);
            } finally {
                installButton?.removeAttribute("aria-disabled");
            }
        });

        document.body.appendChild(installButton);
    }

    function updateInstallAvailability() {
        if (isStandalone()) {
            removeInstallButton();
            return;
        }

        if (supportsWebInstall() || deferredPrompt) {
            createInstallButton();
        }
    }

    window.addEventListener("beforeinstallprompt", (event) => {
        event.preventDefault();
        deferredPrompt = event;
        updateInstallAvailability();
    });

    window.addEventListener("appinstalled", () => {
        deferredPrompt = null;
        removeInstallButton();
    });

    if ("serviceWorker" in navigator) {
        window.addEventListener("load", () => {
            navigator.serviceWorker.register("/service-worker.js?v=2", { scope: "/" })
                .catch((error) => console.warn("Misuki service worker registration failed:", error));
        });
    }

    window.addEventListener("load", updateInstallAvailability);
})();
