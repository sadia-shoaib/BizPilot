/* Settings — business profile, AI status, team accounts and demo reset. */
(function () {
  "use strict";
  const Api = window.BizApi;
  const UI = window.BizUI;
  const App = window.BizApp;

  const CURRENCIES = ["PKR", "USD", "EUR", "GBP", "INR", "AED", "SAR"];
  const ROLES = ["admin", "manager", "staff", "customer"];

  const settingsView = {
    async render(el) {
      const isAdmin = App.isAdmin;
      let settings = {};
      let users = [];
      let requests = [];

      el.innerHTML =
        '<div class="page-head"><div><h2>Settings</h2>' +
        '<div class="sub">Business profile, AI configuration visibility and team access.</div></div></div>' +
        '<div class="grid grid-2-1">' +
        '<section class="card"><div class="card-head"><div><h3>Business profile</h3><div class="sub">Shown across the dashboard, invoices and reports</div></div>' +
        (isAdmin ? '<button class="btn btn-primary btn-sm" id="saveSettings">' + UI.icon("save") + "Save changes</button>" : '<span class=\"chip chip-outline\">Admin only</span>') +
        '</div><div class="card-body" id="bizForm">' + UI.skeletonTable(4) + "</div></section>" +
        '<section class="card"><div class="card-head"><div><h3>AI &amp; system</h3><div class="sub">What is powering this instance</div></div></div>' +
        '<div class="card-body" id="sysBox">' + UI.skeletonCards(2, 80) + "</div></section>" +
        "</div>" +
        '<section class="card mt-16" id="teamCard" style="display:none"><div class="card-head"><div><h3>Team access</h3><div class="sub">Role-based permissions enforced by the API</div></div>' +
        (isAdmin ? '<button class="btn btn-outline btn-sm" id="addUser">' + UI.icon("user-plus") + "Add user</button>" : "") +
        '</div><div id="teamTable"></div></section>' +
        (isAdmin
          ? '<section class="card mt-16" id="requestsCard" style="display:none"><div class="card-head"><div><h3>Account requests</h3>' +
            '<div class="sub">New staff sign-ups wait here until you approve them</div></div>' +
            '<span class="chip chip-amber" id="requestCount"></span></div><div id="requestsBox"></div></section>'
          : "") +
        (isAdmin
          ? '<section class="card mt-16" style="border-color:rgba(220,38,38,.35)"><div class="card-head"><div><h3 style="color:var(--red)">Danger zone</h3>' +
            '<div class="sub">Wipe all data and reseed the deterministic demo dataset</div></div>' +
            '<button class="btn btn-outline btn-sm" id="resetDemo" style="color:var(--red);border-color:rgba(220,38,38,.4)">' + UI.icon("rotate-ccw") + "Reset demo data</button></div>" +
            '<div class="card-body"><p class="small" style="color:var(--muted)">This drops every table — orders, inventory, purchase orders, expenses, users — and recreates the seeded canteen. You will be signed out. The demo credentials are restored.</p></div></section>'
          : "");

      UI.refreshIcons();

      async function load() {
        const results = await Promise.all([
          Api.get("/api/settings"),
          Api.get("/api/system/info"),
          isAdmin || App.role === "manager" ? Api.get("/api/users") : Promise.resolve([]),
          isAdmin ? Api.get("/api/users/account-requests") : Promise.resolve([]),
        ]);
        settings = results[0].settings || {};
        users = results[2] || [];
        requests = results[3] || [];
        renderForm();
        renderSystem(results[1]);
        if (isAdmin || App.role === "manager") {
          document.getElementById("teamCard").style.display = "block";
          renderTeam();
        }
        if (isAdmin) renderRequests();
      }

      function renderRequests() {
        const card = document.getElementById("requestsCard");
        const box = document.getElementById("requestsBox");
        if (!card || !box) return;
        card.style.display = "block";
        document.getElementById("requestCount").textContent = requests.length
          ? requests.length + " pending"
          : "None pending";
        if (!requests.length) {
          box.innerHTML = UI.emptyState({
            icon: "inbox",
            title: "No pending requests",
            text: "New customer sign-ups will appear here for your approval.",
          });
          UI.refreshIcons();
          return;
        }
        box.innerHTML =
          '<div class="card-body" style="display:flex;flex-direction:column;gap:10px">' +
          requests
            .map(
              (req) =>
                '<div class="request-row"><span class="avatar">' + UI.esc(UI.initials(req.full_name)) + "</span>" +
                '<div class="request-body"><div class="cell-main">' + UI.esc(req.full_name) + "</div>" +
                '<div class="tiny muted">' + UI.esc(req.email) + (req.phone ? " · " + UI.esc(req.phone) : "") +
                " · requested " + UI.timeAgo(req.created_at) + "</div></div>" +
                '<div class="flex gap-8">' +
                '<button class="btn btn-primary btn-sm" data-approve="' + req.id + '">' + UI.icon("check") + "Approve</button>" +
                '<button class="btn btn-ghost btn-sm" data-decline="' + req.id + '" style="color:var(--red)">' + UI.icon("x") + "Decline</button>" +
                "</div></div>"
            )
            .join("") +
          "</div>";
        UI.refreshIcons();

        box.querySelectorAll("[data-approve]").forEach((btn) =>
          btn.addEventListener("click", async () => {
            const req = requests.find((r) => String(r.id) === btn.dataset.approve);
            if (!req) return;
            btn.disabled = true;
            try {
              await Api.post("/api/users/account-requests/" + req.id + "/decision", { action: "approve" });
              UI.toast(req.full_name + " approved — they can sign in now.", "success");
              await load();
            } catch (err) {
              UI.toastError(err);
              btn.disabled = false;
            }
          })
        );
        box.querySelectorAll("[data-decline]").forEach((btn) =>
          btn.addEventListener("click", async () => {
            const req = requests.find((r) => String(r.id) === btn.dataset.decline);
            if (!req) return;
            const ok = await UI.confirm({
              title: "Decline " + req.full_name + "?",
              text: "They will not be able to sign in. You can reactivate the account later from Team access.",
              danger: true,
              confirmText: "Decline request",
            });
            if (!ok) return;
            btn.disabled = true;
            try {
              await Api.post("/api/users/account-requests/" + req.id + "/decision", { action: "decline" });
              UI.toast("Request from " + req.full_name + " declined.", "success");
              await load();
            } catch (err) {
              UI.toastError(err);
              btn.disabled = false;
            }
          })
        );
      }

      function renderForm() {
        const disabled = isAdmin ? "" : " disabled";
        document.getElementById("bizForm").innerHTML =
          '<div class="form-grid">' +
          field("Business name", '<input class="input" id="setName" value="' + UI.esc(settings.business_name || "") + '"' + disabled + ">") +
          field("Business type", '<input class="input" id="setType" value="' + UI.esc(settings.business_type || "") + '"' + disabled + ">") +
          field(
            "Currency",
            '<select class="select" id="setCurrency"' + disabled + ">" +
              CURRENCIES.map((c) => '<option' + (settings.currency === c ? " selected" : "") + ">" + c + "</option>").join("") +
              "</select>"
          ) +
          field("Timezone", '<input class="input" id="setTimezone" value="' + UI.esc(settings.timezone || "") + '"' + disabled + ">") +
          field("Opening hours", '<input class="input" id="setHours" value="' + UI.esc(settings.opening_hours || "") + '"' + disabled + ">") +
          field("Phone", '<input class="input" id="setPhone" value="' + UI.esc(settings.phone || "") + '"' + disabled + ">") +
          '<div class="field span-2">' + '<label>Address</label><input class="input" id="setAddress" value="' + UI.esc(settings.address || "") + '"' + disabled + "></div>" +
          '<div class="field span-2"><label class="check-row"><input type="checkbox" id="setAutoForecast"' + (settings.ai_auto_forecast === "true" ? " checked" : "") + disabled + "> Generate demand forecasts automatically on schedule</label></div>" +
          "</div>";
        UI.refreshIcons();
        const save = document.getElementById("saveSettings");
        if (save) save.addEventListener("click", saveSettings);
      }

      function renderSystem(info) {
        const status = App.state.aiStatus || {};
        const counts = info.counts || {};
        document.getElementById("sysBox").innerHTML =
          '<div class="flex items-center justify-between gap-12 mb-16">' +
          '<div><span class="tiny muted">AI mode</span><div class="mt-8">' +
          (status.mode === "live"
            ? '<span class="badge-live">' + UI.icon("zap") + "Live model</span>"
            : '<span class="badge-demo">' + UI.icon("cpu") + "Demo intelligence (simulated)</span>") +
          "</div></div>" +
          '<div style="text-align:right"><span class="tiny muted">Provider</span><div class="small strong">' + UI.esc(status.provider || info.llm_provider || "—") + "</div></div></div>" +
          (status.mode === "live"
            ? '<p class="tiny muted mb-16">Requests are sent to ' + UI.esc(status.provider || "the configured LLM") + " using environment-supplied credentials. No keys are stored in the frontend.</p>"
            : '<p class="tiny muted mb-16">No API key is configured, so agent decisions come from a deterministic rule engine. The UI labels every simulated response — nothing is presented as live model output.</p>') +
          '<div class="grid grid-2" style="gap:10px">' +
          miniStat("Products", counts.products) +
          miniStat("Ingredients", counts.ingredients) +
          miniStat("Orders", counts.orders) +
          miniStat("Open insights", counts.recommendations_open) +
          "</div>" +
          '<div class="flex gap-8 wrap mt-16"><span class="chip chip-outline">' + UI.esc(info.app) + "</span>" +
          '<span class="chip chip-outline">' + UI.esc(info.environment) + "</span>" +
          (status.model ? '<span class="chip chip-outline">model: ' + UI.esc(status.model) + "</span>" : "") + "</div>";
        UI.refreshIcons();
      }

      async function saveSettings() {
        const payload = {
          business_name: document.getElementById("setName").value.trim(),
          business_type: document.getElementById("setType").value.trim(),
          currency: document.getElementById("setCurrency").value,
          timezone: document.getElementById("setTimezone").value.trim(),
          opening_hours: document.getElementById("setHours").value.trim(),
          phone: document.getElementById("setPhone").value.trim(),
          address: document.getElementById("setAddress").value.trim(),
          ai_auto_forecast: document.getElementById("setAutoForecast").checked ? "true" : "false",
        };
        if (!payload.business_name) {
          UI.toast("Business name is required.", "warning");
          return;
        }
        try {
          const result = await Api.put("/api/settings", { values: payload });
          settings = result.settings || payload;
          App.state.settings = settings;
          const symbols = { PKR: "Rs ", USD: "$ ", EUR: "€ ", GBP: "£ ", INR: "₹ ", AED: "AED ", SAR: "SAR " };
          UI.currencySymbol = symbols[settings.currency] || settings.currency + " ";
          UI.toast("Settings saved — currency symbol updated to " + UI.currencySymbol.trim() + ".", "success");
          const header = document.querySelector("#bizSelect .label");
          if (header) header.textContent = settings.business_name;
        } catch (err) {
          UI.toastError(err);
        }
      }

      function renderTeam() {
        const box = document.getElementById("teamTable");
        if (!users.length) {
          box.innerHTML = UI.emptyState({ icon: "users", title: "No users", text: "Add the first team account." });
          UI.refreshIcons();
          return;
        }
        const pendingIds = new Set(requests.map((r) => r.user_id));
        box.innerHTML =
          '<div class="table-wrap"><table class="bp compact"><thead><tr><th>Member</th><th>Role</th><th>Status</th><th>Last login</th>' +
          (isAdmin ? "<th style=\"width:90px\"></th>" : "") +
          "</tr></thead><tbody>" +
          users
            .map(
              (user) =>
                "<tr><td><div class=\"flex items-center gap-10\"><span class=\"avatar\">" + UI.esc(UI.initials(user.full_name)) + "</span>" +
                "<div><div class=\"cell-main\">" + UI.esc(user.full_name) + "</div><div class=\"tiny muted\">" + UI.esc(user.email) + "</div></div></div></td>" +
                '<td><span class="chip ' + (user.role.name === "admin" ? "chip-red" : user.role.name === "manager" ? "chip-blue" : user.role.name === "staff" ? "chip-teal" : "chip-gray") + '">' + UI.esc(UI.titleCase(user.role.name)) + "</span></td>" +
                "<td>" + (pendingIds.has(user.id)
                  ? '<span class="chip chip-amber chip-dot">Pending approval</span>'
                  : user.is_active
                    ? '<span class="chip chip-green chip-dot">Active</span>'
                    : '<span class="chip chip-red chip-dot">Deactivated</span>') + "</td>" +
                '<td class="tiny muted">' + (user.last_login_at ? UI.timeAgo(user.last_login_at) : "Never") + "</td>" +
                (isAdmin
                  ? '<td><div class="flex gap-4"><button class="btn btn-ghost btn-sm" data-uedit="' + user.id + '" title="Edit">' + UI.icon("pencil") + "</button>" +
                    (user.id !== App.state.user.id
                      ? '<button class="btn btn-ghost btn-sm" data-utoggle="' + user.id + '" title="' + (user.is_active ? "Deactivate" : "Reactivate") + '" style="color:' + (user.is_active ? "var(--red)" : "var(--green)") + '">' + UI.icon(user.is_active ? "user-x" : "user-check") + "</button>"
                      : "") +
                    "</div></td>"
                  : "") +
                "</tr>"
            )
            .join("") +
          "</tbody></table></div>";
        UI.refreshIcons();
        box.querySelectorAll("[data-uedit]").forEach((btn) =>
          btn.addEventListener("click", () => openUserModal(users.find((u) => String(u.id) === btn.dataset.uedit)))
        );
        box.querySelectorAll("[data-utoggle]").forEach((btn) =>
          btn.addEventListener("click", async () => {
            const user = users.find((u) => String(u.id) === btn.dataset.utoggle);
            const deactivating = user.is_active;
            const ok = await UI.confirm({
              title: (deactivating ? "Deactivate " : "Reactivate ") + user.full_name + "?",
              text: deactivating ? "They will be signed out and unable to log in." : "They will be able to log in again.",
              danger: deactivating,
              confirmText: deactivating ? "Deactivate" : "Reactivate",
            });
            if (!ok) return;
            try {
              if (deactivating) await Api.del("/api/users/" + user.id);
              else await Api.patch("/api/users/" + user.id, { is_active: true });
              UI.toast(user.full_name + (deactivating ? " deactivated." : " reactivated."), "success");
              await load();
            } catch (err) {
              UI.toastError(err);
            }
          })
        );
      }

      function openUserModal(user) {
        const editing = Boolean(user);
        UI.openModal({
          title: editing ? "Edit " + user.full_name : "Add team member",
          subtitle: "Roles control what each person can see and approve",
          size: "lg",
          body:
            '<div class="form-grid">' +
            field("Full name", '<input class="input" id="ufName" value="' + UI.esc(user ? user.full_name : "") + '">') +
            field("Email", '<input class="input" id="ufEmail" type="email" value="' + UI.esc(user ? user.email : "") + '"' + (editing ? " disabled" : "") + ">") +
            field("Role", '<select class="select" id="ufRole">' + ROLES.map((r) => '<option value="' + r + '"' + (user && user.role.name === r ? " selected" : "") + ">" + UI.titleCase(r) + "</option>").join("") + "</select>") +
            field("Phone", '<input class="input" id="ufPhone" value="' + UI.esc(user && user.phone ? user.phone : "") + '">') +
            '<div class="field span-2"><label>' + (editing ? "New password (leave blank to keep current)" : "Password (min 8 characters)") + '</label><input class="input" id="ufPassword" type="password" autocomplete="new-password"></div>' +
            "</div>",
          footer: '<button class="btn btn-outline" data-role="cancel">Cancel</button><button class="btn btn-primary" data-role="save">' + (editing ? "Save user" : "Create user") + "</button>",
        });
        document.querySelector('#modalRoot [data-role="cancel"]').addEventListener("click", UI.closeModal);
        document.querySelector('#modalRoot [data-role="save"]').addEventListener("click", async () => {
          const fullName = document.getElementById("ufName").value.trim();
          const password = document.getElementById("ufPassword").value;
          if (!fullName) {
            UI.toast("Full name is required.", "warning");
            return;
          }
          try {
            if (editing) {
              const payload = {
                full_name: fullName,
                phone: document.getElementById("ufPhone").value.trim(),
                role: document.getElementById("ufRole").value,
              };
              if (password) payload.password = password;
              await Api.patch("/api/users/" + user.id, payload);
            } else {
              await Api.post("/api/users", {
                full_name: fullName,
                email: document.getElementById("ufEmail").value.trim(),
                password,
                role: document.getElementById("ufRole").value,
                phone: document.getElementById("ufPhone").value.trim() || null,
              });
            }
            UI.closeModal();
            UI.toast(editing ? "User updated." : "User created.", "success");
            await load();
          } catch (err) {
            UI.toastError(err);
          }
        });
      }

      const addUser = document.getElementById("addUser");
      if (addUser) addUser.addEventListener("click", () => openUserModal(null));

      const resetBtn = document.getElementById("resetDemo");
      if (resetBtn)
        resetBtn.addEventListener("click", async () => {
          const ok = await UI.confirm({
            title: "Reset the entire demo?",
            text: "All tables are dropped and reseeded. Everyone is signed out. This cannot be undone.",
            danger: true,
            confirmText: "Reset demo data",
          });
          if (!ok) return;
          try {
            resetBtn.disabled = true;
            await Api.post("/api/admin/reset-demo", { confirm: true });
            UI.toast("Demo data reset. Please sign in again.", "success");
            Api.clearSession();
            setTimeout(() => (window.location.href = "/login?reset=1"), 900);
          } catch (err) {
            resetBtn.disabled = false;
            UI.toastError(err);
          }
        });

      await load();
    },
  };

  function field(label, control) {
    return '<div class="field"><label>' + label + "</label>" + control + "</div>";
  }
  function miniStat(label, value) {
    return '<div class="card" style="padding:12px 14px;background:var(--surface-2)"><span class="tiny muted">' + label + '</span><div style="font-family:var(--font-head);font-weight:800;font-size:18px;color:var(--heading)">' + (value == null ? "—" : UI.fmtNum(value, 0)) + "</div></div>";
  }

  window.BizViews.settings = settingsView;
})();
