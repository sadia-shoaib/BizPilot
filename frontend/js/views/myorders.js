/* My Orders — customer order history, reordering and feedback. */
(function () {
  "use strict";
  const Api = window.BizApi;
  const UI = window.BizUI;
  const App = window.BizApp;

  const CART_KEY = "bizpilot.cart";
  const PER_PAGE = 8;
  const ACTIVE = ["pending", "confirmed", "preparing", "ready"];
  const FILTERS = [
    { key: "all", label: "All" },
    { key: "active", label: "In progress" },
    { key: "completed", label: "Completed" },
    { key: "cancelled", label: "Cancelled" },
  ];

  const myordersView = {
    async render(el) {
      const state = { filter: "all", page: 1 };
      const reviewed = new Set();
      let orders = [];

      el.innerHTML =
        '<div class="page-head"><div><h2>My Orders</h2>' +
        '<div class="sub">Track your orders, reorder favourites and tell us how it went.</div></div>' +
        '<div class="actions"><a class="btn btn-primary btn-sm" href="#/menu">' + UI.icon("utensils") + "Browse menu</a></div></div>" +
        '<div class="grid grid-4 mb-16" id="myStats">' + UI.skeletonCards(4, 96) + "</div>" +
        '<div class="card mb-16" style="padding:12px 16px"><div class="segmented" id="myFilters">' +
        FILTERS.map((f) => '<button data-filter="' + f.key + '" class="' + (f.key === "all" ? "active" : "") + '">' + f.label + "</button>").join("") +
        "</div></div>" +
        '<div id="myList">' + UI.skeletonTable(4) + "</div>";

      UI.refreshIcons();

      async function load() {
        try {
          const data = await Api.get("/api/orders", { page: 1, page_size: 100 });
          orders = data.items || [];
          renderStats();
          renderList();
        } catch (err) {
          document.getElementById("myList").innerHTML = UI.errorState(err.message);
          UI.refreshIcons();
        }
      }

      function renderStats() {
        const active = orders.filter((o) => ACTIVE.includes(o.status)).length;
        const spent = orders.filter((o) => o.status === "completed").reduce((sum, o) => sum + o.total, 0);
        const last = orders[0];
        document.getElementById("myStats").innerHTML =
          kpi("Orders placed", orders.length, "Lifetime with this canteen", "receipt-text", "") +
          kpi("In progress", active, active ? "Being prepared right now" : "Nothing cooking", "timer", "amber") +
          kpi("Total spent", UI.fmtMoney(spent, { compact: true }), "On completed orders", "wallet", "teal") +
          kpi("Last order", last ? UI.timeAgo(last.created_at) : "—", last ? last.order_number : "No orders yet", "history", "violet");
        UI.refreshIcons();
      }

      function filtered() {
        if (state.filter === "all") return orders;
        if (state.filter === "active") return orders.filter((o) => ACTIVE.includes(o.status));
        return orders.filter((o) => o.status === state.filter);
      }

      function renderList() {
        const rows = filtered();
        const box = document.getElementById("myList");
        if (!orders.length) {
          box.innerHTML = UI.emptyState({
            icon: "utensils",
            title: "No orders yet",
            text: "Your first canteen order is one tap away.",
            action: '<a class="btn btn-primary btn-sm" href="#/menu">Browse the menu</a>',
          });
          UI.refreshIcons();
          return;
        }
        if (!rows.length) {
          box.innerHTML = UI.emptyState({ icon: "filter", title: "Nothing in this filter", text: "Try another status." });
          UI.refreshIcons();
          return;
        }
        const pages = Math.max(1, Math.ceil(rows.length / PER_PAGE));
        if (state.page > pages) state.page = pages;
        const slice = rows.slice((state.page - 1) * PER_PAGE, state.page * PER_PAGE);
        box.innerHTML =
          '<div class="stack" style="display:flex;flex-direction:column;gap:12px">' +
          slice
            .map((order) => {
              const items = (order.items || []).map((i) => i.quantity + "× " + i.product_name).join(", ");
              return (
                '<article class="card pad">' +
                '<div class="flex items-start justify-between gap-12 wrap">' +
                "<div><div class=\"flex items-center gap-8 wrap\"><b style=\"color:var(--heading)\">" + UI.esc(order.order_number) + "</b>" +
                UI.chip(order.status) + UI.chip(order.payment_status) + "</div>" +
                '<div class="tiny muted" style="margin-top:6px">' + UI.fmtDateTime(order.created_at) + " · " + UI.titleCase(order.order_type.replace(/_/g, " ")) + "</div></div>" +
                '<div class="kpi-value" style="font-size:18px">' + UI.fmtMoney(order.total) + "</div></div>" +
                '<p class="small mt-12" style="color:var(--muted)">' + UI.esc(items || "No items") + "</p>" +
                (order.cancelled_reason ? '<div class="tiny mt-8" style="color:var(--red)">Cancelled: ' + UI.esc(order.cancelled_reason) + "</div>" : "") +
                '<div class="flex gap-8 wrap mt-12">' +
                '<button class="btn btn-outline btn-sm" data-view="' + order.id + '">' + UI.icon("eye") + "Details</button>" +
                (order.status === "completed"
                  ? '<button class="btn btn-outline btn-sm" data-reorder="' + order.id + '">' + UI.icon("rotate-ccw") + "Order again</button>"
                  : "") +
                (order.status === "completed" && !reviewed.has(order.id)
                  ? '<button class="btn btn-teal btn-sm" data-feedback="' + order.id + '">' + UI.icon("star") + "Rate</button>"
                  : "") +
                "</div></article>"
              );
            })
            .join("") +
          "</div>" +
          (pages > 1
            ? '<div class="pagination" style="border:1px solid var(--border);border-radius:12px;margin-top:12px"><span class="tiny muted">Page ' +
              state.page + " of " + pages + '</span><div class="flex gap-8">' +
              '<button class="btn btn-outline btn-sm" data-page="prev"' + (state.page === 1 ? " disabled" : "") + ">Previous</button>" +
              '<button class="btn btn-outline btn-sm" data-page="next"' + (state.page === pages ? " disabled" : "") + ">Next</button></div></div>"
            : "");
        UI.refreshIcons();

        box.querySelectorAll("[data-view]").forEach((btn) => btn.addEventListener("click", () => openDetail(orders.find((o) => String(o.id) === btn.dataset.view))));
        box.querySelectorAll("[data-reorder]").forEach((btn) => btn.addEventListener("click", () => reorder(orders.find((o) => String(o.id) === btn.dataset.reorder))));
        box.querySelectorAll("[data-feedback]").forEach((btn) => btn.addEventListener("click", () => openFeedback(orders.find((o) => String(o.id) === btn.dataset.feedback))));
        box.querySelectorAll("[data-page]").forEach((btn) =>
          btn.addEventListener("click", () => {
            state.page += btn.dataset.page === "next" ? 1 : -1;
            renderList();
          })
        );
      }

      function reorder(order) {
        let cart = {};
        try {
          cart = JSON.parse(localStorage.getItem(CART_KEY) || "{}");
        } catch (_) {
          cart = {};
        }
        (order.items || []).forEach((item) => {
          cart[item.product_id] = Math.min(100, (Number(cart[item.product_id]) || 0) + item.quantity);
        });
        localStorage.setItem(CART_KEY, JSON.stringify(cart));
        UI.toast("Items added to your cart.", "success");
        App.navigate("#/menu");
      }

      function openDetail(order) {
        UI.openModal({
          title: "Order " + order.order_number,
          subtitle: UI.fmtDateTime(order.created_at) + " · " + UI.titleCase(order.status),
          size: "lg",
          body:
            '<div class="table-wrap" style="border:1px solid var(--border);border-radius:10px"><table class="bp compact"><thead><tr><th>Item</th><th class="num">Qty</th><th class="num">Unit</th><th class="num">Total</th></tr></thead><tbody>' +
            (order.items || [])
              .map(
                (item) =>
                  "<tr><td>" + UI.esc(item.product_name) + '</td><td class="num">' + item.quantity + '</td><td class="num">' + UI.fmtMoney(item.unit_price) + '</td><td class="num strong">' + UI.fmtMoney(item.line_total) + "</td></tr>"
              )
              .join("") +
            "</tbody></table></div>" +
            '<div class="mt-16" style="max-width:280px;margin-left:auto">' +
            row("Subtotal", UI.fmtMoney(order.subtotal)) +
            (order.discount ? row("Discount", "− " + UI.fmtMoney(order.discount)) : "") +
            row("Payment", UI.titleCase(order.payment_status)) +
            '<div class="flex justify-between" style="padding-top:8px;border-top:1px solid var(--border)"><b>Total</b><b>' + UI.fmtMoney(order.total) + "</b></div></div>" +
            (order.notes ? '<p class="tiny muted mt-12">Note: ' + UI.esc(order.notes) + "</p>" : ""),
          footer: '<button class="btn btn-outline" data-role="close">Close</button>' +
            (order.status === "completed" ? '<button class="btn btn-primary" data-role="again">Order again</button>' : ""),
        });
        document.querySelector('#modalRoot [data-role="close"]').addEventListener("click", UI.closeModal);
        const again = document.querySelector('#modalRoot [data-role="again"]');
        if (again)
          again.addEventListener("click", () => {
            UI.closeModal();
            reorder(order);
          });
      }

      function openFeedback(order) {
        let rating = 5;
        UI.openModal({
          title: "Rate order " + order.order_number,
          subtitle: "Your feedback trains the Customer Service Agent's sentiment insights",
          body:
            '<div class="flex gap-6" id="starRow" style="font-size:26px">' +
            [1, 2, 3, 4, 5]
              .map((n) => '<button type="button" class="star-btn active" data-star="' + n + '" aria-label="' + n + ' stars" style="background:none;border:none;cursor:pointer;color:#f59e0b;padding:2px">' + UI.icon("star") + "</button>")
              .join("") +
            "</div>" +
            '<div class="field mt-12"><label>Comment</label><textarea class="textarea" id="fbComment" placeholder="How was the food and service?"></textarea></div>',
          footer: '<button class="btn btn-outline" data-role="cancel">Cancel</button><button class="btn btn-primary" data-role="send">Submit feedback</button>',
        });
        UI.refreshIcons();
        const stars = document.querySelectorAll("#starRow [data-star]");
        function paint() {
          stars.forEach((star) => star.classList.toggle("active", Number(star.dataset.star) <= rating));
        }
        paint();
        stars.forEach((star) =>
          star.addEventListener("click", () => {
            rating = Number(star.dataset.star);
            paint();
          })
        );
        document.querySelector('#modalRoot [data-role="cancel"]').addEventListener("click", UI.closeModal);
        document.querySelector('#modalRoot [data-role="send"]').addEventListener("click", async () => {
          try {
            await Api.post("/api/orders/" + order.id + "/feedback", {
              rating,
              comment: document.getElementById("fbComment").value.trim(),
              order_id: order.id,
            });
            reviewed.add(order.id);
            UI.closeModal();
            UI.toast("Thanks for the feedback!", "success");
            renderList();
          } catch (err) {
            UI.toastError(err);
          }
        });
      }

      el.querySelectorAll("#myFilters button").forEach((btn) =>
        btn.addEventListener("click", () => {
          el.querySelectorAll("#myFilters button").forEach((b) => b.classList.toggle("active", b === btn));
          state.filter = btn.dataset.filter;
          state.page = 1;
          renderList();
        })
      );

      await load();
    },
  };

  function kpi(label, value, sub, icon, tone) {
    return (
      '<div class="card kpi"><div class="kpi-label">' + label + '</div><div class="kpi-value">' + value + "</div>" +
      '<div class="kpi-sub">' + sub + "</div>" +
      '<div class="kpi-icon ' + (tone || "") + '">' + UI.icon(icon) + "</div></div>"
    );
  }
  function row(label, value) {
    return '<div class="flex justify-between small" style="padding:3px 0"><span class="muted">' + label + "</span><span>" + value + "</span></div>";
  }

  window.BizViews.myorders = myordersView;
})();
