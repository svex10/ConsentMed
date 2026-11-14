(() => {
    const copy = document.getElementById("consent-copy-fingerprint");
    if (!copy || !navigator.clipboard?.writeText) return;

    const fingerprint = document.getElementById("consent-fingerprint");
    const feedback = document.getElementById("consent-fingerprint-feedback");
    copy.hidden = false;
    copy.addEventListener("click", async () => {
        try {
            await navigator.clipboard.writeText(fingerprint.textContent.trim());
            feedback.textContent = "Empreinte copiée.";
        } catch {
            feedback.textContent = "Sélectionnez l’empreinte pour la copier.";
        }
    });
})();

(() => {
    const trigger = document.getElementById("consent-revoke-open");
    const dialog = document.getElementById("consent-revoke-dialog");
    if (!trigger || typeof dialog?.showModal !== "function") return;

    const cancel = document.getElementById("consent-revoke-cancel");
    trigger.setAttribute("aria-haspopup", "dialog");
    trigger.addEventListener("click", (event) => {
        if (event.button !== 0 || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
        dialog.showModal();
        event.preventDefault();
    });
    cancel.addEventListener("click", () => dialog.close());
    dialog.addEventListener("close", () => trigger.focus());
})();
