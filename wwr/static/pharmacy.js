(function () {
    "use strict";

    const sidebar = document.getElementById("sidebar");
    const menuToggle = document.getElementById("menu-toggle");
    if (menuToggle && sidebar) {
        menuToggle.addEventListener("click", function () {
            sidebar.classList.toggle("open");
        });
        document.addEventListener("keydown", function (event) {
            if (event.key === "Escape") sidebar.classList.remove("open");
        });
        document.querySelectorAll(".nav-link").forEach(function (link) {
            link.addEventListener("click", function () {
                sidebar.classList.remove("open");
            });
        });
    }

    const dispenseLines = document.getElementById("dispense-lines");
    const addLine = document.getElementById("add-dispense-line");
    if (dispenseLines && addLine) {
        addLine.addEventListener("click", function () {
            const firstLine = dispenseLines.querySelector(".dispense-line");
            const clone = firstLine.cloneNode(true);
            clone.querySelector("select").selectedIndex = 0;
            clone.querySelector('input[name="quantity"]').value = "";
            clone.querySelector('textarea[name="instructions"]').value = "";
            clone.querySelector(".dispense-line-stock").textContent = "Select medicine to see stock balance at hand.";
            clone.querySelector(".remove-line").hidden = false;
            dispenseLines.appendChild(clone);
        });
        dispenseLines.addEventListener("click", function (event) {
            const remove = event.target.closest(".remove-line");
            if (remove && dispenseLines.querySelectorAll(".dispense-line").length > 1) {
                remove.closest(".dispense-line").remove();
            }
        });
        dispenseLines.addEventListener("change", function (event) {
            if (!event.target.matches('select[name="medicine_id"]')) return;
            const option = event.target.selectedOptions[0];
            const line = event.target.closest(".dispense-line");
            const stockLabel = line.querySelector(".dispense-line-stock");
            if (!option.value) {
                stockLabel.textContent = "Select medicine to see stock balance at hand.";
                stockLabel.classList.add("muted");
                return;
            }
            stockLabel.textContent = "Stock balance at hand: " + option.dataset.stock +
                " units · FEFO batch " + option.dataset.fefo +
                (option.dataset.controlled === "1" ? " · controlled: authorized pharmacist + prescription required" : "");
            stockLabel.classList.remove("muted");
        });
    }

    const patientSelect = document.getElementById("patient-select");
    const patientAlert = document.getElementById("patient-alert");
    if (patientSelect && patientAlert) {
        patientSelect.addEventListener("change", function () {
            const option = patientSelect.selectedOptions[0];
            const notes = option.dataset.notes || "";
            patientAlert.textContent = notes ? "Patient notes / allergy alert: " + notes : "No allergy or medication notes recorded.";
            patientAlert.hidden = !option.value;
            patientAlert.classList.toggle("notice-danger", Boolean(notes));
        });
    }

    const medicineFilter = document.getElementById("adjustment-medicine");
    const batchFilter = document.getElementById("adjustment-batch");
    if (medicineFilter && batchFilter) {
        medicineFilter.addEventListener("change", function () {
            const medicineId = medicineFilter.value;
            batchFilter.value = "";
            Array.from(batchFilter.options).forEach(function (option) {
                option.hidden = Boolean(option.value && option.dataset.medicine !== medicineId);
            });
        });
    }

    document.addEventListener("click", function (event) {
        if (event.target.closest("[data-print]")) window.print();
        const exportButton = event.target.closest("[data-export]");
        if (!exportButton) return;
        const table = document.getElementById("report-stock");
        if (!table) return;
        const rows = Array.from(table.querySelectorAll("tr")).map(function (row) {
            return Array.from(row.querySelectorAll("th, td")).map(function (cell) {
                return '"' + cell.innerText.replace(/"/g, '""').trim() + '"';
            }).join(",");
        });
        const blob = new Blob(["\ufeff" + rows.join("\r\n")], { type: "text/csv;charset=utf-8" });
        const link = document.createElement("a");
        link.href = URL.createObjectURL(blob);
        link.download = "bitmoi-med-stock-report.csv";
        link.click();
        URL.revokeObjectURL(link.href);
    });
}());
