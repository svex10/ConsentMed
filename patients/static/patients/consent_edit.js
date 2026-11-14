(() => {
    const professional = document.getElementById("id_professional");
    const organization = document.getElementById("consent-edit-organization");
    const end = document.getElementById("id_ends_on");
    const originalEnd = document.getElementById("consent-edit-original-end");

    const updateOrganization = () => {
        const selected = professional.selectedOptions[0];
        organization.value = selected?.value
            ? selected.dataset.organization || "Non renseigné"
            : organization.dataset.current;
    };

    const updateEndDate = () => {
        const changed = Boolean(end.value && end.value !== originalEnd.dataset.date);
        end.classList.toggle("consent-edit-date-changed", changed);
        originalEnd.hidden = !changed;
    };

    professional.addEventListener("change", updateOrganization);
    end.addEventListener("input", updateEndDate);
    updateOrganization();
    updateEndDate();
})();
