/* Procurement — AI-drafted purchase orders, owner approval, receiving and supplier sourcing. */
(function () {
  "use strict";
  const Api = window.BizApi;
  const UI = window.BizUI;
  const App = window.BizApp;

  const STATUS_TABS = ["", "pending_approval", "approved", "ordered", "received", "cancelled"];

  const procurementView = {
    async render(el) {
      const state = { tab: "orders", status: "", orders: [], approvals: [], suppliers: [] };

      el.innerHTML =
        '<div class="page-head"><div><h2>Procurement</h2>' +
        '<div class="sub">The Procurement Agent drafts orders from shortages — nothing is purchased until the owner approves.</div></div>' +
        '<div class="actions">' +
        '<button class="btn btn-outline btn-sm" id="runSourcing">' + UI.icon("sparkles") + "AI sourcing run</button>" +
        (App.canManage ? '<button class="btn btn-primary btn-sm" id="newPO">' + UI.icon("plus") + "New purchase order</button>" : "") +
        "</div></div>" +
        '<div class="grid grid-4" id="poStats">' + UI.skeletonCards(4, 100) + "</div>" +
        '<div class="flex items-center justify-between wrap gap-12 mt-16 mb-12">' +
        '<div class="segmented" id="procTabs"><button data-tab="orders" class="active">Purchase orders</button><button data-tab="approvals">Approvals <span class="chip chip-amber" id="apprCount" style="margin-left:5px">0</span></button></div>' +
        '<div class="segmented" id="statusTabs">' +
        STATUS_TABS.map((s) => '<button data-status="' + s + '" class="' + (s === "" ? "active" : "") + '">' + (s ? UI.titleCase(s.replace("_", " ")) : "All") + "</button>").join("") +
        "</div></div>" +
        '<section class="card" id="procBody">' + UI.skeletonTable(7, 6) + "</section>";

      UI.refreshIcons();
      document.getElementById("runSourcing").addEventListener("click", () => {
        App.navigate("agents");
        UI.toast("Run the “Demand → Procurement” workflow to let the agents draft POs.", "info");
      });
      const newPO = document.getElementById("newPO");
      if (newPO) newPO.addEventListener("click", () => openCreatePO());

      document.querySelectorAll("#procTabs button").forEach((btn) => {
        btn.addEventListener("click", () => {
          state.tab = btn.dataset.tab;
          document.querySelectorAll("#procTabs button").forEach((b) => b.classList.toggle("active", b === btn));
          document.getElementById("statusTabs").style.display = state.tab === "orders" ? "" : "none";
          renderBody();
        });
      });
      document.querySelectorAll("#statusTabs button").forEach((btn) => {
        btn.addEventListener("click", () => {
          state.status = btn.dataset.status;
          document.querySelectorAll("#statusTabs button").forEach((b) => b.classList.toggle("active", b === btn));
          renderBody();
        });
      });

      await load();

      async function load() {
        try {
          const results = await Promise.all([
            Api.get("/api/procurement/orders"),
            Api.get("/api/procurement/approvals").catch(() => []),
            Api.get("/api/suppliers").catch(() => []),
          ]);
          state.orders = results[0] || [];
          state.approvals = results[1] || [];
          state.suppliers = results[2] || [];
          renderStats();
          renderBody();
        } catch (err) {
          document.getElementById("procBody").innerHTML = UI.errorState(err.message, "procRetry");
          const retry = document.getElementById("procRetry");
          if (retry) retry.addEventListener("click", load);
          UI.refreshIcons();
        }
      }

      function renderStats() {
        const pending = state.orders.filter((po) => po.status === "pending_approval").length;
        const inFlight = state.orders.filter((po) => po.status === "approved" || po.status === "ordered").length;
        const spend = state.orders.filter((po) => po.status !== "cancelled").reduce((sum, po) => sum + po.total, 0);
        const received = state.orders.filter((po) => po.status === "received").length;
        document.getElementById("poStats").innerHTML =
          '<div class="card kpi"><div class="kpi-label">Awaiting approval</div><div class="kpi-value">' + pending + "</div>" +
          '<div class="kpi-sub"><span class="muted">Owner review required</span></div><div class="kpi-icon amber">' + UI.icon("clock") + "</div></div>" +
          '<div class="card kpi"><div class="kpi-label">In flight</div><div class="kpi-value">' + inFlight + "</div>" +
          '<div class="kpi-sub"><span class="muted">Approved or ordered</span></div><div class="kpi-icon">' + UI.icon("truck") + "</div></div>" +
          '<div class="card kpi"><div class="kpi-label">Committed spend</div><div class="kpi-value">' + UI.fmtMoney(spend) + "</div>" +
          '<div class="kpi-sub"><span class="muted">Excluding cancelled POs</span></div><div class="kpi-icon teal">' + UI.icon("banknote") + "</div></div>" +
          '<div class="card kpi"><div class="kpi-label">Received</div><div class="kpi-value">' + received + "</div>" +
          '<div class="kpi-sub"><span class="muted">Stock updated on receipt</span></div><div class="kpi-icon green">' + UI.icon("package-check") + "</div></div>";
        const badge = document.getElementById("apprCount");
        if (badge) badge.textContent = state.approvals.length;
        UI.refreshIcons();
      }

      function renderBody() {
        const box = document.getElementById("procBody");
        if (state.tab === "approvals") return renderApprovals(box);
        const items = state.orders.filter((po) => !state.status || po.status === state.status);
        if (!items.length) {
          box.innerHTML = UI.emptyState({
            icon: "clipboard-check",
            title: state.status ? "No orders with this status" : "No purchase orders yet",
            text: "Run the Demand → Procurement workflow or create one manually.",
          });
          UI.refreshIcons();
          return;
        }
        const rows = items
          .map((po) => {
            const itemSummary = (po.items || []).map((i) => i.ingredient_name).filter(Boolean).slice(0, 3).join(", ");
            return (
              "<tr>" +
              '<td><div class="cell-main mono" style="font-size:12px">' + UI.esc(po.po_number) + "</div>" +
              '<div class="cell-sub">' + UI.fmtDate(po.created_at) + "</div></td>" +
              "<td><div>" + UI.esc(po.supplier ? po.supplier.name : "Supplier #" + po.supplier_id) + "</div>" +
              '<div class="cell-sub truncate" style="max-width:200px">' + UI.esc(itemSummary || "—") + "</div></td>" +
              '<td class="num">' + (po.items || []).length + "</td>" +
              '<td class="num strong">' + UI.fmtMoney(po.total) + "</td>" +
              "<td>" + UI.chip(po.status) + (po.created_by_agent ? ' <span class="tiny muted">AI</span>' : "") + "</td>" +
              "<td>" + actionButtons(po) + "</td></tr>"
            );
          })
          .join("");
        box.innerHTML =
          '<div class="table-wrap"><table class="bp"><thead><tr><th>PO</th><th>Supplier & items</th><th class="num">Lines</th><th class="num">Total</th><th>Status</th><th style="text-align:right">Actions</th></tr></thead><tbody>' +
          rows + "</tbody></table></div>";
        UI.refreshIcons();
        box.querySelectorAll("[data-view]").forEach((btn) =>
          btn.addEventListener("click", () => openPODetail(items.find((po) => String(po.id) === btn.dataset.view)))
        );
        box.querySelectorAll("[data-approve]").forEach((btn) =>
          btn.addEventListener("click", () => decide(items.find((po) => String(po.id) === btn.dataset.approve), "approve"))
        );
        box.querySelectorAll("[data-reject]").forEach((btn) =>
          btn.addEventListener("click", () => decide(items.find((po) => String(po.id) === btn.dataset.reject), "reject"))
        );
        box.querySelectorAll("[data-order]").forEach((btn) =>
          btn.addEventListener("click", () => advanceOrder(items.find((po) => String(po.id) === btn.dataset.order)))
        );
        box.querySelectorAll("[data-receive]").forEach((btn) =>
          btn.addEventListener("click", () => openReceive(items.find((po) => String(po.id) === btn.dataset.receive)))
        );
      }

      function actionButtons(po) {
        let html = '<div class="table-actions">';
        if (po.status === "pending_approval") {
          if (App.isAdmin) {
            html += '<button class="btn btn-sm btn-success" data-approve="' + po.id + '">' + UI.icon("check") + "Approve</button>" +
              '<button class="btn btn-sm btn-danger" data-reject="' + po.id + '">' + UI.icon("x") + "Reject</button>";
          } else {
            html += '<span class="chip chip-amber" title="Only the owner (admin) can approve purchases">Owner approval</span>';
          }
        }
        if (po.status === "approved") {
          html += '<button class="btn btn-sm btn-outline" data-order="' + po.id + '">' + UI.icon("send") + "Mark ordered</button>";
        }
        if (po.status === "ordered") {
          html += '<button class="btn btn-sm btn-primary" data-receive="' + po.id + '">' + UI.icon("package-check") + "Receive</button>";
        }
        html += '<button class="btn btn-sm btn-ghost" data-view="' + po.id + '" title="View">' + UI.icon("eye") + "</button></div>";
        return html;
      }

      function renderApprovals(box) {
        if (!state.approvals.length) {
          box.innerHTML = UI.emptyState({
            icon: "shield-check",
            title: "No pending approvals",
            text: "When agents draft purchase orders, they queue here for the owner's decision.",
          });
          UI.refreshIcons();
          return;
        }
        box.innerHTML =
          '<div class="card-body"><div class="stack">' +
          state.approvals
            .map((req) => {
              const payload = req.payload || {};
              const lines = (payload.items || [])
                .map((item) => UI.esc(item.ingredient_name || "Ingredient #" + item.ingredient_id) + " · " + item.ordered_quantity + " @ " + UI.fmtMoney(item.unit_price))
                .join("<br>");
              return (
                '<div class="card pad" style="border-left:3px solid var(--amber)">' +
                '<div class="flex justify-between items-start gap-12 wrap"><div style="flex:1;min-width:220px">' +
                '<div class="flex items-center gap-8 wrap mb-8">' + UI.agentBadge(req.requested_by_agent) + UI.chip("pending_approval") + "</div>" +
                "<b>" + UI.esc(req.title) + "</b>" +
                '<p class="small muted mt-8">' + UI.esc(req.summary) + "</p>" +
                (lines ? '<div class="small mt-12" style="line-height:1.7">' + lines + "</div>" : "") +
                '<div class="tiny muted mt-8">Requested ' + UI.timeAgo(req.created_at) + " · reference PO #" + UI.esc(req.reference_id) + "</div></div>" +
                '<div class="flex gap-8 wrap">' +
                (App.isAdmin
                  ? '<button class="btn btn-success btn-sm" data-approve="' + req.reference_id + '">' + UI.icon("shield-check") + "Approve</button>" +
                    '<button class="btn btn-danger btn-sm" data-reject="' + req.reference_id + '">' + UI.icon("x") + "Reject</button>"
                  : '<span class="chip chip-amber">Owner approval required</span>') +
                '<button class="btn btn-outline btn-sm" data-view="' + req.reference_id + '">' + UI.icon("eye") + "View PO</button>" +
                "</div></div></div>"
              );
            })
            .join("") +
          "</div></div>";
        UI.refreshIcons();
        box.querySelectorAll("[data-approve]").forEach((btn) =>
          btn.addEventListener("click", () => decide(state.orders.find((po) => String(po.id) === btn.dataset.approve) || { id: Number(btn.dataset.approve) }, "approve"))
        );
        box.querySelectorAll("[data-reject]").forEach((btn) =>
          btn.addEventListener("click", () => decide(state.orders.find((po) => String(po.id) === btn.dataset.reject) || { id: Number(btn.dataset.reject) }, "reject"))
        );
        box.querySelectorAll("[data-view]").forEach((btn) =>
          btn.addEventListener("click", () => {
            const po = state.orders.find((p) => String(p.id) === btn.dataset.view);
            if (po) openPODetail(po);
            else load().then(() => {
              const found = state.orders.find((p) => String(p.id) === btn.dataset.view);
              if (found) openPODetail(found);
            });
          })
        );
      }

      async function decide(po, action) {
        if (!po) return;
        const label = po.po_number || "PO #" + po.id;
        if (action === "approve") {
          const ok = await UI.confirm({
            title: "Approve " + label + "?",
            text: "Approving authorises the purchase. The operations workflow will resume automatically.",
            confirmText: "Approve purchase",
          });
          if (!ok) return;
          const comment = (await UI.prompt({ title: "Approval note", placeholder: "Optional comment", confirmText: "Approve" })) ;
          if (comment === null) return;
          try {
            await Api.post("/api/procurement/orders/" + po.id + "/approve", { comment: comment || "" });
            UI.toast(label + " approved — the supplier can be notified.", "success");
            await load();
            App.refreshBadges();
          } catch (err) {
            UI.toastError(err);
          }
        } else {
          const reason = await UI.prompt({ title: "Reject " + label, placeholder: "Reason for rejection", confirmText: "Reject purchase" });
          if (reason === null) return;
          try {
            await Api.post("/api/procurement/orders/" + po.id + "/reject", { comment: reason || "" });
            UI.toast(label + " rejected.", "success");
            await load();
            App.refreshBadges();
          } catch (err) {
            UI.toastError(err);
          }
        }
      }

      async function advanceOrder(po) {
        if (!po) return;
        try {
          await Api.post("/api/procurement/orders/" + po.id + "/order");
          UI.toast(po.po_number + " marked as ordered.", "success");
          await load();
        } catch (err) {
          UI.toastError(err);
        }
      }

      function openReceive(po) {
        if (!po) return;
        const rows = (po.items || [])
          .map(
            (item) =>
              '<div class="flex items-center gap-8" style="padding:8px 0;border-bottom:1px dashed var(--border)">' +
              '<div style="flex:1"><b class="small">' + UI.esc(item.ingredient_name || "Ingredient") + "</b>" +
              '<div class="tiny muted">Ordered ' + item.ordered_quantity + " " + UI.esc(item.unit || "") + "</div></div>" +
              '<input class="input" data-item="' + item.id + '" type="number" min="0" step="0.5" value="' + Math.max(0, item.ordered_quantity - item.received_quantity) + '" style="width:110px">' +
              "</div>"
          )
          .join("");
        UI.openModal({
          title: "Receive " + po.po_number,
          subtitle: "Received quantities are added to inventory and recorded as purchase movements",
          body: rows + '<p class="tiny muted mt-12">Adjust quantities for partial deliveries. Receiving updates stock immediately.</p>',
          footer: '<button class="btn btn-outline" data-role="cancel">Cancel</button><button class="btn btn-primary" data-role="confirm">' + UI.icon("package-check") + "Confirm receipt</button>",
        });
        document.querySelector('#modalRoot [data-role="cancel"]').addEventListener("click", UI.closeModal);
        document.querySelector('#modalRoot [data-role="confirm"]').addEventListener("click", async () => {
          const items = Array.from(document.querySelectorAll("#modalRoot [data-item]")).map((input) => ({
            item_id: Number(input.dataset.item),
            received_quantity: Number(input.value || 0),
          }));
          try {
            await Api.post("/api/procurement/orders/" + po.id + "/receive", { items });
            UI.closeModal();
            UI.toast(po.po_number + " received — inventory updated.", "success");
            await load();
            App.refreshBadges();
          } catch (err) {
            UI.toastError(err);
          }
        });
      }

      function openPODetail(po) {
        if (!po) return;
        const itemsRows = (po.items || [])
          .map(
            (item) =>
              "<tr><td>" + UI.esc(item.ingredient_name || "") + '</td><td class="num">' + item.ordered_quantity + " " + UI.esc(item.unit || "") +
              '</td><td class="num">' + UI.fmtMoney(item.unit_price) + '</td><td class="num strong">' + UI.fmtMoney(item.line_total) + "</td></tr>"
          )
          .join("");
        const timeline = [
          { label: "Created", at: po.created_at, done: true },
          { label: "Approved", at: po.approved_at, done: Boolean(po.approved_at) },
          { label: "Expected delivery", at: po.expected_delivery, done: Boolean(po.expected_delivery) },
          { label: "Received", at: po.received_at, done: Boolean(po.received_at) },
        ];
        UI.openModal({
          title: "Purchase order " + po.po_number,
          subtitle: (po.supplier ? po.supplier.name : "Supplier") + " · " + UI.fmtMoney(po.total),
          size: "lg",
          body:
            '<div class="flex items-center gap-8 wrap mb-16">' + UI.chip(po.status) +
            (po.created_by_agent ? UI.agentBadge(po.created_by_agent) : '<span class="chip chip-outline">Created by staff</span>') + "</div>" +
            '<div class="table-wrap" style="border:1px solid var(--border);border-radius:10px"><table class="bp compact"><thead><tr><th>Ingredient</th><th class="num">Qty</th><th class="num">Unit price</th><th class="num">Line total</th></tr></thead><tbody>' +
            itemsRows + "</tbody></table></div>" +
            '<div class="cart-totals mt-16"><div class="row"><span>Subtotal</span><span>' + UI.fmtMoney(po.subtotal) + "</span></div>" +
            '<div class="row"><span>Tax</span><span>' + UI.fmtMoney(po.tax_amount) + "</span></div>" +
            '<div class="row grand"><span>Total</span><span>' + UI.fmtMoney(po.total) + "</span></div></div>" +
            '<div class="mt-16"><span class="tiny muted strong" style="text-transform:uppercase;letter-spacing:.06em">Timeline</span>' +
            timeline
              .map(
                (step) =>
                  '<div class="flex items-center gap-8" style="padding:5px 0"><span class="chip ' + (step.done ? "chip-green" : "chip-gray") + '" style="width:8px;height:8px;padding:0"></span>' +
                  '<span class="small ' + (step.done ? "" : "muted") + '">' + step.label + (step.at ? " · " + UI.fmtDateTime(step.at) : "") + "</span></div>"
              )
              .join("") +
            "</div>" +
            (po.notes ? '<p class="small muted mt-12">Notes: ' + UI.esc(po.notes) + "</p>" : ""),
          footer: '<button class="btn btn-outline" data-role="close">Close</button>',
        });
        document.querySelector('#modalRoot [data-role="close"]').addEventListener("click", UI.closeModal);
      }

      function openCreatePO() {
        if (!state.suppliers.length) {
          UI.toast("Add a supplier first from the Suppliers page.", "warning");
          App.navigate("suppliers");
          return;
        }
        const supplierOptions = state.suppliers
          .map((sup) => '<option value="' + sup.id + '">' + UI.esc(sup.name) + " · " + sup.lead_time_days + "d lead</option>")
          .join("");
        UI.openModal({
          title: "New purchase order",
          subtitle: "Manual orders still require owner approval before ordering",
          size: "lg",
          body:
            '<div class="form-grid"><div class="field"><label>Supplier</label><select class="select" id="poSupplier">' + supplierOptions + "</select></div>" +
            '<div class="field"><label>Notes</label><input class="input" id="poNotes" placeholder="Optional delivery instructions"></div></div>' +
            '<div class="flex items-center justify-between mt-16 mb-8"><span class="section-title">' + UI.icon("list-plus") + "Line items</span>" +
            '<button class="btn btn-outline btn-sm" id="addPOLine">' + UI.icon("plus") + "Add line</button></div>" +
            '<div id="poLines"></div><p class="tiny muted mt-8">Prices come from the supplier catalogue. Orders are created as pending approval.</p>',
          footer: '<button class="btn btn-outline" data-role="cancel">Cancel</button><button class="btn btn-primary" data-role="submit">' + UI.icon("send") + "Create PO</button>",
        });
        const supplierSelect = document.getElementById("poSupplier");
        const linesBox = document.getElementById("poLines");

        function supplierProducts() {
          const supplier = state.suppliers.find((sup) => String(sup.id) === supplierSelect.value);
          return supplier ? supplier.products || [] : [];
        }

        function addLine() {
          const products = supplierProducts();
          if (!products.length) {
            UI.toast("This supplier has no catalogue prices yet — add them on the Suppliers page.", "warning");
            return;
          }
          const options = products
            .map((p) => '<option value="' + p.ingredient_id + '" data-price="' + p.unit_price + '" data-unit="' + UI.esc(p.unit || "") + '">' + UI.esc(p.ingredient_name) + "</option>")
            .join("");
          linesBox.insertAdjacentHTML(
            "beforeend",
            '<div class="flex gap-8 items-center po-line" style="margin-bottom:8px">' +
            '<select class="select" data-ing style="flex:2">' + options + "</select>" +
            '<input class="input" data-qty type="number" min="0.01" step="0.5" value="1" style="flex:1" title="Quantity">' +
            '<input class="input" data-price type="number" min="0" step="1" style="flex:1" title="Unit price">' +
            '<button class="btn btn-ghost btn-sm" data-del style="color:var(--red)">' + UI.icon("x") + "</button></div>"
          );
          const line = linesBox.lastElementChild;
          const syncPrice = () => {
            const opt = line.querySelector("[data-ing]").selectedOptions[0];
            line.querySelector("[data-price]").value = opt ? Number(opt.dataset.price || 0) : 0;
          };
          line.querySelector("[data-ing]").addEventListener("change", syncPrice);
          syncPrice();
          line.querySelector("[data-del]").addEventListener("click", () => line.remove());
          UI.refreshIcons();
        }

        supplierSelect.addEventListener("change", () => {
          linesBox.innerHTML = "";
          addLine();
        });
        document.getElementById("addPOLine").addEventListener("click", addLine);
        addLine();

        document.querySelector('#modalRoot [data-role="cancel"]').addEventListener("click", UI.closeModal);
        document.querySelector('#modalRoot [data-role="submit"]').addEventListener("click", async () => {
          const items = Array.from(linesBox.querySelectorAll(".po-line")).map((line) => ({
            ingredient_id: Number(line.querySelector("[data-ing]").value),
            ordered_quantity: Number(line.querySelector("[data-qty]").value || 0),
            unit_price: Number(line.querySelector("[data-price]").value || 0),
          }));
          if (!items.length) {
            UI.toast("Add at least one line item.", "warning");
            return;
          }
          try {
            const po = await Api.post("/api/procurement/orders", {
              supplier_id: Number(supplierSelect.value),
              items,
              notes: document.getElementById("poNotes").value.trim(),
            });
            UI.closeModal();
            UI.toast(po.po_number + " created — awaiting owner approval.", "success");
            await load();
            App.refreshBadges();
          } catch (err) {
            UI.toastError(err);
          }
        });
      }
    },
  };

  window.BizViews.procurement = procurementView;
})();
