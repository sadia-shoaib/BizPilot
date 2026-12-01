/* Finance — actuals vs AI estimates, cashflow and the expense ledger. */
(function () {
  "use strict";
  const Api = window.BizApi;
  const UI = window.BizUI;
  const App = window.BizApp;

  const CATEGORIES = ["Procurement", "Salaries", "Utilities", "Rent", "Maintenance", "Marketing", "Wastage", "Logistics", "Other"];
  const PER_PAGE = 12;

  const financeView = {
    async render(el, ctx) {
      const canManage = App.isAdmin || App.role === "manager";
      const days = Number(sessionStorage.getItem("bizpilot.finance.days") || 30);
      const filters = { category: "all", type: "all", page: 1 };
      let summary = null;
      let series = [];
      let expenses = [];

      el.innerHTML =
        '<div class="page-head"><div><h2>Finance</h2>' +
        '<div class="sub">Actual ledger figures are kept strictly separate from AI cost estimates and forecasts.</div></div>' +
        '<div class="actions"><div class="segmented" id="finRange">' +
        [7, 30, 90].map((d) => '<button data-days="' + d + '" class="' + (d === days ? "active" : "") + '">' + d + "d</button>").join("") +
        "</div>" + (canManage ? '<button class="btn btn-primary btn-sm" id="addExpense">' + UI.icon("receipt") + "Record expense</button>" : "") + "</div></div>" +
        '<div class="grid grid-4" id="finStats">' + UI.skeletonCards(4, 100) + "</div>" +
        '<div class="card mt-16" id="estimateBand" style="display:none"></div>' +
        '<div class="grid grid-2-1 mt-16">' +
        '<section class="card"><div class="card-head"><div><h3>Cashflow</h3><div class="sub">Daily revenue, expenses and gross profit</div></div></div>' +
        '<div class="card-body"><div class="chart-box" style="height:290px"><canvas id="finChart"></canvas></div></div></section>' +
        '<section class="card"><div class="card-head"><div><h3>Expense mix</h3><div class="sub">Actual spend by category</div></div></div>' +
        '<div class="card-body"><div class="chart-box" style="height:180px"><canvas id="finMix"></canvas></div><div id="finMixList" class="mt-12"></div></div></section>' +
        "</div>" +
        '<section class="card mt-16"><div class="card-head"><div><h3>Expense ledger</h3><div class="sub">Every line recorded here feeds the P&amp;L</div></div>' +
        '<div class="flex gap-8 wrap"><select class="select sm" id="finCategory"><option value="all">All categories</option>' +
        CATEGORIES.map((c) => '<option value="' + c + '">' + c + "</option>").join("") +
        '</select><div class="segmented" id="finType"><button data-type="all" class="active">All</button><button data-type="actual">Actual</button><button data-type="estimate">Estimates</button></div></div>' +
        '</div><div id="finTable"></div></section>';

      UI.refreshIcons();

      async function load() {
        try {
          const results = await Promise.all([
            Api.get("/api/finance/summary", { days }),
            Api.get("/api/finance/series", { days }),
            Api.get("/api/finance/expenses"),
          ]);
          summary = results[0];
          series = results[1].series || [];
          expenses = results[2] || [];
          renderStats();
          renderEstimateBand();
          renderChart();
          renderMix();
          renderTable();
        } catch (err) {
          document.getElementById("finStats").innerHTML = UI.errorState(err.message);
          UI.refreshIcons();
        }
      }

      function renderStats() {
        document.getElementById("finStats").innerHTML =
          kpi("Revenue", UI.fmtMoney(summary.revenue, { compact: true }), summary.orders + " completed sales", "trending-up", "") +
          kpi("Gross profit", UI.fmtMoney(summary.gross_profit, { compact: true }), summary.margin_pct + "% margin · COGS " + UI.fmtMoney(summary.cogs, { compact: true }), "percent", "teal") +
          kpi("Net profit", UI.fmtMoney(summary.net_profit, { compact: true }), "After recorded expenses", "wallet", summary.net_profit >= 0 ? "" : "amber") +
          kpi("Recorded expenses", UI.fmtMoney(summary.expenses, { compact: true }), summary.estimated_expenses ? UI.fmtMoney(summary.estimated_expenses, { compact: true }) + " flagged as estimates" : "Actuals only", "receipt", "amber");
        UI.refreshIcons();
      }

      function renderEstimateBand() {
        const band = document.getElementById("estimateBand");
        const wastage = summary.wastage || { quantity: 0, value: 0 };
        band.style.display = "block";
        band.innerHTML =
          '<div class="flex items-center justify-between gap-16 wrap" style="padding:4px 6px">' +
          '<div class="flex gap-12 items-center"><span class="agent-avatar violet">' + UI.icon("sparkles") + "</span>" +
          "<div><b style=\"color:var(--heading);font-size:13.5px\">" + UI.fmtMoney(summary.estimated_expenses) + " of this period is AI-estimated, not booked spend.</b>" +
          '<div class="tiny muted mt-8">Simulated expense projections are excluded from net profit until a human records them. Wastage this period: ' +
          UI.fmtQty(wastage.quantity) + " units valued at " + UI.fmtMoney(wastage.value) + ".</div></div></div>" +
          '<div class="flex gap-8"><span class="badge-demo">' + UI.icon("cpu") + "Estimate</span>" +
          '<a class="btn btn-outline btn-sm" href="#/reports">Open reports</a></div></div>';
        UI.refreshIcons();
      }

      function renderChart() {
        UI.chart(document.getElementById("finChart"), {
          type: "line",
          data: {
            labels: series.map((row) => UI.fmtDay(row.date)),
            datasets: [
              line("Revenue", series.map((r) => r.revenue), "#2563eb", "rgba(37,99,235,.10)", true),
              line("Expenses", series.map((r) => r.expenses), "#d97706", "rgba(217,119,6,.05)", true),
              line("Gross profit", series.map((r) => r.profit), "#0d9488", "rgba(13,148,136,0)", false),
            ],
          },
          options: {
            scales: { y: { ticks: { callback: UI.moneyTicks() } } },
            plugins: { tooltip: { callbacks: { label: (item) => item.dataset.label + ": " + UI.fmtMoney(item.parsed.y) } } },
          },
        });
      }

      function renderMix() {
        const rows = summary.expense_breakdown || [];
        const canvas = document.getElementById("finMix");
        const listBox = document.getElementById("finMixList");
        if (!rows.length) {
          canvas.style.display = "none";
          listBox.innerHTML = '<p class="tiny muted" style="text-align:center">No expenses recorded in this period.</p>';
          return;
        }
        canvas.style.display = "block";
        const total = rows.reduce((sum, row) => sum + row.amount, 0);
        UI.chart(canvas, {
          type: "doughnut",
          legend: false,
          data: {
            labels: rows.map((row) => row.category),
            datasets: [{ data: rows.map((row) => row.amount), backgroundColor: UI.palette, borderWidth: 0, hoverOffset: 5 }],
          },
          options: { cutout: "70%", plugins: { legend: { display: false }, tooltip: { callbacks: { label: (item) => item.label + ": " + UI.fmtMoney(item.parsed) } } } },
        });
        listBox.innerHTML = rows
          .slice(0, 6)
          .map(
            (row) =>
              '<div class="flex items-center justify-between gap-12" style="padding:5px 0;border-bottom:1px dashed var(--border)">' +
              '<span class="small">' + UI.esc(row.category) + " <span class=\"tiny muted\">(" + row.count + ")</span></span>" +
              '<span class="small strong">' + UI.fmtMoney(row.amount) + " <span class=\"tiny muted\">" + Math.round((row.amount / total) * 100) + "%</span></span></div>"
          )
          .join("");
      }

      function renderTable() {
        const rows = expenses.filter(
          (exp) => (filters.category === "all" || exp.category === filters.category) && (filters.type === "all" || (filters.type === "estimate" ? exp.is_estimate : !exp.is_estimate))
        );
        const pages = Math.max(1, Math.ceil(rows.length / PER_PAGE));
        if (filters.page > pages) filters.page = pages;
        const slice = rows.slice((filters.page - 1) * PER_PAGE, filters.page * PER_PAGE);
        const box = document.getElementById("finTable");
        if (!rows.length) {
          box.innerHTML = UI.emptyState({ icon: "receipt", title: "No expenses here", text: "Adjust the filters or record a new expense." });
          UI.refreshIcons();
          return;
        }
        box.innerHTML =
          '<div class="table-wrap"><table class="bp compact"><thead><tr><th>Date</th><th>Category</th><th>Description</th><th class="num">Amount</th><th>Type</th>' +
          (canManage ? "<th style=\"width:70px\"></th>" : "") +
          "</tr></thead><tbody>" +
          slice
            .map(
              (exp) =>
                "<tr><td style=\"white-space:nowrap\">" + UI.fmtDate(exp.expense_date) + "</td>" +
                '<td><span class="chip chip-outline">' + UI.esc(exp.category) + "</span></td>" +
                "<td><div class=\"cell-main\">" + UI.esc(exp.description || "—") + "</div>" + (exp.notes ? '<div class="tiny muted">' + UI.esc(exp.notes) + "</div>" : "") + "</td>" +
                '<td class="num strong">' + UI.fmtMoney(exp.amount) + "</td>" +
                "<td>" + (exp.is_estimate ? '<span class="chip chip-violet chip-dot">AI estimate</span>' : '<span class="chip chip-green chip-dot">Actual</span>') + "</td>" +
                (canManage
                  ? '<td><div class="flex gap-4"><button class="btn btn-ghost btn-sm" data-edit="' + exp.id + '" title="Edit">' + UI.icon("pencil") + "</button>" +
                    (App.isAdmin ? '<button class="btn btn-ghost btn-sm" data-del="' + exp.id + '" title="Delete" style="color:var(--red)">' + UI.icon("trash-2") + "</button>" : "") + "</div></td>"
                  : "") +
                "</tr>"
            )
            .join("") +
          "</tbody></table></div>" +
          (pages > 1
            ? '<div class="pagination"><span class="tiny muted">' +
              rows.length + " expenses · page " + filters.page + " of " + pages + '</span><div class="flex gap-8">' +
              '<button class="btn btn-outline btn-sm" data-page="prev"' + (filters.page === 1 ? " disabled" : "") + ">Previous</button>" +
              '<button class="btn btn-outline btn-sm" data-page="next"' + (filters.page === pages ? " disabled" : "") + ">Next</button></div></div>"
            : "");
        UI.refreshIcons();

        box.querySelectorAll("[data-edit]").forEach((btn) =>
          btn.addEventListener("click", () => openExpenseModal(expenses.find((e) => String(e.id) === btn.dataset.edit)))
        );
        box.querySelectorAll("[data-del]").forEach((btn) =>
          btn.addEventListener("click", async () => {
            const exp = expenses.find((e) => String(e.id) === btn.dataset.del);
            const ok = await UI.confirm({ title: "Delete this expense?", text: exp.category + " · " + UI.fmtMoney(exp.amount) + " — the P&L will be recalculated.", danger: true, confirmText: "Delete" });
            if (!ok) return;
            try {
              await Api.del("/api/finance/expenses/" + exp.id);
              UI.toast("Expense deleted.", "success");
              await load();
            } catch (err) {
              UI.toastError(err);
            }
          })
        );
        box.querySelectorAll("[data-page]").forEach((btn) =>
          btn.addEventListener("click", () => {
            filters.page += btn.dataset.page === "next" ? 1 : -1;
            renderTable();
          })
        );
      }

      function openExpenseModal(expense) {
        const editing = Boolean(expense);
        UI.openModal({
          title: editing ? "Edit expense" : "Record expense",
          subtitle: "Estimates are clearly labelled and excluded from actual net profit",
          size: "lg",
          body:
            '<div class="form-grid">' +
            '<div class="field"><label>Category</label><select class="select" id="exCategory">' +
            CATEGORIES.map((c) => '<option' + (expense && expense.category === c ? " selected" : "") + ">" + c + "</option>").join("") +
            "</select></div>" +
            '<div class="field"><label>Amount</label><input class="input" id="exAmount" type="number" min="0.01" step="1" value="' + (expense ? expense.amount : "") + '" placeholder="0"></div>' +
            '<div class="field"><label>Date</label><input class="input" id="exDate" type="date" value="' + (expense ? expense.expense_date : new Date().toISOString().slice(0, 10)) + '"></div>' +
            '<div class="field"><label>Booked as</label><select class="select" id="exEstimate"' + (editing ? " disabled" : "") + '><option value="actual">Actual spend</option><option value="estimate"' + (expense && expense.is_estimate ? " selected" : "") + ">AI estimate (simulated)</option></select></div>" +
            '<div class="field span-2"><label>Description</label><input class="input" id="exDescription" value="' + UI.esc(expense ? expense.description : "") + '" placeholder="e.g. Weekly produce restock"></div>' +
            '<div class="field span-2"><label>Notes</label><textarea class="textarea" id="exNotes">' + UI.esc(expense ? expense.notes : "") + "</textarea></div>" +
            "</div>",
          footer: '<button class="btn btn-outline" data-role="cancel">Cancel</button><button class="btn btn-primary" data-role="save">' + (editing ? "Save expense" : "Record expense") + "</button>",
        });
        document.querySelector('#modalRoot [data-role="cancel"]').addEventListener("click", UI.closeModal);
        document.querySelector('#modalRoot [data-role="save"]').addEventListener("click", async () => {
          const payload = {
            category: document.getElementById("exCategory").value,
            description: document.getElementById("exDescription").value.trim(),
            amount: Number(document.getElementById("exAmount").value || 0),
            expense_date: document.getElementById("exDate").value || null,
            notes: document.getElementById("exNotes").value.trim(),
          };
          if (!(payload.amount > 0)) {
            UI.toast("Enter an amount greater than zero.", "warning");
            return;
          }
          try {
            if (editing) {
              await Api.patch("/api/finance/expenses/" + expense.id, payload);
            } else {
              payload.is_estimate = document.getElementById("exEstimate").value === "estimate";
              await Api.post("/api/finance/expenses", payload);
            }
            UI.closeModal();
            UI.toast(editing ? "Expense updated." : "Expense recorded.", "success");
            await load();
          } catch (err) {
            UI.toastError(err);
          }
        });
      }

      /* interactions */
      el.querySelectorAll("#finRange button").forEach((btn) =>
        btn.addEventListener("click", () => {
          sessionStorage.setItem("bizpilot.finance.days", btn.dataset.days);
          financeView.render(el, ctx);
        })
      );
      document.getElementById("finCategory").value = filters.category;
      document.getElementById("finCategory").addEventListener("change", (event) => {
        filters.category = event.target.value;
        filters.page = 1;
        renderTable();
      });
      document.querySelectorAll("#finType button").forEach((btn) =>
        btn.addEventListener("click", () => {
          document.querySelectorAll("#finType button").forEach((b) => b.classList.toggle("active", b === btn));
          filters.type = btn.dataset.type;
          filters.page = 1;
          renderTable();
        })
      );
      const addBtn = document.getElementById("addExpense");
      if (addBtn) addBtn.addEventListener("click", () => openExpenseModal(null));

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

  function line(label, data, color, fill, filled) {
    return {
      label,
      data,
      borderColor: color,
      backgroundColor: fill,
      fill: filled || false,
      tension: 0.35,
      borderWidth: 2,
      borderDash: label === "Expenses" ? [5, 4] : [],
      pointRadius: 0,
      pointHoverRadius: 4,
    };
  }

  window.BizViews.finance = financeView;
})();
