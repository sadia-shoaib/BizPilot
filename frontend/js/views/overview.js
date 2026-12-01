/* Executive overview — live KPIs, charts, alerts and AI recommendations. */
(function () {
  "use strict";
  const Api = window.BizApi;
  const UI = window.BizUI;
  const App = window.BizApp;

  function card(title, sub, body, actions, cls) {
    return (
      '<section class="card ' + (cls || "") + '">' +
      '<div class="card-head"><div><h3>' + title + "</h3>" + (sub ? '<div class="sub">' + sub + "</div>" : "") + "</div>" +
      (actions ? '<div class="card-actions">' + actions + "</div>" : "") +
      "</div>" + body + "</section>"
    );
  }

  function greeting() {
    const hour = new Date().getHours();
    if (hour < 12) return "Good morning";
    if (hour < 17) return "Good afternoon";
    return "Good evening";
  }

  function confPct(value) {
    const n = Number(value || 0);
    return Math.max(0, Math.min(100, n > 1 ? n : n * 100));
  }

  function deltaHtml(pct) {
    if (pct === null || pct === undefined) return '<span class="delta flat">No prior data</span>';
    const up = pct >= 0;
    return (
      '<span class="delta ' + (up ? "up" : "down") + '">' + UI.icon(up ? "arrow-up-right" : "arrow-down-right") +
      Math.abs(pct).toFixed(1) + "%</span>"
    );
  }

  const overview = {
    async render(el, ctx) {
      const days = Number(sessionStorage.getItem("bizpilot.overview.days") || 30);
      const end = new Date();
      const start = new Date();
      start.setDate(end.getDate() - (days - 1));
      const iso = (d) => d.toISOString().slice(0, 10);

      el.innerHTML =
        '<div class="page-head"><div><h2>' + greeting() + ", " + UI.esc(App.state.user.full_name.split(" ")[0]) + "</h2>" +
        '<div class="sub">Everything happening across demand, stock, procurement and sales — refreshed from the live database.</div></div>' +
        '<div class="actions">' + UI.skeletonCards(1, 38) + "</div></div>" +
        UI.skeletonCards(4, 128) +
        '<div class="grid grid-2-1 mt-16">' + UI.skeletonCards(1, 300) + UI.skeletonCards(1, 300) + "</div>";

      let data;
      let analytics;
      try {
        [data, analytics] = await Promise.all([
          Api.get("/api/dashboard/summary", { start: iso(start), end: iso(end) }),
          Api.get("/api/dashboard/analytics", { days }),
        ]);
      } catch (err) {
        el.innerHTML =
          '<div class="page-head"><div><h2>Executive overview</h2></div></div>' +
          UI.errorState(err.message, "overviewRetry");
        const retry = document.getElementById("overviewRetry");
        if (retry) retry.addEventListener("click", () => overview.render(el, ctx));
        UI.refreshIcons();
        return;
      }

      const summary = data.summary;
      const series = data.revenue_series || [];
      const forecast = data.forecast || [];
      const lowStock = data.low_stock || [];
      const recs = data.recommendations || [];
      const recent = data.recent_orders || [];
      const statusCounts = analytics.status_counts || {};

      const kpis =
        '<div class="grid grid-4">' +
        '<div class="card kpi"><div class="kpi-label">Revenue · ' + days + "d</div>" +
        '<div class="kpi-value">' + UI.fmtMoney(summary.revenue) + "</div>" +
        '<div class="kpi-sub">' + deltaHtml(data.revenue_change_pct) + "<span>vs previous " + days + " days</span></div>" +
        '<div class="kpi-icon">' + UI.icon("banknote") + "</div></div>" +
        '<div class="card kpi"><div class="kpi-label">Orders completed</div>' +
        '<div class="kpi-value">' + UI.fmtNum(summary.orders, 0) + "</div>" +
        '<div class="kpi-sub">' + UI.icon("receipt-text") + "<span>" + data.today.orders + " today · " + UI.fmtMoney(summary.average_order_value) + " avg</span></div>" +
        '<div class="kpi-icon teal">' + UI.icon("shopping-bag") + "</div></div>" +
        '<div class="card kpi"><div class="kpi-label">Gross profit</div>' +
        '<div class="kpi-value">' + UI.fmtMoney(summary.gross_profit) + "</div>" +
        '<div class="kpi-sub"><span class="chip chip-teal">' + summary.margin_pct + "% margin</span><span>COGS " + UI.fmtMoney(summary.cogs) + "</span></div>" +
        '<div class="kpi-icon green">' + UI.icon("trending-up") + "</div></div>" +
        '<div class="card kpi"><div class="kpi-label">Net profit</div>' +
        '<div class="kpi-value">' + UI.fmtMoney(summary.net_profit) + "</div>" +
        '<div class="kpi-sub"><span>After ' + UI.fmtMoney(summary.expenses) + " recorded expenses</span></div>" +
        '<div class="kpi-icon violet">' + UI.icon("wallet") + "</div></div>" +
        "</div>";

      const miniStrip =
        '<div class="card mt-16" style="padding:14px 20px"><div class="flex wrap gap-20 items-center">' +
        '<div class="flex items-center gap-8"><span class="kpi-icon amber" style="position:static;width:30px;height:30px;border-radius:9px">' + UI.icon("boxes") + "</span>" +
        '<div><div class="tiny muted strong" style="text-transform:uppercase;letter-spacing:.06em">Stock value</div><b>' + UI.fmtMoney(data.inventory_value) + "</b></div></div>" +
        '<div class="flex items-center gap-8"><span class="kpi-icon red" style="position:static;width:30px;height:30px;border-radius:9px">' + UI.icon("trash-2") + "</span>" +
        '<div><div class="tiny muted strong" style="text-transform:uppercase;letter-spacing:.06em">Wastage · ' + days + 'd</div><b>' + UI.fmtMoney(data.wastage.value) + "</b></div></div>" +
        '<div class="flex items-center gap-8"><span class="kpi-icon" style="position:static;width:30px;height:30px;border-radius:9px">' + UI.icon("clipboard-check") + "</span>" +
        '<div><div class="tiny muted strong" style="text-transform:uppercase;letter-spacing:.06em">Pending approvals</div><b>' + data.pending_approvals + "</b></div></div>" +
        '<div class="flex items-center gap-8"><span class="kpi-icon amber" style="position:static;width:30px;height:30px;border-radius:9px">' + UI.icon("alert-triangle") + "</span>" +
        '<div><div class="tiny muted strong" style="text-transform:uppercase;letter-spacing:.06em">Low-stock items</div><b>' + data.low_stock_count + "</b></div></div>" +
        '<div style="margin-left:auto" class="flex gap-8">' +
        '<button class="btn btn-outline btn-sm" id="goInsights">' + UI.icon("sparkles") + "AI insights</button>" +
        '<button class="btn btn-outline btn-sm" id="goAgents">' + UI.icon("bot") + "Agent activity</button>" +
        "</div></div></div>";

      const revenueChart =
        '<div class="card-body"><div class="chart-box" style="height:280px"><canvas id="revenueChart"></canvas></div></div>';

      const catList = (data.category_sales || [])
        .map((row, index) => {
          const total = (data.category_sales || []).reduce((sum, item) => sum + item.revenue, 0) || 1;
          const share = (row.revenue / total) * 100;
          return (
            '<div class="flex items-center gap-8" style="padding:6px 0">' +
            '<span style="width:9px;height:9px;border-radius:3px;background:' + UI.palette[index % UI.palette.length] + '"></span>' +
            '<span class="small" style="flex:1">' + UI.esc(row.category) + "</span>" +
            '<span class="small muted">' + share.toFixed(0) + "%</span>" +
            '<b class="small" style="min-width:74px;text-align:right">' + UI.fmtMoney(row.revenue) + "</b></div>"
          );
        })
        .join("");

      const categoryCard = card(
        "Sales by category",
        "Completed orders in the selected range",
        '<div class="card-body"><div class="chart-box" style="height:190px"><canvas id="categoryChart"></canvas></div>' +
          '<div class="mt-12">' + (catList || UI.emptyState({ icon: "pie-chart", title: "No category sales yet", text: "Complete an order to populate this chart." })) + "</div></div>"
      );

      const topProducts = data.top_products || [];
      const topRows = topProducts
        .map((row, index) => {
          const max = topProducts[0] ? topProducts[0].quantity || 1 : 1;
          return (
            '<tr><td class="num muted" style="width:34px">' + (index + 1) + "</td>" +
            '<td><div class="cell-main">' + UI.esc(row.name) + "</div></td>" +
            '<td style="min-width:130px"><div class="progress"><span style="width:' + Math.max(6, (row.quantity / max) * 100) + '%"></span></div></td>' +
            '<td class="num">' + UI.fmtNum(row.quantity, 0) + " sold</td>" +
            '<td class="num strong">' + UI.fmtMoney(row.revenue) + "</td></tr>"
          );
        })
        .join("");
      const topCard = card(
        "Top products",
        "Ranked by units sold",
        topRows
          ? '<div class="table-wrap"><table class="bp compact"><thead><tr><th>#</th><th>Product</th><th>Share of leader</th><th class="num">Units</th><th class="num">Revenue</th></tr></thead><tbody>' + topRows + "</tbody></table></div>"
          : UI.emptyState({ icon: "bar-chart-3", title: "No product sales in range", text: "Sales appear here once orders are completed." })
      );

      const forecastRows = forecast
        .map((item) => {
          const conf = confPct(item.confidence);
          return (
            '<div style="padding:9px 0;border-bottom:1px dashed var(--border)">' +
            '<div class="flex items-center justify-between gap-8"><b class="small">' + UI.esc(item.product_name) + "</b>" +
            '<span class="tiny muted">' + Math.round(item.lower_bound) + "–" + Math.round(item.upper_bound) + " range</span></div>" +
            '<div class="flex items-center gap-8 mt-8"><div class="progress" style="flex:1"><span style="width:' + conf + '%"></span></div>' +
            '<b class="small" style="min-width:62px;text-align:right">' + Math.round(item.predicted_quantity) + " units</b></div>" +
            '<div class="tiny muted mt-8">' + conf.toFixed(0) + "% confidence · preparation plan</div></div>"
          );
        })
        .join("");
      const forecastCard = card(
        "Tomorrow's demand plan",
        forecast.length ? "Demand Intelligence Agent · " + forecast.length + " products" : "No forecast available",
        forecastRows
          ? '<div class="card-body" style="padding-top:6px">' + forecastRows + "</div>"
          : UI.emptyState({
              icon: "calendar-clock",
              title: "Forecasts are warming up",
              text: "Run the Demand → Procurement workflow to generate tomorrow's plan.",
              action: '<button class="btn btn-primary btn-sm" id="runForecast">' + UI.icon("play") + "Run demand workflow</button>",
            })
      );

      const recentRows = recent
        .map(
          (order) =>
            '<tr class="clickable" data-order="' + UI.esc(order.order_number) + '">' +
            '<td><div class="cell-main mono" style="font-size:12px">' + UI.esc(order.order_number) + "</div>" +
            '<div class="cell-sub">' + UI.timeAgo(order.created_at) + "</div></td>" +
            '<td>' + UI.esc(order.customer_name) + "</td>" +
            '<td class="num strong">' + UI.fmtMoney(order.total) + "</td>" +
            "<td>" + UI.chip(order.status) + "</td></tr>"
        )
        .join("");
      const ordersCard = card(
        "Recent orders",
        "Latest activity across the counter",
        recentRows
          ? '<div class="table-wrap"><table class="bp compact"><thead><tr><th>Order</th><th>Customer</th><th class="num">Total</th><th>Status</th></tr></thead><tbody>' + recentRows + "</tbody></table></div>"
          : UI.emptyState({ icon: "receipt", title: "No orders yet", text: "Create an order from Sales & Orders." }),
        '<button class="btn btn-ghost btn-sm" id="viewAllOrders">View all ' + UI.icon("arrow-right") + "</button>"
      );

      const lowStockRows = lowStock.length
        ? lowStock
            .slice(0, 6)
            .map(
              (item) =>
                '<div class="flex items-center justify-between gap-8" style="padding:7px 0;border-bottom:1px dashed var(--border)">' +
                '<div><div class="small strong">' + UI.esc(item.name) + "</div>" +
                '<div class="tiny muted">' + UI.fmtQty(item.current_stock, item.unit) + " · min " + UI.fmtQty(item.min_stock, item.unit) + "</div></div>" +
                '<span class="chip chip-red">Low</span></div>'
            )
            .join("")
        : '<div class="tiny muted" style="padding:8px 0">All ingredients are above their minimum levels. ✔</div>';

      const recRows = recs.length
        ? recs
            .slice(0, 4)
            .map(
              (rec) =>
                '<div class="flex items-start gap-8" style="padding:8px 0;border-bottom:1px dashed var(--border);cursor:pointer" data-rec="' + rec.id + '">' +
                '<div style="flex:1"><div class="small strong" style="line-height:1.35">' + UI.esc(rec.title) + "</div>" +
                '<div class="tiny muted mt-8">' + UI.esc(rec.agent) + " · " + UI.timeAgo(rec.created_at) + "</div></div>" +
                UI.priorityChip(rec.priority) + "</div>"
            )
            .join("")
        : '<div class="tiny muted" style="padding:8px 0">No open recommendations.</div>';

      const attentionCard = card(
        "Needs attention",
        data.pending_approvals > 0 ? data.pending_approvals + " purchase approval(s) waiting" : "Live operational alerts",
        '<div class="card-body" style="padding-top:10px">' +
          '<div class="flex items-center justify-between mb-8"><span class="section-title">' + UI.icon("alert-triangle") + " Low stock</span>" +
          '<button class="btn btn-ghost btn-sm" id="goInventory">Open</button></div>' +
          lowStockRows +
          '<div class="flex items-center justify-between mt-16 mb-8"><span class="section-title">' + UI.icon("sparkles") + " AI recommendations</span>" +
          '<button class="btn btn-ghost btn-sm" id="goInsights2">Open</button></div>' +
          recRows +
          "</div>"
      );

      const statusChips = Object.entries(statusCounts || {})
        .map(([status, count]) => UI.chip(status) + ' <span class="tiny muted" style="margin-right:8px">' + count + "</span>")
        .join(" ");

      el.innerHTML =
        '<div class="page-head"><div><h2>' + greeting() + ", " + UI.esc(App.state.user.full_name.split(" ")[0]) + "</h2>" +
        '<div class="sub">Everything happening across demand, stock, procurement and sales — refreshed from the live database.</div></div>' +
        '<div class="actions"><span class="tiny muted">' + UI.fmtDate(iso(start)) + " → " + UI.fmtDate(iso(end)) + "</span>" +
        '<div class="segmented" id="rangeSeg">' +
        [7, 30, 90].map((d) => '<button data-days="' + d + '" class="' + (d === days ? "active" : "") + '">' + d + "d</button>").join("") +
        "</div>" +
        '<button class="btn btn-outline btn-sm" id="refreshOverview">' + UI.icon("refresh-cw") + "Refresh</button></div></div>" +
        kpis +
        miniStrip +
        '<div class="grid grid-2-1 mt-16">' +
        card("Revenue & expenses", "Daily completed sales against recorded expenses", revenueChart) +
        categoryCard +
        "</div>" +
        '<div class="grid grid-2-1 mt-16">' + topCard + forecastCard + "</div>" +
        '<div class="grid grid-2-1 mt-16">' +
        ordersCard +
        attentionCard +
        "</div>" +
        '<div class="card mt-16" style="padding:14px 20px"><div class="flex items-center gap-12 wrap">' +
        '<span class="section-title">' + UI.icon("activity") + " Order pipeline</span>" +
        (statusChips || '<span class="tiny muted">No orders recorded yet.</span>') +
        "</div></div>";

      UI.refreshIcons();

      /* charts */
      const labels = series.map((row) => UI.fmtDay(row.date));
      UI.chart(document.getElementById("revenueChart"), {
        type: "line",
        data: {
          labels,
          datasets: [
            {
              label: "Revenue",
              data: series.map((row) => row.revenue),
              borderColor: "#2563eb",
              backgroundColor: "rgba(37,99,235,.10)",
              fill: true,
              tension: 0.35,
              borderWidth: 2,
              pointRadius: 0,
              pointHoverRadius: 4,
            },
            {
              label: "Expenses",
              data: series.map((row) => row.expenses),
              borderColor: "#d97706",
              backgroundColor: "rgba(217,119,6,.06)",
              fill: true,
              tension: 0.35,
              borderWidth: 2,
              pointRadius: 0,
              pointHoverRadius: 4,
            },
          ],
        },
        options: {
          scales: { y: { ticks: { callback: UI.moneyTicks() } } },
          plugins: { tooltip: { callbacks: { label: (item) => item.dataset.label + ": " + UI.fmtMoney(item.parsed.y) } } },
        },
      });

      UI.chart(document.getElementById("categoryChart"), {
        type: "doughnut",
        legend: false,
        data: {
          labels: (data.category_sales || []).map((row) => row.category),
          datasets: [
            {
              data: (data.category_sales || []).map((row) => row.revenue),
              backgroundColor: UI.palette,
              borderWidth: 0,
              hoverOffset: 6,
            },
          ],
        },
        options: {
          cutout: "68%",
          plugins: {
            legend: { display: false },
            tooltip: { callbacks: { label: (item) => item.label + ": " + UI.fmtMoney(item.parsed) } },
          },
        },
      });

      /* interactions */
      el.querySelectorAll("#rangeSeg button").forEach((btn) => {
        btn.addEventListener("click", () => {
          sessionStorage.setItem("bizpilot.overview.days", btn.dataset.days);
          overview.render(el, ctx);
        });
      });
      const refresh = document.getElementById("refreshOverview");
      if (refresh) refresh.addEventListener("click", () => overview.render(el, ctx));
      const viewAll = document.getElementById("viewAllOrders");
      if (viewAll) viewAll.addEventListener("click", () => App.navigate("sales"));
      const goInv = document.getElementById("goInventory");
      if (goInv) goInv.addEventListener("click", () => App.navigate("inventory"));
      ["goInsights", "goInsights2"].forEach((id) => {
        const btn = document.getElementById(id);
        if (btn) btn.addEventListener("click", () => App.navigate("insights"));
      });
      const goAgents = document.getElementById("goAgents");
      if (goAgents) goAgents.addEventListener("click", () => App.navigate("agents"));
      const runForecast = document.getElementById("runForecast");
      if (runForecast) {
        runForecast.addEventListener("click", () => {
          App.navigate("agents");
          UI.toast("Use “Run workflow” in the Agent Activity Center to generate the demand plan.", "info");
        });
      }
      el.querySelectorAll("tr[data-order]").forEach((row) => {
        row.addEventListener("click", () => App.navigate("sales?search=" + encodeURIComponent(row.dataset.order)));
      });
      el.querySelectorAll("[data-rec]").forEach((row) => {
        row.addEventListener("click", () => App.navigate("insights"));
      });
    },
  };

  window.BizViews.overview = overview;
})();
