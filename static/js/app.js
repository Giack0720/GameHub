// Piccoli miglioramenti dell'interfaccia, senza dipendenze esterne.
document.addEventListener("DOMContentLoaded", () => {
    // Conferma di eliminazione con modale invece del dialog nativo del browser.
    const modal = document.getElementById("confirm-modal");
    let pendingForm = null;

    const bindDeleteConfirm = (form) => {
        if (!form.querySelector(".delete-btn") || form.dataset.confirmBound === "1") return;
        form.dataset.confirmBound = "1";
        form.addEventListener("submit", (event) => {
            if (form.dataset.confirmed === "1") return;
            event.preventDefault();
            pendingForm = form;
            if (modal) modal.hidden = false;
        });
    };

    document.querySelectorAll("form").forEach(bindDeleteConfirm);

    const cancel = document.getElementById("confirm-cancel");
    const confirm = document.getElementById("confirm-ok");

    if (cancel) cancel.addEventListener("click", () => {
        pendingForm = null;
        if (modal) modal.hidden = true;
    });

    if (confirm) confirm.addEventListener("click", () => {
        if (modal) modal.hidden = true;
        if (!pendingForm) return;
        pendingForm.dataset.confirmed = "1";
        pendingForm.requestSubmit();
        pendingForm = null;
    });

    if (modal) modal.addEventListener("click", (event) => {
        if (event.target === modal) {
            modal.hidden = true;
            pendingForm = null;
        }
    });

    // Click su una scheda gioco apre il modale di modifica dedicato.
    const openEditModal = (card) => {
        if (!card) return;
        const target = document.getElementById(card.dataset.editTarget);
        if (target) target.hidden = false;
    };

    document.querySelectorAll("[data-edit-target]").forEach((card) => {
        card.addEventListener("click", (event) => {
            if (event.target.closest("button, form, a")) return;
            openEditModal(card);
        });
        card.addEventListener("keydown", (event) => {
            if (event.key === "Enter" || event.key === " ") {
                event.preventDefault();
                openEditModal(card);
            }
        });
    });

    document.querySelectorAll(".open-edit-btn").forEach((button) => {
        button.addEventListener("click", (event) => {
            event.stopPropagation();
            openEditModal(button.closest("[data-edit-target]"));
        });
    });

    document.querySelectorAll("[data-close-modal]").forEach((button) => {
        button.addEventListener("click", () => {
            const backdrop = button.closest(".modal-backdrop");
            if (backdrop) backdrop.hidden = true;
        });
    });

    document.querySelectorAll(".modal-backdrop").forEach((backdrop) => {
        backdrop.addEventListener("click", (event) => {
            if (event.target === backdrop) backdrop.hidden = true;
        });
    });

    document.addEventListener("keydown", (event) => {
        if (event.key !== "Escape") return;
        document.querySelectorAll(".modal-backdrop").forEach((backdrop) => {
            backdrop.hidden = true;
        });
    });

    // Pannello valutazioni: si aggiorna da solo ogni pochi secondi.
    const ratingsBody = document.getElementById("ratings-body");
    if (ratingsBody) {
        const panel = ratingsBody.closest(".ratings-panel");
        const token = panel ? panel.dataset.csrf : "";
        const esc = (value) => String(value ?? "").replace(/[&<>"']/g, (ch) => ({
            "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
        })[ch]);

        const refreshRatings = async () => {
            try {
                const response = await fetch("/admin/live-data", { headers: { "Accept": "application/json" } });
                if (!response.ok) return;
                const data = await response.json();
                ratingsBody.innerHTML = data.ratings.length
                    ? data.ratings.map((row) => `
                        <tr>
                            <td>#${row.id || row.game_id || "—"}</td>
                            <td>${esc(row.username || row.uploader || "—")}</td>
                            <td>${esc(row.game_name)}</td>
                            <td>${row.vote ? row.vote + "/10" : "Nessun voto"}</td>
                            <td>${row.id
                                ? `<form action="/admin/delete-vote/${row.id}" method="POST"><input type="hidden" name="csrf_token" value="${token}"><button type="submit" class="delete-btn">Elimina</button></form>`
                                : '<span class="muted">—</span>'}</td>
                        </tr>`).join("")
                    : '<tr><td colspan="5">Nessun videogioco presente.</td></tr>';
                ratingsBody.querySelectorAll("form").forEach(bindDeleteConfirm);

                const ratingsCount = document.getElementById("ratings-count");
                if (ratingsCount) ratingsCount.textContent = data.total_votes + " valutazioni";
                const gamesCount = document.getElementById("games-count");
                if (gamesCount) gamesCount.textContent = data.total_games + " giochi";
            } catch (error) {
                // Rete non disponibile: i dati già mostrati restano validi.
            }
        };

        refreshRatings();
        setInterval(refreshRatings, 5000);
    }

    // Pulsante "Aggiungi un videogioco": apre il modale dedicato.
    const addButton = document.getElementById("open-add-game");
    if (addButton) addButton.addEventListener("click", () => {
        const modal = document.getElementById("add-game-modal");
        if (modal) modal.hidden = false;
    });

    // File picker in italiano + anteprima immediata dell'immagine scelta.
    document.querySelectorAll('input[type="file"][accept*="image"]').forEach((input) => {
        input.addEventListener("change", () => {
            const file = input.files && input.files[0];
            const field = input.closest(".file-field");
            const nameLabel = field ? field.querySelector(".file-name") : null;
            const modal = input.closest(".modal-backdrop");
            const preview = modal ? modal.querySelector(".modal-preview") : null;

            const reset = () => {
                input.value = "";
                if (nameLabel) nameLabel.textContent = "Nessun file selezionato";
            };

            if (!file) {
                if (nameLabel) nameLabel.textContent = "Nessun file selezionato";
                return;
            }
            if (!file.type.startsWith("image/")) {
                window.alert("Seleziona un file immagine valido.");
                reset();
                return;
            }
            if (file.size > 5 * 1024 * 1024) {
                window.alert("L'immagine non può superare 5 MB.");
                reset();
                return;
            }

            if (nameLabel) nameLabel.textContent = file.name;
            if (preview) {
                if (preview.dataset.objectUrl) URL.revokeObjectURL(preview.dataset.objectUrl);
                const url = URL.createObjectURL(file);
                preview.dataset.objectUrl = url;
                preview.src = url;
                preview.hidden = false;
                const placeholder = modal ? modal.querySelector(".preview-placeholder") : null;
                if (placeholder) placeholder.hidden = true;
            }
        });
    });
});
