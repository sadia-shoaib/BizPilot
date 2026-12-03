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
    tool_execution: "chip-teal",
    agent_message: "chip-violet",
    evaluation: "chip-blue",
    observation: "chip-amber",
    planning: "chip-teal",
    replanning: "chip-amber",
    goal_analysis: "chip-blue",
    llm_reasoning: "chip-violet",
  };

  const agentsView = {
    async render(el) {
      const canRun = App.canManage;
      const state = {
        activityAgent: "",
        activityType: "",
        activitySearch: "",
        executions: [],
        definitions: {},
        approvals: [],
        pollTimer: null,
      };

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
        '<span id="aiProviderBadge" class="chip chip-outline" style="margin-left:auto">AI: loading…</span></div></div>' +
        (canRun ? '<div id="approvalsContainer"></div>' : "") +
        '<div class="grid grid-3" id="agentGrid">' + UI.skeletonCards(3, 200) + "</div>" +
        '<div class="grid grid-2-1 mt-16">' +
        '<section class="card"><div class="card-head"><div><h3>Workflows</h3><div class="sub">End-to-end runs that touch real orders, inventory and purchase orders</div></div>' +
        (canRun ? '<button class="btn btn-outline btn-sm" id="runWorkflowBtn2">' + UI.icon("play") + "Run</button>" : "") +
        '</div><div class="card-body" id="wfPanel">' + UI.skeletonTable(3) + "</div>" +
        '<div class="card-head" style="border-top:1px solid var(--border)"><div><h3>Execution history</h3><div class="sub">Most recent runs</div></div></div>' +
        '<div id="wfHistory"></div></section>' +
        '<section class="card"><div class="card-head"><div style="flex:1"><h3>Activity feed</h3><div class="sub">Immutable log of agent events</div></div>' +
        '<div class="flex gap-6 wrap items-center">' +
        '<select class="select sm" id="actAgent" style="width:130px"><option value="">All agents</option></select>' +
        '<select class="select sm" id="actType" style="width:120px">' +
        '<option value="">All events</option>' +
        '<option value="llm_reasoning">LLM Calls</option>' +
        '<option value="tool_execution">Tools</option>' +
        '<option value="agent_message">Messages</option>' +
        '<option value="evaluation">Decisions</option>' +
        '<option value="observation">Observations</option>' +
        '<option value="planning">Planning</option>' +
        '<option value="replanning">Replanning</option>' +
        "</select>" +
        '<input class="input sm" id="actSearch" placeholder="Search..." style="width:110px">' +
        "</div></div>" +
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
          const requests = [
            Api.get("/api/agents"),
            Api.get("/api/agents/workflows"),
            Api.get("/api/agents/activity", { limit: 60 }),
          ];
          if (canRun) {
            requests.push(Api.get("/api/agents/approvals", { status: "pending" }));
          }
          const results = await Promise.all(requests);
          const agentsData = results[0] || {};
          renderAgents(agentsData.agents || []);
          const aiBadge = document.getElementById("aiProviderBadge");
          if (aiBadge) {
            const isLlm = agentsData.ai_mode === "llm_reasoning";
            aiBadge.className = "chip " + (isLlm ? "chip-violet" : "chip-blue");
            aiBadge.style.marginLeft = "auto";
            aiBadge.textContent = "Provider: " + (agentsData.ai_provider || "demo") + " · " + (agentsData.ai_model || "deterministic") + " (" + (isLlm ? "LLM" : "Deterministic") + ")";
          }
          state.definitions = results[1].definitions || {};
          state.executions = results[1].executions || [];
          if (canRun && results[3]) {
            state.approvals = results[3].approvals || [];
            renderApprovals();
          }
          renderWorkflows();
          renderHistory();
          renderFeed(results[2] || []);
          checkPolling();
        } catch (err) {
          document.getElementById("agentGrid").innerHTML = UI.errorState(err.message);
          UI.refreshIcons();
        }
      }

      function checkPolling() {
        const hasActive = state.executions.some(
          (e) => e.status === "running" || e.status === "awaiting_approval"
        );
        if (hasActive && !state.pollTimer) {
          state.pollTimer = setTimeout(async () => {
            state.pollTimer = null;
            await loadAll();
          }, 3500);
        } else if (!hasActive && state.pollTimer) {
          clearTimeout(state.pollTimer);
          state.pollTimer = null;
        }
      }

      function renderApprovals() {
        const container = document.getElementById("approvalsContainer");
        if (!container) return;
        if (!state.approvals || !state.approvals.length) {
          container.innerHTML = "";
          return;
        }
        container.innerHTML =
          '<div class="card mb-16" style="border-left:4px solid var(--amber);background:rgba(245,158,11,.04)">' +
          '<div class="card-head" style="padding-bottom:8px"><div>' +
          '<h3 style="color:#b45309">' + UI.icon("alert-circle") + " Approval Center (" + state.approvals.length + " pending)</h3>" +
          '<div class="sub">Pending purchase orders and business actions requiring owner or manager authorization</div>' +
          "</div></div>" +
          '<div class="card-body" style="padding-top:0"><div class="table-wrap"><table class="bp compact"><thead><tr><th>Request</th><th>Requested By</th><th class="num">Spend Total</th><th>Requested At</th><th class="num">Actions</th></tr></thead><tbody>' +
          state.approvals
            .map((app) => {
              return (
                "<tr>" +
                '<td><div class="cell-main">' + UI.esc(app.title) + "</div>" +
                '<div class="tiny muted">' + UI.esc(app.summary) + "</div></td>" +
                "<td>" + UI.esc(app.requested_by_agent) + "</td>" +
                '<td class="num strong">' + UI.fmtMoney(app.total_amount) + "</td>" +
                '<td class="tiny">' + UI.timeAgo(app.created_at) + "</td>" +
                '<td class="num"><div class="flex gap-4 justify-end">' +
                '<button class="btn btn-primary btn-xs" data-approve-id="' + app.id + '" data-wf-id="' + (app.workflow_id || "") + '">' + UI.icon("check") + "Approve</button>" +
                '<button class="btn btn-outline btn-xs" data-reject-id="' + app.id + '" data-wf-id="' + (app.workflow_id || "") + '">' + UI.icon("x") + "Reject</button>" +
                "</div></td></tr>"
              );
            })
            .join("") +
          "</tbody></table></div></div></div>";
        UI.refreshIcons();

        container.querySelectorAll("[data-approve-id]").forEach((btn) => {
          btn.addEventListener("click", () => {
            const wfId = btn.dataset.wfId;
            promptApprovalDecision(wfId, true, "Approved purchase order.");
          });
        });
        container.querySelectorAll("[data-reject-id]").forEach((btn) => {
          btn.addEventListener("click", () => {
            const wfId = btn.dataset.wfId;
            promptApprovalDecision(wfId, false, "Declined purchase order.");
          });
        });
      }

      function promptApprovalDecision(workflowId, approved, defaultComment) {
        if (!workflowId) {
          UI.toast("Direct approval link not found. Please review via the workflow or Procurement view.", "info");
          return;
        }
        UI.openModal({
          title: (approved ? "Approve" : "Reject") + " Workflow #" + workflowId,
          subtitle: "Authorize or reject purchase orders drafted by specialized agents",
          size: "sm",
          body:
            '<div class="field"><label>Decision Comment (optional)</label>' +
            '<input class="input" id="approvalCommentInput" value="' + UI.esc(defaultComment) + '" placeholder="Add decision reason or guidance...">' +
            "</div>",
          footer:
            '<button class="btn btn-outline" data-role="cancel">Cancel</button>' +
            '<button class="btn ' + (approved ? "btn-primary" : "btn-danger") + '" data-role="confirm">' +
            (approved ? UI.icon("check") + "Confirm Approval" : UI.icon("x") + "Confirm Rejection") +
            "</button>",
        });
        UI.refreshIcons();

        document.querySelector('#modalRoot [data-role="cancel"]').addEventListener("click", UI.closeModal);
        document.querySelector('#modalRoot [data-role="confirm"]').addEventListener("click", async (e) => {
          const btn = e.currentTarget;
          btn.disabled = true;
          const comment = (document.getElementById("approvalCommentInput").value || "").trim();
          try {
            await Api.post("/api/agents/workflows/" + workflowId + "/resume", {
              approved: approved,
              comment: comment,
            });
            UI.closeModal();
            UI.toast("Workflow #" + workflowId + (approved ? " approved and resumed." : " rejected and cancelled."), approved ? "success" : "info");
            await loadAll();
            App.refreshBadges();
          } catch (err) {
            btn.disabled = false;
            UI.toastError(err);
          }
        });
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
          const query = { limit: 80 };
          if (state.activityAgent) query.agent = state.activityAgent;
          if (state.activityType) query.event_type = state.activityType;
          if (state.activitySearch) query.search = state.activitySearch;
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
              const tone = act.status === "error" || act.status === "failure" ? "warning" : act.status === "warning" ? "warning" : "success";
              const det = act.detail || {};
              const llmMeta = det.provider
                ? '<span class="chip chip-outline" style="font-size:10px">' + UI.esc(det.provider + "/" + (det.model || "")) + "</span>" +
                  (det.total_tokens ? '<span class="tiny muted">' + det.total_tokens + " tok</span>" : "") +
                  (det.duration_ms ? '<span class="tiny muted">' + det.duration_ms + "ms</span>" : "")
                : "";
              return (
                '<div class="timeline-item ' + tone + '"><span class="t-dot">' + UI.icon("dot") + "</span>" +
                '<div class="t-head"><b>' + UI.esc(UI.agentMeta(act.agent).short) + "</b>" +
                '<span class="chip ' + (EVENT_TONES[act.event_type] || "chip-gray") + '" style="font-size:10px">' + UI.esc(act.event_type.replace(/_/g, " ")) + "</span>" +
                (act.tool_name ? '<span class="tool-chip">' + UI.icon("wrench") + UI.esc(act.tool_name) + "</span>" : "") +
                llmMeta +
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
        let timelineData = { timeline: [] };
        let toolsData = { tools: [] };
        let decisionsData = { decisions: [] };
        let llmData = { llm_calls: [], total_tokens: 0 };

        try {
          const results = await Promise.all([
            Api.get("/api/agents/workflows/" + execution.id),
            Api.get("/api/agents/activity", { workflow_id: execution.id, limit: 100 }),
            Api.get("/api/agents/workflows/" + execution.id + "/timeline").catch(() => ({ timeline: [] })),
            Api.get("/api/agents/workflows/" + execution.id + "/tools").catch(() => ({ tools: [] })),
            Api.get("/api/agents/workflows/" + execution.id + "/decisions").catch(() => ({ decisions: [] })),
            Api.get("/api/agents/workflows/" + execution.id + "/llm").catch(() => ({ llm_calls: [], total_tokens: 0 })),
          ]);
          detail = results[0];
          activities = results[1] || [];
          timelineData = results[2] || { timeline: [] };
          toolsData = results[3] || { tools: [] };
          decisionsData = results[4] || { decisions: [] };
          llmData = results[5] || { llm_calls: [], total_tokens: 0 };
        } catch (_) {}

        const stateObj = detail.state || {};
        const timelineList = timelineData.timeline || [];
        const toolsList = toolsData.tools || [];
        const decisionsList = decisionsData.decisions || [];
        const llmCallsList = llmData.llm_calls || [];

        // Build Modal Content
        const modalParts = [];

        // Header chips
        modalParts.push(
          '<div class="flex gap-8 wrap mb-12 items-center">' +
          UI.chip(detail.status) +
          '<span class="chip chip-outline">' + UI.esc(detail.trigger) + " trigger</span>" +
          (stateObj.stage ? '<span class="chip chip-outline">stage: ' + UI.esc(stateObj.stage) + "</span>" : "") +
          '<span class="chip chip-outline">' + UI.fmtDateTime(detail.started_at) + "</span>" +
          "</div>"
        );

        // Awaiting approval callout
        if (detail.status === "awaiting_approval") {
          const poTotal = (stateObj.purchase_orders || []).reduce((acc, p) => acc + (p.total || 0), 0);
          modalParts.push(
            '<div class="card mb-16" style="border-left:4px solid var(--amber);background:rgba(245,158,11,.06);padding:12px 16px">' +
            '<div class="flex items-center justify-between gap-12 wrap">' +
            '<div><b style="color:#b45309">' + UI.icon("alert-circle") + " Awaiting Owner / Manager Approval</b>" +
            '<div class="tiny muted mt-2">Purchase orders totaling ' + UI.fmtMoney(poTotal) + " require authorization before suppliers are notified.</div></div>" +
            (canRun
              ? '<div class="flex gap-6">' +
                '<button class="btn btn-primary btn-sm" id="modalApproveBtn">' + UI.icon("check") + "Approve</button>" +
                '<button class="btn btn-outline btn-sm" id="modalRejectBtn">' + UI.icon("x") + "Reject</button>" +
                "</div>"
              : "") +
            "</div></div>"
          );
        }

        // Sub-tabs navigation
        modalParts.push(
          '<div class="flex gap-4 mb-16 border-b" id="wfModalTabs" style="border-bottom:1px solid var(--border);padding-bottom:8px">' +
          '<button class="btn btn-sm btn-primary" data-wftab="overview">Overview</button>' +
          '<button class="btn btn-sm btn-outline" data-wftab="timeline">Timeline (' + timelineList.length + ")</button>" +
          '<button class="btn btn-sm btn-outline" data-wftab="tools">Tool Traces (' + toolsList.length + ")</button>" +
          '<button class="btn btn-sm btn-outline" data-wftab="decisions">Decisions (' + decisionsList.length + ")</button>" +
          '<button class="btn btn-sm btn-outline" data-wftab="llm">LLM Calls (' + llmCallsList.length + ")</button>" +
          '<button class="btn btn-sm btn-outline" data-wftab="events">Events (' + activities.length + ")</button>" +
          "</div>"
        );

        // TAB 1: OVERVIEW
        const overviewParts = [];
        if (detail.error) overviewParts.push('<div class="error-box mb-12">' + UI.esc(detail.error) + "</div>");
        if (stateObj.summary) overviewParts.push('<div class="rec-action-box mb-12">' + UI.esc(stateObj.summary) + "</div>");

        if (stateObj.purchase_orders && stateObj.purchase_orders.length) {
          overviewParts.push(
            '<div class="section-title mb-8">Purchase orders raised</div><div class="table-wrap mb-12"><table class="bp compact"><thead><tr><th>PO</th><th>Supplier</th><th class="num">Total</th><th>Status</th></tr></thead><tbody>' +
            stateObj.purchase_orders
              .map((po) => "<tr><td class=\"cell-main\">" + UI.esc(po.po_number) + "</td><td>" + UI.esc(po.supplier) + '</td><td class="num">' + UI.fmtMoney(po.total) + "</td><td>" + UI.chip(po.status || "pending_approval") + "</td></tr>")
              .join("") +
            "</tbody></table></div>"
          );
        }
        if (stateObj.forecast && stateObj.forecast.length) {
          overviewParts.push(
            '<div class="section-title mb-8">Forecast (' + stateObj.forecast.length + " items)</div><div class=\"table-wrap mb-12\"><table class=\"bp compact\"><thead><tr><th>Item</th><th class=\"num\">Predicted</th><th class=\"num\">Confidence</th></tr></thead><tbody>" +
            stateObj.forecast
              .slice(0, 6)
              .map((f) => "<tr><td>" + UI.esc(f.product_name) + '</td><td class="num">' + UI.fmtQty(f.predicted_quantity) + '</td><td class="num">' + Math.round((f.confidence || 0) * 100) + "%</td></tr>")
              .join("") +
            "</tbody></table></div>"
          );
        }
        if (stateObj.order_number) {
          overviewParts.push(
            '<div class="rec-action-box mb-12"><b>Order ' + UI.esc(stateObj.order_number) + "</b> · " + UI.fmtMoney(stateObj.order_total || 0) + " · " +
            (stateObj.items || []).map((i) => UI.esc(i.product) + " ×" + i.quantity).join(", ") + "</div>"
          );
        }
        if (stateObj.wastage) {
          overviewParts.push('<p class="small mb-12"><b>Wastage (7d):</b> ' + UI.fmtQty(stateObj.wastage.quantity) + " units · " + UI.fmtMoney(stateObj.wastage.value) + "</p>");
        }
        if (stateObj.shortages && stateObj.shortages.length) {
          overviewParts.push(
            '<div class="section-title mb-8">Shortages (' + stateObj.shortages.length + ")</div>" +
            '<div class="flex gap-6 wrap mb-12">' +
            stateObj.shortages
              .slice(0, 10)
              .map((s) => '<span class="chip chip-amber">' + UI.esc(s.ingredient || s.ingredient_name || "Ingredient") + (s.shortfall ? " −" + UI.fmtQty(s.shortfall) : "") + "</span>")
              .join("") +
            "</div>"
          );
        }
        modalParts.push('<div id="tabContent-overview">' + (overviewParts.join("") || '<p class="tiny muted">No overview summary recorded.</p>') + "</div>");

        // TAB 2: COMMUNICATION TIMELINE
        const timelineParts = [];
        if (!timelineList.length) {
          timelineParts.push(UI.emptyState({ icon: "message-square", title: "No messages yet", text: "Inter-agent messages will appear here as agents coordinate." }));
        } else {
          timelineParts.push('<div class="timeline">');
          timelineList.forEach((msg) => {
            const senderMeta = UI.agentMeta(msg.sender);
            const recipMeta = UI.agentMeta(msg.recipient);
            const statusTone = msg.execution_status === "error" ? "warning" : msg.execution_status === "warning" ? "warning" : "success";
            timelineParts.push(
              '<div class="timeline-item ' + statusTone + '"><span class="t-dot">' + UI.icon("dot") + "</span>" +
              '<div class="t-head flex items-center gap-6 wrap">' +
              '<b>' + UI.esc(senderMeta.short) + "</b>" +
              '<span class="tiny muted">→</span>' +
              '<b>' + UI.esc(recipMeta.short) + "</b>" +
              '<span class="chip chip-violet" style="font-size:10px">' + UI.esc((msg.message_type || "message").replace(/_/g, " ")) + "</span>" +
              UI.chip(msg.execution_status || "success") +
              (msg.task_id ? '<span class="chip chip-outline tiny">' + UI.esc(msg.task_id) + "</span>" : "") +
              "</div>" +
              '<p style="margin:4px 0 6px">' + UI.esc(msg.summary) + "</p>" +
              (msg.input_payload && Object.keys(msg.input_payload).length
                ? '<details class="tiny muted" style="margin-top:4px"><summary style="cursor:pointer">Input details</summary><pre style="background:var(--bg-subtle);padding:6px;border-radius:4px;font-size:10.5px;max-height:120px;overflow:auto">' + UI.esc(JSON.stringify(msg.input_payload, null, 2)) + "</pre></details>"
                : "") +
              (msg.output_payload && Object.keys(msg.output_payload).length
                ? '<details class="tiny muted" style="margin-top:4px"><summary style="cursor:pointer">Output payload</summary><pre style="background:var(--bg-subtle);padding:6px;border-radius:4px;font-size:10.5px;max-height:120px;overflow:auto">' + UI.esc(JSON.stringify(msg.output_payload, null, 2)) + "</pre></details>"
                : "") +
              '<div class="t-time" style="margin-top:4px">' + UI.fmtDateTime(msg.timestamp) + "</div></div>"
            );
          });
          timelineParts.push("</div>");
        }
        modalParts.push('<div id="tabContent-timeline" style="display:none">' + timelineParts.join("") + "</div>");

        // TAB 3: TOOL TRACES
        const toolParts = [];
        if (!toolsList.length) {
          toolParts.push(UI.emptyState({ icon: "wrench", title: "No tool traces", text: "No tool calls were recorded for this execution." }));
        } else {
          toolParts.push(
            '<div class="table-wrap"><table class="bp compact"><thead><tr><th>Agent</th><th>Tool</th><th>Duration</th><th>Status</th><th>Arguments</th><th>Result</th></tr></thead><tbody>' +
            toolsList
              .map((t) => {
                return (
                  "<tr>" +
                  '<td><b>' + UI.esc(UI.agentMeta(t.agent).short) + "</b></td>" +
                  '<td><span class="tool-chip">' + UI.icon("wrench") + UI.esc(t.tool_name) + "</span></td>" +
                  '<td class="tiny font-mono">' + (t.duration_ms != null ? t.duration_ms + " ms" : "—") + "</td>" +
                  "<td>" + UI.chip(t.status || "success") + "</td>" +
                  '<td class="tiny font-mono" style="max-width:180px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap" title="' + UI.esc(JSON.stringify(t.arguments)) + '">' + UI.esc(JSON.stringify(t.arguments)) + "</td>" +
                  '<td class="tiny" style="max-width:200px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap" title="' + UI.esc(t.result_summary) + '">' + UI.esc(t.result_summary) + "</td>" +
                  "</tr>"
                );
              })
              .join("") +
            "</tbody></table></div>"
          );
        }
        modalParts.push('<div id="tabContent-tools" style="display:none">' + toolParts.join("") + "</div>");

        // TAB 4: DECISIONS & REASONING
        const decisionParts = [];
        if (!decisionsList.length) {
          decisionParts.push(UI.emptyState({ icon: "cpu", title: "No decision logs", text: "No structured supervisory evaluations were logged." }));
        } else {
          decisionParts.push('<div class="timeline">');
          decisionsList.forEach((d) => {
            const isLlm = d.mode === "llm_reasoning";
            const decisionClass = d.decision === "proceed" ? "chip-green" : d.decision === "replan" ? "chip-amber" : d.decision === "request_approval" ? "chip-violet" : "chip-red";
            decisionParts.push(
              '<div class="timeline-item success"><span class="t-dot">' + UI.icon("dot") + "</span>" +
              '<div class="t-head flex items-center gap-6 wrap">' +
              '<b>' + UI.esc(d.step_id || "Decision") + "</b>" +
              '<span class="chip ' + decisionClass + '" style="font-weight:600">' + UI.esc((d.decision || "proceed").toUpperCase()) + "</span>" +
              '<span class="chip ' + (isLlm ? "chip-violet" : "chip-blue") + '">' + UI.icon(isLlm ? "sparkles" : "cpu") + (isLlm ? "LLM Reasoning" : "Deterministic Logic") + "</span>" +
              (d.criteria_met ? '<span class="chip chip-green tiny">Criteria Met</span>' : '<span class="chip chip-red tiny">Criteria Unmet</span>') +
              "</div>" +
              '<p style="margin:4px 0">' + UI.esc(d.summary) + "</p>" +
              (d.discovered_constraints && d.discovered_constraints.length
                ? '<div class="flex gap-4 wrap mt-4">' + d.discovered_constraints.map((c) => '<span class="chip chip-amber tiny">' + UI.esc(c) + "</span>").join("") + "</div>"
                : "") +
              (d.recommended_action
                ? '<div class="tiny muted" style="margin-top:4px"><b>Recommended action:</b> ' + UI.esc(d.recommended_action) + "</div>"
                : "") +
              '<div class="t-time" style="margin-top:4px">' + UI.fmtDateTime(d.timestamp) + "</div></div>"
            );
          });
          decisionParts.push("</div>");
        }
        modalParts.push('<div id="tabContent-decisions" style="display:none">' + decisionParts.join("") + "</div>");

        // TAB 4B: LLM CALLS
        const llmParts = [];
        if (!llmCallsList.length) {
          llmParts.push(UI.emptyState({ icon: "sparkles", title: "Deterministic Execution", text: "No external LLM calls were invoked for this workflow run (deterministic mode)." }));
        } else {
          llmParts.push(
            '<div class="tiny muted mb-8">Total tokens: <b>' + (llmData.total_tokens || 0) + "</b> · Total LLM duration: <b>" + (llmData.total_duration_ms || 0) + " ms</b></div>" +
            '<div class="table-wrap"><table class="bp compact"><thead><tr><th>Agent</th><th>Provider / Model</th><th>Mode</th><th class="num">Tokens</th><th class="num">Duration</th><th>Tool Calls</th><th>Status</th></tr></thead><tbody>' +
            llmCallsList
              .map((c) => {
                const tok = (c.prompt_tokens || 0) + " / " + (c.completion_tokens || 0) + " (" + (c.total_tokens || 0) + ")";
                return (
                  "<tr>" +
                  "<td><b>" + UI.esc(UI.agentMeta(c.agent).short) + "</b></td>" +
                  '<td class="tiny">' + UI.esc(c.provider) + " · <code>" + UI.esc(c.model) + "</code></td>" +
                  '<td><span class="chip chip-violet tiny">' + UI.esc(c.mode || "llm_reasoning") + "</span></td>" +
                  '<td class="num tiny font-mono">' + UI.esc(tok) + "</td>" +
                  '<td class="num tiny font-mono">' + (c.duration_ms || 0) + " ms</td>" +
                  '<td class="tiny">' + (c.tool_calls && c.tool_calls.length ? UI.esc(c.tool_calls.join(", ")) : "—") + "</td>" +
                  "<td>" + UI.chip(c.status || "success") + "</td>" +
                  "</tr>"
                );
              })
              .join("") +
            "</tbody></table></div>"
          );
        }
        modalParts.push('<div id="tabContent-llm" style="display:none">' + llmParts.join("") + "</div>");

        // TAB 5: EVENT LOG
        const events = activities.length
          ? activities
              .slice()
              .reverse()
              .map(
                (act) =>
                  '<div class="timeline-item ' + (act.status === "error" || act.status === "failure" ? "warning" : "success") + '"><span class="t-dot">' + UI.icon("dot") + "</span>" +
                  '<div class="t-head"><b>' + UI.esc(UI.agentMeta(act.agent).short) + "</b>" +
                  '<span class="t-agent">' + UI.esc(act.event_type.replace(/_/g, " ")) + "</span>" +
                  (act.tool_name ? '<span class="tool-chip">' + UI.icon("wrench") + UI.esc(act.tool_name) + "</span>" : "") + "</div>" +
                  "<p>" + UI.esc(act.message) + "</p>" +
                  '<div class="t-time">' + UI.fmtDateTime(act.created_at) + "</div></div>"
              )
              .join("")
          : '<p class="tiny muted" style="padding:16px">No raw events recorded.</p>';
        modalParts.push('<div id="tabContent-events" style="display:none"><div class="timeline">' + events + "</div></div>");

        // Open Modal
        UI.openModal({
          title: UI.titleCase(detail.workflow_name.replace(/_/g, " ")) + " · workflow #" + detail.id,
          subtitle: detail.finished_at ? "Finished " + UI.fmtDateTime(detail.finished_at) : "Started " + UI.fmtDateTime(detail.started_at),
          size: "lg",
          body: modalParts.join(""),
          footer:
            '<button class="btn btn-outline" data-role="close">Close</button>' +
            (detail.status === "awaiting_approval" && canRun ? '<button class="btn btn-primary" id="modalFooterApproveBtn">' + UI.icon("check") + "Approve Workflow</button>" : ""),
        });
        UI.refreshIcons();

        // Bind Sub-Tabs
        const tabBtns = document.querySelectorAll("#wfModalTabs [data-wftab]");
        tabBtns.forEach((btn) => {
          btn.addEventListener("click", () => {
            const targetTab = btn.dataset.wftab;
            tabBtns.forEach((b) => {
              b.classList.remove("btn-primary");
              b.classList.add("btn-outline");
            });
            btn.classList.remove("btn-outline");
            btn.classList.add("btn-primary");
            ["overview", "timeline", "tools", "decisions", "llm", "events"].forEach((t) => {
              const el = document.getElementById("tabContent-" + t);
              if (el) el.style.display = t === targetTab ? "block" : "none";
            });
          });
        });

        // Bind Approval Buttons inside Modal
        ["modalApproveBtn", "modalFooterApproveBtn"].forEach((id) => {
          const btn = document.getElementById(id);
          if (btn) {
            btn.addEventListener("click", () => {
              promptApprovalDecision(detail.id, true, "Approved purchase order.");
            });
          }
        });
        const modalRejectBtn = document.getElementById("modalRejectBtn");
        if (modalRejectBtn) {
          modalRejectBtn.addEventListener("click", () => {
            promptApprovalDecision(detail.id, false, "Declined purchase order.");
          });
        }

        document.querySelector('#modalRoot [data-role="close"]').addEventListener("click", UI.closeModal);
      }

      // Filter events
      document.getElementById("actAgent").addEventListener("change", (event) => {
        state.activityAgent = event.target.value;
        loadFeed();
      });
      document.getElementById("actType").addEventListener("change", (event) => {
        state.activityType = event.target.value;
        loadFeed();
      });
      let searchTimeout = null;
      document.getElementById("actSearch").addEventListener("input", (event) => {
        clearTimeout(searchTimeout);
        searchTimeout = setTimeout(() => {
          state.activitySearch = event.target.value.trim();
          loadFeed();
        }, 300);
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
