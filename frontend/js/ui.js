/* BizPilot shared UI toolkit — formatting, chips, toasts, modals, charts. */
(function () {
  "use strict";

  window.BizViews = window.BizViews || {};

  const STATUS_CLASS = {
    pending: "chip-amber",
    confirmed: "chip-blue",
    preparing: "chip-violet",
    ready: "chip-teal",
    completed: "chip-green",
    cancelled: "chip-red",
    unpaid: "chip-amber",
    paid: "chip-green",
    refunded: "chip-gray",
    draft: "chip-gray",
    pending_approval: "chip-amber",
    approved: "chip-blue",
    ordered: "chip-violet",
    received: "chip-green",
    open: "chip-blue",
    accepted: "chip-green",
    rejected: "chip-red",
    deferred: "chip-amber",
    running: "chip-blue",
    awaiting_approval: "chip-amber",
    failed: "chip-red",
    online: "chip-green",
    working: "chip-amber",
    low: "chip-gray",
    medium: "chip-blue",
    high: "chip-amber",
    critical: "chip-red",
    positive: "chip-green",
    neutral: "chip-gray",
    negative: "chip-red",
    purchase: "chip-teal",
    sale: "chip-blue",
    waste: "chip-red",
    adjustment: "chip-amber",
    initial: "chip-gray",
  };

  const LABELS = {
    pending_approval: "Pending approval",
    awaiting_approval: "Awaiting approval",
    upfront: "upfront",
  };

  const UI = {
    currencySymbol: "Rs ",
    palette: ["#2563eb", "#0d9488", "#f59e0b", "#7c3aed", "#16a34a", "#dc2626", "#0ea5e9", "#64748b"],

    esc(value) {
      if (value === null || value === undefined) return "";
      return String(value)
        .replace(/&/g, "&amp;")
        .replace(/</g, "&lt;")
        .replace(/>/g, "&gt;")
        .replace(/"/g, "&quot;")
        .replace(/'/g, "&#39;");
    },

    fmtNum(value, digits) {
      const n = Number(value || 0);
      return n.toLocaleString("en-US", {
        maximumFractionDigits: digits === undefined ? 1 : digits,
        minimumFractionDigits: 0,
      });
    },
    fmtMoney(value, opts) {
      const n = Number(value || 0);
      const options = opts || {};
      if (options.compact && Math.abs(n) >= 1000) {
        const abs = Math.abs(n);
        const units = [
          [1e6, "M"],
          [1e3, "K"],
        ];
        for (const [size, suffix] of units) {
          if (abs >= size) {
            const scaled = n / size;
            return UI.currencySymbol + scaled.toFixed(scaled >= 100 ? 0 : 1) + suffix;
          }
        }
      }
      return (
        UI.currencySymbol +
        n.toLocaleString("en-US", { maximumFractionDigits: 0 })
      );
    },
    fmtQty(value, unit) {
      const n = Number(value || 0);
      const text = n.toLocaleString("en-US", { maximumFractionDigits: 2 });
      return unit ? text + " " + unit : text;
    },
    fmtDate(value) {
      if (!value) return "—";
      const d = new Date(value);
      if (isNaN(d.getTime())) return "—";
      return d.toLocaleDateString("en-GB", { day: "2-digit", month: "short", year: "numeric" });
    },
    fmtDay(value) {
      if (!value) return "—";
      const d = new Date(value);
      if (isNaN(d.getTime())) return "—";
      return d.toLocaleDateString("en-GB", { day: "2-digit", month: "short" });
    },
    fmtDateTime(value) {
      if (!value) return "—";
      const d = new Date(value);
      if (isNaN(d.getTime())) return "—";
      return (
        d.toLocaleDateString("en-GB", { day: "2-digit", month: "short" }) +
        ", " +
        d.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" })
      );
    },
    timeAgo(value) {
      if (!value) return "";
      const d = new Date(value);
      if (isNaN(d.getTime())) return "";
      const seconds = Math.max(1, Math.floor((Date.now() - d.getTime()) / 1000));
      if (seconds < 60) return seconds + "s ago";
      const minutes = Math.floor(seconds / 60);
      if (minutes < 60) return minutes + "m ago";
      const hours = Math.floor(minutes / 60);
      if (hours < 24) return hours + "h ago";
      const days = Math.floor(hours / 24);
      if (days < 7) return days + "d ago";
      return UI.fmtDate(value);
    },
    titleCase(value) {
      if (!value) return "";
      return String(value)
        .replace(/_/g, " ")
        .replace(/\b\w/g, (c) => c.toUpperCase());
    },
    statusLabel(status) {
      return LABELS[status] || UI.titleCase(status);
    },
    chip(status, extra) {
      const cls = STATUS_CLASS[status] || "chip-gray";
      return (
        '<span class="chip ' + cls + " chip-dot" + (extra ? " " + extra : "") + '">' +
        UI.esc(UI.statusLabel(status)) +
        "</span>"
      );
    },
    priorityChip(priority) {
      const cls = STATUS_CLASS[priority] || "chip-gray";
      return '<span class="chip ' + cls + '">' + UI.esc(UI.titleCase(priority)) + " priority</span>";
    },
    initials(name) {
      return String(name || "?")
        .split(/\s+/)
        .filter(Boolean)
        .slice(0, 2)
        .map((part) => part[0].toUpperCase())
        .join("");
    },
    icon(name, cls) {
      return '<i data-lucide="' + name + '"' + (cls ? ' class="' + cls + '"' : "") + "></i>";
    },
    refreshIcons() {
      if (window.lucide && typeof window.lucide.createIcons === "function") {
        window.lucide.createIcons({ attrs: { "stroke-width": 2 } });
      }
    },

    agentSlug(agentName) {
      const name = String(agentName || "").toLowerCase();
      if (name.includes("demand")) return "demand";
      if (name.includes("inventory")) return "inventory";
      if (name.includes("procurement")) return "procurement";
      if (name.includes("customer")) return "customer";
      if (name.includes("operations")) return "operations";
      return "operations";
    },
    agentMeta(agentName) {
      const slug = UI.agentSlug(agentName);
      const map = {
        demand: { icon: "trending-up", tone: "", short: "Demand" },
        inventory: { icon: "package-search", tone: "teal", short: "Inventory" },
        procurement: { icon: "truck", tone: "amber", short: "Procurement" },
        customer: { icon: "headset", tone: "violet", short: "Customer" },
        operations: { icon: "workflow", tone: "green", short: "Operations" },
      };
      return map[slug] || map.operations;
    },
    agentBadge(agentName) {
      const meta = UI.agentMeta(agentName);
      return (
        '<span class="chip chip-outline" style="gap:5px">' +
        UI.icon(meta.icon) +
        UI.esc(meta.short + " Agent") +
        "</span>"
      );
    },

    toast(message, type) {
      const colors = {
        success: "#16a34a",
        error: "#dc2626",
        info: "#2563eb",
        warning: "#d97706",
      };
      if (window.Toastify) {
        window.Toastify({
          text: message,
          duration: type === "error" ? 5200 : 3600,
          gravity: "top",
          position: "right",
          close: true,
          stopOnFocus: true,
          offset: { x: 18, y: 18 },
          style: {
            background: colors[type || "info"],
            borderRadius: "11px",
            boxShadow: "0 20px 45px -18px rgba(15,23,42,.5)",
            fontFamily: "'Inter', sans-serif",
            fontSize: "13px",
            fontWeight: "600",
          },
        }).showToast();
      } else {
        console.log("[toast:" + (type || "info") + "]", message);
      }
    },
    toastError(err) {
      const message = err && err.message ? err.message : "Something went wrong.";
      UI.toast(message, "error");
      return message;
    },

    async confirm(opts) {
      const options = opts || {};
      if (window.Swal) {
        const result = await window.Swal.fire({
          title: options.title || "Are you sure?",
          text: options.text || "",
          html: options.html,
          icon: options.danger ? "warning" : "question",
          showCancelButton: true,
          confirmButtonText: options.confirmText || "Confirm",
          cancelButtonText: options.cancelText || "Cancel",
          confirmButtonColor: options.danger ? "#dc2626" : "#2563eb",
          cancelButtonColor: "#64748b",
          reverseButtons: true,
          focusCancel: Boolean(options.danger),
        });
        return result.isConfirmed;
      }
      return window.confirm((options.title || "Are you sure?") + "\n" + (options.text || ""));
    },

    async prompt(opts) {
      const options = opts || {};
      if (!window.Swal) return null;
      const result = await window.Swal.fire({
        title: options.title || "Add a note",
        input: options.input || "text",
        inputLabel: options.inputLabel,
        inputPlaceholder: options.placeholder || "Optional comment…",
        inputValue: options.value || "",
        showCancelButton: true,
        confirmButtonText: options.confirmText || "Submit",
        confirmButtonColor: "#2563eb",
        cancelButtonColor: "#64748b",
        reverseButtons: true,
      });
      if (!result.isConfirmed) return null;
      return result.value || "";
    },

    successAlert(title, text) {
      if (window.Swal) {
        return window.Swal.fire({ icon: "success", title, text, confirmButtonColor: "#2563eb" });
      }
      UI.toast(title, "success");
      return Promise.resolve();
    },

    errorAlert(title, text) {
      if (window.Swal) {
        return window.Swal.fire({ icon: "error", title, text, confirmButtonColor: "#dc2626" });
      }
      UI.toast(title, "error");
      return Promise.resolve();
    },

    /* ---------- modal ---------- */
    openModal(opts) {
      const options = opts || {};
      const root = document.getElementById("modalRoot");
      if (!root) return null;
      root.innerHTML =
        '<div class="modal-backdrop" data-role="backdrop">' +
        '<div class="modal-card ' + (options.size || "") + '" role="dialog" aria-modal="true">' +
        '<div class="modal-head">' +
        "<div>" +
        "<h3>" + UI.esc(options.title || "") + "</h3>" +
        (options.subtitle ? '<div class="sub">' + UI.esc(options.subtitle) + "</div>" : "") +
        "</div>" +
        '<button class="modal-close" data-role="close" aria-label="Close">' + UI.icon("x") + "</button>" +
        "</div>" +
        '<div class="modal-body">' + (options.body || "") + "</div>" +
        (options.footer ? '<div class="modal-foot">' + options.footer + "</div>" : "") +
        "</div></div>";
      root.classList.add("show");
      UI.refreshIcons();

      const close = () => {
        root.classList.remove("show");
        root.innerHTML = "";
        document.removeEventListener("keydown", onKey);
      };
      const onKey = (event) => {
        if (event.key === "Escape") close();
      };
      document.addEventListener("keydown", onKey);
      root.querySelector('[data-role="close"]').addEventListener("click", close);
      const backdrop = root.querySelector('[data-role="backdrop"]');
      backdrop.addEventListener("mousedown", (event) => {
        if (event.target === backdrop && options.dismissible !== false) close();
      });
      return { root, close, body: root.querySelector(".modal-body") };
    },

    closeModal() {
      const root = document.getElementById("modalRoot");
      if (root) {
        root.classList.remove("show");
        root.innerHTML = "";
      }
    },

    /* ---------- states ---------- */
    skeletonCards(count, height) {
      let html = '<div class="grid grid-4">';
      for (let i = 0; i < (count || 4); i++) {
        html += '<div class="skeleton sk-card" style="height:' + (height || 120) + 'px"></div>';
      }
      return html + "</div>";
    },
    skeletonTable(rows, cols) {
      let html = '<div class="card"><div class="card-body">';
      for (let r = 0; r < (rows || 6); r++) {
        html += '<div class="flex gap-12 items-center" style="padding:9px 0">';
        for (let c = 0; c < (cols || 5); c++) {
          html += '<div class="skeleton sk-line" style="flex:1;margin:0"></div>';
        }
        html += "</div>";
      }
      return html + "</div></div>";
    },
    emptyState(opts) {
      const options = opts || {};
      return (
        '<div class="empty">' +
        '<div class="icon-wrap">' + UI.icon(options.icon || "inbox") + "</div>" +
        "<h4>" + UI.esc(options.title || "Nothing here yet") + "</h4>" +
        "<p>" + UI.esc(options.text || "") + "</p>" +
        (options.action ? '<div class="mt-12">' + options.action + "</div>" : "") +
        "</div>"
      );
    },
    errorState(message, retryId) {
      return (
        '<div class="error-box">' +
        UI.icon("alert-triangle") +
        "<div><b>Could not load data.</b><br>" +
        UI.esc(message || "Unexpected error") +
        "</div></div>" +
        (retryId ? '<div class="mt-12"><button class="btn btn-outline btn-sm" id="' + retryId + '">' + UI.icon("refresh-cw") + "Retry</button></div>" : "")
      );
    },

    debounce(fn, wait) {
      let handle = null;
      return function debounced(...args) {
        clearTimeout(handle);
        handle = setTimeout(() => fn.apply(this, args), wait || 300);
      };
    },

    /* ---------- charts ---------- */
    chartColors() {
      const css = getComputedStyle(document.documentElement);
      return {
        text: css.getPropertyValue("--muted").trim() || "#64748b",
        grid: css.getPropertyValue("--border").trim() || "#e2e8f0",
        surface: css.getPropertyValue("--surface").trim() || "#ffffff",
        heading: css.getPropertyValue("--heading").trim() || "#111827",
      };
    },
    chart(canvas, config) {
      if (!canvas) return null;
      if (!window.Chart) {
        const parent = canvas.parentElement;
        if (parent) {
          parent.innerHTML =
            '<div class="empty" style="padding:24px"><div class="icon-wrap">' + UI.icon("bar-chart-3") +
            "</div><h4>Charts library unavailable</h4><p>The Chart.js CDN could not load. Tables and metrics above still reflect live data.</p></div>";
          UI.refreshIcons();
        }
        return null;
      }
      const colors = UI.chartColors();
      window.Chart.defaults.font.family = "'Inter', sans-serif";
      window.Chart.defaults.font.size = 11.5;
      window.Chart.defaults.color = colors.text;

      const base = {
        responsive: true,
        maintainAspectRatio: false,
        interaction: { mode: "index", intersect: false },
        plugins: {
          legend: {
            display: config.legend !== false,
            position: "top",
            align: "end",
            labels: {
              usePointStyle: true,
              boxWidth: 7,
              boxHeight: 7,
              padding: 16,
              color: colors.text,
              font: { size: 11.5, weight: "600" },
            },
          },
          tooltip: {
            backgroundColor: colors.heading,
            titleFont: { size: 12, weight: "700" },
            bodyFont: { size: 12 },
            padding: 12,
            cornerRadius: 10,
            displayColors: true,
            boxPadding: 4,
          },
        },
      };
      if (config.type !== "doughnut" && config.type !== "pie" && config.type !== "polarArea") {
        base.scales = {
          x: {
            grid: { display: false },
            border: { display: false },
            ticks: { maxRotation: 0, autoSkipPadding: 14, color: colors.text },
          },
          y: {
            grid: { color: colors.grid, drawTicks: false },
            border: { display: false, dash: [0, 0] },
            ticks: { padding: 8, color: colors.text, maxTicksLimit: 6 },
            beginAtZero: true,
          },
        };
      }
      const options = Object.assign({}, base, config.options || {});
      if (config.options && config.options.plugins) {
        options.plugins = Object.assign({}, base.plugins, config.options.plugins);
        if (base.scales && config.options.scales) {
          options.scales = {
            x: Object.assign({}, base.scales.x, config.options.scales.x || {}),
            y: Object.assign({}, base.scales.y, config.options.scales.y || {}),
          };
        }
      }
      const existing = window.Chart.getChart ? window.Chart.getChart(canvas) : null;
      if (existing) existing.destroy();
      return new window.Chart(canvas, {
        type: config.type,
        data: config.data,
        options,
        plugins: config.plugins || [],
      });
    },

    moneyTicks(axis) {
      return function (value) {
        return UI.fmtMoney(value, { compact: true });
      };
    },

    downloadJSON(data, filename) {
      const blob = new Blob([JSON.stringify(data, null, 2)], { type: "application/json" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = filename;
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 3000);
    },
  };

  window.BizUI = UI;
})();
