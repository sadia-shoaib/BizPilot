/* Suppliers — sourcing comparison, contacts and price catalogues. */
(function () {
  "use strict";
  const Api = window.BizApi;
  const UI = window.BizUI;
  const App = window.BizApp;

  const suppliersView = {
    async render(el) {
      let suppliers = [];
      let ingredients = [];
      const canManage = App.canManage;

      el.innerHTML =
        '<div class="page-head"><div><h2>Suppliers</h2>' +
        '<div class="sub">Compare landing prices, lead times and ratings. The scoring weighs price 60%, lead time 25% and rating 15%.</div></div>' +
        '<div class="actions">' + (canManage ? '<button class="btn btn-primary btn-sm" id="addSupplier">' + UI.icon("plus") + "Add supplier</button>" : "") + "</div></div>" +
        '<section class="card mb-16"><div class="card-head"><div><h3>Supplier comparison</h3><div class="sub">Ask the Procurement Agent\'s scoring engine who to buy from</div></div></div>' +
        '<div class="card-body"><div class="grid grid-3">' +
        '<div class="field"><label>Ingredient</label><select class="select" id="cmpIngredient"><option value="">Select ingredient…</option></select></div>' +
        '<div class="field"><label>Quantity needed</label><input class="input" id="cmpQty" type="number" min="1" step="1" value="10"></div>' +
        '<div class="field" style="justify-content:flex-end"><label>&nbsp;</label><button class="btn btn-primary" id="runCompare">' + UI.icon("scale") + "Compare suppliers</button></div>" +
        '</div><div id="cmpResults" class="mt-16"></div></div></section>' +
        '<div class="grid grid-4" id="supStats">' + UI.skeletonCards(4, 96) + "</div>" +
        '<div class="grid grid-2 mt-16" id="supGrid">' + UI.skeletonCards(2, 260) + "</div>";

      UI.refreshIcons();
      const addBtn = document.getElementById("addSupplier");
      if (addBtn) addBtn.addEventListener("click", () => openSupplierModal(null));

      try {
        const results = await Promise.all([Api.get("/api/suppliers"), Api.get("/api/inventory")]);
        suppliers = results[0] || [];
        ingredients = results[1] || [];
      } catch (err) {
        document.getElementById("supGrid").innerHTML = UI.errorState(err.message);
        UI.refreshIcons();
        return;
      }
      document.getElementById("cmpIngredient").innerHTML =
        '<option value="">Select ingredient…</option>' +
        ingredients.map((ing) => '<option value="' + ing.id + '">' + UI.esc(ing.name) + " (" + ing.unit + ")</option>").join("");
      renderStats();
      renderSuppliers();

      document.getElementById("runCompare").addEventListener("click", async () => {
        const ingredientId = Number(document.getElementById("cmpIngredient").value);
        const qty = Number(document.getElementById("cmpQty").value || 0);
        const box = document.getElementById("cmpResults");
        if (!ingredientId || !(qty > 0)) {
          UI.toast("Pick an ingredient and a positive quantity.", "warning");
          return;
        }
        box.innerHTML = '<div class="skeleton sk-line w60"></div><div class="skeleton sk-line w80"></div>';
        try {
          const result = await Api.get("/api/suppliers/compare", { ingredient_id: ingredientId, quantity: qty });
          if (!result.options || !result.options.length) {
            box.innerHTML = UI.emptyState({ icon: "package-x", title: "No supplier offers this", text: result.reasoning || "No active supplier lists this ingredient." });
            UI.refreshIcons();
            return;
          }
          const rows = result.options
            .map((opt) => {
              const recommended = opt.supplier_id === result.recommended_supplier_id;
              return (
                "<tr" + (recommended ? ' style="background:var(--teal-soft)"' : "") + ">" +
                "<td><div class=\"cell-main\">" + UI.esc(opt.supplier_name) + "</div>" +
                (recommended ? '<span class="chip chip-teal">Recommended</span>' : "") + "</td>" +
                '<td class="num">' + UI.fmtMoney(opt.unit_price) + "</td>" +
                '<td class="num">' + opt.order_quantity + "</td>" +
                '<td class="num strong">' + UI.fmtMoney(opt.estimated_cost) + "</td>" +
                '<td class="num">' + opt.lead_time_days + "d</td>" +
                '<td class="num">' + opt.rating.toFixed(1) + " / 5</td>" +
                '<td class="num"><span class="chip ' + (recommended ? "chip-teal" : "chip-gray") + '">' + opt.score.toFixed(2) + "</span></td></tr>"
              );
            })
            .join("");
          box.innerHTML =
            '<div class="table-wrap" style="border:1px solid var(--border);border-radius:10px"><table class="bp compact"><thead><tr><th>Supplier</th><th class="num">Unit price</th><th class="num">Order qty</th><th class="num">Est. cost</th><th class="num">Lead</th><th class="num">Rating</th><th class="num">Score</th></tr></thead><tbody>' +
            rows + "</tbody></table></div>" +
            '<div class="rec-action-box mt-12 small"><b>' + UI.esc(result.ingredient_name) + " × " + result.quantity + ":</b> " + UI.esc(result.reasoning) + "</div>";
          UI.refreshIcons();
        } catch (err) {
          box.innerHTML = UI.errorState(err.message);
          UI.refreshIcons();
        }
      });

      function renderStats() {
        const avgRating = suppliers.length ? suppliers.reduce((sum, s) => sum + s.rating, 0) / suppliers.length : 0;
        const avgLead = suppliers.length ? suppliers.reduce((sum, s) => sum + s.lead_time_days, 0) / suppliers.length : 0;
        const lines = suppliers.reduce((sum, s) => sum + (s.products || []).length, 0);
        document.getElementById("supStats").innerHTML =
          '<div class="card kpi"><div class="kpi-label">Active suppliers</div><div class="kpi-value">' + suppliers.length + "</div>" +
          '<div class="kpi-sub"><span class="muted">Vetted sourcing partners</span></div><div class="kpi-icon teal">' + UI.icon("handshake") + "</div></div>" +
          '<div class="card kpi"><div class="kpi-label">Average rating</div><div class="kpi-value">' + avgRating.toFixed(1) + "</div>" +
          '<div class="kpi-sub"><span class="muted">Out of 5</span></div><div class="kpi-icon amber">' + UI.icon("star") + "</div></div>" +
          '<div class="card kpi"><div class="kpi-label">Average lead time</div><div class="kpi-value">' + avgLead.toFixed(1) + "d</div>" +
          '<div class="kpi-sub"><span class="muted">Days to delivery</span></div><div class="kpi-icon">' + UI.icon("timer") + "</div></div>" +
          '<div class="card kpi"><div class="kpi-label">Catalogue lines</div><div class="kpi-value">' + lines + "</div>" +
          '<div class="kpi-sub"><span class="muted">Ingredient price points</span></div><div class="kpi-icon violet">' + UI.icon("table-2") + "</div></div>";
        UI.refreshIcons();
      }

      function renderSuppliers() {
        const grid = document.getElementById("supGrid");
        if (!suppliers.length) {
          grid.innerHTML = UI.emptyState({ icon: "handshake", title: "No suppliers yet", text: "Add a supplier to start comparing sourcing options." });
          UI.refreshIcons();
          return;
        }
        grid.innerHTML = suppliers
          .map((sup) => {
            const productRows = (sup.products || [])
              .map(
                (prod) =>
                  '<tr><td>' + UI.esc(prod.ingredient_name || "") + "</td>" +
                  '<td class="num">' + UI.fmtMoney(prod.unit_price) + " / " + UI.esc(prod.unit || "unit") + "</td>" +
                  '<td class="num">' + prod.min_order_quantity + "</td>" +
                  '<td class="num">' + prod.lead_time_days + "d</td>" +
                  '<td><span class="chip ' + (prod.in_stock ? "chip-green" : "chip-red") + ' chip-dot">' + (prod.in_stock ? "In stock" : "Out of stock") + "</span></td></tr>"
              )
              .join("");
            return (
              '<div class="card pad">' +
              '<div class="flex justify-between items-start gap-12">' +
              '<div class="flex gap-12"><span class="agent-avatar teal" style="width:42px;height:42px">' + UI.icon("building-2") + "</span>" +
              "<div><b style=\"font-size:14.5px;color:var(--heading)\">" + UI.esc(sup.name) + "</b>" +
              '<div class="tiny muted mt-8">' + UI.esc(sup.contact_name || "No contact") + " · " + UI.esc(sup.phone || "No phone") + "</div></div></div>" +
              '<div class="flex gap-8">' +
              (canManage
                ? '<button class="btn btn-ghost btn-sm" data-edit="' + sup.id + '" title="Edit">' + UI.icon("pencil") + "</button>" +
                  '<button class="btn btn-ghost btn-sm" data-price="' + sup.id + '" title="Add price">' + UI.icon("plus-circle") + "</button>" +
                  '<button class="btn btn-ghost btn-sm" data-del="' + sup.id + '" title="Deactivate" style="color:var(--red)">' + UI.icon("trash-2") + "</button>"
                : "") +
              "</div></div>" +
              '<div class="flex gap-8 wrap mt-12">' +
              '<span class="chip chip-amber">' + UI.icon("star") + sup.rating.toFixed(1) + "</span>" +
              '<span class="chip chip-outline">' + sup.lead_time_days + "d lead</span>" +
              '<span class="chip chip-outline">' + (sup.products || []).length + " products</span></div>" +
              '<p class="tiny muted mt-12" style="min-height:20px">' + UI.esc(sup.notes || sup.address || "") + "</p>" +
              ((sup.products || []).length
                ? '<details class="mt-8"><summary class="small strong" style="cursor:pointer;color:var(--primary)">Price catalogue (' + sup.products.length + ")</summary>" +
                  '<div class="table-wrap mt-8"><table class="bp compact"><thead><tr><th>Ingredient</th><th class="num">Price</th><th class="num">MOQ</th><th class="num">Lead</th><th>Stock</th></tr></thead><tbody>' +
                  productRows + "</tbody></table></div></details>"
                : '<p class="tiny muted mt-8">No catalogue lines yet — add one to include this supplier in comparisons.</p>') +
              "</div>"
            );
          })
          .join("");
        UI.refreshIcons();
        grid.querySelectorAll("[data-edit]").forEach((btn) =>
          btn.addEventListener("click", () => openSupplierModal(suppliers.find((s) => String(s.id) === btn.dataset.edit)))
        );
        grid.querySelectorAll("[data-price]").forEach((btn) => btn.addEventListener("click", () => openPriceModal(Number(btn.dataset.price))));
        grid.querySelectorAll("[data-del]").forEach((btn) =>
          btn.addEventListener("click", async () => {
            const supplier = suppliers.find((s) => String(s.id) === btn.dataset.del);
            const ok = await UI.confirm({ title: "Deactivate " + supplier.name + "?", text: "Existing purchase orders are unaffected.", danger: true, confirmText: "Deactivate" });
            if (!ok) return;
            try {
              await Api.del("/api/suppliers/" + supplier.id);
              UI.toast(supplier.name + " deactivated.", "success");
              renderAll();
            } catch (err) {
              UI.toastError(err);
            }
          })
        );
      }

      async function renderAll() {
        const results = await Promise.all([Api.get("/api/suppliers"), Api.get("/api/inventory")]);
        suppliers = results[0] || [];
        ingredients = results[1] || [];
        renderStats();
        renderSuppliers();
      }

      function openSupplierModal(supplier) {
        const editing = Boolean(supplier);
        UI.openModal({
          title: editing ? "Edit " + supplier.name : "Add supplier",
          subtitle: "Sourcing partners and their delivery terms",
          size: "lg",
          body:
            '<div class="form-grid">' +
            '<div class="field"><label>Business name</label><input class="input" id="sfName" value="' + UI.esc(supplier ? supplier.name : "") + '"></div>' +
            '<div class="field"><label>Contact person</label><input class="input" id="sfContact" value="' + UI.esc(supplier ? supplier.contact_name : "") + '"></div>' +
            '<div class="field"><label>Phone</label><input class="input" id="sfPhone" value="' + UI.esc(supplier ? supplier.phone : "") + '"></div>' +
            '<div class="field"><label>Email</label><input class="input" id="sfEmail" value="' + UI.esc(supplier ? supplier.email : "") + '"></div>' +
            '<div class="field"><label>Lead time (days)</label><input class="input" id="sfLead" type="number" min="0" max="30" value="' + (supplier ? supplier.lead_time_days : 2) + '"></div>' +
            '<div class="field"><label>Rating (0–5)</label><input class="input" id="sfRating" type="number" min="0" max="5" step="0.1" value="' + (supplier ? supplier.rating : 4) + '"></div>' +
            '<div class="field span-2"><label>Address</label><input class="input" id="sfAddress" value="' + UI.esc(supplier ? supplier.address : "") + '"></div>' +
            '<div class="field span-2"><label>Notes</label><textarea class="textarea" id="sfNotes">' + UI.esc(supplier ? supplier.notes : "") + "</textarea></div>" +
            "</div>",
          footer: '<button class="btn btn-outline" data-role="cancel">Cancel</button><button class="btn btn-primary" data-role="save">' + (editing ? "Save changes" : "Add supplier") + "</button>",
        });
        document.querySelector('#modalRoot [data-role="cancel"]').addEventListener("click", UI.closeModal);
        document.querySelector('#modalRoot [data-role="save"]').addEventListener("click", async () => {
          const payload = {
            name: document.getElementById("sfName").value.trim(),
            contact_name: document.getElementById("sfContact").value.trim(),
            phone: document.getElementById("sfPhone").value.trim(),
            email: document.getElementById("sfEmail").value.trim(),
            address: document.getElementById("sfAddress").value.trim(),
            lead_time_days: Number(document.getElementById("sfLead").value || 2),
            rating: Number(document.getElementById("sfRating").value || 4),
            notes: document.getElementById("sfNotes").value.trim(),
          };
          if (!payload.name) {
            UI.toast("Business name is required.", "warning");
            return;
          }
          try {
            if (editing) await Api.patch("/api/suppliers/" + supplier.id, payload);
            else await Api.post("/api/suppliers", payload);
            UI.closeModal();
            UI.toast(payload.name + (editing ? " updated." : " added."), "success");
            await renderAll();
          } catch (err) {
            UI.toastError(err);
          }
        });
      }

      function openPriceModal(supplierId) {
        UI.openModal({
          title: "Add catalogue price",
          subtitle: "Feed the comparison engine with real unit prices",
          body:
            '<div class="form-grid">' +
            '<div class="field span-2"><label>Ingredient</label><select class="select" id="ppIngredient">' +
            ingredients.map((ing) => '<option value="' + ing.id + '">' + UI.esc(ing.name) + " (" + ing.unit + ")</option>").join("") +
            "</select></div>" +
            '<div class="field"><label>Unit price</label><input class="input" id="ppPrice" type="number" min="0.01" step="1" value="100"></div>' +
            '<div class="field"><label>Min order quantity</label><input class="input" id="ppMoq" type="number" min="0.1" step="0.5" value="1"></div>' +
            '<div class="field"><label>Lead time (days)</label><input class="input" id="ppLead" type="number" min="0" max="30" value="2"></div>' +
            '<div class="field"><label class="check-row" style="margin-top:26px"><input type="checkbox" id="ppStock" checked> In stock</label></div>' +
            "</div>",
          footer: '<button class="btn btn-outline" data-role="cancel">Cancel</button><button class="btn btn-primary" data-role="save">Save price</button>',
        });
        document.querySelector('#modalRoot [data-role="cancel"]').addEventListener("click", UI.closeModal);
        document.querySelector('#modalRoot [data-role="save"]').addEventListener("click", async () => {
          try {
            await Api.post("/api/suppliers/" + supplierId + "/products", {
              ingredient_id: Number(document.getElementById("ppIngredient").value),
              unit_price: Number(document.getElementById("ppPrice").value || 0),
              min_order_quantity: Number(document.getElementById("ppMoq").value || 1),
              lead_time_days: Number(document.getElementById("ppLead").value || 2),
              in_stock: document.getElementById("ppStock").checked,
            });
            UI.closeModal();
            UI.toast("Catalogue price saved.", "success");
            await renderAll();
          } catch (err) {
            UI.toastError(err);
          }
        });
      }
    },
  };

  window.BizViews.suppliers = suppliersView;
})();
