/* Reports — build, preview and export operational reports. */
(function () {
  "use strict";
  const Api = window.BizApi;
  const UI = window.BizUI;

  const TYPES = [
    { type: "sales", title: "Daily Sales", desc: "Completed orders with items and totals", icon: "receipt-text", tone: "" },
    { type: "financial", title: "Financial", desc: "Revenue, profit and the expense ledger", icon: "wallet", tone: "teal" },
    { type: "inventory", title: "Inventory", desc: "Stock levels, values and low-stock flags", icon: "boxes", tone: "amber" },
    { type: "wastage", title: "Wastage", desc: "Recorded waste by ingredient", icon: "trash-2", tone: "violet" },
    { type: "procurement", title: "Procurement", desc: "Purchase orders and their status", icon: "truck", tone: "" },
    { type: "agents", title: "AI Operations", desc: "Agent activity, workflows and recommendations", icon: "bot", tone: "teal" },
  ];

  function isoDaysAgo(days) {
    const d = new Date();
    d.setDate(d.getDate() - days);
    return d.toISOString().slice(0, 10);
  }

  const reportsView = {
    async render(el) {
      if (!(window.BizApp.isAdmin || window.BizApp.role === "manager")) {
        el.innerHTML =
          '<div class="page-head"><div><h2>Reports</h2><div class="sub">Export business data.</div></div></div>' +
          UI.emptyState({ icon: "lock", title: "Admin and managers only", text: "Ask an administrator for access to reports." });
        UI.refreshIcons();
        return;
      }
      const state = { type: "sales", start: isoDaysAgo(29), end: new Date().toISOString().slice(0, 10) };
      let preview = null;

      el.innerHTML =
        '<div class="page-head"><div><h2>Reports</h2>' +
        '<div class="sub">Every figure comes from recorded database transactions — preview first, then export.</div></div></div>' +
        '<div class="grid grid-3 mb-16" id="reportTypes">' +
        TYPES.map(
          (t) =>
            '<button class="card pad type-card' + (t.type === state.type ? " active" : "") + '" data-type="' + t.type + '" style="text-align:left;cursor:pointer">' +
            '<div class="flex items-center gap-12"><span class="agent-avatar ' + t.tone + '">' + UI.icon(t.icon) + "</span>" +
            "<div><b style=\"color:var(--heading);font-size:13.5px\">" + t.title + ' report</b><div class="tiny muted" style="margin-top:2px">' + t.desc + "</div></div></div></button>"
        ).join("") +
        "</div>" +
        '<section class="card mb-16"><div class="flex items-end gap-12 wrap" style="padding:16px 18px">' +
        '<div class="field"><label>From</label><input class="input" type="date" id="repStart" value="' + state.start + '"></div>' +
        '<div class="field"><label>To</label><input class="input" type="date" id="repEnd" value="' + state.end + '"></div>' +
        '<button class="btn btn-primary" id="repPreview">' + UI.icon("eye") + "Preview</button>" +
        '<div class="flex gap-8" style="margin-left:auto">' +
        '<button class="btn btn-outline btn-sm" data-export="csv">' + UI.icon("file-text") + "CSV</button>" +
        '<button class="btn btn-outline btn-sm" data-export="xlsx">' + UI.icon("file-spreadsheet") + "Excel</button>" +
        '<button class="btn btn-outline btn-sm" data-export="pdf">' + UI.icon("file-down") + "PDF</button>" +
        "</div></div></section>" +
        '<section class="card"><div class="card-head" id="repHead"><div><h3>Preview</h3><div class="sub">Select a report and press Preview</div></div></div>' +
        '<div id="repBody" style="padding:18px">' + UI.emptyState({ icon: "file-search", title: "Nothing previewed yet", text: "Pick a report type and date range above." }) + "</div></section>";

      UI.refreshIcons();

      el.querySelectorAll("[data-type]").forEach((btn) =>
        btn.addEventListener("click", () => {
          state.type = btn.dataset.type;
          el.querySelectorAll("[data-type]").forEach((b) => b.classList.toggle("active", b === btn));
          loadPreview();
        })
      );

      function readRange() {
        state.start = document.getElementById("repStart").value || isoDaysAgo(29);
        state.end = document.getElementById("repEnd").value || new Date().toISOString().slice(0, 10);
        if (state.start > state.end) {
          const tmp = state.start;
          state.start = state.end;
          state.end = tmp;
          document.getElementById("repStart").value = state.start;
          document.getElementById("repEnd").value = state.end;
        }
      }

      async function loadPreview() {
        readRange();
        const body = document.getElementById("repBody");
        body.innerHTML = UI.skeletonTable(6);
        try {
          preview = await Api.get("/api/reports/" + state.type, { start: state.start, end: state.end });
          renderPreview();
        } catch (err) {
          preview = null;
          body.innerHTML = UI.errorState(err.message);
          UI.refreshIcons();
        }
      }

      function renderPreview() {
        const meta = TYPES.find((t) => t.type === state.type);
        document.getElementById("repHead").innerHTML =
          '<div><h3>' + (preview.title || meta.title + " report") + "</h3>" +
          '<div class="sub">' + UI.esc(preview.business || "Business") + " · " + preview.range.start + " → " + preview.range.end +
          " · generated " + UI.fmtDateTime(preview.generated_at) + "</div></div>" +
          '<span class="chip chip-outline">' + preview.rows.length + " rows</span>";
        const summary = (preview.summary || [])
          .map(
            (item) =>
              '<div class="rep-stat"><span class="tiny muted">' + UI.esc(item.label) + '</span><b>' +
              (typeof item.value === "number" ? UI.fmtNum(item.value) : UI.esc(item.value)) + "</b></div>"
          )
          .join("");
        const cols = preview.columns || [];
        let table;
        if (!cols.length || !preview.rows.length) {
          table = UI.emptyState({ icon: "inbox", title: "No rows in this range", text: "Try a wider date range or check that activity was recorded." });
        } else {
          const shown = preview.rows.slice(0, 60);
          table =
            '<div class="table-wrap" style="border:1px solid var(--border);border-radius:10px"><table class="bp compact"><thead><tr>' +
            cols.map((c) => '<th class="' + (typeof preview.rows[0][c] === "number" ? "num" : "") + '">' + UI.esc(c) + "</th>").join("") +
            "</tr></thead><tbody>" +
            shown
              .map(
                (row) =>
                  "<tr>" +
                  cols
                    .map((c) => {
                      const value = row[c];
                      const numeric = typeof value === "number";
                      return '<td class="' + (numeric ? "num" : "") + '">' + (numeric ? UI.fmtNum(value) : UI.esc(value == null ? "" : value)) + "</td>";
                    })
                    .join("") +
                  "</tr>"
              )
              .join("") +
            "</tbody></table></div>" +
            (preview.rows.length > shown.length
              ? '<p class="tiny muted mt-8">Showing first ' + shown.length + " of " + preview.rows.length + " rows — export for the full report.</p>"
              : "");
        }
        const extra =
          state.type === "agents" && preview.workflows && preview.workflows.length
            ? '<div class="section-title mt-16 mb-8">' + UI.icon("workflow") + "Workflows</div><div class=\"flex gap-6 wrap\">" +
              preview.workflows
                .slice(0, 10)
                .map((w) => '<span class="chip chip-outline">' + UI.esc(w.name.replace(/_/g, " ")) + " · " + UI.esc(w.status) + "</span>")
                .join("") +
              "</div>"
            : "";
        document.getElementById("repBody").innerHTML =
          '<div class="flex gap-16 wrap mb-16">' + summary + "</div>" + table + extra +
          '<p class="tiny muted mt-12">' + UI.esc(preview.notes || "") + "</p>";
        UI.refreshIcons();
      }

      document.getElementById("repPreview").addEventListener("click", loadPreview);

      el.querySelectorAll("[data-export]").forEach((btn) =>
        btn.addEventListener("click", async () => {
          readRange();
          const format = btn.dataset.export;
          btn.disabled = true;
          try {
            await Api.download("/api/reports/" + state.type + "?format=" + format + "&start=" + state.start + "&end=" + state.end, "bizpilot-" + state.type + "." + format);
            UI.toast(UI.titleCase(format) + " export downloaded.", "success");
          } catch (err) {
            UI.toastError(err);
          } finally {
            btn.disabled = false;
          }
        })
      );

      await loadPreview();
    },
  };

  window.BizViews.reports = reportsView;
})();
