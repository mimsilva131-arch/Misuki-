(() => {
    let deferredPrompt = null;

    function isStandalone() {
        return window.matchMedia("(display-mode: standalone)").matches ||
            window.navigator.standalone === true;
    }

    function createInstallButton() {
        if (document.getElementById("misukiInstallApp") || isStandalone()) {
            return;
        }

        const button = document.createElement("button");
        button.id = "misukiInstallApp";
        button.type = "button";
        button.textContent = "Install Misuki";
        button.setAttribute("aria-label", "Install Misuki app");

        Object.assign(button.style, {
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

        button.addEventListener("click", async () => {
            if (!deferredPrompt) {
                return;
            }

            deferredPrompt.prompt();
            await deferredPrompt.userChoice;
            deferredPrompt = null;
            button.remove();
        });

        document.body.appendChild(button);
    }

    window.addEventListener("beforeinstallprompt", (event) => {
        event.preventDefault();
        deferredPrompt = event;
        createInstallButton();
    });

    window.addEventListener("appinstalled", () => {
        deferredPrompt = null;
        document.getElementById("misukiInstallApp")?.remove();
    });

    if ("serviceWorker" in navigator) {
        window.addEventListener("load", () => {
            navigator.serviceWorker.register("/service-worker.js", { scope: "/" })
                .catch((error) => console.warn("Misuki service worker registration failed:", error));
        });
    }
})();
