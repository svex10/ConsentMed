(() => {
    const json = document.getElementById("fhir-json");
    if (!json) return;

    const form = document.getElementById("fhir-export-form");
    const download = document.getElementById("fhir-download");
    const copy = document.getElementById("fhir-copy");
    const feedback = document.getElementById("fhir-feedback");
    const exported = new URL(download.href).searchParams;
    const canCopy = typeof navigator.clipboard?.writeText === "function";

    function selection(params) {
        return JSON.stringify([params.getAll("ressources").sort(), params.get("consentement") || ""]);
    }

    function updateActions() {
        const current = new URLSearchParams(new FormData(form));
        const changed = selection(current) !== selection(exported);
        download.hidden = changed;
        copy.hidden = changed || !canCopy;
        feedback.textContent = changed ? "Mettez à jour l’aperçu pour exporter la nouvelle sélection." : "";
    }

    form.addEventListener("change", updateActions);
    window.addEventListener("pageshow", updateActions);
    updateActions();

    if (canCopy) {
        copy.addEventListener("click", async () => {
            try {
                await navigator.clipboard.writeText(json.textContent);
                feedback.textContent = "JSON copié.";
            } catch {
                feedback.textContent = "Sélectionnez le texte de l’aperçu pour le copier.";
            }
        });
    }
})();
