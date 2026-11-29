(() => {
    let deferredPrompt = null;
    let installButton = null;
    let statusElement = null;

    const isStandalone = () =>
        window.matchMedia("(display-mode: standalone)").matches ||
        window.navigator.standalone === true;

    const supportsWebInstall = () =>
        typeof navigator !== "undefined" &&
        typeof navigator.install === "function";

    function setStatus(message) {
        if (statusElement) statusElement.textContent = message;
    }

    function bindInstallUi() {
        installButton = document.getElementById("misukiInstallButton");
        statusElement = document.getElementById("misukiPwaInstallStatus");

        if (!installButton || installButton.dataset.bound === "true") return;
        installButton.dataset.bound = "true";

        installButton.addEventListener("click", async () => {
            installButton.disabled = true;
            try {
                if (supportsWebInstall()) {
                    await navigator.install();
                    setStatus("O pedido de instalação foi enviado ao Chrome.");
                    return;
                }

                if (deferredPrompt) {
                    const promptEvent = deferredPrompt;
                    deferredPrompt = null;
                    await promptEvent.prompt();
                    const choice = await promptEvent.userChoice;

                    if (choice?.outcome === "accepted") {
                        setStatus("Misuki foi instalado.");
                    } else {
                        setStatus("A instalação foi cancelada.");
                    }
                    return;
                }

                setStatus(
                    "O Chrome ainda não disponibilizou a instalação automática. " +
                    "Abre o menu ⋮ do Chrome e escolhe «Instalar app» ou «Adicionar ao ecrã principal»."
                );
            } catch (error) {
                console.warn("Misuki app installation failed:", error);
                setStatus(
                    "O Chrome não aceitou o pedido. Abre o menu ⋮ e procura «Instalar app»."
                );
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
            setStatus("Misuki já está instalado como aplicação.");
        } else if (result.installabilityCore && (result.beforeInstallPrompt || result.webInstallApi)) {
            setStatus("Pronto para instalar.");
        } else if (result.installabilityCore) {
            setStatus(
                "A PWA está válida. Se o botão não abrir o instalador, usa o menu ⋮ do Chrome → «Instalar app»."
            );
        } else {
            setStatus("Há um requisito técnico da PWA que ainda não passou no diagnóstico.");
        }

        return result;
    }

    window.addEventListener("beforeinstallprompt", event => {
        event.preventDefault();
        deferredPrompt = event;
        bindInstallUi();
        setStatus("Pronto para instalar.");
    });

    window.addEventListener("appinstalled", () => {
        deferredPrompt = null;
        bindInstallUi();
        setStatus("Misuki foi instalado.");
        if (installButton) installButton.style.display = "none";
    });

    window.addEventListener("load", async () => {
        bindInstallUi();

        if ("serviceWorker" in navigator) {
            try {
                const registration = await navigator.serviceWorker.register(
                    "/service-worker.js?v=4",
                    { scope: "/" }
                );
                await registration.update();
                await navigator.serviceWorker.ready;
            } catch (error) {
                console.warn("Misuki service worker registration failed:", error);
            }
        }

        bindInstallUi();
        await runDiagnostics();
    });
})();