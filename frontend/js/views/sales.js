/* Sales & Orders — POS ticket builder, order lifecycle and payment status. */
(function () {
  "use strict";
  const Api = window.BizApi;
  const UI = window.BizUI;
  const App = window.BizApp;

  const NEXT_STATUS = {
    pending: { to: "confirmed", label: "Confirm" },
    confirmed: { to: "preparing", label: "Start preparing" },
    preparing: { to: "ready", label: "Mark ready" },
    ready: { to: "completed", label: "Complete & deduct stock" },
  };

  const salesView = {
    async render(el, ctx) {
      const query = ctx.query || new URLSearchParams();
      const initialSearch = query.get("search") || "";
      const cart = new Map();
      let products = [];
      let categories = [];
      let categoryFilter = null;
      let productSearch = "";
      let ordersState = { page: 1, pageSize: 10, status: "", search: initialSearch, total: 0 };

      el.innerHTML =
        '<div class="page-head"><div><h2>Sales & orders</h2>' +
        '<div class="sub">Ring up walk-in orders and move tickets through the kitchen pipeline. Stock is deducted when an order is completed.</div></div>' +
        '<div class="actions"><button class="btn btn-outline btn-sm" id="scrollOrders">' + UI.icon("list-ordered") + "Order queue</button></div></div>" +
        '<div class="pos-layout">' +
        '<section class="card">' +
        '<div class="card-head"><div><h3>New order</h3><div class="sub">Tap a product to add it to the ticket</div></div>' +
        '<div class="card-actions"><div class="search-field" style="min-width:180px">' + UI.icon("search") +
        '<input class="input" id="posSearch" placeholder="Find a product…" style="padding-top:8px;padding-bottom:8px"></div></div></div>' +
        '<div class="card-body">' +
        '<div class="flex gap-8 wrap mb-16" id="posCategories"></div>' +
        '<div class="product-grid" id="posProducts">' + UI.skeletonCards(6, 120) + "</div>" +
        "</div></section>" +
        '<section class="card cart-panel"><div class="card-head"><div><h3>Current ticket</h3><div class="sub" id="cartCount">0 items</div></div>' +
        '<button class="btn btn-ghost btn-sm" id="clearCart">' + UI.icon("trash-2") + "Clear</button></div>" +
        '<div class="card-body">' +
        '<div class="cart-lines" id="cartLines"></div>' +
        '<div class="form-grid mt-16" style="gap:10px">' +
        '<div class="field"><label>Customer</label><input class="input" id="customerName" placeholder="Walk-in customer"></div>' +
        '<div class="field"><label>Order type</label><select class="select" id="orderType"><option value="dine_in">Dine in</option><option value="takeaway">Takeaway</option><option value="delivery">Delivery</option></select></div>' +
        '<div class="field"><label>Payment</label><select class="select" id="paymentMethod"><option value="cash">Cash</option><option value="card">Card</option><option value="wallet">Wallet</option><option value="online">Online</option></select></div>' +
        '<div class="field"><label>Discount</label><input class="input" id="discountInput" type="number" min="0" step="10" value="0"></div>' +
        "</div>" +
        '<div class="cart-totals" id="cartTotals"></div>' +
        '<button class="btn btn-primary w-100 mt-16" id="createOrder">' + UI.icon("check-circle-2") + "Create order</button>" +
        '<p class="tiny muted mt-8" style="text-align:center">Stock availability is validated against live ingredient levels.</p>' +
        "</div></section></div>" +
        '<section class="card mt-16" id="ordersCard">' +
        '<div class="card-head"><div><h3>Order queue</h3><div class="sub" id="ordersSummary">Loading orders…</div></div>' +
        '<div class="card-actions">' +
        '<select class="select" id="statusFilter" style="width:150px"><option value="">All statuses</option>' +
        ["pending", "confirmed", "preparing", "ready", "completed", "cancelled"].map((s) => '<option value="' + s + '">' + UI.titleCase(s) + "</option>").join("") +
        "</select>" +
        '<div class="search-field" style="width:220px">' + UI.icon("search") + '<input class="input" id="orderSearch" placeholder="Order # or customer" value="' + UI.esc(initialSearch) + '"></div>' +
        "</div></div>" +
        '<div id="ordersTable">' + UI.skeletonTable(6, 6) + "</div>" +
        '<div class="pagination" id="ordersPagination"></div>' +
        "</section>";

      UI.refreshIcons();

      /* ---------- product catalogue ---------- */
      try {
        const results = await Promise.all([Api.get("/api/menu/products"), Api.get("/api/menu/categories")]);
        products = results[0] || [];
        categories = results[1] || [];
      } catch (err) {
        document.getElementById("posProducts").innerHTML = UI.errorState(err.message);
        UI.refreshIcons();
      }
      renderCategories();
      renderProducts();

      function renderCategories() {
        const box = document.getElementById("posCategories");
        const chips = ['<button class="chip ' + (categoryFilter === null ? "chip-blue" : "chip-outline") + '" data-cat="">All</button>']
          .concat(
            categories.map(
              (cat) =>
                '<button class="chip ' + (categoryFilter === cat.id ? "chip-blue" : "chip-outline") + '" data-cat="' + cat.id + '">' + UI.esc(cat.name) + "</button>"
            )
          )
          .join("");
        box.innerHTML = chips;
        box.querySelectorAll("button").forEach((btn) => {
          btn.addEventListener("click", () => {
            const value = btn.dataset.cat;
            categoryFilter = value ? Number(value) : null;
            renderCategories();
            renderProducts();
          });
        });
      }

      function renderProducts() {
        const box = document.getElementById("posProducts");
        const filtered = products.filter((p) => {
          if (categoryFilter && p.category_id !== categoryFilter) return false;
          if (productSearch && !p.name.toLowerCase().includes(productSearch.toLowerCase())) return false;
          return true;
        });
        if (!filtered.length) {
          box.innerHTML = UI.emptyState({ icon: "utensils-crossed", title: "No products match", text: "Try another category or search term." });
          UI.refreshIcons();
          return;
        }
        box.innerHTML = filtered
          .map((p) => {
            const unavailable = !p.is_available;
            return (
              '<button class="pos-tile' + (unavailable ? " disabled" : "") + '" data-id="' + p.id + '" title="' + UI.esc(p.description || p.name) + '">' +
              '<div class="tile-img">' +
              (p.image_url ? '<img src="' + UI.esc(p.image_url) + '" alt="">' : UI.icon("shopping-bag")) +
              "</div>" +
              "<b>" + UI.esc(p.name) + "</b>" +
              '<div class="flex items-center justify-between"><span class="tile-price">' + UI.fmtMoney(p.price) + "</span>" +
              (unavailable ? '<span class="chip chip-red">Off</span>' : '<span class="chip chip-gray">' + (p.prep_minutes || 10) + " min</span>") +
              "</div></button>"
            );
          })
          .join("");
        UI.refreshIcons();
        box.querySelectorAll(".pos-tile").forEach((tile) => {
          tile.addEventListener("click", () => {
            const id = Number(tile.dataset.id);
            cart.set(id, (cart.get(id) || 0) + 1);
            renderCart();
          });
        });
      }

      const posSearch = document.getElementById("posSearch");
      posSearch.addEventListener(
        "input",
        UI.debounce(() => {
          productSearch = posSearch.value.trim();
          renderProducts();
        }, 200)
      );

      /* ---------- cart ---------- */
      function cartItems() {
        return Array.from(cart.entries())
          .map(([id, qty]) => {
            const product = products.find((p) => p.id === id);
            return product ? { product, qty } : null;
          })
          .filter(Boolean);
      }

      function renderCart() {
        const lines = cartItems();
        const linesBox = document.getElementById("cartLines");
        const count = lines.reduce((sum, item) => sum + item.qty, 0);
        document.getElementById("cartCount").textContent = count + " item" + (count === 1 ? "" : "s");
        if (!lines.length) {
          linesBox.innerHTML = UI.emptyState({ icon: "shopping-cart", title: "Ticket is empty", text: "Add products from the grid to begin." });
          UI.refreshIcons();
        } else {
          linesBox.innerHTML = lines
            .map(
              ({ product, qty }) =>
                '<div class="cart-line"><div style="flex:1;min-width:0"><div class="c-name">' + UI.esc(product.name) + "</div>" +
                '<div class="c-price">' + UI.fmtMoney(product.price) + " each</div></div>" +
                '<div class="qty-control"><button data-act="dec" data-id="' + product.id + '">−</button><span>' + qty + "</span>" +
                '<button data-act="inc" data-id="' + product.id + '">+</button></div>' +
                '<b class="small" style="min-width:64px;text-align:right">' + UI.fmtMoney(product.price * qty) + "</b></div>"
            )
            .join("");
          linesBox.querySelectorAll("[data-act]").forEach((btn) => {
            btn.addEventListener("click", () => {
              const id = Number(btn.dataset.id);
              const current = cart.get(id) || 0;
              const next = btn.dataset.act === "inc" ? current + 1 : current - 1;
              if (next <= 0) cart.delete(id);
              else cart.set(id, next);
              renderCart();
            });
          });
        }
        const subtotal = lines.reduce((sum, item) => sum + item.product.price * item.qty, 0);
        const discount = Math.min(Number(document.getElementById("discountInput").value || 0), subtotal * 0.5);
        document.getElementById("cartTotals").innerHTML =
          '<div class="row"><span>Subtotal</span><span>' + UI.fmtMoney(subtotal) + "</span></div>" +
          '<div class="row"><span>Discount</span><span>− ' + UI.fmtMoney(discount) + "</span></div>" +
          '<div class="row grand"><span>Total</span><span>' + UI.fmtMoney(subtotal - discount) + "</span></div>";
      }

      document.getElementById("discountInput").addEventListener("input", renderCart);
      document.getElementById("clearCart").addEventListener("click", () => {
        cart.clear();
        renderCart();
      });

      document.getElementById("createOrder").addEventListener("click", async () => {
        const lines = cartItems();
        if (!lines.length) {
          UI.toast("Add at least one product to the ticket.", "warning");
          return;
        }
        const btn = document.getElementById("createOrder");
        btn.disabled = true;
        btn.innerHTML = UI.icon("loader-circle") + " Creating…";
        UI.refreshIcons();
        const payload = {
          items: lines.map(({ product, qty }) => ({ product_id: product.id, quantity: qty })),
          customer_name: document.getElementById("customerName").value.trim() || "Walk-in customer",
          order_type: document.getElementById("orderType").value,
          payment_method: document.getElementById("paymentMethod").value,
          discount: Number(document.getElementById("discountInput").value || 0),
        };
        try {
          const order = await Api.post("/api/orders", payload);
          cart.clear();
          document.getElementById("customerName").value = "";
          document.getElementById("discountInput").value = "0";
          renderCart();
          UI.toast("Order " + order.order_number + " created — " + UI.fmtMoney(order.total) + " charged.", "success");
          UI.successAlert(
            "Order created",
            order.order_number + " · " + UI.fmtMoney(order.total) + ". Ingredients are deducted when the ticket is completed."
          );
          loadOrders(1);
          App.refreshBadges();
        } catch (err) {
          if (err.detail && err.detail.shortages && err.detail.shortages.length) {
            const list = err.detail.shortages
              .map((s) => s.ingredient + " — short " + s.shortfall + " " + s.unit)
              .join("<br>");
            UI.errorAlert("Not enough ingredients", "");
            if (window.Swal) {
              window.Swal.fire({ icon: "error", title: "Not enough ingredients", html: list + "<br><br>Create a purchase order from Procurement.", confirmButtonColor: "#dc2626" });
            }
          } else {
            UI.toastError(err);
          }
        } finally {
          btn.disabled = false;
          btn.innerHTML = UI.icon("check-circle-2") + "Create order";
          UI.refreshIcons();
        }
      });

      renderCart();

      /* ---------- orders ---------- */
      function orderActionHtml(order) {
        const next = NEXT_STATUS[order.status];
        const canCancel = App.canManage && order.status !== "completed" && order.status !== "cancelled";
        let html = '<div class="table-actions">';
        if (next) {
          html +=
            '<button class="btn btn-sm ' + (next.to === "completed" ? "btn-success" : "btn-outline") + '" data-advance="' + order.id + '" data-to="' + next.to + '" data-label="' + next.label + '">' +
            UI.esc(next.label) + "</button>";
        }
        if (canCancel) {
          html += '<button class="btn btn-sm btn-danger" data-cancel="' + order.id + '" title="Cancel order">' + UI.icon("x") + "</button>";
        }
        html += '<button class="btn btn-sm btn-ghost" data-view="' + order.id + '" title="View ticket">' + UI.icon("eye") + "</button></div>";
        return html;
      }

      async function loadOrders(page) {
        ordersState.page = page || ordersState.page;
        const tableBox = document.getElementById("ordersTable");
        tableBox.innerHTML = UI.skeletonTable(6, 6);
        document.getElementById("ordersPagination").innerHTML = "";
        try {
          const data = await Api.get("/api/orders", {
            status: ordersState.status || undefined,
            search: ordersState.search || undefined,
            page: ordersState.page,
            page_size: ordersState.pageSize,
          });
          const items = data.items || [];
          ordersState.total = data.total || 0;
          const open = items.filter((o) => !["completed", "cancelled"].includes(o.status)).length;
          document.getElementById("ordersSummary").textContent =
            data.total + " order" + (data.total === 1 ? "" : "s") + " · " + open + " open on this page";
          if (!items.length) {
            tableBox.innerHTML = UI.emptyState({
              icon: "receipt",
              title: "No orders found",
              text: ordersState.search ? 'Nothing matches "' + ordersState.search + '".' : "Start a new ticket on the left.",
            });
            UI.refreshIcons();
            renderPagination();
            return;
          }
          const rows = items
            .map((order) => {
              const itemsText = (order.items || [])
                .slice(0, 2)
                .map((item) => item.quantity + "× " + item.product_name)
                .join(", ");
              const extra = (order.items || []).length > 2 ? " +" + ((order.items || []).length - 2) + " more" : "";
              return (
                "<tr>" +
                '<td><div class="cell-main mono" style="font-size:12px">' + UI.esc(order.order_number) + "</div>" +
                '<div class="cell-sub">' + UI.timeAgo(order.created_at) + "</div></td>" +
                '<td><div class="cell-main">' + UI.esc(order.customer_name) + "</div>" +
                '<div class="cell-sub truncate" style="max-width:220px">' + UI.esc(itemsText + extra) + "</div></td>" +
                '<td class="num strong">' + UI.fmtMoney(order.total) + "</td>" +
                "<td>" + UI.chip(order.payment_status) + "</td>" +
                "<td>" + UI.chip(order.status) + "</td>" +
                "<td>" + orderActionHtml(order) + "</td></tr>"
              );
            })
            .join("");
          tableBox.innerHTML =
            '<div class="table-wrap"><table class="bp"><thead><tr><th>Order</th><th>Customer & items</th><th class="num">Total</th><th>Payment</th><th>Status</th><th style="text-align:right">Actions</th></tr></thead><tbody>' +
            rows + "</tbody></table></div>";
          UI.refreshIcons();

          tableBox.querySelectorAll("[data-advance]").forEach((btn) => {
            btn.addEventListener("click", async () => {
              const to = btn.dataset.to;
              if (to === "completed") {
                const ok = await UI.confirm({
                  title: "Complete this order?",
                  text: "Ingredients will be deducted from inventory and a sales record will be created.",
                  confirmText: "Complete order",
                });
                if (!ok) return;
              }
              try {
                await Api.patch("/api/orders/" + btn.dataset.advance + "/status", { status: to });
                UI.toast(
                  to === "completed"
                    ? "Order completed — ingredients deducted and sale recorded."
                    : "Order moved to " + UI.titleCase(to) + ".",
                  "success"
                );
                loadOrders();
                App.refreshBadges();
              } catch (err) {
                UI.toastError(err);
              }
            });
          });
          tableBox.querySelectorAll("[data-cancel]").forEach((btn) => {
            btn.addEventListener("click", async () => {
              const ok = await UI.confirm({ title: "Cancel this order?", text: "This cannot be undone.", confirmText: "Cancel order", danger: true });
              if (!ok) return;
              const reason = (await UI.prompt({ title: "Cancellation reason", placeholder: "e.g. customer changed mind", confirmText: "Cancel order" })) || "";
              try {
                await Api.patch("/api/orders/" + btn.dataset.cancel + "/status", { status: "cancelled", reason });
                UI.toast("Order cancelled.", "success");
                loadOrders();
              } catch (err) {
                UI.toastError(err);
              }
            });
          });
          tableBox.querySelectorAll("[data-view]").forEach((btn) => {
            btn.addEventListener("click", () => {
              const order = items.find((o) => String(o.id) === btn.dataset.view);
              if (order) showOrderModal(order);
            });
          });
          renderPagination();
        } catch (err) {
          tableBox.innerHTML = UI.errorState(err.message, "ordersRetry");
          const retry = document.getElementById("ordersRetry");
          if (retry) retry.addEventListener("click", () => loadOrders());
          UI.refreshIcons();
        }
      }

      function renderPagination() {
        const pages = Math.max(1, Math.ceil(ordersState.total / ordersState.pageSize));
        document.getElementById("ordersPagination").innerHTML =
          "<span>Page " + ordersState.page + " of " + pages + " · " + ordersState.total + " total</span>" +
          '<div class="flex gap-8"><button class="btn btn-outline btn-sm" id="prevPage"' + (ordersState.page <= 1 ? " disabled" : "") + ">Previous</button>" +
          '<button class="btn btn-outline btn-sm" id="nextPage"' + (ordersState.page >= pages ? " disabled" : "") + ">Next</button></div>";
        const prev = document.getElementById("prevPage");
        const next = document.getElementById("nextPage");
        if (prev) prev.addEventListener("click", () => loadOrders(ordersState.page - 1));
        if (next) next.addEventListener("click", () => loadOrders(ordersState.page + 1));
      }

      function showOrderModal(order) {
        const itemsRows = (order.items || [])
          .map(
            (item) =>
              "<tr><td>" + UI.esc(item.product_name) + '</td><td class="num">' + item.quantity + '</td><td class="num">' +
              UI.fmtMoney(item.unit_price) + '</td><td class="num strong">' + UI.fmtMoney(item.line_total) + "</td></tr>"
          )
          .join("");
        const payments = (order.payments || [])
          .map(
            (payment) =>
              '<span class="chip chip-green">' + UI.esc(payment.method) + " · " + UI.fmtMoney(payment.amount) + "</span>"
          )
          .join(" ");
        const next = NEXT_STATUS[order.status];
        const footer =
          '<button class="btn btn-outline" data-role="close-btn">Close</button>' +
          (next
            ? '<button class="btn btn-primary" data-role="advance-btn" data-to="' + next.to + '">' + UI.esc(next.label) + "</button>"
            : "");
        UI.openModal({
          title: "Order " + order.order_number,
          subtitle: UI.titleCase(order.order_type) + " · " + UI.fmtDateTime(order.created_at),
          size: "lg",
          body:
            '<div class="flex items-center gap-8 wrap mb-16">' + UI.chip(order.status) + UI.chip(order.payment_status) +
            '<span class="chip chip-outline">' + UI.esc(order.customer_name) + "</span></div>" +
            '<div class="table-wrap" style="border:1px solid var(--border);border-radius:10px">' +
            '<table class="bp compact"><thead><tr><th>Item</th><th class="num">Qty</th><th class="num">Price</th><th class="num">Total</th></tr></thead><tbody>' +
            itemsRows + "</tbody></table></div>" +
            '<div class="cart-totals mt-16">' +
            '<div class="row"><span>Subtotal</span><span>' + UI.fmtMoney(order.subtotal) + "</span></div>" +
            '<div class="row"><span>Discount</span><span>− ' + UI.fmtMoney(order.discount) + "</span></div>" +
            '<div class="row grand"><span>Total</span><span>' + UI.fmtMoney(order.total) + "</span></div></div>" +
            (payments ? '<div class="mt-12"><span class="tiny muted strong" style="text-transform:uppercase;letter-spacing:.06em">Payments</span><div class="flex gap-8 mt-8">' + payments + "</div></div>" : "") +
            (order.notes ? '<p class="small muted mt-12">Notes: ' + UI.esc(order.notes) + "</p>" : "") +
            (order.cancelled_reason ? '<p class="small mt-12 text-red">Cancelled: ' + UI.esc(order.cancelled_reason) + "</p>" : ""),
          footer,
        });
        const closeBtn = document.querySelector('#modalRoot [data-role="close-btn"]');
        if (closeBtn) closeBtn.addEventListener("click", UI.closeModal);
        const advanceBtn = document.querySelector('#modalRoot [data-role="advance-btn"]');
        if (advanceBtn) {
          advanceBtn.addEventListener("click", async () => {
            const to = advanceBtn.dataset.to;
            if (to === "completed") {
              const ok = await UI.confirm({ title: "Complete this order?", text: "Ingredients will be deducted from inventory.", confirmText: "Complete" });
              if (!ok) return;
            }
            try {
              await Api.patch("/api/orders/" + order.id + "/status", { status: to });
              UI.closeModal();
              UI.toast(to === "completed" ? "Order completed — stock deducted and sale recorded." : "Order updated.", "success");
              loadOrders();
              App.refreshBadges();
            } catch (err) {
              UI.toastError(err);
            }
          });
        }
      }

      document.getElementById("statusFilter").addEventListener("change", (event) => {
        ordersState.status = event.target.value;
        loadOrders(1);
      });
      document.getElementById("orderSearch").addEventListener(
        "input",
        UI.debounce((event) => {
          ordersState.search = event.target.value.trim();
          loadOrders(1);
        }, 350)
      );
      document.getElementById("scrollOrders").addEventListener("click", () => {
        document.getElementById("ordersCard").scrollIntoView({ behavior: "smooth", block: "start" });
      });

      loadOrders(1);
    },
  };

  window.BizViews.sales = salesView;
})();
