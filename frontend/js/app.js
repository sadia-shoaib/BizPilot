/* BizPilot dashboard shell — routing, sidebar, topbar, notifications, search, assistant. */
(function () {
  "use strict";

  const Api = window.BizApi;
  const UI = window.BizUI;
  const Views = (window.BizViews = window.BizViews || {});

  const ROUTES = [
    { id: "overview", label: "Overview", icon: "layout-dashboard", roles: ["admin", "manager", "staff", "customer"], group: "Workspace", view: "overview" },
    { id: "sales", label: "Sales & Orders", icon: "shopping-cart", roles: ["admin", "manager", "staff"], group: "Workspace", view: "sales" },
    { id: "menu", label: "Menu", icon: "utensils-crossed", roles: ["admin", "manager", "staff", "customer"], group: "Workspace", view: "menu" },
    { id: "inventory", label: "Inventory", icon: "boxes", roles: ["admin", "manager", "staff"], group: "Workspace", view: "inventory" },
    { id: "procurement", label: "Procurement", icon: "clipboard-check", roles: ["admin", "manager"], group: "Operations", view: "procurement" },
    { id: "suppliers", label: "Suppliers", icon: "handshake", roles: ["admin", "manager"], group: "Operations", view: "suppliers" },
    { id: "finance", label: "Finance", icon: "wallet", roles: ["admin", "manager"], group: "Operations", view: "finance" },
    { id: "insights", label: "AI Insights", icon: "sparkles", roles: ["admin", "manager", "staff"], group: "Intelligence", view: "insights" },
    { id: "agents", label: "Agent Activity", icon: "bot", roles: ["admin", "manager"], group: "Intelligence", view: "agents" },
    { id: "reports", label: "Reports", icon: "file-bar-chart", roles: ["admin", "manager"], group: "Intelligence", view: "reports" },
    { id: "settings", label: "Settings", icon: "settings", roles: ["admin"], group: "Admin", view: "settings" },
    { id: "myorders", label: "My Orders", icon: "receipt-text", roles: ["customer"], group: "Workspace", view: "myorders" },
  ];

  const GROUP_ORDER = ["Workspace", "Operations", "Intelligence", "Admin"];

  const state = {
    user: null,
    aiStatus: null,
    systemInfo: null,
    settings: {},
    notifications: [],
    unread: 0,
    badges: {},
    chat: [],
    chatBusy: false,
    currentRoute: null,
    activeChartView: null,
  };

  const App = {
    state,
    routes: ROUTES,
    get role() {
      return state.user && state.user.role ? state.user.role.name : "customer";
    },
    roleIn(...roles) {
      return roles.includes(App.role);
    },
    get isAdmin() {
      return App.role === "admin";
    },
    get canManage() {
      return App.role === "admin" || App.role === "manager";
    },
    views: Views,
  };

  /* ============================= theme ============================= */
  function applyTheme(theme) {
    document.documentElement.setAttribute("data-theme", theme);
    localStorage.setItem("bizpilot.theme", theme);
    const btn = document.getElementById("themeToggle");
    if (btn) btn.innerHTML = UI.icon(theme === "dark" ? "sun" : "moon");
    UI.refreshIcons();
  }

  function initTheme() {
    const stored = localStorage.getItem("bizpilot.theme");
    const preferred = window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
    applyTheme(stored || preferred);
  }

  function toggleTheme() {
    const next = document.documentElement.getAttribute("data-theme") === "dark" ? "light" : "dark";
    applyTheme(next);
    if (state.currentRoute) renderRoute(state.currentRoute.slug, state.currentRoute.query, true);
  }

  /* ============================= boot ============================= */
  async function boot() {
    initTheme();
    if (!Api.isAuthenticated()) {
      window.location.replace("/login");
      return;
    }
    try {
      const me = await Api.get("/api/auth/me");
      state.user = me;
      const isCustomer = !me.role || me.role.name === "customer";
      const results = await Promise.all([
        Api.get("/api/ai/status"),
        isCustomer ? null : Api.get("/api/system/info").catch(() => null),
        isCustomer ? { settings: {} } : Api.get("/api/settings").catch(() => ({ settings: {} })),
      ]);
      state.aiStatus = results[0];
      state.systemInfo = results[1];
      state.settings = results[2].settings || {};
      Api.updateUser(state.user);
    } catch (err) {
      if (err.status === 401) return;
      document.getElementById("view").innerHTML =
        '<div class="card pad" style="max-width:560px;margin:60px auto">' +
        UI.errorState(err.message || "Unable to reach the BizPilot API.") +
        '<div class="mt-16"><button class="btn btn-primary" onclick="location.reload()">Reload</button></div></div>';
      return;
    }
    if (state.settings.currency && state.settings.currency !== "PKR") {
      const symbols = { USD: "$", EUR: "€", GBP: "£", AED: "AED ", SAR: "SAR ", INR: "₹" };
      UI.currencySymbol = symbols[state.settings.currency] || state.settings.currency + " ";
    }
    renderShell();
    bindGlobalShortcuts();
    bindAssistant();
    handleRoute();
    window.addEventListener("hashchange", handleRoute);
    refreshNotifications();
    refreshBadges();
    setInterval(refreshNotifications, 60000);
  }

  /* ============================= sidebar ============================= */
  function navBadge(routeId) {
    const count = state.badges[routeId] || 0;
    return count > 0 ? '<span class="nav-count" id="navBadge-' + routeId + '">' + count + "</span>" : '<span class="nav-count hidden" id="navBadge-' + routeId + '"></span>';
  }

  function renderSidebar() {
    const sidebar = document.getElementById("sidebar");
    const allowed = ROUTES.filter((route) => route.roles.includes(App.role));
    const groups = GROUP_ORDER.map((group) => {
      const links = allowed.filter((route) => route.group === group);
      if (!links.length) return "";
      return (
        '<div class="nav-label">' + group + "</div>" +
        links
          .map(
            (route) =>
              '<a class="nav-link" data-route="' + route.id + '" href="#/' + route.id + '">' +
              UI.icon(route.icon) +
              "<span>" + ((route.id === "overview" && App.role === "customer") ? "Home" : route.label) + "</span>" +
              (route.id === "procurement" || route.id === "inventory" ? navBadge(route.id) : "") +
              "</a>"
          )
          .join("")
      );
    }).join("");

    const demo = state.aiStatus && state.aiStatus.mode !== "live";
    sidebar.innerHTML =
      '<div class="sidebar-brand">' +
      '<div class="brand-logo">' + UI.icon("compass") + "</div>" +
      '<div><div class="brand-name">BizPilot</div><div class="brand-sub">Operations</div></div>' +
      "</div>" +
      '<div class="sidebar-scroll">' + groups + "</div>" +
      '<div class="sidebar-footer">' +
      '<div class="ai-status-pill' + (demo ? "" : " live") + '" id="aiStatusPill" role="button" tabindex="0">' +
      '<span class="dot"></span><span>' + (demo ? "Demo AI engine" : "Live AI enabled") + "</span>" +
      "<span>v1.0</span></div>" +
      "</div>";

    sidebar.querySelectorAll(".nav-link").forEach((link) => {
      link.addEventListener("click", () => closeSidebar());
    });
    const pill = document.getElementById("aiStatusPill");
    if (pill) pill.addEventListener("click", showAiStatus);
  }

  /* ============================= topbar ============================= */
  function renderTopbar() {
    const topbar = document.getElementById("topbar");
    const business = state.settings.business_name || "Campus Bites Canteen";
    topbar.innerHTML =
      '<button class="icon-btn menu-toggle" id="menuToggle" aria-label="Open menu">' + UI.icon("menu") + "</button>" +
      '<div class="topbar-title"><h1 id="topbarTitle">Overview</h1><div class="sub" id="topbarSub">' + UI.esc(state.user.full_name) + " · " + UI.titleCase(App.role) + "</div></div>" +
      '<div class="topbar-spacer"></div>' +
      '<button class="biz-select" id="bizSelect" title="Business">' +
      '<span class="biz-avatar">' + UI.initials(business) + "</span>" +
      '<span class="label">' + UI.esc(business) + "</span>" + UI.icon("chevron-down") +
      "</button>" +
      '<button class="search-pill" id="globalSearch" aria-label="Search">' + UI.icon("search") + "<span>Search orders, menu…</span><kbd>Ctrl K</kbd></button>" +
      '<button class="icon-btn" id="assistantBtn" title="AI assistant" aria-label="AI assistant">' + UI.icon("bot") + "</button>" +
      '<button class="icon-btn" id="themeToggle" title="Toggle theme">' + UI.icon("moon") + "</button>" +
      '<button class="icon-btn" id="bellBtn" title="Notifications" aria-label="Notifications">' + UI.icon("bell") +
      '<span class="count-badge hidden" id="bellCount">0</span><span class="notif-dot hidden" id="bellDot"></span></button>' +
      '<button class="avatar-btn" id="profileBtn">' +
      '<span class="avatar">' + UI.initials(state.user.full_name) + "</span>" +
      '<span class="who"><b>' + UI.esc(state.user.full_name) + "</b><span>" + UI.esc(state.user.role.name) + "</span></span>" +
      UI.icon("chevron-down") +
      "</button>";

    document.getElementById("menuToggle").addEventListener("click", openSidebar);
    document.getElementById("bizSelect").addEventListener("click", (event) => showBusinessMenu(event.currentTarget));
    document.getElementById("globalSearch").addEventListener("click", openSearch);
    document.getElementById("assistantBtn").addEventListener("click", openAssistant);
    document.getElementById("themeToggle").addEventListener("click", toggleTheme);
    document.getElementById("bellBtn").addEventListener("click", (event) => showNotifications(event.currentTarget));
    document.getElementById("profileBtn").addEventListener("click", (event) => showProfile(event.currentTarget));
    updateBell();
  }

  function renderShell() {
    renderSidebar();
    renderTopbar();
    UI.refreshIcons();
  }

  function openSidebar() {
    document.getElementById("sidebar").classList.add("open");
    document.getElementById("sidebarBackdrop").classList.add("show");
  }
  function closeSidebar() {
    document.getElementById("sidebar").classList.remove("open");
    document.getElementById("sidebarBackdrop").classList.remove("show");
  }

  /* ============================= routing ============================= */
  function parseHash() {
    const raw = window.location.hash.replace(/^#\/?/, "");
    const [slug, qs] = raw.split("?");
    return { slug: slug || "", query: new URLSearchParams(qs || "") };
  }

  function defaultRoute() {
    if (App.role === "customer") return "overview";
    if (App.role === "staff") return "sales";
    return "overview";
  }

  function handleRoute() {
    UI.closeModal();
    const { slug, query } = parseHash();
    renderRoute(slug, query);
  }

  function renderRoute(slug, query, force) {
    const allowed = ROUTES.filter((route) => route.roles.includes(App.role));
    let route = allowed.find((item) => item.id === slug);
    if (!route) {
      const fallback = defaultRoute();
      if (slug !== fallback) {
        window.location.hash = "#/" + fallback;
        return;
      }
      route = allowed.find((item) => item.id === fallback) || allowed[0];
    }
    if (!route) return;
    state.currentRoute = { slug: route.id, query };
    document.querySelectorAll(".nav-link").forEach((link) => {
      link.classList.toggle("active", link.dataset.route === route.id);
    });
    const titleEl = document.getElementById("topbarTitle");
    if (titleEl) titleEl.textContent = (route.id === "overview" && App.role === "customer") ? "Home" : route.label;
    const view = Views[route.view];
    const container = document.getElementById("view");
    if (!view) {
      container.innerHTML = UI.emptyState({ icon: "construction", title: "View not available", text: "This module has not been loaded." });
      UI.refreshIcons();
      return;
    }
    if (force) container.innerHTML = "";
    window.scrollTo({ top: 0 });
    try {
      const result = view.render(container, { query, route });
      if (result && typeof result.catch === "function") {
        result.catch((err) => {
          if (err && err.status === 401) return;
          container.innerHTML = UI.errorState(err && err.message);
          UI.refreshIcons();
        });
      }
    } catch (err) {
      container.innerHTML = UI.errorState(err && err.message);
    }
    UI.refreshIcons();
    closePopover();
  }

  function navigate(path) {
    const target = path.startsWith("#") ? path : "#/" + path.replace(/^\//, "");
    if (window.location.hash === target) {
      handleRoute();
    } else {
      window.location.hash = target;
    }
    closeSidebar();
  }

  App.navigate = navigate;
  App.reload = () => {
    if (state.currentRoute) renderRoute(state.currentRoute.slug, state.currentRoute.query, true);
  };

  /* ============================= notifications ============================= */
  async function refreshNotifications() {
    try {
      const data = await Api.get("/api/notifications", { limit: 30 });
      state.notifications = data.items || [];
      state.unread = data.unread || 0;
      updateBell();
      const panel = document.getElementById("notifPanelList");
      if (panel) renderNotificationList(panel);
    } catch (err) {
      /* notifications are non-critical */
    }
  }
  App.refreshNotifications = refreshNotifications;

  function updateBell() {
    const badge = document.getElementById("bellCount");
    const dot = document.getElementById("bellDot");
    if (!badge || !dot) return;
    if (state.unread > 0) {
      badge.textContent = state.unread > 9 ? "9+" : String(state.unread);
      badge.classList.remove("hidden");
      dot.classList.remove("hidden");
    } else {
      badge.classList.add("hidden");
      dot.classList.add("hidden");
    }
  }

  function renderNotificationList(container) {
    if (!state.notifications.length) {
      container.innerHTML = '<div class="popover-empty">No notifications yet.</div>';
      return;
    }
    container.innerHTML = state.notifications
      .map((item) => {
        const sev = item.severity === "danger" ? "danger" : item.severity === "warning" ? "warning" : item.severity === "success" ? "success" : "";
        const iconName = sev === "danger" ? "alert-octagon" : sev === "warning" ? "alert-triangle" : sev === "success" ? "check-circle-2" : "info";
        return (
          '<div class="notif-item' + (item.is_read ? "" : " unread") + '" data-id="' + item.id + '" data-link="' + UI.esc(item.link || "") + '">' +
          '<div class="n-icon ' + sev + '">' + UI.icon(iconName) + "</div>" +
          '<div class="n-body"><b>' + UI.esc(item.title) + "</b><p>" + UI.esc(item.message) + "</p>" +
          '<div class="n-time">' + UI.timeAgo(item.created_at) + "</div></div></div>"
        );
      })
      .join("");
    container.querySelectorAll(".notif-item").forEach((row) => {
      row.addEventListener("click", async () => {
        const id = row.dataset.id;
        const link = row.dataset.link;
        try {
          await Api.post("/api/notifications/" + id + "/read");
        } catch (err) {
          /* ignore */
        }
        refreshNotifications();
        closePopover();
        if (link) {
          const hashIndex = link.indexOf("#/");
          navigate(hashIndex >= 0 ? link.slice(hashIndex) : "#/overview");
        }
      });
    });
  }

  function showNotifications(trigger) {
    showPopover(
      trigger,
      '<div class="popover-head"><b>Notifications</b><button class="btn btn-ghost btn-sm" id="markAllRead">Mark all read</button></div>' +
        '<div class="popover-list" id="notifPanelList"></div>',
      { width: 380 }
    );
    const list = document.getElementById("notifPanelList");
    renderNotificationList(list);
    const markAll = document.getElementById("markAllRead");
    if (markAll) {
      markAll.addEventListener("click", async () => {
        try {
          await Api.post("/api/notifications/read-all");
          UI.toast("All notifications marked as read.", "success");
        } catch (err) {
          UI.toastError(err);
        }
        refreshNotifications();
      });
    }
  }

  function showProfile(trigger) {
    showPopover(
      trigger,
      '<div class="profile-head"><span class="avatar lg">' + UI.initials(state.user.full_name) + "</span>" +
        "<div><b>" + UI.esc(state.user.full_name) + "</b><span>" + UI.esc(state.user.email) + " · " + UI.titleCase(App.role) + "</span></div></div>" +
        '<div style="padding:6px 0">' +
        '<div class="menu-item" data-action="assistant">' + UI.icon("bot") + "Ask the AI assistant</div>" +
        (App.isAdmin ? '<div class="menu-item" data-action="settings">' + UI.icon("settings") + "Workspace settings</div>" : "") +
        '<div class="menu-item" data-action="docs">' + UI.icon("book-open") + "API documentation</div>" +
        '<div class="menu-sep"></div>' +
        '<div class="menu-item danger" data-action="logout">' + UI.icon("log-out") + "Sign out</div>" +
        "</div>",
      { width: 280 }
    );
    document.querySelectorAll(".profile-panel .menu-item").forEach((item) => {
      item.addEventListener("click", async () => {
        const action = item.dataset.action;
        closePopover();
        if (action === "assistant") openAssistant();
        else if (action === "settings") navigate("settings");
        else if (action === "docs") window.open("/api/docs", "_blank");
        else if (action === "logout") {
          try {
            await Api.post("/api/auth/logout");
          } catch (err) {
            /* ignore */
          }
          Api.clearSession();
          window.location.replace("/login");
        }
      });
    });
  }

  function showBusinessMenu(trigger) {
    const business = state.settings.business_name || "Campus Bites Canteen";
    showPopover(
      trigger,
      '<div class="popover-head"><b>Business</b><span class="chip chip-teal">Active</span></div>' +
        '<div style="padding:8px 0">' +
        '<div class="menu-item">' + UI.icon("store") + UI.esc(business) + '<span class="chip chip-green" style="margin-left:auto">Current</span></div>' +
        '<div class="menu-item" data-action="add">' + UI.icon("plus-circle") + "Add another location" + '<span class="chip chip-amber" style="margin-left:auto">Demo</span></div>' +
        "</div>" +
        '<div style="padding:4px 16px 14px;font-size:11.5px;color:var(--muted)">The demo workspace serves one canteen. Multi-location switching ships with the hosted edition.</div>',
      { width: 320 }
    );
    const add = document.querySelector('.profile-panel [data-action="add"], .popover-panel [data-action="add"]');
    if (add) {
      add.addEventListener("click", () => {
        closePopover();
        UI.toast("Multi-location support is part of the hosted BizPilot edition.", "info");
      });
    }
  }

  function showAiStatus() {
    const status = state.aiStatus || {};
    const demo = status.mode !== "live";
    UI.openModal({
      title: "AI engine status",
      subtitle: "How BizPilot is generating insights right now",
      body:
        '<div class="stack">' +
        '<div class="flex items-center gap-12 wrap">' +
        (demo ? '<span class="badge-demo">Demo engine</span>' : '<span class="badge-live">Live LLM</span>') +
        '<span class="chip chip-outline">Provider: ' + UI.esc(status.provider || "demo") + "</span>" +
        '<span class="chip chip-outline">Model: ' + UI.esc(status.model || "rule-based") + "</span></div>" +
        '<p style="font-size:13px;color:var(--muted)">' + UI.esc(status.note || "") + "</p>" +
        '<div class="rec-action-box" style="font-size:12.5px">' +
        "<b>Authorized tools:</b> " +
        Object.entries(status.available_tools || {})
          .map(([channel, count]) => UI.esc(channel) + " channel — " + count + " tools")
          .join(" · ") +
        "</div>" +
        '<p class="tiny muted">Every AI answer is grounded in workspace data through whitelisted backend tools. Live mode activates automatically when an OpenAI or Gemini API key is configured in the server environment.</p>' +
        "</div>",
      footer: '<button class="btn btn-outline" data-role="close-btn">Close</button>',
    });
    const btn = document.querySelector('#modalRoot [data-role="close-btn"]');
    if (btn) btn.addEventListener("click", UI.closeModal);
  }

  /* ============================= popovers ============================= */
  function showPopover(trigger, html, opts) {
    const layer = document.getElementById("dropdownLayer");
    const options = opts || {};
    layer.innerHTML = '<div class="popover-panel profile-panel" style="width:' + (options.width || 340) + 'px">' + html + "</div>";
    layer.classList.add("show");
    const panel = layer.querySelector(".popover-panel");
    const rect = trigger.getBoundingClientRect();
    panel.style.top = Math.min(rect.bottom + 8, window.innerHeight - 120) + "px";
    if (options.alignLeft) {
      panel.style.left = Math.max(12, Math.min(rect.left, window.innerWidth - (options.width || 340) - 16)) + "px";
      panel.style.right = "auto";
    } else {
      const width = options.width || 340;
      panel.style.left = Math.max(12, Math.min(rect.right - width, window.innerWidth - width - 16)) + "px";
      panel.style.right = "auto";
    }
    UI.refreshIcons();
    layer.addEventListener("click", (event) => {
      if (!panel.contains(event.target)) closePopover();
    });
  }

  function closePopover() {
    const layer = document.getElementById("dropdownLayer");
    if (!layer) return;
    layer.classList.remove("show");
    layer.innerHTML = "";
  }
  App.closePopover = closePopover;

  /* ============================= global search ============================= */
  function openSearch() {
    const modal = UI.openModal({
      title: "Search BizPilot",
      subtitle: "Find menu items and orders across the workspace",
      size: "lg",
      body:
        '<div class="search-field mb-16">' + UI.icon("search") +
        '<input class="input" id="searchInput" placeholder="Type at least 2 characters…" autocomplete="off" autofocus></div>' +
        '<div id="searchResults">' + UI.emptyState({ icon: "search", title: "Start typing", text: "Search menu products or order numbers." }) + "</div>",
      footer: '<span class="tiny muted">Search hits the live database via protected API queries.</span>',
    });
    const input = document.getElementById("searchInput");
    const results = document.getElementById("searchResults");
    const run = UI.debounce(async () => {
      const q = input.value.trim();
      if (q.length < 2) {
        results.innerHTML = UI.emptyState({ icon: "search", title: "Start typing", text: "Search menu products or order numbers." });
        UI.refreshIcons();
        return;
      }
      results.innerHTML = '<div class="skeleton sk-line w60"></div><div class="skeleton sk-line w80"></div>';
      try {
        const [products, orders] = await Promise.all([
          Api.get("/api/menu/products", { search: q }).catch(() => []),
          Api.get("/api/orders", { search: q, page_size: 5 }).catch(() => ({ items: [] })),
        ]);
        let html = "";
        if (products && products.length) {
          html += '<div class="nav-label" style="padding-left:0">Menu items</div>';
          html += products
            .slice(0, 5)
            .map(
              (p) =>
                '<div class="menu-item search-result" data-kind="product">' + UI.icon("utensils") +
                "<span><b>" + UI.esc(p.name) + "</b> <span class='muted small'>· " + UI.fmtMoney(p.price) + "</span></span>" +
                '<span class="chip ' + (p.is_available ? "chip-green" : "chip-red") + '" style="margin-left:auto">' + (p.is_available ? "Available" : "Unavailable") + "</span></div>"
            )
            .join("");
        }
        const orderItems = (orders && orders.items) || [];
        if (orderItems.length) {
          html += '<div class="nav-label" style="padding-left:0">Orders</div>';
          html += orderItems
            .map(
              (o) =>
                '<div class="menu-item search-result" data-kind="order" data-status="' + UI.esc(o.status) + '">' + UI.icon("receipt-text") +
                "<span><b>" + UI.esc(o.order_number) + "</b> <span class='muted small'>· " + UI.esc(o.customer_name) + " · " + UI.fmtMoney(o.total) + "</span></span>" +
                UI.chip(o.status, "small") + "</div>"
            )
            .join("");
        }
        if (!html) {
          html = UI.emptyState({ icon: "search-x", title: "No matches", text: 'Nothing found for "' + q + '".' });
        }
        results.innerHTML = html;
        UI.refreshIcons();
        results.querySelectorAll('.search-result[data-kind="product"]').forEach((row) => {
          row.addEventListener("click", () => {
            UI.closeModal();
            navigate("menu");
          });
        });
        results.querySelectorAll('.search-result[data-kind="order"]').forEach((row) => {
          row.addEventListener("click", () => {
            UI.closeModal();
            if (App.role === "customer") navigate("myorders");
            else navigate("sales?search=" + encodeURIComponent(q));
          });
        });
      } catch (err) {
        results.innerHTML = UI.errorState(err.message);
        UI.refreshIcons();
      }
    }, 280);
    input.addEventListener("input", run);
    setTimeout(() => input.focus(), 60);
  }

  function bindGlobalShortcuts() {
    document.addEventListener("keydown", (event) => {
      const tag = (event.target.tagName || "").toLowerCase();
      const typing = tag === "input" || tag === "textarea" || tag === "select" || event.target.isContentEditable;
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        openSearch();
      } else if (event.key === "Escape") {
        closePopover();
      } else if (event.key === "/" && !typing) {
        event.preventDefault();
        openSearch();
      }
    });
    const backdrop = document.getElementById("sidebarBackdrop");
    if (backdrop) backdrop.addEventListener("click", closeSidebar);
  }

  /* ============================= badges ============================= */
  async function refreshBadges() {
    if (!App.canManage) return;
    try {
      const summary = await Api.get("/api/dashboard/summary");
      state.badges.procurement = summary.pending_approvals || 0;
      state.badges.inventory = summary.low_stock_count || 0;
      updateNavBadge("procurement");
      updateNavBadge("inventory");
    } catch (err) {
      /* silent */
    }
  }
  App.refreshBadges = refreshBadges;

  function updateNavBadge(routeId) {
    const el = document.getElementById("navBadge-" + routeId);
    if (!el) return;
    const count = state.badges[routeId] || 0;
    el.textContent = count;
    el.classList.toggle("hidden", count <= 0);
  }

  /* ============================= assistant ============================= */
  const ASSISTANT_GREETINGS = {
    admin: () =>
      "Hi " + state.user.full_name.split(" ")[0] + " — I'm your operations copilot. Ask me about demand, stock risks, suppliers or finances. Every answer is computed from your live workspace data.",
    manager: () =>
      "Hello " + state.user.full_name.split(" ")[0] + " — I'm watching sales, stock and procurement for you. What would you like to check?",
    staff: () =>
      "Hey " + state.user.full_name.split(" ")[0] + " — ask me about menu availability, sales today or which ingredients are running low.",
    customer: () =>
      "Hi! I'm the canteen assistant. Ask me what's on the menu, what's available right now, or check the status of your order.",
  };

  const SUGGESTIONS = {
    admin: ["What should we prepare tomorrow?", "Which ingredients will run out this week?", "Summarise finances for the last 7 days", "Which supplier is cheapest for chicken?"],
    manager: ["What should we prepare tomorrow?", "Any low-stock ingredients?", "Which orders are still open?", "Compare suppliers for rice"],
    staff: ["What's low on stock today?", "How many orders did we complete today?", "Is everything on the menu available?"],
    customer: ["What's on the menu today?", "What is available right now?", "What's the status of my last order?", "Suggest a light lunch under Rs 300"],
  };

  function bindAssistant() {
    const drawer = document.getElementById("assistantDrawer");
    const backdrop = document.getElementById("drawerBackdrop");
    document.getElementById("assistantClose").addEventListener("click", closeAssistant);
    backdrop.addEventListener("click", closeAssistant);
    document.getElementById("chatForm").addEventListener("submit", (event) => {
      event.preventDefault();
      sendChat();
    });
    const input = document.getElementById("chatInput");
    input.addEventListener("keydown", (event) => {
      if (event.key === "Enter" && !event.shiftKey) {
        event.preventDefault();
        sendChat();
      }
    });
    input.addEventListener("input", () => {
      input.style.height = "auto";
      input.style.height = Math.min(input.scrollHeight, 120) + "px";
    });
    try {
      state.chat = JSON.parse(localStorage.getItem("bizpilot.chat") || "[]");
    } catch (err) {
      state.chat = [];
    }
    if (!state.chat.length) {
      const greet = ASSISTANT_GREETINGS[App.role] || ASSISTANT_GREETINGS.manager;
      state.chat = [{ role: "assistant", content: greet(), suggestions: SUGGESTIONS[App.role] || SUGGESTIONS.manager }];
    }
  }

  function openAssistant() {
    document.getElementById("assistantDrawer").classList.add("open");
    document.getElementById("drawerBackdrop").classList.add("show");
    renderChat();
    UI.refreshIcons();
    setTimeout(() => document.getElementById("chatInput").focus(), 250);
  }
  function closeAssistant() {
    document.getElementById("assistantDrawer").classList.remove("open");
    document.getElementById("drawerBackdrop").classList.remove("show");
  }
  App.openAssistant = openAssistant;

  function renderChat() {
    const body = document.getElementById("chatBody");
    const modeBadge = document.getElementById("assistantMode");
    if (modeBadge) {
      const demo = !state.aiStatus || state.aiStatus.mode !== "live";
      modeBadge.className = demo ? "badge-demo" : "badge-live";
      modeBadge.textContent = demo ? "Demo engine" : "Live AI";
    }
    body.innerHTML = state.chat
      .map((msg) => {
        if (msg.role === "user") {
          return '<div class="msg user"><div class="bubble">' + UI.esc(msg.content) + "</div></div>";
        }
        const tools = (msg.tools || [])
          .map((tool) => '<span class="tool-chip">' + UI.icon("wrench") + UI.esc(tool.tool) + "</span>")
          .join("");
        return (
          '<div class="msg assistant"><div class="msg-avatar">' + UI.icon("bot") + "</div>" +
          '<div><div class="bubble">' + UI.esc(msg.content) +
          (tools ? '<div class="msg-tools">' + tools + "</div>" : "") +
          (msg.disclaimer ? '<div class="msg-disclaimer">' + UI.esc(msg.disclaimer) + "</div>" : "") +
          "</div></div></div>"
        );
      })
      .join("");
    if (state.chatBusy) {
      body.innerHTML +=
        '<div class="msg assistant" id="typingMsg"><div class="msg-avatar">' + UI.icon("bot") +
        '</div><div class="bubble"><span class="typing"><span></span><span></span><span></span></span></div></div>';
    }
    body.scrollTop = body.scrollHeight;
    const lastAssistant = [...state.chat].reverse().find((msg) => msg.role === "assistant");
    const sugBox = document.getElementById("chatSuggestions");
    const suggestions = (lastAssistant && lastAssistant.suggestions) || SUGGESTIONS[App.role] || [];
    sugBox.innerHTML = suggestions
      .slice(0, 4)
      .map((text) => '<button class="suggestion-chip" type="button">' + UI.esc(text) + "</button>")
      .join("");
    sugBox.querySelectorAll(".suggestion-chip").forEach((chip) => {
      chip.addEventListener("click", () => {
        document.getElementById("chatInput").value = chip.textContent;
        sendChat();
      });
    });
    persistChat();
    UI.refreshIcons();
  }

  function persistChat() {
    try {
      const slim = state.chat.slice(-16).map((msg) => ({
        role: msg.role,
        content: msg.content,
        tools: msg.tools,
        disclaimer: msg.disclaimer,
        suggestions: msg.suggestions,
      }));
      localStorage.setItem("bizpilot.chat", JSON.stringify(slim));
    } catch (err) {
      /* storage full — ignore */
    }
  }

  async function sendChat() {
    if (state.chatBusy) return;
    const input = document.getElementById("chatInput");
    const message = input.value.trim();
    if (!message) return;
    input.value = "";
    input.style.height = "auto";
    state.chat.push({ role: "user", content: message });
    state.chatBusy = true;
    renderChat();
    const sendBtn = document.getElementById("chatSend");
    sendBtn.disabled = true;
    try {
      const history = state.chat
        .filter((msg) => msg.role === "user" || msg.role === "assistant")
        .slice(0, -1)
        .slice(-10)
        .map((msg) => ({ role: msg.role, content: msg.content }));
      const response = await Api.post("/api/ai/chat", { message, history });
      state.chat.push({
        role: "assistant",
        content: response.reply,
        tools: response.tools_used || [],
        disclaimer: response.disclaimer,
        suggestions: response.suggestions || [],
      });
    } catch (err) {
      state.chat.push({
        role: "assistant",
        content: "I couldn't answer that just now: " + (err.message || "unknown error") + ". Please try again.",
      });
      UI.toastError(err);
    } finally {
      state.chatBusy = false;
      sendBtn.disabled = false;
      renderChat();
    }
  }

  /* ============================= startup ============================= */
  document.addEventListener("DOMContentLoaded", () => {
    boot();
  });

  window.BizApp = App;
})();
