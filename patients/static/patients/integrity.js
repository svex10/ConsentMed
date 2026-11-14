(() => {
    if (!navigator.clipboard?.writeText) return;

    const feedback = document.getElementById("integrity-copy-feedback");
    for (const button of document.querySelectorAll("[data-fingerprint]")) {
        const fingerprint = document.getElementById(button.dataset.fingerprint);
        button.hidden = false;
        button.addEventListener("click", async () => {
            try {
                await navigator.clipboard.writeText(fingerprint.textContent.trim());
                feedback.textContent = "Empreinte copiée.";
            } catch {
                feedback.textContent = "Sélectionnez l’empreinte pour la copier.";
            }
        });
    }
})();
