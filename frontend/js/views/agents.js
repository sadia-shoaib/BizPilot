/* Agent Activity Center — live agent cards, workflow runner and audit timeline. */
(function () {
  "use strict";
  const Api = window.BizApi;
  const UI = window.BizUI;
  const App = window.BizApp;

  const PIPELINE = ["Detect", "Analyse", "Decide", "Coordinate", "Execute", "Evaluate"];
  const EVENT_TONES = {
    task_started: "chip-blue",
    analysis: "chip-violet",
    action: "chip-teal",
    decision: "chip-amber",
    status: "chip-blue",
    summary: "chip-green",
    error: "chip-red",
  };

  const agentsView = {
    async render(el) {
      const canRun = App.canManage;
      const state = { activityAgent: "", executions: [], definitions: {} };

      el.innerHTML =
        '<div class="page-head"><div><h2>Agent Activity Center</h2>' +
        '<div class="sub">Five cooperating agents share workflow state. Every tool call below is a real, authorized backend action.</div></div>' +
        '<div class="actions">' +
        (canRun ? '<button class="btn btn-outline btn-sm" id="briefingBtn">' + UI.icon("clipboard-list") + "Daily briefing</button>" : "") +
        (canRun ? '<button class="btn btn-primary btn-sm" id="runWorkflowBtn">' + UI.icon("play") + "Run workflow</button>" : "") +
        "</div></div>" +
        '<div class="card mb-16" style="padding:12px 18px"><div class="flex items-center gap-8 wrap">' +
        '<span class="tiny muted strong" style="letter-spacing:.06em;text-transform:uppercase;font-size:10.5px">Coordination pipeline</span>' +
        PIPELINE.map((step, i) => (i ? '<span class="tiny muted">→</span>' : "") + '<span class="chip chip-outline">' + (i + 1) + ". " + step + "</span>").join("") +
        '<span class="tiny muted" style="margin-left:auto">Shared state · authorized tools only · audited</span></div></div>' +
        '<div class="grid grid-3" id="agentGrid">' + UI.skeletonCards(3, 200) + "</div>" +
        '<div class="grid grid-2-1 mt-16">' +
        '<section class="card"><div class="card-head"><div><h3>Workflows</h3><div class="sub">End-to-end runs that touch real orders, inventory and purchase orders</div></div>' +
        (canRun ? '<button class="btn btn-outline btn-sm" id="runWorkflowBtn2">' + UI.icon("play") + "Run</button>" : "") +
        '</div><div class="card-body" id="wfPanel">' + UI.skeletonTable(3) + "</div>" +
        '<div class="card-head" style="border-top:1px solid var(--border)"><div><h3>Execution history</h3><div class="sub">Most recent runs</div></div></div>' +
        '<div id="wfHistory"></div></section>' +
        '<section class="card"><div class="card-head"><div><h3>Activity feed</h3><div class="sub">Immutable log of agent events</div></div>' +
        '<select class="select sm" id="actAgent"><option value="">All agents</option></select></div>' +
        '<div class="card-body" id="actFeed">' + UI.skeletonTable(5) + "</div></section>" +
        "</div>";

      UI.refreshIcons();

      function bindRunButtons() {
        ["runWorkflowBtn", "runWorkflowBtn2"].forEach((id) => {
          const btn = document.getElementById(id);
          if (btn) btn.addEventListener("click", () => openRunModal());
        });
      }

      async function loadAll() {
        try {
          const results = await Promise.all([
            Api.get("/api/agents"),
            Api.get("/api/agents/workflows"),
            Api.get("/api/agents/activity", { limit: 60 }),
          ]);
          renderAgents(results[0].agents || []);
          state.definitions = results[1].definitions || {};
          state.executions = results[1].executions || [];
          renderWorkflows();
          renderHistory();
          renderFeed(results[2] || []);
        } catch (err) {
          document.getElementById("agentGrid").innerHTML = UI.errorState(err.message);
          UI.refreshIcons();
        }
      }

      function renderAgents(agents) {
        const grid = document.getElementById("agentGrid");
        if (!agents.length) {
          grid.innerHTML = UI.emptyState({ icon: "bot", title: "No agents registered", text: "The backend did not return any agents." });
          UI.refreshIcons();
          return;
        }
        grid.innerHTML = agents
          .map((agent) => {
            const meta = UI.agentMeta(agent.name);
            return (
              '<article class="card agent-card">' +
              '<div class="agent-top"><span class="agent-avatar ' + (meta.tone || "") + '">' + UI.icon(meta.icon) + "</span>" +
              '<div style="flex:1;min-width:0"><h4>' + UI.esc(meta.short + " Agent") + "</h4>" +
              '<div class="tiny muted" style="margin-top:2px">' + UI.esc(agent.name) + "</div></div>" +
              '<span class="agent-status ' + (agent.status === "working" ? "working" : "") + '"><span class="dot"></span>' + (agent.status === "working" ? "Working" : "Online") + "</span></div>" +
              '<p class="purpose">' + UI.esc(agent.purpose) + "</p>" +
              '<div class="flex gap-4 wrap">' + agent.tools.map((tool) => '<span class="tool-chip">' + UI.icon("wrench") + UI.esc(tool) + "</span>").join("") + "</div>" +
              '<div class="agent-meta"><div><b>' + agent.tasks_completed + "</b>events logged</div>" +
              "<div><b>" + (agent.last_activity ? UI.timeAgo(agent.last_activity) : "—") + "</b>last activity</div></div>" +
              (agent.recent_activities && agent.recent_activities.length
                ? '<div class="agent-recent">' +
                  agent.recent_activities
                    .slice(0, 3)
                    .map((act) => '<div class="r-item">' + UI.icon("chevron-right") + "<span>" + UI.esc(act.message) + "</span></div>")
                    .join("") +
                  "</div>"
                : '<div class="tiny muted">No activity yet.</div>') +
              "</article>"
            );
          })
          .join("");
        UI.refreshIcons();
        grid.querySelectorAll(".agent-card").forEach((card, index) => {
          card.style.cursor = "pointer";
          card.addEventListener("click", () => {
            const agentName = agents[index].name;
            const select = document.getElementById("actAgent");
            if (select && Array.from(select.options).some((opt) => opt.value === agentName)) {
              select.value = agentName;
              state.activityAgent = agentName;
              loadFeed();
              select.scrollIntoView({ behavior: "smooth", block: "center" });
            }
          });
        });
        const select = document.getElementById("actAgent");
        select.innerHTML = '<option value="">All agents</option>' + agents.map((a) => '<option value="' + UI.esc(a.name) + '">' + UI.esc(a.name) + "</option>").join("");
      }

      function renderWorkflows() {
        const defs = Object.entries(state.definitions);
        const tones = ["", "teal", "violet"];
        const cards = defs
          .map(
            ([key, description], index) =>
              '<div class="workflow-card card ' + (tones[index % tones.length] || "") + '" style="margin-bottom:10px">' +
              '<div class="flex items-start justify-between gap-12"><div><h4>' + UI.titleCase(key.replace(/_/g, " ")) + "</h4>" +
              '<p style="margin-top:4px">' + UI.esc(description) + "</p></div>" +
              (canRun ? '<button class="btn btn-outline btn-sm" data-run="' + key + '">' + UI.icon("play") + "Run</button>" : "") +
              "</div></div>"
          )
          .join("");
        document.getElementById("wfPanel").innerHTML = cards;
        UI.refreshIcons();
        document.querySelectorAll("[data-run]").forEach((btn) => btn.addEventListener("click", () => openRunModal(btn.dataset.run)));
      }

      function renderHistory() {
        const box = document.getElementById("wfHistory");
        if (!state.executions.length) {
          box.innerHTML = '<p class="tiny muted" style="text-align:center;padding:18px">No workflow has run yet.</p>';
          return;
        }
        box.innerHTML =
          '<div class="table-wrap"><table class="bp compact"><thead><tr><th>Workflow</th><th>Trigger</th><th>Status</th><th>Started</th><th class="num">Duration</th></tr></thead><tbody>' +
          state.executions
            .map((exec) => {
              const seconds = exec.finished_at ? Math.max(0, Math.round((new Date(exec.finished_at) - new Date(exec.started_at)) / 1000)) : null;
              return (
                '<tr class="clickable" data-exec="' + exec.id + '"><td><div class="cell-main">' + UI.titleCase(exec.workflow_name.replace(/_/g, " ")) + "</div>" +
                (exec.state && exec.state.stage ? '<div class="tiny muted">stage: ' + UI.esc(exec.state.stage) + "</div>" : "") + "</td>" +
                "<td>" + UI.chip(exec.trigger === "manual" ? "confirmed" : exec.trigger).replace("Confirmed", "Manual") + "</td>" +
                "<td>" + UI.chip(exec.status) + "</td>" +
                '<td class="tiny">' + UI.fmtDateTime(exec.started_at) + "</td>" +
                '<td class="num tiny">' + (seconds == null ? "—" : seconds + "s") + "</td></tr>"
              );
            })
            .join("") +
          "</tbody></table></div>";
        UI.refreshIcons();
        box.querySelectorAll("[data-exec]").forEach((row) =>
          row.addEventListener("click", () => openExecution(state.executions.find((e) => String(e.id) === row.dataset.exec)))
        );
      }

      async function loadFeed() {
        const box = document.getElementById("actFeed");
        box.innerHTML = UI.skeletonTable(5);
        try {
          const query = state.activityAgent ? { agent: state.activityAgent, limit: 80 } : { limit: 80 };
          const activities = await Api.get("/api/agents/activity", query);
          renderFeed(activities);
        } catch (err) {
          box.innerHTML = UI.errorState(err.message);
          UI.refreshIcons();
        }
      }

      function renderFeed(activities) {
        const box = document.getElementById("actFeed");
        if (!activities.length) {
          box.innerHTML = UI.emptyState({ icon: "activity", title: "No activity yet", text: "Run a workflow to see agents coordinate." });
          UI.refreshIcons();
          return;
        }
        box.innerHTML =
          '<div class="timeline">' +
          activities
            .map((act) => {
              const tone = act.status === "error" ? "warning" : act.status === "warning" ? "warning" : "success";
              return (
                '<div class="timeline-item ' + tone + '"><span class="t-dot">' + UI.icon("dot") + "</span>" +
                '<div class="t-head"><b>' + UI.esc(UI.agentMeta(act.agent).short) + "</b>" +
                '<span class="chip ' + (EVENT_TONES[act.event_type] || "chip-gray") + '" style="font-size:10px">' + UI.esc(act.event_type.replace(/_/g, " ")) + "</span>" +
                (act.tool_name ? '<span class="tool-chip">' + UI.icon("wrench") + UI.esc(act.tool_name) + "</span>" : "") +
                (act.workflow_id ? '<span class="tiny muted">workflow #' + act.workflow_id + "</span>" : "") +
                "</div>" +
                "<p>" + UI.esc(act.message) + "</p>" +
                '<div class="t-time">' + UI.timeAgo(act.created_at) + " · " + UI.fmtDateTime(act.created_at) + "</div></div>"
              );
            })
            .join("") +
          "</div>";
        UI.refreshIcons();
      }

      function openRunModal(preselect) {
        const keys = Object.keys(state.definitions);
        const selected = preselect || keys[0];
        UI.openModal({
          title: "Run an agent workflow",
          subtitle: "This executes real database operations — purchases still require owner approval",
          size: "lg",
          body:
            '<div class="flex gap-8 wrap mb-16" id="wfChoices">' +
            keys
              .map(
                (key) =>
                  '<label class="choice-card' + (key === selected ? " active" : "") + '" data-key="' + key + '">' +
                  '<input type="radio" name="workflowPick" value="' + key + '"' + (key === selected ? " checked" : "") + ">" +
                  '<div><b style="font-size:12.5px">' + UI.titleCase(key.replace(/_/g, " ")) + "</b>" +
                  '<div class="tiny muted" style="margin-top:3px">' + UI.esc(state.definitions[key]) + "</div></div></label>"
              )
              .join("") +
            '</div><div id="runExtras"></div>',
          footer: '<button class="btn btn-outline" data-role="cancel">Cancel</button><button class="btn btn-primary" data-role="go">' + UI.icon("play") + "Run workflow</button>",
        });
        UI.refreshIcons();

        let products = null;
        const extras = document.getElementById("runExtras");
        function pick() {
          return document.querySelector('input[name="workflowPick"]:checked').value;
        }
        function renderExtras() {
          const key = pick();
          document.querySelectorAll("#wfChoices .choice-card").forEach((card) => card.classList.toggle("active", card.dataset.key === key));
          if (key === "demand_to_procurement") {
            extras.innerHTML =
              '<div class="form-grid"><div class="field"><label>Forecast horizon</label><select class="select" id="runDays">' +
              [1, 2, 3, 5, 7].map((d) => '<option value="' + d + '">' + (d === 1 ? "Tomorrow" : "In " + d + " days") + "</option>").join("") +
              '</select></div><div class="field"><label>&nbsp;</label><div class="tiny muted" style="padding-top:12px">Forecasts every active menu item, checks stock and drafts POs for approval.</div></div></div>';
          } else if (key === "order_to_inventory") {
            extras.innerHTML =
              '<label class="check-row mb-12"><input type="checkbox" id="autoPick" checked> Let the agent pick the top-selling product automatically</label>' +
              '<div class="form-grid" id="orderFields" style="display:none"><div class="field"><label>Product</label><select class="select" id="runProduct"><option value="">Loading…</option></select></div>' +
              '<div class="field"><label>Quantity</label><input class="input" id="runQty" type="number" min="1" max="20" value="2"></div></div>' +
              '<p class="tiny muted" style="margin-top:10px">Runs a real order through pending → completed, deducting recipe ingredients from stock.</p>';
            const auto = document.getElementById("autoPick");
            const fields = document.getElementById("orderFields");
            auto.addEventListener("change", () => (fields.style.display = auto.checked ? "none" : "grid"));
            if (!products) {
              Api.get("/api/menu/products")
                .then((rows) => {
                  products = rows || [];
                  const select = document.getElementById("runProduct");
                  if (select) select.innerHTML = products.map((p) => '<option value="' + p.id + '">' + UI.esc(p.name) + "</option>").join("");
                })
                .catch(() => {});
            }
          } else {
            extras.innerHTML =
              '<div class="rec-action-box small">Analyses the last 7 days of sales and stock movements, flags slow movers and expiry risk, and records fresh waste-prevention recommendations. No inputs needed.</div>';
          }
          UI.refreshIcons();
        }
        document.querySelectorAll('input[name="workflowPick"]').forEach((input) => input.addEventListener("change", renderExtras));
        renderExtras();

        document.querySelector('#modalRoot [data-role="cancel"]').addEventListener("click", UI.closeModal);
        document.querySelector('#modalRoot [data-role="go"]').addEventListener("click", async (event) => {
          const btn = event.currentTarget;
          const key = pick();
          const payload = { workflow: key };
          if (key === "demand_to_procurement") {
            payload.days_ahead = Number(document.getElementById("runDays").value || 1);
          } else if (key === "order_to_inventory") {
            const auto = document.getElementById("autoPick").checked;
            if (!auto) {
              const productId = Number(document.getElementById("runProduct").value);
              const qty = Number(document.getElementById("runQty").value || 0);
              if (!productId || !(qty > 0)) {
                UI.toast("Choose a product and quantity.", "warning");
                return;
              }
              payload.items = [{ product_id: productId, quantity: qty }];
            }
          }
          btn.disabled = true;
          btn.innerHTML = "Running…";
          try {
            const execution = await Api.post("/api/agents/run", payload);
            UI.closeModal();
            if (execution.status === "awaiting_approval") {
              UI.toast("Workflow complete — purchase orders are awaiting owner approval.", "info");
            } else if (execution.status === "failed") {
              UI.toast("Workflow failed: " + (execution.error || "unknown error"), "error");
            } else {
              UI.toast("Workflow finished successfully.", "success");
            }
            await loadAll();
            App.refreshBadges();
            openExecution(execution);
          } catch (err) {
            btn.disabled = false;
            btn.innerHTML = UI.icon("play") + "Run workflow";
            UI.refreshIcons();
            UI.toastError(err);
          }
        });
      }

      async function openExecution(execution) {
        if (!execution) return;
        let detail = execution;
        let activities = [];
        try {
          const results = await Promise.all([
            Api.get("/api/agents/workflows/" + execution.id),
            Api.get("/api/agents/activity", { workflow_id: execution.id, limit: 100 }),
          ]);
          detail = results[0];
          activities = results[1] || [];
        } catch (_) {}
        const stateObj = detail.state || {};
        const parts = [];

        parts.push(
          '<div class="flex gap-8 wrap mb-12">' + UI.chip(detail.status) + '<span class="chip chip-outline">' + UI.esc(detail.trigger) + " trigger</span>" +
          (stateObj.stage ? '<span class="chip chip-outline">stage: ' + UI.esc(stateObj.stage) + "</span>" : "") +
          '<span class="chip chip-outline">' + UI.fmtDateTime(detail.started_at) + "</span></div>"
        );
        if (detail.error) parts.push('<div class="error-box mb-12">' + UI.esc(detail.error) + "</div>");
        if (stateObj.summary) parts.push('<div class="rec-action-box mb-12">' + UI.esc(stateObj.summary) + "</div>");

        if (stateObj.purchase_orders && stateObj.purchase_orders.length) {
          parts.push(
            '<div class="section-title mb-8">Purchase orders raised</div><div class="table-wrap mb-12"><table class="bp compact"><thead><tr><th>PO</th><th>Supplier</th><th class="num">Total</th><th>Status</th></tr></thead><tbody>' +
            stateObj.purchase_orders
              .map((po) => "<tr><td class=\"cell-main\">" + UI.esc(po.po_number) + "</td><td>" + UI.esc(po.supplier) + '</td><td class="num">' + UI.fmtMoney(po.total) + "</td><td>" + UI.chip(po.status || "pending_approval") + "</td></tr>")
              .join("") +
            "</tbody></table></div>"
          );
        }
        if (stateObj.forecast && stateObj.forecast.length) {
          parts.push(
            '<div class="section-title mb-8">Forecast (' + stateObj.forecast.length + " items)</div><div class=\"table-wrap mb-12\"><table class=\"bp compact\"><thead><tr><th>Item</th><th class=\"num\">Predicted</th><th class=\"num\">Confidence</th></tr></thead><tbody>" +
            stateObj.forecast
              .slice(0, 6)
              .map((f) => "<tr><td>" + UI.esc(f.product_name) + '</td><td class="num">' + UI.fmtQty(f.predicted_quantity) + '</td><td class="num">' + Math.round((f.confidence || 0) * 100) + "%</td></tr>")
              .join("") +
            "</tbody></table></div>"
          );
        }
        if (stateObj.order_number) {
          parts.push(
            '<div class="rec-action-box mb-12"><b>Order ' + UI.esc(stateObj.order_number) + "</b> · " + UI.fmtMoney(stateObj.order_total || 0) + " · " +
            (stateObj.items || []).map((i) => UI.esc(i.product) + " ×" + i.quantity).join(", ") + "</div>"
          );
        }
        if (stateObj.wastage) {
          parts.push('<p class="small mb-12"><b>Wastage (7d):</b> ' + UI.fmtQty(stateObj.wastage.quantity) + " units · " + UI.fmtMoney(stateObj.wastage.value) + "</p>");
        }
        if (stateObj.shortages && stateObj.shortages.length) {
          parts.push(
            '<div class="section-title mb-8">Shortages (' + stateObj.shortages.length + ")</div>" +
            '<div class="flex gap-6 wrap mb-12">' +
            stateObj.shortages
              .slice(0, 10)
              .map((s) => '<span class="chip chip-amber">' + UI.esc(s.ingredient || s.ingredient_name || "Ingredient") + (s.shortfall ? " −" + UI.fmtQty(s.shortfall) : "") + "</span>")
              .join("") +
            "</div>"
          );
        }

        const events = activities.length
          ? activities
              .slice()
              .reverse()
              .map(
                (act) =>
                  '<div class="timeline-item ' + (act.status === "error" ? "warning" : "success") + '"><span class="t-dot">' + UI.icon("dot") + "</span>" +
                  '<div class="t-head"><b>' + UI.esc(UI.agentMeta(act.agent).short) + "</b>" +
                  '<span class="t-agent">' + UI.esc(act.event_type.replace(/_/g, " ")) + "</span>" +
                  (act.tool_name ? '<span class="tool-chip">' + UI.icon("wrench") + UI.esc(act.tool_name) + "</span>" : "") + "</div>" +
                  "<p>" + UI.esc(act.message) + "</p></div>"
              )
              .join("")
          : (stateObj.events || [])
              .map(
                (ev) =>
                  '<div class="timeline-item info"><span class="t-dot">' + UI.icon("dot") + "</span>" +
                  '<div class="t-head"><b>' + UI.esc(UI.agentMeta(ev.agent).short) + "</b></div>" +
                  "<p>" + UI.esc(ev.message) + "</p></div>"
              )
              .join("");
        if (events) parts.push('<div class="section-title mb-8">Agent trace</div><div class="timeline">' + events + "</div>");

        UI.openModal({
          title: UI.titleCase(detail.workflow_name.replace(/_/g, " ")) + " · workflow #" + detail.id,
          subtitle: detail.finished_at ? "Finished " + UI.fmtDateTime(detail.finished_at) : "Still running",
          size: "lg",
          body: parts.join(""),
          footer: '<button class="btn btn-outline" data-role="close">Close</button>' +
            (detail.status === "awaiting_approval" ? '<a class="btn btn-primary" href="#/procurement">Review purchase orders</a>' : ""),
        });
        UI.refreshIcons();
        document.querySelector('#modalRoot [data-role="close"]').addEventListener("click", UI.closeModal);
      }

      document.getElementById("actAgent").addEventListener("change", (event) => {
        state.activityAgent = event.target.value;
        loadFeed();
      });

      const briefingBtn = document.getElementById("briefingBtn");
      if (briefingBtn)
        briefingBtn.addEventListener("click", async () => {
          briefingBtn.disabled = true;
          try {
            const data = await Api.post("/api/agents/briefing");
            UI.openModal({
              title: "Daily briefing",
              subtitle: "Prepared by the Operations Manager Agent at " + UI.fmtDateTime(data.generated_at),
              size: "lg",
              body:
                '<div class="rec-action-box" style="white-space:pre-line;line-height:1.7">' + UI.esc(data.briefing) + "</div>" +
                '<div class="grid grid-3 mt-16">' +
                "<div><span class=\"tiny muted\">Low stock</span><div class=\"kpi-value\" style=\"font-size:20px\">" + data.low_stock + "</div></div>" +
                "<div><span class=\"tiny muted\">Expiring &lt; 5 days</span><div class=\"kpi-value\" style=\"font-size:20px\">" + data.expiring + "</div></div>" +
                "<div><span class=\"tiny muted\">New recommendations</span><div class=\"kpi-value\" style=\"font-size:20px\">" + data.recommendations_created + "</div></div></div>",
              footer: '<button class="btn btn-outline" data-role="close">Close</button><a class="btn btn-primary" href="#/insights">Open AI insights</a>',
            });
            UI.refreshIcons();
            document.querySelector('#modalRoot [data-role="close"]').addEventListener("click", UI.closeModal);
            await loadAll();
          } catch (err) {
            UI.toastError(err);
          } finally {
            briefingBtn.disabled = false;
          }
        });

      bindRunButtons();
      await loadAll();
    },
  };

  window.BizViews.agents = agentsView;
})();
