/* Role-Aware Business Operations Dashboards (Admin, Manager, Staff, Customer). */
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
      const role = App.role;
      el.innerHTML =
        '<div class="page-head"><div><h2>' + greeting() + ", " + UI.esc(App.state.user ? App.state.user.full_name.split(" ")[0] : "User") + "</h2>" +
        '<div class="sub">Loading your ' + UI.titleCase(role) + " workspace...</div></div></div>" +
        UI.skeletonCards(4, 120) +
        '<div class="grid grid-2-1 mt-16">' + UI.skeletonCards(1, 280) + UI.skeletonCards(1, 280) + "</div>";

      try {
        if (role === "admin") {
          await this.renderAdmin(el, ctx);
        } else if (role === "manager") {
          await this.renderManager(el, ctx);
        } else if (role === "staff") {
          await this.renderStaff(el, ctx);
        } else {
          await this.renderCustomer(el, ctx);
        }
      } catch (err) {
        el.innerHTML =
          '<div class="page-head"><div><h2>Dashboard</h2></div></div>' +
          UI.errorState(err.message, "overviewRetry");
        const retry = document.getElementById("overviewRetry");
        if (retry) retry.addEventListener("click", () => overview.render(el, ctx));
        UI.refreshIcons();
      }
    },

    /* =====================================================================
     * 1. ADMIN DASHBOARD (Executive Strategic Overview)
     * ===================================================================== */
    async renderAdmin(el, ctx) {
      const days = Number(sessionStorage.getItem("bizpilot.overview.days") || 30);
      const [data, analytics] = await Promise.all([
        Api.get("/api/dashboard/admin"),
        Api.get("/api/dashboard/analytics", { days }),
      ]);

      const fin = data.financials;
      const periods = data.sales_periods;
      const inv = data.inventory;
      const waste = data.wastage;
      const approvals = data.pending_approvals;
      const suppliers = data.supplier_performance || [];
      const agents = data.agent_health || [];
      const audit = data.recent_activity || [];
      const series = analytics.series || [];

      const kpis =
        '<div class="grid grid-4">' +
        '<div class="card kpi"><div class="kpi-label">Total Revenue</div>' +
        '<div class="kpi-value">' + UI.fmtMoney(fin.revenue) + "</div>" +
        '<div class="kpi-sub">' + UI.icon("receipt-text") + "<span>" + fin.orders + " orders · " + UI.fmtMoney(fin.average_order_value) + " avg</span></div>" +
        '<div class="kpi-icon">' + UI.icon("banknote") + "</div></div>" +

        '<div class="card kpi"><div class="kpi-label">Gross Profit</div>' +
        '<div class="kpi-value">' + UI.fmtMoney(fin.gross_profit) + "</div>" +
        '<div class="kpi-sub"><span class="chip chip-teal">' + fin.margin_pct + "% margin</span><span>COGS " + UI.fmtMoney(fin.cogs) + "</span></div>" +
        '<div class="kpi-icon green">' + UI.icon("trending-up") + "</div></div>" +

        '<div class="card kpi"><div class="kpi-label">Net Operating Profit</div>' +
        '<div class="kpi-value">' + UI.fmtMoney(fin.net_profit) + "</div>" +
        '<div class="kpi-sub"><span>After ' + UI.fmtMoney(fin.expenses) + " recorded expenses</span></div>" +
        '<div class="kpi-icon violet">' + UI.icon("wallet") + "</div></div>" +

        '<div class="card kpi"><div class="kpi-label">Inventory Valuation</div>' +
        '<div class="kpi-value">' + UI.fmtMoney(inv.total_value) + "</div>" +
        '<div class="kpi-sub"><span class="chip ' + (inv.low_stock_count > 0 ? "chip-amber" : "chip-green") + '">' + inv.low_stock_count + " low stock</span><span>" + inv.active_ingredients + " active items</span></div>" +
        '<div class="kpi-icon teal">' + UI.icon("boxes") + "</div></div>" +
        "</div>";

      const periodStrip =
        '<div class="card mt-16" style="padding:14px 20px"><div class="flex wrap gap-20 items-center justify-between">' +
        '<div class="flex items-center gap-16 wrap">' +
        '<div><span class="tiny muted strong uppercase">Today:</span> <b>' + UI.fmtMoney(periods.today.revenue) + "</b> <span class='tiny muted'>(" + periods.today.orders + " orders)</span></div>" +
        '<div class="vr" style="height:20px;width:1px;background:var(--border)"></div>' +
        '<div><span class="tiny muted strong uppercase">This Week:</span> <b>' + UI.fmtMoney(periods.this_week.revenue) + "</b> <span class='tiny muted'>(" + periods.this_week.orders + " orders)</span></div>" +
        '<div class="vr" style="height:20px;width:1px;background:var(--border)"></div>' +
        '<div><span class="tiny muted strong uppercase">This Month:</span> <b>' + UI.fmtMoney(periods.this_month.revenue) + "</b> <span class='tiny muted'>(" + periods.this_month.orders + " orders)</span></div>" +
        '<div class="vr" style="height:20px;width:1px;background:var(--border)"></div>' +
        '<div><span class="tiny muted strong uppercase">Waste At Risk:</span> <b class="text-danger">' + UI.fmtMoney(waste.at_risk_value) + "</b> <span class='tiny muted'>(" + waste.expiring_count + " expiring)</span></div>" +
        "</div>" +
        '<div class="flex gap-8">' +
        '<button class="btn btn-primary btn-sm" id="adminGoApprovals">' + UI.icon("clipboard-check") + "Pending Approvals (" + approvals.count + ")</button>" +
        "</div></div></div>";

      const chartSection = card(
        "Executive Revenue & Expense Trends",
        "30-day daily sales revenue vs operating expense ledger",
        '<div class="card-body"><div class="chart-box" style="height:260px"><canvas id="adminRevenueChart"></canvas></div></div>'
      );

      const supplierRows = suppliers.length
        ? suppliers
            .map(
              (s) =>
                '<tr><td><div class="cell-main">' + UI.esc(s.name) + '</div></td>' +
                '<td><span class="chip chip-teal">' + s.rating.toFixed(1) + ' ★</span></td>' +
                '<td class="num">' + s.lead_time_days + 'd</td>' +
                '<td class="num">' + s.active_pos + ' active</td>' +
                '<td class="num strong">' + UI.fmtMoney(s.total_spend) + '</td></tr>'
            )
            .join("")
        : '<tr><td colspan="5" class="tiny muted center">No supplier spend records yet.</td></tr>';

      const supplierCard = card(
        "Key Supplier Performance",
        "Lead times, ratings, and cumulative purchase volume",
        '<div class="table-wrap"><table class="bp compact"><thead><tr><th>Supplier</th><th>Rating</th><th class="num">Lead</th><th class="num">POs</th><th class="num">Spend</th></tr></thead><tbody>' + supplierRows + '</tbody></table></div>',
        '<button class="btn btn-ghost btn-sm" id="adminGoSuppliers">Manage ' + UI.icon("arrow-right") + '</button>'
      );

      const agentRows = agents
        .map((a) => {
          const isWorking = a.status === "working";
          return (
            '<div class="flex items-center justify-between gap-12" style="padding:10px 0;border-bottom:1px dashed var(--border)">' +
            '<div class="flex items-center gap-10">' +
            '<span class="kpi-icon ' + (isWorking ? "amber" : "teal") + '" style="position:static;width:32px;height:32px;border-radius:8px">' + UI.icon("bot") + '</span>' +
            '<div><div class="small strong">' + UI.esc(a.name) + '</div>' +
            '<div class="tiny muted">' + (a.current_task ? UI.esc(a.current_task) : UI.esc(a.role)) + '</div></div></div>' +
            '<div class="flex items-center gap-8">' +
            '<span class="chip ' + (isWorking ? "chip-amber" : "chip-green") + '">' + UI.esc(a.status) + '</span>' +
            '<span class="tiny muted">' + a.tasks_completed + ' tasks</span></div></div>'
          );
        })
        .join("");

      const agentCard = card(
        "Autonomous Agent Operational Health",
        "Supervisory fleet running under Operations Manager",
        '<div class="card-body" style="padding-top:4px">' + agentRows + '</div>',
        '<button class="btn btn-ghost btn-sm" id="adminGoAgents">Activity Center ' + UI.icon("arrow-right") + '</button>'
      );

      const auditRows = audit.length
        ? audit
            .map(
              (log) =>
                '<tr><td><div class="small strong mono">' + UI.esc(log.action) + '</div><div class="tiny muted">' + (log.user_email || "system") + '</div></td>' +
                '<td>' + (log.entity ? UI.esc(log.entity) : '—') + '</td>' +
                '<td class="tiny muted num">' + UI.timeAgo(log.created_at) + '</td></tr>'
            )
            .join("")
        : '<tr><td colspan="3" class="tiny muted center">No audit activity logged.</td></tr>';

      const auditCard = card(
        "Recent System & Security Audit",
        "Authorized actions and ledger modifications",
        '<div class="table-wrap"><table class="bp compact"><thead><tr><th>Action</th><th>Entity</th><th class="num">Time</th></tr></thead><tbody>' + auditRows + '</tbody></table></div>',
        '<button class="btn btn-ghost btn-sm" id="adminGoSettings">Settings ' + UI.icon("arrow-right") + '</button>'
      );

      const shortcutsHtml = (data.shortcuts || [])
        .map(
          (sc) =>
            '<div class="card card-hover" style="padding:14px;cursor:pointer" data-shortcut="' + sc.url + '">' +
            '<div class="flex items-center gap-12">' +
            '<span class="kpi-icon violet" style="position:static;width:34px;height:34px;border-radius:9px">' + UI.icon(sc.icon) + '</span>' +
            '<div><div class="small strong">' + UI.esc(sc.title) + '</div>' +
            '<div class="tiny muted">' + UI.esc(sc.description) + '</div></div></div></div>'
        )
        .join("");

      const shortcutsCard = card(
        "Administrative Shortcuts",
        "Direct access to enterprise modules and controls",
        '<div class="grid grid-2" style="padding:14px;gap:12px">' + shortcutsHtml + '</div>'
      );

      el.innerHTML =
        '<div class="page-head"><div><h2>Executive Overview · ' + UI.esc(App.state.user.full_name) + '</h2>' +
        '<div class="sub">Strategic business performance, financial solvency, and multi-agent health.</div></div>' +
        '<div class="actions">' +
        '<button class="btn btn-outline btn-sm" id="adminRefresh">' + UI.icon("refresh-cw") + "Refresh</button></div></div>" +
        kpis +
        periodStrip +
        '<div class="grid grid-2-1 mt-16">' + chartSection + supplierCard + '</div>' +
        '<div class="grid grid-2-1 mt-16">' + agentCard + auditCard + '</div>' +
        '<div class="mt-16">' + shortcutsCard + '</div>';

      UI.refreshIcons();

      // Chart setup
      const labels = series.map((row) => UI.fmtDay(row.date));
      UI.chart(document.getElementById("adminRevenueChart"), {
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
            },
            {
              label: "Expenses",
              data: series.map((row) => row.expenses),
              borderColor: "#d97706",
              backgroundColor: "rgba(217,119,6,.06)",
              fill: true,
              tension: 0.35,
              borderWidth: 2,
            },
          ],
        },
        options: {
          scales: { y: { ticks: { callback: UI.moneyTicks() } } },
        },
      });

      // Events
      const refBtn = document.getElementById("adminRefresh");
      if (refBtn) refBtn.addEventListener("click", () => overview.render(el, ctx));
      const appBtn = document.getElementById("adminGoApprovals");
      if (appBtn) appBtn.addEventListener("click", () => App.navigate("procurement"));
      const supBtn = document.getElementById("adminGoSuppliers");
      if (supBtn) supBtn.addEventListener("click", () => App.navigate("suppliers"));
      const agBtn = document.getElementById("adminGoAgents");
      if (agBtn) agBtn.addEventListener("click", () => App.navigate("agents"));
      const setBtn = document.getElementById("adminGoSettings");
      if (setBtn) setBtn.addEventListener("click", () => App.navigate("settings"));

      el.querySelectorAll("[data-shortcut]").forEach((item) => {
        item.addEventListener("click", () => App.navigate(item.dataset.shortcut.replace(/^#/, "")));
      });
    },

    /* =====================================================================
     * 2. MANAGER DASHBOARD (Operations Command Center)
     * ===================================================================== */
    async renderManager(el, ctx) {
      const data = await Api.get("/api/dashboard/manager");
      const ops = data.operations;
      const demand = data.demand_intelligence;
      const inv = data.inventory_waste;
      const proc = data.procurement;
      const agent = data.agent_supervision;

      const kpis =
        '<div class="grid grid-4">' +
        '<div class="card kpi"><div class="kpi-label">Today\'s Sales</div>' +
        '<div class="kpi-value">' + UI.fmtMoney(ops.today.sales) + "</div>" +
        '<div class="kpi-sub">' + UI.icon("shopping-bag") + "<span>" + ops.today.orders + " orders received today</span></div>" +
        '<div class="kpi-icon">' + UI.icon("banknote") + "</div></div>" +

        '<div class="card kpi"><div class="kpi-label">Fulfillment Completion</div>' +
        '<div class="kpi-value">' + ops.today.completion_rate + "%</div>" +
        '<div class="kpi-sub"><span class="chip chip-teal">' + ops.today.completed_orders + " completed</span><span>" + ops.today.ready_orders + " ready</span></div>" +
        '<div class="kpi-icon green">' + UI.icon("check-circle") + "</div></div>" +

        '<div class="card kpi"><div class="kpi-label">Active Queue</div>' +
        '<div class="kpi-value">' + (ops.today.pending_orders + ops.today.preparing_orders) + "</div>" +
        '<div class="kpi-sub"><span class="chip chip-amber">' + ops.today.pending_orders + " pending</span><span>" + ops.today.preparing_orders + " preparing</span></div>" +
        '<div class="kpi-icon amber">' + UI.icon("clock") + "</div></div>" +

        '<div class="card kpi"><div class="kpi-label">Pending PO Approvals</div>' +
        '<div class="kpi-value">' + proc.pending_po_approvals.length + "</div>" +
        '<div class="kpi-sub"><span>Requires manager sign-off</span></div>' +
        '<div class="kpi-icon violet">' + UI.icon("clipboard-check") + "</div></div>" +
        "</div>";

      // Issues Banner
      const issuesHtml = (ops.operational_issues || [])
        .map(
          (issue) =>
            '<div class="chip ' + (issue.level === "danger" ? "chip-red" : "chip-amber") + ' flex items-center gap-6" style="padding:6px 12px;font-size:12px">' +
            UI.icon("alert-circle") + "<b>" + UI.titleCase(issue.type) + ":</b> " + UI.esc(issue.message) +
            "</div>"
        )
        .join("");

      const issuesStrip = issuesHtml
        ? '<div class="card mt-16" style="padding:12px 18px"><div class="flex items-center gap-12 wrap">' +
          '<span class="section-title">' + UI.icon("alert-triangle") + " Operational Alerts:</span>" +
          issuesHtml +
          "</div></div>"
        : "";

      // Active Orders Table
      const orderRows = ops.active_orders.length
        ? ops.active_orders
            .map(
              (o) =>
                '<tr class="clickable" data-order="' + UI.esc(o.order_number) + '">' +
                '<td><div class="cell-main mono">' + UI.esc(o.order_number) + '</div><div class="cell-sub">' + UI.timeAgo(o.created_at) + '</div></td>' +
                '<td>' + UI.esc(o.customer_name) + '</td>' +
                '<td class="num">' + o.items_count + ' items</td>' +
                '<td class="num strong">' + UI.fmtMoney(o.total) + '</td>' +
                '<td>' + UI.chip(o.status) + '</td></tr>'
            )
            .join("")
        : '<tr><td colspan="5" class="tiny muted center">No active orders in the queue.</td></tr>';

      const activeOrdersCard = card(
        "Live Orders Dispatch Queue",
        "Active tickets currently pending, preparing, or awaiting handoff",
        '<div class="table-wrap"><table class="bp compact"><thead><tr><th>Order #</th><th>Customer</th><th class="num">Items</th><th class="num">Total</th><th>Status</th></tr></thead><tbody>' + orderRows + '</tbody></table></div>',
        '<button class="btn btn-ghost btn-sm" id="mgrGoOrders">Open Sales ' + UI.icon("arrow-right") + '</button>'
      );

      // Demand Forecast vs Prep Recommendations
      const prepRows = demand.prep_recommendations.length
        ? demand.prep_recommendations
            .map(
              (p) =>
                '<div class="flex items-center justify-between gap-12" style="padding:8px 0;border-bottom:1px dashed var(--border)">' +
                '<div><div class="small strong">' + UI.esc(p.product_name) + '</div>' +
                '<div class="tiny muted">' + UI.esc(p.reason) + '</div></div>' +
                '<div class="right"><b class="small text-primary">' + p.target_prep_quantity + ' units</b>' +
                '<div class="tiny muted">target batch</div></div></div>'
            )
            .join("")
        : '<div class="tiny muted" style="padding:8px 0">No preparation batches scheduled.</div>';

      const demandCard = card(
        "Demand Intelligence & Batch Prep",
        "Autonomous projections and kitchen preparation quotas",
        '<div class="card-body" style="padding-top:4px">' + prepRows + '</div>',
        '<button class="btn btn-ghost btn-sm" id="mgrRunDemand">Run Workflow ' + UI.icon("play") + '</button>'
      );

      // Inventory Shortages & Replenishment
      const shortageRows = inv.shortages.length
        ? inv.shortages
            .map(
              (s) =>
                '<tr class="text-danger"><td><div class="cell-main font-weight-bold">' + UI.esc(s.ingredient_name) + '</div></td>' +
                '<td class="num">' + UI.fmtQty(s.available, s.unit) + '</td>' +
                '<td class="num">' + UI.fmtQty(s.required, s.unit) + '</td>' +
                '<td class="num strong">-' + UI.fmtQty(s.shortfall, s.unit) + '</td></tr>'
            )
            .join("")
        : '<tr><td colspan="4" class="tiny muted center">No stock shortages detected. ✔</td></tr>';

      const shortagesCard = card(
        "Stock Shortfall & Reorder Alerts",
        "Ingredients below minimum safety buffer",
        '<div class="table-wrap"><table class="bp compact"><thead><tr><th>Ingredient</th><th class="num">Available</th><th class="num">Required</th><th class="num">Deficit</th></tr></thead><tbody>' + shortageRows + '</tbody></table></div>',
        '<button class="btn btn-ghost btn-sm" id="mgrGoInventory">Inventory ' + UI.icon("arrow-right") + '</button>'
      );

      // Waste Mitigation Opportunities
      const wasteRows = inv.waste_mitigation.length
        ? inv.waste_mitigation
            .map(
              (w) =>
                '<div class="flex items-start gap-10" style="padding:8px 0;border-bottom:1px dashed var(--border)">' +
                '<span class="kpi-icon red" style="position:static;width:28px;height:28px;border-radius:6px">' + UI.icon("trash-2") + '</span>' +
                '<div style="flex:1"><div class="small strong">' + UI.esc(w.title) + '</div>' +
                '<div class="tiny muted">' + UI.esc(w.suggested_action) + '</div>' +
                '<div class="tiny text-success mt-4">' + UI.esc(w.expected_impact) + '</div></div>' +
                UI.priorityChip(w.priority) + '</div>'
            )
            .join("")
        : '<div class="tiny muted" style="padding:8px 0">No active food waste alerts.</div>';

      const wasteCard = card(
        "Food Waste Prevention & Expiry Risk",
        "Ingredients nearing expiration and promotional rescue actions",
        '<div class="card-body" style="padding-top:4px">' + wasteRows + '</div>',
        '<button class="btn btn-ghost btn-sm" id="mgrGoInsights">Insights ' + UI.icon("arrow-right") + '</button>'
      );

      // Procurement & Approvals
      const poRows = proc.pending_po_approvals.length
        ? proc.pending_po_approvals
            .map(
              (po) =>
                '<tr><td><div class="cell-main mono">' + UI.esc(po.po_number) + '</div><div class="cell-sub">' + UI.timeAgo(po.created_at) + '</div></td>' +
                '<td>' + UI.esc(po.supplier_name) + '</td>' +
                '<td class="num">' + po.items_count + ' items</td>' +
                '<td class="num strong">' + UI.fmtMoney(po.total) + '</td>' +
                '<td><button class="btn btn-outline btn-xs btn-review-po" data-poid="' + po.id + '">Review</button></td></tr>'
            )
            .join("")
        : '<tr><td colspan="5" class="tiny muted center">No purchase orders pending approval. ✔</td></tr>';

      const procurementCard = card(
        "Purchase Orders Requiring Approval",
        "Authorize replenishment before supplier order placement",
        '<div class="table-wrap"><table class="bp compact"><thead><tr><th>PO #</th><th>Supplier</th><th class="num">Items</th><th class="num">Total</th><th>Action</th></tr></thead><tbody>' + poRows + '</tbody></table></div>',
        '<button class="btn btn-ghost btn-sm" id="mgrGoProcurement">All POs ' + UI.icon("arrow-right") + '</button>'
      );

      // Multi-Agent Supervision Hub
      const wfRows = (agent.active_workflows || [])
        .map(
          (w) =>
            '<div class="flex items-center justify-between gap-10" style="padding:8px 0;border-bottom:1px dashed var(--border)">' +
            '<div><div class="small strong mono">' + UI.esc(w.workflow_name) + '</div>' +
            '<div class="tiny muted">Trigger: ' + UI.esc(w.trigger) + ' · ' + UI.timeAgo(w.started_at) + '</div></div>' +
            '<span class="chip ' + (w.status === "running" ? "chip-amber" : "chip-green") + '">' + UI.esc(w.status) + '</span></div>'
        )
        .join("");

      const agentCard = card(
        "Multi-Agent Execution Engine",
        "Operations Manager: " + UI.titleCase(agent.operations_manager_status) + " · 5 agents coordinated",
        '<div class="card-body" style="padding-top:4px">' +
        (wfRows || '<div class="tiny muted" style="padding:8px 0">No workflows active right now.</div>') +
        '</div>',
        '<button class="btn btn-ghost btn-sm" id="mgrGoAgents">Agent Hub ' + UI.icon("arrow-right") + '</button>'
      );

      el.innerHTML =
        '<div class="page-head"><div><h2>Operations Command Center · ' + UI.esc(App.state.user.full_name) + '</h2>' +
        '<div class="sub">Real-time kitchen queues, inventory fulfillment, procurement approvals, and AI agent monitoring.</div></div>' +
        '<div class="actions">' +
        '<button class="btn btn-primary btn-sm" id="mgrNewOrder">' + UI.icon("plus") + "New POS Order</button>" +
        '<button class="btn btn-outline btn-sm" id="mgrRefresh">' + UI.icon("refresh-cw") + "Refresh</button></div></div>" +
        kpis +
        issuesStrip +
        '<div class="grid grid-2-1 mt-16">' + activeOrdersCard + demandCard + '</div>' +
        '<div class="grid grid-2-1 mt-16">' + shortagesCard + wasteCard + '</div>' +
        '<div class="grid grid-2-1 mt-16">' + procurementCard + agentCard + '</div>';

      UI.refreshIcons();

      // Events
      const refBtn = document.getElementById("mgrRefresh");
      if (refBtn) refBtn.addEventListener("click", () => overview.render(el, ctx));
      const ordBtn = document.getElementById("mgrNewOrder");
      if (ordBtn) ordBtn.addEventListener("click", () => App.navigate("sales"));
      const goOrd = document.getElementById("mgrGoOrders");
      if (goOrd) goOrd.addEventListener("click", () => App.navigate("sales"));
      const goInv = document.getElementById("mgrGoInventory");
      if (goInv) goInv.addEventListener("click", () => App.navigate("inventory"));
      const goIns = document.getElementById("mgrGoInsights");
      if (goIns) goIns.addEventListener("click", () => App.navigate("insights"));
      const goProc = document.getElementById("mgrGoProcurement");
      if (goProc) goProc.addEventListener("click", () => App.navigate("procurement"));
      const goAg = document.getElementById("mgrGoAgents");
      if (goAg) goAg.addEventListener("click", () => App.navigate("agents"));
      const runD = document.getElementById("mgrRunDemand");
      if (runD) {
        runD.addEventListener("click", () => {
          App.navigate("agents");
          UI.toast("Launching Demand → Procurement workflow...", "info");
        });
      }

      el.querySelectorAll(".btn-review-po").forEach((btn) => {
        btn.addEventListener("click", () => App.navigate("procurement"));
      });
      el.querySelectorAll("tr[data-order]").forEach((row) => {
        row.addEventListener("click", () => App.navigate("sales?search=" + encodeURIComponent(row.dataset.order)));
      });
    },

    /* =====================================================================
     * 3. STAFF DASHBOARD (Kitchen Prep Queue & Inventory Stock - NO FINANCIALS)
     * ===================================================================== */
    async renderStaff(el, ctx) {
      const data = await Api.get("/api/dashboard/staff");
      const kq = data.kitchen_queue;
      const counts = kq.counts;
      const prepItems = data.prep_items || [];
      const stock = data.inventory_stock || [];
      const menu = data.menu_availability || [];
      const tasks = data.assigned_tasks || [];

      const queueBadges =
        '<div class="grid grid-4">' +
        '<div class="card kpi"><div class="kpi-label">Tickets Pending</div>' +
        '<div class="kpi-value">' + counts.pending + "</div>" +
        '<div class="kpi-sub">' + UI.icon("clock") + "<span>Waiting to begin prep</span></div>" +
        '<div class="kpi-icon amber">' + UI.icon("clock") + "</div></div>" +

        '<div class="card kpi"><div class="kpi-label">In Preparation</div>' +
        '<div class="kpi-value">' + counts.preparing + "</div>" +
        '<div class="kpi-sub">' + UI.icon("flame") + "<span>Active on kitchen line</span></div>" +
        '<div class="kpi-icon teal">' + UI.icon("utensils") + "</div></div>" +

        '<div class="card kpi"><div class="kpi-label">Ready for Pickup</div>' +
        '<div class="kpi-value">' + counts.ready + "</div>" +
        '<div class="kpi-sub">' + UI.icon("bell") + "<span>Awaiting counter pickup</span></div>" +
        '<div class="kpi-icon green">' + UI.icon("check-circle") + "</div></div>" +

        '<div class="card kpi"><div class="kpi-label">Total Active Line</div>' +
        '<div class="kpi-value">' + counts.total_active + "</div>" +
        '<div class="kpi-sub"><span>Orders in kitchen pipeline</span></div>' +
        '<div class="kpi-icon violet">' + UI.icon("list-ordered") + "</div></div>" +
        "</div>";

      // Pending and Preparing Ticket Cards
      const renderTicket = (o, nextAction, nextStatus) => {
        const isLate = o.minutes_ago > 15;
        const itemsList = o.items
          .map((it) => '<span class="chip" style="font-size:12px;font-weight:600">' + it.quantity + "x " + UI.esc(it.product_name) + "</span>")
          .join(" ");

        return (
          '<div class="card ' + (isLate ? "border-amber" : "") + '" style="padding:14px;margin-bottom:12px">' +
          '<div class="flex items-center justify-between gap-10">' +
          '<div class="flex items-center gap-8">' +
          '<span class="mono strong" style="font-size:14px">#' + UI.esc(o.order_number) + "</span>" +
          '<span class="chip chip-teal">' + UI.titleCase(o.order_type) + "</span>" +
          (isLate ? '<span class="chip chip-red">' + o.minutes_ago + "m ago</span>" : '<span class="tiny muted">' + o.minutes_ago + "m ago</span>") +
          "</div>" +
          '<button class="btn btn-primary btn-sm btn-ticket-action" data-id="' + o.id + '" data-status="' + nextStatus + '">' +
          nextAction +
          "</button></div>" +
          '<div class="small muted mt-4">Customer: <b>' + UI.esc(o.customer_name) + "</b>" + (o.notes ? " · <i>" + UI.esc(o.notes) + "</i>" : "") + "</div>" +
          '<div class="flex wrap gap-6 mt-10">' + itemsList + "</div>" +
          "</div>"
        );
      };

      const pendingTickets = kq.pending_orders.length
        ? kq.pending_orders.map((o) => renderTicket(o, "Start Cooking " + UI.icon("flame"), "preparing")).join("")
        : '<div class="tiny muted" style="padding:16px 0;text-align:center">No pending orders waiting. Kitchen caught up! ✔</div>';

      const preparingTickets = kq.preparing_orders.length
        ? kq.preparing_orders.map((o) => renderTicket(o, "Mark Ready " + UI.icon("check"), "ready")).join("")
        : '<div class="tiny muted" style="padding:16px 0;text-align:center">No orders currently on the line.</div>';

      const kitchenQueueCard = card(
        "Active Kitchen Prep Queue",
        "Tickets currently waiting and on the line",
        '<div class="card-body">' +
        '<div class="flex items-center justify-between mb-8"><span class="section-title text-amber">' + UI.icon("clock") + ' Pending Orders (' + counts.pending + ')</span></div>' +
        pendingTickets +
        '<div class="flex items-center justify-between mt-16 mb-8"><span class="section-title text-teal">' + UI.icon("flame") + ' In Preparation (' + counts.preparing + ')</span></div>' +
        preparingTickets +
        '</div>'
      );

      // Aggregated Batch Preparation List
      const prepRows = prepItems.length
        ? prepItems
            .map(
              (p) =>
                '<div class="flex items-center justify-between gap-10" style="padding:8px 0;border-bottom:1px dashed var(--border)">' +
                '<div class="small strong">' + UI.esc(p.product_name) + '</div>' +
                '<div class="flex items-center gap-8">' +
                '<span class="chip chip-amber">' + p.total_quantity_waiting + ' needed</span>' +
                '<span class="tiny muted">(' + p.orders_waiting + ' orders)</span></div></div>'
            )
            .join("")
        : '<div class="tiny muted" style="padding:8px 0">No items queued for cooking.</div>';

      const prepCard = card(
        "Immediate Cooking Batches",
        "Aggregated quantities required across active tickets",
        '<div class="card-body" style="padding-top:4px">' + prepRows + "</div>"
      );

      // Relevant Kitchen Inventory Stock (NO PRICES!)
      const stockRows = stock
        .slice(0, 10)
        .map((s) => {
          const isCrit = s.status === "critical";
          const isLow = s.status === "low";
          return (
            '<tr class="' + (isCrit ? "text-danger" : isLow ? "text-amber" : "") + '">' +
            '<td><div class="cell-main font-weight-bold">' + UI.esc(s.name) + '</div></td>' +
            '<td class="num strong">' + UI.fmtQty(s.current_stock, s.unit) + '</td>' +
            '<td class="num muted">' + UI.fmtQty(s.min_stock, s.unit) + '</td>' +
            '<td><span class="chip ' + (isCrit ? "chip-red" : isLow ? "chip-amber" : "chip-green") + '">' + UI.esc(s.status) + '</span></td></tr>'
          );
        })
        .join("");

      const stockCard = card(
        "Kitchen Inventory Stock Monitor",
        "Physical quantities available (Restricted: Wholesale pricing masked)",
        '<div class="table-wrap"><table class="bp compact"><thead><tr><th>Ingredient</th><th class="num">Stock</th><th class="num">Min</th><th>Status</th></tr></thead><tbody>' + stockRows + '</tbody></table></div>',
        '<button class="btn btn-ghost btn-sm" id="staffReportStock">' + UI.icon("alert-circle") + ' Report Stock Incident</button>'
      );

      // Operational Tasks
      const taskRows = tasks
        .map(
          (t) =>
            '<div class="flex items-center justify-between gap-10" style="padding:8px 0;border-bottom:1px dashed var(--border)">' +
            '<div class="flex items-center gap-8">' +
            UI.icon(t.status === "completed" ? "check-circle" : "circle") +
            '<span class="small ' + (t.status === "completed" ? "line-through muted" : "strong") + '">' + UI.esc(t.title) + '</span></div>' +
            UI.priorityChip(t.priority) + '</div>'
        )
        .join("");

      const taskCard = card(
        "Kitchen Shift Operational Tasks",
        "Hygiene, FIFO rotation, and station checklists",
        '<div class="card-body" style="padding-top:4px">' + taskRows + '</div>'
      );

      el.innerHTML =
        '<div class="page-head"><div><h2>' + UI.esc(data.greeting) + '</h2>' +
        '<div class="sub">Live kitchen line dispatch, batch preparation quotas, and stock level checks.</div></div>' +
        '<div class="actions">' +
        '<button class="btn btn-outline btn-sm" id="staffRefresh">' + UI.icon("refresh-cw") + "Refresh Line</button></div></div>" +
        queueBadges +
        '<div class="grid grid-2-1 mt-16">' + kitchenQueueCard + prepCard + '</div>' +
        '<div class="grid grid-2-1 mt-16">' + stockCard + taskCard + '</div>';

      UI.refreshIcons();

      // Ticket status update buttons
      el.querySelectorAll(".btn-ticket-action").forEach((btn) => {
        btn.addEventListener("click", async () => {
          const id = btn.dataset.id;
          const status = btn.dataset.status;
          try {
            await Api.patch("/api/orders/" + id + "/status", { status });
            UI.toast("Order updated to " + status + " ✔", "success");
            overview.render(el, ctx);
          } catch (err) {
            UI.toast(err.message, "error");
          }
        });
      });

      const refBtn = document.getElementById("staffRefresh");
      if (refBtn) refBtn.addEventListener("click", () => overview.render(el, ctx));
      const repBtn = document.getElementById("staffReportStock");
      if (repBtn) {
        repBtn.addEventListener("click", () => {
          App.navigate("inventory");
          UI.toast("Navigate to Inventory to log stock adjustment.", "info");
        });
      }
    },

    /* =====================================================================
     * 4. CUSTOMER DASHBOARD (Café / Canteen Dining & Order Portal)
     * ===================================================================== */
    async renderCustomer(el, ctx) {
      const data = await Api.get("/api/dashboard/customer");
      const loyalty = data.loyalty || {};
      const activeOrders = data.active_orders || [];
      const history = data.order_history || [];
      const menu = data.recommended_menu || [];
      const prompt = data.ai_assistant_prompt || {};

      function getOrderStepInfo(status) {
        const s = String(status || "").toLowerCase();
        if (s === "ready") return { step: 3, trackPct: 66, label: "Ready for Pickup", badgeCls: "chip-teal" };
        if (s === "completed") return { step: 4, trackPct: 100, label: "Completed", badgeCls: "chip-green" };
        if (s === "preparing" || s === "in_prep") return { step: 2, trackPct: 33, label: "Kitchen Preparing", badgeCls: "chip-amber" };
        return { step: 1, trackPct: 10, label: "Order Placed", badgeCls: "chip-primary" };
      }

      // 1. Loyalty Rewards Card
      const tierBadge = '<span class="chip chip-teal" style="font-size:12px;font-weight:700;padding:5px 12px;letter-spacing:0.04em">' +
        UI.icon("award") + ' ' + UI.esc(loyalty.tier || "Member") + ' Tier</span>';

      const loyaltyCard =
        '<div class="card cust-loyalty-card">' +
        '<div class="clc-wrap">' +
        '  <div class="clc-info">' +
        '    <div class="clc-kicker">' + UI.icon("sparkles") + ' BizPilot Canteen Rewards</div>' +
        '    <h2 class="clc-name">' + UI.esc(loyalty.customer_name || "Valued Diner") + '</h2>' +
        '    <div class="clc-meta">Member since ' + UI.esc(loyalty.member_since || "recently") + ' · <b style="color:var(--heading)">' + Number(loyalty.orders_count || 0) + ' orders</b> placed</div>' +
        '  </div>' +
        '  <div class="clc-balance">' +
        '    <div class="clc-pts-box">' +
        '      <span class="clc-pts-lbl">Loyalty Balance</span>' +
        '      <div class="clc-pts-val">' + Number(loyalty.points || 0).toLocaleString() + ' <span class="clc-pts-unit">pts</span></div>' +
        '    </div>' +
        '    <div class="clc-tier-wrap">' + tierBadge + '</div>' +
        '  </div>' +
        '</div>' +
        '</div>';

      // 2. Active Orders Tracker with 4-step visual stepper
      let activeOrdersHtml = "";
      if (activeOrders.length > 0) {
        activeOrdersHtml = activeOrders
          .map((o) => {
            const stepInfo = getOrderStepInfo(o.status);
            const items = (o.items || []).map((i) => '<span class="cust-item-pill"><b>' + i.quantity + 'x</b> ' + UI.esc(i.product_name) + '</span>').join("");

            const steps = [
              { num: 1, label: "Placed", icon: "check" },
              { num: 2, label: "Preparing", icon: "flame" },
              { num: 3, label: "Ready", icon: "bell-ring" },
              { num: 4, label: "Picked Up", icon: "check-circle-2" },
            ];

            const stepsHtml = steps
              .map((st) => {
                const isCompleted = stepInfo.step > st.num;
                const isActive = stepInfo.step === st.num;
                const cls = isCompleted ? "completed" : isActive ? "active" : "pending";
                return (
                  '<div class="cust-step ' + cls + '">' +
                  '  <div class="cust-step-circle">' +
                  (isCompleted ? UI.icon("check") : isActive ? UI.icon(st.icon) : st.num) +
                  '  </div>' +
                  '  <div class="cust-step-label">' + st.label + '</div>' +
                  '</div>'
                );
              })
              .join("");

            return (
              '<div class="card cust-order-card mt-16">' +
              '  <div class="cust-order-head">' +
              '    <div>' +
              '      <div class="cust-order-num"><span class="badge-live-pulse"><span class="dot live"></span>Active Order</span> <span class="mono strong">#' + UI.esc(o.order_number) + '</span></div>' +
              '      <div class="cust-order-est">' + UI.icon("clock") + ' Estimated Pickup: <b>~' + (o.estimated_prep_time_mins || 15) + ' mins</b></div>' +
              '    </div>' +
              '    <div class="right">' +
              '      <span class="chip ' + stepInfo.badgeCls + '">' + stepInfo.label + '</span>' +
              (o.total ? '<div class="cust-order-amt mt-4">' + UI.fmtMoney(o.total) + '</div>' : '') +
              '    </div>' +
              '  </div>' +
              '  <div class="cust-stepper">' +
              '    <div class="cust-stepper-track"><div class="cust-stepper-progress" style="width:' + stepInfo.trackPct + '%"></div></div>' +
              stepsHtml +
              '  </div>' +
              '  <div class="cust-order-items">' + items + '</div>' +
              '</div>'
            );
          })
          .join("");
      } else {
        activeOrdersHtml =
          '<div class="card cust-empty-order mt-16">' +
          '  <div class="kpi-icon teal" style="margin:0 auto 12px;width:44px;height:44px;border-radius:12px">' + UI.icon("utensils") + '</div>' +
          '  <h3 style="font-size:18px">No active orders right now</h3>' +
          '  <p class="small muted mt-4" style="max-width:400px;margin:4px auto 0">Our kitchen is firing! Explore today\'s chef specials and hot student meals.</p>' +
          '  <button class="btn btn-primary btn-sm mt-16" id="custGoMenu">' + UI.icon("utensils-crossed") + ' Browse Fresh Menu</button>' +
          '</div>';
      }

      // 3. Recommended Menu Highlights
      const menuCards = menu
        .map(
          (m) =>
            '<div class="card card-hover food-card-modern">' +
            '  <div class="fcm-head">' +
            '    <span class="chip chip-teal tiny uppercase" style="font-size:10px;padding:2px 8px">' + UI.esc(m.category || "Special") + '</span>' +
            '    <b class="fcm-price">' + UI.fmtMoney(m.price) + '</b>' +
            '  </div>' +
            '  <div class="fcm-title">' + UI.esc(m.name) + '</div>' +
            '  <p class="fcm-desc">' + UI.esc(m.description || "Prepared fresh daily with premium ingredients.") + '</p>' +
            '  <div class="fcm-footer">' +
            '    <button class="btn btn-outline btn-xs w-full btn-cust-order" data-id="' + m.id + '">' + UI.icon("plus") + ' Order Now</button>' +
            '  </div>' +
            '</div>'
        )
        .join("");

      const menuCard = card(
        "Chef Specials & Recommended Dishes",
        "Freshly sourced and prepared to order for your shift",
        '<div class="grid grid-3" style="padding:16px;gap:14px">' + (menuCards || '<div class="tiny muted center">Menu updating...</div>') + '</div>'
      );

      // 4. Order History
      const historyRows = history.length
        ? history
            .map(
              (h) =>
                '<tr><td><div class="cell-main mono strong">' + UI.esc(h.order_number) + '</div><div class="cell-sub">' + UI.timeAgo(h.created_at) + '</div></td>' +
                '<td>' + (h.items || []).map((i) => i.quantity + "x " + UI.esc(i.product_name)).join(", ") + '</td>' +
                '<td class="num strong">' + UI.fmtMoney(h.total) + '</td>' +
                '<td>' + UI.chip(h.status) + '</td></tr>'
            )
            .join("")
        : '<tr><td colspan="4" class="tiny muted center" style="padding:24px">No past orders found.</td></tr>';

      const historyCard = card(
        "Recent Orders",
        "Your recent visits and completed meals",
        '<div class="table-wrap"><table class="bp compact"><thead><tr><th>Order #</th><th>Items</th><th class="num">Total</th><th>Status</th></tr></thead><tbody>' + historyRows + '</tbody></table></div>',
        '<button class="btn btn-ghost btn-sm" id="custGoHistory">View All ' + UI.icon("arrow-right") + '</button>'
      );

      // 5. Customer AI Assistant Prompt Box
      const promptButtons = (prompt.suggested_questions || [])
        .map(
          (q) =>
            '<button class="btn btn-outline btn-sm cust-prompt-btn w-full" type="button">' +
            UI.icon("message-square") + " " + UI.esc(q) +
            "</button>"
        )
        .join("");

      const aiCard = card(
        "Customer Service AI Assistant",
        "Instant answers to menu inquiries, ingredient customization, and orders",
        '<div class="card-body">' +
        '<p class="small muted mb-12">Ask about allergen safety, spice levels, or nutrition:</p>' +
        '<div class="cust-prompt-list">' + promptButtons + '</div>' +
        '</div>'
      );

      // Top Greeting
      el.innerHTML =
        '<div class="page-head"><div><h2 style="font-family:var(--font-head);letter-spacing:-0.02em">' + UI.esc(data.greeting || "Welcome") + '</h2>' +
        '<div class="sub">Track live kitchen orders, browse personalized chef recommendations, and earn rewards.</div></div>' +
        '<div class="actions">' +
        '<button class="btn btn-primary btn-sm" id="custNewOrder">' + UI.icon("shopping-cart") + "Order Food</button>" +
        '<button class="btn btn-outline btn-sm" id="custRefresh">' + UI.icon("refresh-cw") + "Refresh</button></div></div>" +
        loyaltyCard +
        activeOrdersHtml +
        '<div class="mt-16">' + menuCard + '</div>' +
        '<div class="grid grid-2-1 mt-16">' + historyCard + aiCard + '</div>';

      UI.refreshIcons();

      // Events
      const refBtn = document.getElementById("custRefresh");
      if (refBtn) refBtn.addEventListener("click", () => overview.render(el, ctx));
      const ordBtn = document.getElementById("custNewOrder");
      if (ordBtn) ordBtn.addEventListener("click", () => App.navigate("menu"));
      const goMenu = document.getElementById("custGoMenu");
      if (goMenu) goMenu.addEventListener("click", () => App.navigate("menu"));
      const goHis = document.getElementById("custGoHistory");
      if (goHis) goHis.addEventListener("click", () => App.navigate("myorders"));

      el.querySelectorAll(".btn-cust-order").forEach((btn) => {
        btn.addEventListener("click", () => App.navigate("menu"));
      });

      el.querySelectorAll(".cust-prompt-btn").forEach((btn) => {
        btn.addEventListener("click", () => {
          const text = btn.innerText.trim();
          if (window.App && typeof window.App.openAssistant === "function") {
            window.App.openAssistant();
          }
          const chatInput = document.getElementById("chatInput");
          const chatPanel = document.getElementById("chatPanel");
          if (chatPanel && chatPanel.classList.contains("hidden")) {
            const toggle = document.getElementById("chatToggle");
            if (toggle) toggle.click();
          }
          if (chatInput) {
            chatInput.value = text;
            chatInput.focus();
          }
        });
      });
    },
  };

  window.BizViews.overview = overview;
})();
