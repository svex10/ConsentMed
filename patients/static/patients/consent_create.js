(() => {
    const selectAll = document.getElementById("consent-select-all");
    if (selectAll) {
        const categories = Array.from(document.querySelectorAll('input[name="categories"]'));
        const updateLabel = () => {
            selectAll.textContent = categories.every((box) => box.checked)
                ? "Tout désélectionner"
                : "Tout sélectionner";
        };

        selectAll.hidden = false;
        selectAll.addEventListener("click", () => {
            const checked = !categories.every((box) => box.checked);
            categories.forEach((box) => { box.checked = checked; });
            updateLabel();
        });
        categories.forEach((box) => box.addEventListener("change", updateLabel));
        updateLabel();
    }

    const shortcuts = document.getElementById("consent-period-shortcuts");
    if (!shortcuts) return;

    const start = document.getElementById("id_starts_on");
    const end = document.getElementById("id_ends_on");
    const preview = document.getElementById("consent-period-preview");
    const firstAllowedDate = start.min;
    const millisecondsPerDay = 86_400_000;

    const updatePeriod = () => {
        end.min = start.value >= firstAllowedDate ? start.value : firstAllowedDate;
        const days = (end.valueAsNumber - start.valueAsNumber) / millisecondsPerDay + 1;
        preview.textContent = start.validity.valid && end.validity.valid && days >= 1
            ? `${days} jour${days === 1 ? "" : "s"} de validité`
            : "";
    };

    shortcuts.querySelectorAll("button[data-months]").forEach((button) => {
        button.addEventListener("click", () => {
            if (!start.reportValidity()) return;

            const finish = new Date(start.valueAsNumber);
            const startDay = finish.getUTCDate();
            finish.setUTCDate(1);
            finish.setUTCMonth(finish.getUTCMonth() + Number(button.dataset.months));
            const lastDay = new Date(finish);
            lastDay.setUTCMonth(lastDay.getUTCMonth() + 1, 0);
            finish.setUTCDate(Math.min(startDay - 1, lastDay.getUTCDate()));
            finish.setTime(Math.min(finish.getTime(), Date.UTC(9999, 11, 31)));
            end.valueAsNumber = finish.getTime();
            updatePeriod();
        });
    });
    start.addEventListener("input", updatePeriod);
    end.addEventListener("input", updatePeriod);
    shortcuts.hidden = false;
    updatePeriod();
})();
