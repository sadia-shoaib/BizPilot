/* Inventory — live stock levels, expiry risk, adjustments and the movement ledger. */
(function () {
  "use strict";
  const Api = window.BizApi;
  const UI = window.BizUI;
  const App = window.BizApp;

  function daysLeft(dateStr) {
    if (!dateStr) return null;
    const target = new Date(dateStr + "T00:00:00");
    const today = new Date();
    today.setHours(0, 0, 0, 0);
    return Math.round((target - today) / 86400000);
  }

  const inventoryView = {
    async render(el) {
      const canManage = App.canManage;
      let rows = [];
      let alerts = { low_stock: [], expiring: [], total_stock_value: 0 };
      let search = "";
      let lowOnly = false;

      el.innerHTML =
        '<div class="page-head"><div><h2>Smart inventory</h2>' +
        '<div class="sub">Every gram tracked. Adjustments create ledger entries, and waste is recorded with cost impact.</div></div>' +
        '<div class="actions">' +
        '<button class="btn btn-outline btn-sm" id="openLedger">' + UI.icon("history") + "Movement ledger</button>" +
        (canManage ? '<button class="btn btn-primary btn-sm" id="addIngredient">' + UI.icon("plus") + "Add ingredient</button>" : "") +
        "</div></div>" +
        '<div class="grid grid-4" id="invStats">' + UI.skeletonCards(4, 100) + "</div>" +
        '<div id="invAlerts" class="mt-16"></div>' +
        '<section class="card mt-16"><div class="card-head"><div><h3>Ingredients</h3><div class="sub" id="invSub">Loading…</div></div>' +
        '<div class="card-actions"><label class="check-row tiny"><input type="checkbox" id="lowOnlyToggle"> Low stock only</label>' +
        '<div class="search-field" style="width:200px">' + UI.icon("search") + '<input class="input" id="invSearch" placeholder="Search ingredients…"></div></div></div>' +
        '<div id="invTable">' + UI.skeletonTable(8, 6) + "</div></section>";

      UI.refreshIcons();

      await load();

      async function load() {
        try {
          const results = await Promise.all([
            Api.get("/api/inventory"),
            Api.get("/api/inventory/alerts"),
          ]);
          rows = results[0] || [];
          alerts = results[1] || { low_stock: [], expiring: [], total_stock_value: 0 };
          renderStats();
          renderAlerts();
          renderTable();
        } catch (err) {
          document.getElementById("invTable").innerHTML = UI.errorState(err.message, "invRetry");
          const retry = document.getElementById("invRetry");
          if (retry) retry.addEventListener("click", load);
          UI.refreshIcons();
        }
      }

      function renderStats() {
        const lowCount = rows.filter((row) => row.current_stock <= row.min_stock).length;
        const expiring = alerts.expiring || [];
        document.getElementById("invStats").innerHTML =
          '<div class="card kpi"><div class="kpi-label">Stock value</div><div class="kpi-value">' + UI.fmtMoney(alerts.total_stock_value) + "</div>" +
          '<div class="kpi-sub"><span class="muted">' + rows.length + " active ingredients</span></div>" +
          '<div class="kpi-icon teal">' + UI.icon("warehouse") + "</div></div>" +
          '<div class="card kpi"><div class="kpi-label">Below minimum</div><div class="kpi-value">' + lowCount + "</div>" +
          '<div class="kpi-sub"><span class="muted">Trigger purchase recommendations</span></div>' +
          '<div class="kpi-icon red">' + UI.icon("alert-triangle") + "</div></div>" +
          '<div class="card kpi"><div class="kpi-label">Expiring ≤ 5 days</div><div class="kpi-value">' + expiring.length + "</div>" +
          '<div class="kpi-sub"><span class="muted">Prioritise in tomorrow\'s prep</span></div>' +
          '<div class="kpi-icon amber">' + UI.icon("hourglass") + "</div></div>" +
          '<div class="card kpi"><div class="kpi-label">Movements</div><div class="kpi-value">' + UI.icon("arrow-left-right") + "</div>" +
          '<div class="kpi-sub"><span class="muted">Full audit trail per ingredient</span></div>' +
          '<div class="kpi-icon violet">' + UI.icon("history") + "</div></div>";
        UI.refreshIcons();
      }

      function renderAlerts() {
        const box = document.getElementById("invAlerts");
        const low = alerts.low_stock || [];
        const expiring = alerts.expiring || [];
        if (!low.length && !expiring.length) {
          box.innerHTML = "";
          return;
        }
        const lowChips = low
          .map(
            (item) =>
              '<span class="chip chip-red" title="Shortfall ' + item.shortfall + ' ' + item.unit + '">' +
              UI.esc(item.name) + " · " + UI.fmtQty(item.current_stock, item.unit) + "</span>"
          )
          .join("");
        const expChips = expiring
          .map((item) => {
            const days = daysLeft(item.expiry_date);
            return '<span class="chip ' + (days !== null && days <= 2 ? "chip-red" : "chip-amber") + '">' +
              UI.esc(item.name) + (days !== null ? " · " + (days < 0 ? "expired" : days + "d") : "") + "</span>";
          })
          .join("");
        box.innerHTML =
          '<div class="card pad" style="border-left:3px solid var(--amber)"><div class="flex wrap gap-16" style="align-items:flex-start">' +
          (low.length ? '<div><div class="section-title mb-8">' + UI.icon("alert-triangle") + " Low stock (" + low.length + ')</div><div class="flex gap-8 wrap">' + lowChips + "</div></div>" : "") +
          (expiring.length ? '<div><div class="section-title mb-8">' + UI.icon("hourglass") + " Expiring soon (" + expiring.length + ')</div><div class="flex gap-8 wrap">' + expChips + "</div></div>" : "") +
          '<button class="btn btn-outline btn-sm" id="fixStock" style="margin-left:auto">' + UI.icon("truck") + "Review procurement</button>" +
          "</div></div>";
        UI.refreshIcons();
        const fix = document.getElementById("fixStock");
        if (fix) fix.addEventListener("click", () => App.navigate("procurement"));
      }

      function renderTable() {
        const tableBox = document.getElementById("invTable");
        const filtered = rows.filter((row) => {
          if (lowOnly && row.current_stock > row.min_stock) return false;
          if (search && !row.name.toLowerCase().includes(search.toLowerCase())) return false;
          return true;
        });
        document.getElementById("invSub").textContent = filtered.length + " of " + rows.length + " ingredients";
        if (!filtered.length) {
          tableBox.innerHTML = UI.emptyState({ icon: "package-search", title: "No ingredients match", text: "Adjust the filter or add a new ingredient." });
          UI.refreshIcons();
          return;
        }
        const body = filtered
          .map((row) => {
            const low = row.current_stock <= row.min_stock;
            const ratio = row.min_stock > 0 ? Math.min(100, (row.current_stock / (row.min_stock * 2)) * 100) : 100;
            const days = daysLeft(row.expiry_date);
            let expiryCell = '<span class="tiny muted">—</span>';
            if (row.expiry_date) {
              const cls = days !== null && days <= 5 ? "chip-red" : days !== null && days <= 14 ? "chip-amber" : "chip-gray";
              expiryCell = '<span class="chip ' + cls + '">' + UI.fmtDate(row.expiry_date) + (days !== null ? " · " + (days < 0 ? "expired" : days + "d") : "") + "</span>";
            }
            return (
              "<tr>" +
              '<td><div class="cell-main">' + UI.esc(row.name) + '</div><div class="cell-sub">' + UI.esc(row.storage_location || "Main Store") + "</div></td>" +
              '<td style="min-width:150px"><div class="flex items-center gap-8"><div class="progress ' + (low ? "warn" : "ok") + '" style="flex:1"><span style="width:' + Math.max(5, ratio) + '%"></span></div></div>' +
              '<div class="tiny muted mt-8">' + UI.fmtQty(row.current_stock, row.unit) + " · min " + UI.fmtQty(row.min_stock, row.unit) + "</div></td>" +
              '<td class="num">' + UI.fmtMoney(row.stock_value) + "</td>" +
              "<td>" + expiryCell + "</td>" +
              "<td>" + (low ? '<span class="chip chip-red chip-dot">Low stock</span>' : '<span class="chip chip-green chip-dot">Healthy</span>') + "</td>" +
              '<td><div class="table-actions"><button class="btn btn-sm btn-outline" data-adjust="' + row.id + '">' + UI.icon("sliders-horizontal") + "Adjust</button>" +
              (canManage ? '<button class="btn btn-sm btn-ghost" data-edit="' + row.id + '" title="Edit">' + UI.icon("pencil") + "</button>" : "") +
              '<button class="btn btn-sm btn-ghost" data-moves="' + row.id + '" title="Movements">' + UI.icon("history") + "</button></div></td></tr>"
            );
          })
          .join("");
        tableBox.innerHTML =
          '<div class="table-wrap"><table class="bp"><thead><tr><th>Ingredient</th><th>Stock level</th><th class="num">Value</th><th>Expiry</th><th>Status</th><th style="text-align:right">Actions</th></tr></thead><tbody>' +
          body + "</tbody></table></div>";
        UI.refreshIcons();
        tableBox.querySelectorAll("[data-adjust]").forEach((btn) => btn.addEventListener("click", () => openAdjust(rows.find((r) => String(r.id) === btn.dataset.adjust))));
        tableBox.querySelectorAll("[data-edit]").forEach((btn) => btn.addEventListener("click", () => openEdit(rows.find((r) => String(r.id) === btn.dataset.edit))));
        tableBox.querySelectorAll("[data-moves]").forEach((btn) => btn.addEventListener("click", () => openMovements(rows.find((r) => String(r.id) === btn.dataset.moves))));
      }

      function openAdjust(row) {
        UI.openModal({
          title: "Adjust · " + row.name,
          subtitle: "Current stock: " + UI.fmtQty(row.current_stock, row.unit),
          body:
            '<div class="form-grid">' +
            '<div class="field"><label>Action</label><select class="select" id="adjDirection"><option value="add">Add stock (purchase / correction)</option><option value="remove">Remove stock (waste / spoilage)</option></select></div>' +
            '<div class="field"><label>Quantity (' + UI.esc(row.unit) + ")</label><input class=\"input\" id=\"adjQty\" type=\"number\" min=\"0.01\" step=\"0.5\" value=\"1\"></div>" +
            '<div class="field span-2"><label>Reason</label><input class="input" id="adjReason" placeholder="e.g. Milk expired, supplier delivery" value="Manual adjustment"></div>' +
            "</div>" +
            '<div class="rec-action-box mt-16 small">Negative adjustments are recorded as wastage and count toward waste cost in Finance.</div>',
          footer: '<button class="btn btn-outline" data-role="cancel">Cancel</button><button class="btn btn-primary" data-role="save">Record movement</button>',
        });
        document.querySelector('#modalRoot [data-role="cancel"]').addEventListener("click", UI.closeModal);
        document.querySelector('#modalRoot [data-role="save"]').addEventListener("click", async () => {
          const direction = document.getElementById("adjDirection").value;
          const qty = Math.abs(Number(document.getElementById("adjQty").value));
          const reason = document.getElementById("adjReason").value.trim() || "Manual adjustment";
          if (!(qty > 0)) {
            UI.toast("Quantity must be greater than zero.", "warning");
            return;
          }
          try {
            const movement = await Api.post("/api/inventory/" + row.id + "/adjust", {
              quantity: direction === "add" ? qty : -qty,
              reason,
              unit_cost: row.cost_per_unit,
            });
            UI.closeModal();
            UI.toast(
              row.name + " → " + UI.fmtQty(movement.stock_after, row.unit) + " (" + (direction === "add" ? "+" : "−") + qty + " " + row.unit + ").",
              "success"
            );
            await load();
            App.refreshBadges();
          } catch (err) {
            UI.toastError(err);
          }
        });
      }

      function openEdit(row) {
        UI.openModal({
          title: "Edit · " + row.name,
          subtitle: "Inventory thresholds and storage details",
          body:
            '<div class="form-grid">' +
            '<div class="field"><label>Minimum stock (' + UI.esc(row.unit) + ")</label><input class=\"input\" id=\"edMin\" type=\"number\" min=\"0\" step=\"0.5\" value=\"" + row.min_stock + '"></div>' +
            '<div class="field"><label>Cost per unit (' + UI.currencySymbol.trim() + ")</label><input class=\"input\" id=\"edCost\" type=\"number\" min=\"0\" step=\"1\" value=\"" + row.cost_per_unit + '"></div>' +
            '<div class="field"><label>Expiry date</label><input class="input" id="edExpiry" type="date" value="' + (row.expiry_date || "") + '"></div>' +
            '<div class="field"><label>Storage location</label><input class="input" id="edLoc" value="' + UI.esc(row.storage_location || "Main Store") + '"></div>' +
            "</div>",
          footer: '<button class="btn btn-outline" data-role="cancel">Cancel</button><button class="btn btn-primary" data-role="save">Save</button>',
        });
        document.querySelector('#modalRoot [data-role="cancel"]').addEventListener("click", UI.closeModal);
        document.querySelector('#modalRoot [data-role="save"]').addEventListener("click", async () => {
          try {
            await Api.patch("/api/inventory/" + row.id, {
              min_stock: Number(document.getElementById("edMin").value || 0),
              cost_per_unit: Number(document.getElementById("edCost").value || 0),
              expiry_date: document.getElementById("edExpiry").value || null,
              storage_location: document.getElementById("edLoc").value.trim() || "Main Store",
            });
            UI.closeModal();
            UI.toast(row.name + " updated.", "success");
            await load();
          } catch (err) {
            UI.toastError(err);
          }
        });
      }

      async function openMovements(row) {
        const modal = UI.openModal({
          title: row ? "Movements · " + row.name : "Stock movement ledger",
          subtitle: "Purchases, sales consumption, waste and adjustments",
          size: "lg",
          body: UI.skeletonTable(6, 5),
        });
        try {
          const movements = await Api.get("/api/inventory/movements", {
            ingredient_id: row ? row.id : undefined,
            limit: 60,
          });
          if (!movements.length) {
            modal.body.innerHTML = UI.emptyState({ icon: "history", title: "No movements yet", text: "Adjustments appear here as soon as they are recorded." });
            UI.refreshIcons();
            return;
          }
          const rowsHtml = movements
            .map((m) => {
              const positive = m.quantity > 0;
              return (
                "<tr><td>" + UI.chip(m.movement_type) + '</td><td class="cell-main">' + UI.esc(m.ingredient_name || "") + "</td>" +
                '<td class="num" style="color:' + (positive ? "var(--green)" : "var(--red)") + '">' + (positive ? "+" : "") + UI.fmtNum(m.quantity, 2) + "</td>" +
                '<td class="num">' + UI.fmtNum(m.stock_after, 2) + "</td>" +
                '<td><div class="small">' + UI.esc(m.reason || "") + '</div><div class="cell-sub">' + UI.fmtDateTime(m.created_at) + "</div></td></tr>"
              );
            })
            .join("");
          modal.body.innerHTML =
            '<div class="table-wrap" style="border:1px solid var(--border);border-radius:10px"><table class="bp compact"><thead><tr><th>Type</th><th>Ingredient</th><th class="num">Change</th><th class="num">Stock after</th><th>Reason & time</th></tr></thead><tbody>' +
            rowsHtml + "</tbody></table></div>";
          UI.refreshIcons();
        } catch (err) {
          modal.body.innerHTML = UI.errorState(err.message);
          UI.refreshIcons();
        }
      }

      function openAdd() {
        UI.openModal({
          title: "Add ingredient",
          subtitle: "Opening stock is recorded as an initial movement",
          body:
            '<div class="form-grid">' +
            '<div class="field"><label>Name</label><input class="input" id="niName" placeholder="e.g. Mozzarella"></div>' +
            '<div class="field"><label>Unit</label><input class="input" id="niUnit" placeholder="kg, litres, pcs" value="kg"></div>' +
            '<div class="field"><label>Opening stock</label><input class="input" id="niStock" type="number" min="0" step="0.5" value="0"></div>' +
            '<div class="field"><label>Minimum stock</label><input class="input" id="niMin" type="number" min="0" step="0.5" value="5"></div>' +
            '<div class="field"><label>Cost per unit</label><input class="input" id="niCost" type="number" min="0" step="1" value="100"></div>' +
            '<div class="field"><label>Expiry date</label><input class="input" id="niExpiry" type="date"></div>' +
            '<div class="field span-2"><label>Storage location</label><input class="input" id="niLoc" value="Main Store"></div>' +
            "</div>",
          footer: '<button class="btn btn-outline" data-role="cancel">Cancel</button><button class="btn btn-primary" data-role="save">Add ingredient</button>',
        });
        document.querySelector('#modalRoot [data-role="cancel"]').addEventListener("click", UI.closeModal);
        document.querySelector('#modalRoot [data-role="save"]').addEventListener("click", async () => {
          const name = document.getElementById("niName").value.trim();
          if (!name) {
            UI.toast("Name is required.", "warning");
            return;
          }
          try {
            await Api.post("/api/inventory", {
              name,
              unit: document.getElementById("niUnit").value.trim() || "kg",
              current_stock: Number(document.getElementById("niStock").value || 0),
              min_stock: Number(document.getElementById("niMin").value || 0),
              cost_per_unit: Number(document.getElementById("niCost").value || 0),
              expiry_date: document.getElementById("niExpiry").value || null,
              storage_location: document.getElementById("niLoc").value.trim() || "Main Store",
            });
            UI.closeModal();
            UI.toast(name + " added to inventory.", "success");
            await load();
            App.refreshBadges();
          } catch (err) {
            UI.toastError(err);
          }
        });
      }

      const addBtn = document.getElementById("addIngredient");
      if (addBtn) addBtn.addEventListener("click", openAdd);
      document.getElementById("openLedger").addEventListener("click", () => openMovements(null));
      document.getElementById("invSearch").addEventListener(
        "input",
        UI.debounce((event) => {
          search = event.target.value.trim();
          renderTable();
        }, 220)
      );
      document.getElementById("lowOnlyToggle").addEventListener("change", (event) => {
        lowOnly = event.target.checked;
        renderTable();
      });
    },
  };

  window.BizViews.inventory = inventoryView;
})();
