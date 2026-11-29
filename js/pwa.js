(() => {
    let deferredPrompt = null;
    let installButton = null;
    let statusElement = null;

    const isStandalone = () =>
        window.matchMedia("(display-mode: standalone)").matches ||
        window.navigator.standalone === true;

    const supportsWebInstall = () =>
        typeof Navigator !== "undefined" &&
        typeof Navigator.prototype.install === "function";

    function removeInstallButton() {
        installButton?.remove();
        installButton = null;
    }

    function setStatus(message) {
        if (statusElement) {
            statusElement.textContent = message;
        }
    }

    function createInstallUi() {
        if (installButton || isStandalone()) return;

        const card = document.createElement("div");
        card.id = "misukiPwaInstall";
        Object.assign(card.style, {
            position: "fixed",
            right: "16px",
            bottom: "16px",
            zIndex: "9999",
            maxWidth: "calc(100vw - 32px)",
            padding: "14px",
            border: "1px solid rgba(88,166,255,.35)",
            borderRadius: "16px",
            background: "#111722",
            color: "#fff",
            boxShadow: "0 12px 35px rgba(0,0,0,.4)",
            font: "14px system-ui, sans-serif"
        });

        const title = document.createElement("strong");
        title.textContent = "Misuki app";
        title.style.display = "block";
        title.style.marginBottom = "8px";

        statusElement = document.createElement("div");
        statusElement.style.marginBottom = "10px";
        statusElement.style.opacity = ".85";
        statusElement.textContent = "A verificar a instalação…";

        installButton = document.createElement("button");
        installButton.type = "button";
        installButton.textContent = "Instalar Misuki";
        installButton.setAttribute("aria-label", "Instalar Misuki");

        Object.assign(installButton.style, {
            border: "0",
            borderRadius: "10px",
            padding: "10px 14px",
            background: "#5865f2",
            color: "#fff",
            font: "600 14px system-ui, sans-serif",
            cursor: "pointer"
        });

        installButton.addEventListener("click", async () => {
            installButton.setAttribute("aria-disabled", "true");
            try {
                if (supportsWebInstall()) {
                    await navigator.install();
                    setStatus("Instalação concluída ou aplicação aberta.");
                    removeInstallButton();
                    return;
                }

                if (deferredPrompt) {
                    const promptEvent = deferredPrompt;
                    deferredPrompt = null;
                    await promptEvent.prompt();
                    const choice = await promptEvent.userChoice;

                    if (choice?.outcome === "accepted") {
                        setStatus("Misuki foi instalado.");
                        removeInstallButton();
                    } else {
                        setStatus("A instalação foi cancelada.");
                    }
                    return;
                }

                setStatus("O Chrome ainda não disponibilizou a instalação automática. Usa o menu ⋮ do Chrome e procura “Instalar Misuki”.");
            } catch (error) {
                console.warn("Misuki app installation failed:", error);
                setStatus("A instalação não pôde ser iniciada. Abre o diagnóstico para ver o requisito em falta.");
            } finally {
                installButton?.removeAttribute("aria-disabled");
            }
        });

        card.append(title, statusElement, installButton);
        document.body.appendChild(card);
    }

    async function runDiagnostics() {
        const result = {
            https: location.protocol === "https:",
            standalone: isStandalone(),
            serviceWorkerSupported: "serviceWorker" in navigator,
            serviceWorkerRegistered: false,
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
                    manifest.id === "/" &&
                    typeof manifest.name === "string" &&
                    typeof manifest.short_name === "string" &&
                    manifest.start_url === "/" &&
                    manifest.display === "standalone" &&
                    manifest.prefer_related_applications === false;

                for (const requiredSize of ["192x192", "512x512"]) {
                    const icon = (manifest.icons || []).find(item => item.sizes === requiredSize);
                    if (!icon) {
                        result.icons.push(requiredSize + ":missing");
                        continue;
                    }
                    const iconResponse = await fetch(icon.src, {
                        cache: "no-store",
                        credentials: "same-origin"
                    });
                    result.icons.push(
                        requiredSize + ":" +
                        (iconResponse.ok ? "ok" : "http-" + iconResponse.status) +
                        ":" +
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
            } catch (error) {
                result.serviceWorkerError = String(error);
            }
        }

        window.__misukiPwaDiagnostics = result;
        console.info("Misuki PWA diagnostics:", result);

        if (result.https && result.manifest && result.manifestContentType.includes("manifest+json") &&
            result.manifestFields && result.icons.every(item => item.endsWith(":ok")) &&
            result.serviceWorkerRegistered) {
            setStatus(
                result.beforeInstallPrompt || result.webInstallApi
                    ? "Pronto para instalar."
                    : "PWA válida. O Chrome ainda está a decidir quando disponibiliza a instalação."
            );
        } else {
            setStatus("A PWA ainda tem um requisito por validar. Diagnóstico disponível na consola.");
        }
    }

    window.addEventListener("beforeinstallprompt", event => {
        event.preventDefault();
        deferredPrompt = event;
        createInstallUi();
        setStatus("Pronto para instalar.");
        runDiagnostics();
    });

    window.addEventListener("appinstalled", () => {
        deferredPrompt = null;
        removeInstallButton();
    });

    window.addEventListener("load", async () => {
        if ("serviceWorker" in navigator) {
            try {
                await navigator.serviceWorker.register("/service-worker.js?v=3", { scope: "/" });
            } catch (error) {
                console.warn("Misuki service worker registration failed:", error);
            }
        }

        await runDiagnostics();

        if (supportsWebInstall()) {
            createInstallUi();
        }
    });
})();
