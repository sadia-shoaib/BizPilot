/* AI Insights — recommendations with evidence, demand forecasts and model accuracy. */
(function () {
  "use strict";
  const Api = window.BizApi;
  const UI = window.BizUI;
  const App = window.BizApp;

  const STATUS_TABS = [
    { key: "open", label: "Open" },
    { key: "accepted", label: "Accepted" },
    { key: "rejected", label: "Rejected" },
    { key: "deferred", label: "Deferred" },
    { key: "all", label: "All" },
  ];

  const insightsView = {
    async render(el) {
      const canAct = App.canManage;
      const state = { status: "open", daysAhead: 1 };

      el.innerHTML =
        '<div class="page-head"><div><h2>AI Insights</h2>' +
        '<div class="sub">Every recommendation shows its problem, evidence, reasoning, action and expected impact before you decide.</div></div>' +
        '<div class="actions"><span id="insMode"></span>' +
        (canAct ? '<button class="btn btn-primary btn-sm" id="refreshInsights">' + UI.icon("refresh-cw") + "Refresh intelligence</button>" : "") +
        "</div></div>" +
        '<div class="card mb-16"><div class="card-head"><div><h3>Recommendations</h3><div class="sub">From the five cooperating agents — nothing executes without your approval</div></div>' +
        '<div class="segmented" id="recTabs">' +
        STATUS_TABS.map((tab) => '<button data-status="' + tab.key + '" class="' + (tab.key === state.status ? "active" : "") + '">' + tab.label + "</button>").join("") +
        '</div></div><div id="recList" style="padding:16px">' + UI.skeletonCards(2, 150) + '</div></div>' +
        '<div class="grid grid-2">' +
        '<section class="card"><div class="card-head"><div><h3>Demand forecast</h3><div class="sub">Statistical prediction per menu item (Ridge regression)</div></div>' +
        '<select class="select sm" id="forecastAhead"><option value="1">Tomorrow</option><option value="2">In 2 days</option><option value="3">In 3 days</option><option value="5">In 5 days</option><option value="7">In a week</option></select>' +
        '</div><div id="forecastBox">' + UI.skeletonTable(4) + "</div></section>" +
        '<section class="card"><div class="card-head"><div><h3>Forecast accuracy</h3><div class="sub">Predicted vs actual units, last two weeks</div></div>' +
        '<span class="chip chip-outline" id="accSamples">—</span></div>' +
        '<div class="card-body"><div class="flex gap-16 wrap mb-12" id="accKpis"></div>' +
        '<div class="chart-box" style="height:190px"><canvas id="accChart"></canvas></div></div></section>' +
        "</div>" +
        '<div class="card mt-16"><div class="flex items-center gap-12 wrap" style="padding:14px 18px">' +
        '<span class="small strong">' + UI.icon("shield-check") + ' Every AI action is gated</span>' +
        '<span class="tiny muted">Insights can propose, but purchases need owner approval and inventory changes always flow through audited tools. Estimated figures are labelled; nothing simulated is passed off as live model output.</span></div></div>';

      UI.refreshIcons();
      renderMode();

      async function renderMode() {
        try {
          const status = App.state.aiStatus;
          document.getElementById("insMode").innerHTML =
            status && status.mode === "live"
              ? '<span class="badge-live">' + UI.icon("zap") + "Live model · " + UI.esc(status.provider || "") + "</span>"
              : '<span class="badge-demo">' + UI.icon("cpu") + "Demo intelligence (simulated)</span>";
          UI.refreshIcons();
        } catch (_) {}
      }

      async function loadRecommendations() {
        const box = document.getElementById("recList");
        box.innerHTML = UI.skeletonCards(2, 150);
        try {
          const recs = await Api.get("/api/insights/recommendations", { status: state.status });
          if (!recs.length) {
            box.innerHTML = UI.emptyState({
              icon: "sparkles",
              title: state.status === "open" ? "All clear — no open recommendations" : "Nothing in this state",
              text: "Run Refresh intelligence to re-analyse sales, stock and supplier data.",
            });
            UI.refreshIcons();
            return;
          }
          box.innerHTML = '<div class="grid grid-2">' + recs.map(recCard).join("") + "</div>";
          UI.refreshIcons();
          box.querySelectorAll("[data-act]").forEach((btn) =>
            btn.addEventListener("click", async () => {
              const rec = recs.find((r) => String(r.id) === btn.dataset.id);
              const action = btn.dataset.act;
              const comment = await UI.prompt({
                title: UI.titleCase(action) + " this recommendation",
                text: (rec ? rec.title : "") + " — a short note is optional.",
                confirmText: UI.titleCase(action),
                placeholder: "Reason (optional)",
              });
              if (comment === null) return;
              try {
                btn.disabled = true;
                await Api.post("/api/insights/recommendations/" + rec.id + "/action", { action, comment });
                UI.toast("Recommendation " + action + "ed.", "success");
                await loadRecommendations();
              } catch (err) {
                btn.disabled = false;
                UI.toastError(err);
              }
            })
          );
        } catch (err) {
          box.innerHTML = UI.errorState(err.message);
          UI.refreshIcons();
        }
      }

      function recCard(rec) {
        const tone = UI.agentMeta(rec.agent);
        return (
          '<article class="card rec-card priority-' + UI.esc(rec.priority) + '">' +
          '<div class="rec-head">' +
          '<div class="flex gap-10 items-center"><span class="agent-avatar ' + (tone.tone || "") + '">' + UI.icon(tone.icon) + "</span>" +
          "<div><div class=\"tiny muted\">" + UI.esc(rec.agent) + "</div>" +
          "<h4>" + UI.esc(rec.title) + "</h4></div></div>" +
          UI.priorityChip(rec.priority) + "</div>" +
          '<div class="rec-section"><span class="lbl">Problem</span>' + UI.esc(rec.problem) + "</div>" +
          evidenceBlock(rec.evidence) +
          '<div class="rec-section"><span class="lbl">Reasoning</span>' + UI.esc(rec.reasoning) + "</div>" +
          '<div class="rec-section"><span class="lbl">Suggested action</span><div class="rec-action-box">' + UI.esc(rec.suggested_action) + "</div></div>" +
          '<div class="rec-section"><span class="lbl">Expected impact</span>' + UI.esc(rec.expected_impact) + "</div>" +
          '<div class="rec-foot"><div class="confidence">Confidence<div class="bar"><span style="width:' + Math.round(rec.confidence * 100) + '%"></span></div>' +
          Math.round(rec.confidence * 100) + "%</div>" +
          '<span class="chip chip-outline">' + UI.statusLabel(rec.status) + "</span></div>" +
          (canAct && rec.status === "open"
            ? '<div class="rec-actions"><button class="btn btn-teal btn-sm" data-act="accept" data-id="' + rec.id + '">' + UI.icon("check") + "Accept</button>" +
              '<button class="btn btn-outline btn-sm" data-act="defer" data-id="' + rec.id + '">' + UI.icon("clock") + "Defer</button>" +
              '<button class="btn btn-outline btn-sm" data-act="reject" data-id="' + rec.id + '" style="color:var(--red)">' + UI.icon("x") + "Reject</button></div>"
            : "") +
          "</article>"
        );
      }

      function evidenceBlock(evidence) {
        if (!evidence || !Object.keys(evidence).length) return "";
        const rows = Object.entries(evidence)
          .slice(0, 6)
          .map(([key, value]) => {
            let shown;
            if (Array.isArray(value)) {
              shown = value.length + " item(s)" + (value.length && typeof value[0] !== "object" ? ": " + value.slice(0, 4).join(", ") : "");
            } else if (value && typeof value === "object") {
              shown = Object.entries(value)
                .slice(0, 3)
                .map(([k, v]) => k.replace(/_/g, " ") + " " + v)
                .join(" · ");
            } else {
              shown = String(value);
            }
            return '<div class="rec-evidence-row"><span>' + UI.esc(UI.titleCase(key.replace(/_/g, " "))) + "</span><b>" + UI.esc(shown) + "</b></div>";
          })
          .join("");
        return '<div class="rec-section"><span class="lbl">Evidence</span><div class="rec-evidence">' + rows + "</div></div>";
      }

      async function loadForecast() {
        const box = document.getElementById("forecastBox");
        box.innerHTML = UI.skeletonTable(4);
        try {
          const results = await Promise.all([
            Api.get("/api/insights/forecasts", { days_ahead: state.daysAhead }),
            Api.get("/api/menu/products"),
          ]);
          const forecasts = results[0] || [];
          const names = {};
          (results[1] || []).forEach((p) => (names[p.id] = p.name));
          if (!forecasts.length) {
            box.innerHTML = UI.emptyState({ icon: "line-chart", title: "No forecast for this date", text: "Refresh intelligence to generate a new demand plan." });
            UI.refreshIcons();
            return;
          }
          box.innerHTML =
            '<div class="table-wrap"><table class="bp compact"><thead><tr><th>Item</th><th class="num">Predicted</th><th class="num">Range</th><th>Confidence</th></tr></thead><tbody>' +
            forecasts
              .map(
                (row) =>
                  "<tr><td><div class=\"cell-main\">" + UI.esc(names[row.product_id] || "Product #" + row.product_id) + "</div>" +
                  '<div class="tiny muted">' + UI.esc(row.model_name) + "</div></td>" +
                  '<td class="num strong">' + UI.fmtQty(row.predicted_quantity) + "</td>" +
                  '<td class="num tiny muted">' + UI.fmtQty(row.lower_bound) + " – " + UI.fmtQty(row.upper_bound) + "</td>" +
                  '<td><div class="flex items-center gap-8"><div class="progress" style="width:56px"><span style="width:' + Math.round((row.confidence || 0) * 100) + '%"></span></div>' +
                  '<span class="tiny">' + Math.round((row.confidence || 0) * 100) + "%</span></div></td></tr>"
              )
              .join("") +
            "</tbody></table></div>";
        } catch (err) {
          box.innerHTML = UI.errorState(err.message);
          UI.refreshIcons();
        }
      }

      async function loadAccuracy() {
        try {
          const acc = await Api.get("/api/insights/accuracy", { days: 14 });
          document.getElementById("accSamples").textContent = (acc.samples || 0) + " samples";
          document.getElementById("accKpis").innerHTML =
            '<div><span class="tiny muted">Mean abs. error</span><div class="kpi-value" style="font-size:20px">' + (acc.mae == null ? "—" : acc.mae + " u") + "</div></div>" +
            '<div><span class="tiny muted">MAPE</span><div class="kpi-value" style="font-size:20px">' + (acc.mape == null ? "—" : acc.mape + "%") + "</div></div>";
          if (!acc.series || !acc.series.length) {
            document.getElementById("accChart").parentElement.innerHTML = '<p class="tiny muted" style="text-align:center;padding-top:40px">No forecast history yet — accuracy builds as days pass.</p>';
            return;
          }
          UI.chart(document.getElementById("accChart"), {
            type: "line",
            data: {
              labels: acc.series.map((row) => UI.fmtDay(row.date)),
              datasets: [
                { label: "Predicted", data: acc.series.map((row) => row.predicted), borderColor: "#2563eb", backgroundColor: "rgba(37,99,235,.08)", fill: true, tension: 0.35, borderWidth: 2, pointRadius: 0, pointHoverRadius: 4 },
                { label: "Actual", data: acc.series.map((row) => row.actual), borderColor: "#0d9488", backgroundColor: "rgba(13,148,136,0)", fill: false, tension: 0.35, borderWidth: 2, pointRadius: 0, pointHoverRadius: 4 },
              ],
            },
            options: { scales: { y: { beginAtZero: true, ticks: { precision: 0 } } } },
          });
        } catch (err) {
          document.getElementById("accKpis").innerHTML = '<span class="tiny" style="color:var(--red)">' + UI.esc(err.message) + "</span>";
        }
      }

      document.querySelectorAll("#recTabs button").forEach((btn) =>
        btn.addEventListener("click", () => {
          document.querySelectorAll("#recTabs button").forEach((b) => b.classList.toggle("active", b === btn));
          state.status = btn.dataset.status;
          loadRecommendations();
        })
      );
      document.getElementById("forecastAhead").addEventListener("change", (event) => {
        state.daysAhead = Number(event.target.value);
        loadForecast();
      });
      const refreshBtn = document.getElementById("refreshInsights");
      if (refreshBtn)
        refreshBtn.addEventListener("click", async () => {
          const ok = await UI.confirm({
            title: "Re-analyse the business?",
            text: "Generates fresh forecasts and recommendations from current sales, stock and supplier data.",
            confirmText: "Run analysis",
          });
          if (!ok) return;
          try {
            refreshBtn.disabled = true;
            const result = await Api.post("/api/insights/refresh");
            UI.toast(result.forecasts_generated + " forecasts and " + result.recommendations_created + " recommendations generated.", "success");
            await Promise.all([loadRecommendations(), loadForecast(), loadAccuracy()]);
            App.refreshBadges();
          } catch (err) {
            UI.toastError(err);
          } finally {
            refreshBtn.disabled = false;
          }
        });

      await Promise.all([loadRecommendations(), loadForecast(), loadAccuracy()]);
    },
  };

  window.BizViews.insights = insightsView;
})();
