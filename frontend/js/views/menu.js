/* Menu — management grid (recipes, images, availability) and customer ordering. */
(function () {
  "use strict";
  const Api = window.BizApi;
  const UI = window.BizUI;
  const App = window.BizApp;

  const CART_KEY = "bizpilot.cart";

  function dishIcon(name) {
    const n = String(name || "").toLowerCase();
    if (n.includes("coffee") || n.includes("tea")) return "coffee";
    if (n.includes("juice") || n.includes("drink") || n.includes("shake")) return "cup-soda";
    if (n.includes("burger")) return "beef";
    if (n.includes("sandwich") || n.includes("roll")) return "sandwich";
    if (n.includes("biryani") || n.includes("rice") || n.includes("curry")) return "soup";
    return "utensils-crossed";
  }

  function readStoredCart() {
    try {
      return JSON.parse(localStorage.getItem(CART_KEY) || "{}");
    } catch (err) {
      return {};
    }
  }
  function writeStoredCart(cart) {
    try {
      localStorage.setItem(CART_KEY, JSON.stringify(cart));
    } catch (err) {
      /* ignore */
    }
  }

  const menuView = {
    async render(el, ctx) {
      if (App.role === "customer") return renderCustomer(el);
      return renderManagement(el);
    },
  };

  /* ============================================================
     Customer ordering experience
     ============================================================ */
  async function renderCustomer(el) {
    let products = [];
    let categories = [];
    let categoryFilter = null;
    let search = "";
    const stored = readStoredCart();
    const cart = new Map(Object.entries(stored).map(([id, qty]) => [Number(id), Number(qty)]));

    el.innerHTML =
      '<div class="page-head"><div><h2>Order food</h2><div class="sub">Fresh from the Campus Bites kitchen — availability is checked against live stock.</div></div>' +
      '<div class="actions"><button class="btn btn-outline btn-sm" id="goMyOrders">' + UI.icon("receipt-text") + "My orders</button></div></div>" +
      '<div class="pos-layout">' +
      '<section class="card"><div class="card-head"><div><h3>Today\'s menu</h3><div class="sub" id="menuCount">Loading…</div></div>' +
      '<div class="card-actions"><div class="search-field" style="min-width:180px">' + UI.icon("search") +
      '<input class="input" id="custSearch" placeholder="Search dishes…" style="padding-top:8px;padding-bottom:8px"></div></div></div>' +
      '<div class="card-body"><div class="flex gap-8 wrap mb-16" id="custCategories"></div>' +
      '<div class="product-grid" id="custProducts">' + UI.skeletonCards(6, 120) + "</div></div></section>" +
      '<section class="card cart-panel"><div class="card-head"><div><h3>Your tray</h3><div class="sub" id="trayCount">0 items</div></div>' +
      '<button class="btn btn-ghost btn-sm" id="trayClear">' + UI.icon("trash-2") + "Clear</button></div>" +
      '<div class="card-body"><div class="cart-lines" id="trayLines"></div>' +
      '<div class="form-grid mt-16" style="gap:10px">' +
      '<div class="field"><label>Payment</label><select class="select" id="trayPayment"><option value="cash">Pay at counter</option><option value="wallet">Campus wallet</option></select></div>' +
      '<div class="field"><label>Notes</label><input class="input" id="trayNotes" placeholder="No onions, extra spicy…"></div>' +
      "</div>" +
      '<div class="cart-totals" id="trayTotals"></div>' +
      '<button class="btn btn-primary w-100 mt-16" id="placeOrder">' + UI.icon("shopping-bag") + "Place order</button>" +
      '<p class="tiny muted mt-8" style="text-align:center">The kitchen confirms your order and ingredients are deduplicated at completion.</p>' +
      "</div></section></div>";

    UI.refreshIcons();
    document.getElementById("goMyOrders").addEventListener("click", () => App.navigate("myorders"));

    try {
      const results = await Promise.all([Api.get("/api/menu/products"), Api.get("/api/menu/categories")]);
      products = results[0] || [];
      categories = results[1] || [];
    } catch (err) {
      document.getElementById("custProducts").innerHTML = UI.errorState(err.message);
      UI.refreshIcons();
      return;
    }

    // drop cart lines whose product vanished or is unavailable
    Array.from(cart.keys()).forEach((id) => {
      const product = products.find((p) => p.id === id && p.is_available && p.is_active);
      if (!product) cart.delete(id);
    });

    renderCategories();
    renderProducts();
    renderTray();

    function renderCategories() {
      const box = document.getElementById("custCategories");
      box.innerHTML =
        '<button class="chip ' + (categoryFilter === null ? "chip-blue" : "chip-outline") + '" data-cat="">All</button>' +
        categories
          .map(
            (cat) =>
              '<button class="chip ' + (categoryFilter === cat.id ? "chip-blue" : "chip-outline") + '" data-cat="' + cat.id + '">' + UI.esc(cat.name) + "</button>"
          )
          .join("");
      box.querySelectorAll("button").forEach((btn) => {
        btn.addEventListener("click", () => {
          categoryFilter = btn.dataset.cat ? Number(btn.dataset.cat) : null;
          renderCategories();
          renderProducts();
        });
      });
      UI.refreshIcons();
    }

    function renderProducts() {
      const box = document.getElementById("custProducts");
      const available = products.filter((p) => p.is_active);
      const filtered = available.filter((p) => {
        if (categoryFilter && p.category_id !== categoryFilter) return false;
        if (search && !p.name.toLowerCase().includes(search.toLowerCase())) return false;
        return true;
      });
      document.getElementById("menuCount").textContent =
        available.filter((p) => p.is_available).length + " dishes available · " + categories.length + " categories";
      if (!filtered.length) {
        box.innerHTML = UI.emptyState({ icon: "utensils-crossed", title: "Nothing matches", text: "Try a different category or search." });
        UI.refreshIcons();
        return;
      }
      box.innerHTML = filtered
        .map(
          (p) =>
            '<button class="pos-tile' + (p.is_available ? "" : " disabled") + '" data-id="' + p.id + '">' +
            '<div class="tile-img">' + (p.image_url ? '<img src="' + UI.esc(p.image_url) + '" alt="">' : UI.icon(dishIcon(p.name))) + "</div>" +
            "<b>" + UI.esc(p.name) + "</b>" +
            '<div class="flex items-center justify-between"><span class="tile-price">' + UI.fmtMoney(p.price) + "</span>" +
            '<span class="chip ' + (p.is_available ? "chip-green" : "chip-red") + '">' + (p.is_available ? "Available" : "Sold out") + "</span></div>" +
            "</button>"
        )
        .join("");
      box.querySelectorAll(".pos-tile").forEach((tile) => {
        tile.addEventListener("click", () => {
          const id = Number(tile.dataset.id);
          cart.set(id, (cart.get(id) || 0) + 1);
          renderTray();
        });
      });
      UI.refreshIcons();
    }

    function trayItems() {
      return Array.from(cart.entries())
        .map(([id, qty]) => {
          const product = products.find((p) => p.id === id);
          return product ? { product, qty } : null;
        })
        .filter(Boolean);
    }

    function renderTray() {
      const items = trayItems();
      const box = document.getElementById("trayLines");
      const count = items.reduce((sum, item) => sum + item.qty, 0);
      document.getElementById("trayCount").textContent = count + " item" + (count === 1 ? "" : "s");
      if (!items.length) {
        box.innerHTML = UI.emptyState({ icon: "shopping-bag", title: "Tray is empty", text: "Pick something tasty from the menu." });
      } else {
        box.innerHTML = items
          .map(
            ({ product, qty }) =>
              '<div class="cart-line"><div style="flex:1;min-width:0"><div class="c-name">' + UI.esc(product.name) + "</div>" +
              '<div class="c-price">' + UI.fmtMoney(product.price) + " each</div></div>" +
              '<div class="qty-control"><button data-act="dec" data-id="' + product.id + '">−</button><span>' + qty + "</span>" +
              '<button data-act="inc" data-id="' + product.id + '">+</button></div>' +
              '<b class="small" style="min-width:64px;text-align:right">' + UI.fmtMoney(product.price * qty) + "</b></div>"
          )
          .join("");
        box.querySelectorAll("[data-act]").forEach((btn) => {
          btn.addEventListener("click", () => {
            const id = Number(btn.dataset.id);
            const current = cart.get(id) || 0;
            const next = btn.dataset.act === "inc" ? current + 1 : current - 1;
            if (next <= 0) cart.delete(id);
            else cart.set(id, next);
            renderTray();
          });
        });
      }
      const total = items.reduce((sum, item) => sum + item.product.price * item.qty, 0);
      document.getElementById("trayTotals").innerHTML =
        '<div class="row"><span>Items</span><span>' + count + "</span></div>" +
        '<div class="row grand"><span>Total</span><span>' + UI.fmtMoney(total) + "</span></div>";
      writeStoredCart(Object.fromEntries(cart.entries()));
      UI.refreshIcons();
    }

    document.getElementById("custSearch").addEventListener(
      "input",
      UI.debounce((event) => {
        search = event.target.value.trim();
        renderProducts();
      }, 200)
    );
    document.getElementById("trayClear").addEventListener("click", () => {
      cart.clear();
      renderTray();
    });
    document.getElementById("placeOrder").addEventListener("click", async () => {
      const items = trayItems();
      if (!items.length) {
        UI.toast("Your tray is empty.", "warning");
        return;
      }
      const btn = document.getElementById("placeOrder");
      btn.disabled = true;
      btn.innerHTML = UI.icon("loader-circle") + " Placing…";
      UI.refreshIcons();
      try {
        const order = await Api.post("/api/orders", {
          items: items.map(({ product, qty }) => ({ product_id: product.id, quantity: qty })),
          payment_method: document.getElementById("trayPayment").value,
          notes: document.getElementById("trayNotes").value.trim(),
        });
        cart.clear();
        writeStoredCart({});
        renderTray();
        UI.successAlert("Order placed!", order.order_number + " · total " + UI.fmtMoney(order.total) + ". The kitchen has received your order.");
        App.navigate("myorders");
      } catch (err) {
        if (err.detail && err.detail.shortages && err.detail.shortages.length) {
          UI.errorAlert(
            "Some items just ran out",
            err.detail.shortages.map((s) => s.ingredient + " short " + s.shortfall + " " + s.unit).join(", ")
          );
        } else {
          UI.toastError(err);
        }
      } finally {
        btn.disabled = false;
        btn.innerHTML = UI.icon("shopping-bag") + "Place order";
        UI.refreshIcons();
      }
    });
  }

  /* ============================================================
     Management experience
     ============================================================ */
  async function renderManagement(el) {
    let products = [];
    let categories = [];
    let ingredients = [];
    let categoryFilter = null;
    let search = "";
    const canEdit = App.canManage;

    el.innerHTML =
      '<div class="page-head"><div><h2>Menu management</h2>' +
      '<div class="sub">Products, prices and the ingredient recipes that drive automatic stock deduction.</div></div>' +
      '<div class="actions" id="menuActions">' + (canEdit ? '<button class="btn btn-outline btn-sm" id="manageCategories">' + UI.icon("folder-tree") + "Categories</button><button class=\"btn btn-primary btn-sm\" id=\"addProduct\">" + UI.icon("plus") + "Add product</button>" : "") + "</div></div>" +
      '<div class="grid grid-4" id="menuStats">' + UI.skeletonCards(4, 96) + "</div>" +
      '<section class="card mt-16"><div class="card-head"><div><h3>Products</h3><div class="sub" id="productSub">Loading…</div></div>' +
      '<div class="card-actions"><div class="search-field" style="width:220px">' + UI.icon("search") +
      '<input class="input" id="menuSearch" placeholder="Search products…"></div></div></div>' +
      '<div class="card-body"><div class="flex gap-8 wrap mb-16" id="menuCats"></div>' +
      '<div class="grid grid-3" id="menuGrid">' + UI.skeletonCards(6, 220) + "</div></div></section>";

    UI.refreshIcons();

    try {
      const results = await Promise.all([
        Api.get("/api/menu/products", { include_inactive: true }),
        Api.get("/api/menu/categories"),
        Api.get("/api/inventory").catch(() => []),
      ]);
      products = results[0] || [];
      categories = results[1] || [];
      ingredients = results[2] || [];
    } catch (err) {
      document.getElementById("menuGrid").innerHTML = UI.errorState(err.message);
      UI.refreshIcons();
      return;
    }

    renderStats();
    renderCats();
    renderProducts();
    bindActions();

    function renderStats() {
      const active = products.filter((p) => p.is_active).length;
      const unavailable = products.filter((p) => p.is_active && !p.is_available).length;
      const avgMargin =
        products.filter((p) => p.is_active && p.price > 0).reduce((sum, p) => sum + ((p.price - p.cost_price) / p.price) * 100, 0) /
        (products.filter((p) => p.is_active).length || 1);
      document.getElementById("menuStats").innerHTML =
        '<div class="card kpi"><div class="kpi-label">Active products</div><div class="kpi-value">' + active + "</div>" +
        '<div class="kpi-sub"><span class="muted">' + products.length + " total in catalogue</span></div>" +
        '<div class="kpi-icon">' + UI.icon("utensils-crossed") + "</div></div>" +
        '<div class="card kpi"><div class="kpi-label">Unavailable now</div><div class="kpi-value">' + unavailable + "</div>" +
        '<div class="kpi-sub"><span class="muted">Toggled off on the POS</span></div>' +
        '<div class="kpi-icon amber">' + UI.icon("eye-off") + "</div></div>" +
        '<div class="card kpi"><div class="kpi-label">Categories</div><div class="kpi-value">' + categories.length + "</div>" +
        '<div class="kpi-sub"><span class="muted">Drives menu navigation</span></div>' +
        '<div class="kpi-icon violet">' + UI.icon("folder-tree") + "</div></div>" +
        '<div class="card kpi"><div class="kpi-label">Avg gross margin</div><div class="kpi-value">' + avgMargin.toFixed(1) + "%</div>" +
        '<div class="kpi-sub"><span class="muted">Price vs cost price</span></div>' +
        '<div class="kpi-icon green">' + UI.icon("percent") + "</div></div>";
      UI.refreshIcons();
    }

    function renderCats() {
      const box = document.getElementById("menuCats");
      box.innerHTML =
        '<button class="chip ' + (categoryFilter === null ? "chip-blue" : "chip-outline") + '" data-cat="">All</button>' +
        categories
          .map(
            (cat) =>
              '<button class="chip ' + (categoryFilter === cat.id ? "chip-blue" : "chip-outline") + '" data-cat="' + cat.id + '">' + UI.esc(cat.name) + "</button>"
          )
          .join("");
      box.querySelectorAll("button").forEach((btn) => {
        btn.addEventListener("click", () => {
          categoryFilter = btn.dataset.cat ? Number(btn.dataset.cat) : null;
          renderCats();
          renderProducts();
        });
      });
      UI.refreshIcons();
    }

    function renderProducts() {
      const grid = document.getElementById("menuGrid");
      const filtered = products.filter((p) => {
        if (categoryFilter && p.category_id !== categoryFilter) return false;
        if (search && !p.name.toLowerCase().includes(search.toLowerCase())) return false;
        return true;
      });
      document.getElementById("productSub").textContent =
        filtered.length + " product" + (filtered.length === 1 ? "" : "s") + " · recipes drive stock deduction";
      if (!filtered.length) {
        grid.innerHTML = UI.emptyState({ icon: "utensils", title: "No products here", text: "Adjust the filter or add a new product." });
        UI.refreshIcons();
        return;
      }
      grid.innerHTML = filtered
        .map((p) => {
          const margin = p.price > 0 ? ((p.price - p.cost_price) / p.price) * 100 : 0;
          return (
            '<div class="card hoverable" style="overflow:hidden">' +
            '<div style="height:120px;background:linear-gradient(135deg,rgba(37,99,235,.10),rgba(13,148,136,.14));display:flex;align-items:center;justify-content:center;position:relative">' +
            (p.image_url
              ? '<img src="' + UI.esc(p.image_url) + '" alt="" style="width:100%;height:100%;object-fit:cover">'
              : '<span style="color:var(--primary);opacity:.8">' + UI.icon(dishIcon(p.name)) + "</span>") +
            '<span class="chip ' + (p.is_active ? (p.is_available ? "chip-green" : "chip-amber") : "chip-gray") + '" style="position:absolute;top:10px;left:10px">' +
            (p.is_active ? (p.is_available ? "Live" : "Paused") : "Archived") + "</span></div>" +
            '<div style="padding:14px 16px 16px">' +
            '<div class="flex items-start justify-between gap-8"><div><b style="font-size:13.5px;color:var(--heading)">' + UI.esc(p.name) + "</b>" +
            '<div class="tiny muted mt-8">' + UI.esc(p.category ? p.category.name : "Uncategorised") + " · " + p.recipe_items.length + " ingredients</div></div>" +
            '<b style="font-family:var(--font-head);color:var(--teal);white-space:nowrap">' + UI.fmtMoney(p.price) + "</b></div>" +
            '<p class="tiny muted mt-8" style="min-height:32px;line-height:1.5;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden">' +
            UI.esc(p.description || "No description yet.") + "</p>" +
            '<div class="flex items-center justify-between mt-12"><span class="chip chip-outline">' + margin.toFixed(0) + "% margin</span>" +
            '<span class="chip chip-gray">' + (p.prep_minutes || 10) + " min</span></div>" +
            (canEdit
              ? '<div class="flex gap-8 mt-12 wrap">' +
                '<button class="btn btn-outline btn-sm" data-edit="' + p.id + '">' + UI.icon("pencil") + "Edit</button>" +
                '<button class="btn btn-ghost btn-sm" data-recipe="' + p.id + '">' + UI.icon("list-tree") + "Recipe</button>" +
                '<button class="btn btn-ghost btn-sm" data-upload="' + p.id + '" title="Upload image">' + UI.icon("image-up") + "</button>" +
                '<button class="btn btn-ghost btn-sm" data-toggle="' + p.id + '" title="Toggle availability">' + UI.icon(p.is_available ? "pause" : "play") + "</button>" +
                '<button class="btn btn-ghost btn-sm" data-remove="' + p.id + '" title="Archive product" style="color:var(--red)">' + UI.icon("trash-2") + "</button>" +
                "</div>"
              : "") +
            "</div></div>"
          );
        })
        .join("");
      UI.refreshIcons();

      grid.querySelectorAll("[data-edit]").forEach((btn) =>
        btn.addEventListener("click", () => openProductModal(products.find((p) => String(p.id) === btn.dataset.edit)))
      );
      grid.querySelectorAll("[data-recipe]").forEach((btn) =>
        btn.addEventListener("click", () => openRecipeModal(products.find((p) => String(p.id) === btn.dataset.recipe)))
      );
      grid.querySelectorAll("[data-upload]").forEach((btn) =>
        btn.addEventListener("click", () => uploadImage(Number(btn.dataset.upload)))
      );
      grid.querySelectorAll("[data-toggle]").forEach((btn) =>
        btn.addEventListener("click", async () => {
          const product = products.find((p) => String(p.id) === btn.dataset.toggle);
          try {
            const updated = await Api.patch("/api/menu/products/" + product.id, { is_available: !product.is_available });
            UI.toast(updated.name + (updated.is_available ? " is available again." : " paused on the menu."), "success");
            products = products.map((p) => (p.id === updated.id ? updated : p));
            renderProducts();
            renderStats();
          } catch (err) {
            UI.toastError(err);
          }
        })
      );
      grid.querySelectorAll("[data-remove]").forEach((btn) =>
        btn.addEventListener("click", async () => {
          const product = products.find((p) => String(p.id) === btn.dataset.remove);
          const ok = await UI.confirm({
            title: "Archive " + product.name + "?",
            text: "The product will be removed from the active menu but its history is preserved.",
            confirmText: "Archive",
            danger: true,
          });
          if (!ok) return;
          try {
            await Api.del("/api/menu/products/" + product.id);
            products = products.map((p) => (p.id === product.id ? Object.assign({}, p, { is_active: false, is_available: false }) : p));
            UI.toast(product.name + " archived.", "success");
            renderProducts();
            renderStats();
          } catch (err) {
            UI.toastError(err);
          }
        })
      );
    }

    function bindActions() {
      const addBtn = document.getElementById("addProduct");
      if (addBtn) addBtn.addEventListener("click", () => openProductModal(null));
      const catsBtn = document.getElementById("manageCategories");
      if (catsBtn) catsBtn.addEventListener("click", openCategoriesModal);
      document.getElementById("menuSearch").addEventListener(
        "input",
        UI.debounce((event) => {
          search = event.target.value.trim();
          renderProducts();
        }, 220)
      );
    }

    function recipeRowsHtml(items) {
      return (items || [])
        .map((item) => recipeRowHtml(item.ingredient_id, item.quantity))
        .join("");
    }
    function recipeRowHtml(ingredientId, quantity) {
      const options = ingredients
        .map(
          (ing) =>
            '<option value="' + ing.id + '"' + (Number(ingredientId) === ing.id ? " selected" : "") + ">" +
            UI.esc(ing.name) + " (" + ing.unit + ")</option>"
        )
        .join("");
      return (
        '<div class="flex gap-8 items-center recipe-row" style="margin-bottom:8px">' +
        '<select class="select" data-ing style="flex:2">' + options + "</select>" +
        '<input class="input" data-qty type="number" min="0.01" step="0.01" value="' + (quantity || 1) + '" style="flex:1" placeholder="Qty">' +
        '<button type="button" class="btn btn-ghost btn-sm" data-del style="color:var(--red)">' + UI.icon("x") + "</button></div>"
      );
    }

    function buildRecipeEditor(container, recipeItems) {
      container.innerHTML =
        '<div id="recipeRows">' + recipeRowsHtml(recipeItems) + "</div>" +
        '<button type="button" class="btn btn-outline btn-sm" id="addRecipeRow">' + UI.icon("plus") + "Add ingredient</button>";
      container.querySelectorAll("[data-del]").forEach((btn) =>
        btn.addEventListener("click", () => btn.closest(".recipe-row").remove())
      );
      document.getElementById("addRecipeRow").addEventListener("click", () => {
        container.querySelector("#recipeRows").insertAdjacentHTML("beforeend", recipeRowHtml(null, 1));
        const rows = container.querySelectorAll(".recipe-row");
        rows[rows.length - 1].querySelector("[data-del]").addEventListener("click", (event) => event.currentTarget.closest(".recipe-row").remove());
        UI.refreshIcons();
      });
      UI.refreshIcons();
    }

    function readRecipe(container) {
      const entries = [];
      container.querySelectorAll(".recipe-row").forEach((row) => {
        const ingredientId = Number(row.querySelector("[data-ing]").value);
        const qty = Number(row.querySelector("[data-qty]").value);
        if (ingredientId && qty > 0) entries.push({ ingredient_id: ingredientId, quantity: qty });
      });
      return entries;
    }

    function openProductModal(product) {
      const editing = Boolean(product);
      const categoryOptions = categories
        .map((cat) => '<option value="' + cat.id + '"' + (product && product.category_id === cat.id ? " selected" : "") + ">" + UI.esc(cat.name) + "</option>")
        .join("");
      UI.openModal({
        title: editing ? "Edit " + product.name : "Add product",
        subtitle: editing ? "Changes apply immediately to the POS and menu." : "New dishes appear on the POS right away.",
        size: "lg",
        body:
          '<div class="form-grid">' +
          '<div class="field"><label>Name</label><input class="input" id="pfName" value="' + UI.esc(product ? product.name : "") + '"></div>' +
          '<div class="field"><label>Category</label><select class="select" id="pfCategory">' + categoryOptions + "</select></div>" +
          '<div class="field"><label>Price (' + UI.currencySymbol.trim() + ")</label><input class=\"input\" id=\"pfPrice\" type=\"number\" min=\"1\" step=\"5\" value=\"" + (product ? product.price : 0) + '"></div>' +
          '<div class="field"><label>Cost price</label><input class="input" id="pfCost" type="number" min="0" step="5" value="' + (product ? product.cost_price : 0) + '"></div>' +
          '<div class="field"><label>Prep minutes</label><input class="input" id="pfPrep" type="number" min="1" max="120" value="' + (product ? product.prep_minutes : 10) + '"></div>' +
          '<div class="field"><label>Image URL (optional)</label><input class="input" id="pfImage" placeholder="/assets/uploads/…" value="' + UI.esc(product && product.image_url ? product.image_url : "") + '"></div>' +
          '<div class="field span-2"><label>Description</label><textarea class="textarea" id="pfDesc">' + UI.esc(product ? product.description : "") + "</textarea></div>" +
          '<div class="field span-2"><label class="check-row"><input type="checkbox" id="pfAvailable" ' + (!product || product.is_available ? "checked" : "") + "> Available on the POS</label></div>" +
          '<div class="field span-2"><label>Recipe — ingredients consumed per unit</label><div id="pfRecipe"></div>' +
          '<div class="hint">Completing orders deducts these quantities from inventory automatically.</div></div>' +
          "</div>",
        footer: '<button class="btn btn-outline" data-role="cancel">Cancel</button><button class="btn btn-primary" data-role="save">' + (editing ? "Save changes" : "Create product") + "</button>",
      });
      buildRecipeEditor(document.getElementById("pfRecipe"), product ? product.recipe_items : []);
      document.querySelector('#modalRoot [data-role="cancel"]').addEventListener("click", UI.closeModal);
      document.querySelector('#modalRoot [data-role="save"]').addEventListener("click", async () => {
        const payload = {
          name: document.getElementById("pfName").value.trim(),
          category_id: Number(document.getElementById("pfCategory").value) || null,
          price: Number(document.getElementById("pfPrice").value),
          cost_price: Number(document.getElementById("pfCost").value || 0),
          prep_minutes: Number(document.getElementById("pfPrep").value || 10),
          description: document.getElementById("pfDesc").value.trim(),
          image_url: document.getElementById("pfImage").value.trim() || null,
          is_available: document.getElementById("pfAvailable").checked,
          recipe: readRecipe(document.getElementById("pfRecipe")),
        };
        if (!payload.name || !(payload.price > 0)) {
          UI.toast("A name and positive price are required.", "warning");
          return;
        }
        try {
          if (editing) {
            await Api.patch("/api/menu/products/" + product.id, payload);
            UI.toast(product.name + " updated.", "success");
          } else {
            await Api.post("/api/menu/products", payload);
            UI.toast(payload.name + " added to the menu.", "success");
          }
          UI.closeModal();
          renderManagement(el);
        } catch (err) {
          UI.toastError(err);
        }
      });
    }

    function openRecipeModal(product) {
      UI.openModal({
        title: "Recipe · " + product.name,
        subtitle: "Quantities consumed per single unit sold",
        body: '<div id="recipeModalBody"></div><p class="tiny muted mt-12">Ingredient stock is decremented on order completion using this recipe.</p>',
        footer: '<button class="btn btn-outline" data-role="cancel">Cancel</button><button class="btn btn-primary" data-role="save">Save recipe</button>',
      });
      buildRecipeEditor(document.getElementById("recipeModalBody"), product.recipe_items);
      document.querySelector('#modalRoot [data-role="cancel"]').addEventListener("click", UI.closeModal);
      document.querySelector('#modalRoot [data-role="save"]').addEventListener("click", async () => {
        const recipe = readRecipe(document.getElementById("recipeModalBody"));
        try {
          await Api.patch("/api/menu/products/" + product.id, { recipe });
          UI.closeModal();
          UI.toast("Recipe for " + product.name + " saved.", "success");
          renderManagement(el);
        } catch (err) {
          UI.toastError(err);
        }
      });
    }

    function uploadImage(productId) {
      let input = document.getElementById("menuImageInput");
      if (!input) {
        input = document.createElement("input");
        input.type = "file";
        input.accept = "image/png,image/jpeg,image/webp,image/gif";
        input.id = "menuImageInput";
        input.style.display = "none";
        document.body.appendChild(input);
      }
      input.value = "";
      input.onchange = async () => {
        const file = input.files && input.files[0];
        if (!file) return;
        if (file.size > 2 * 1024 * 1024) {
          UI.toast("Image must be under 2 MB.", "error");
          return;
        }
        const form = new FormData();
        form.append("file", file);
        try {
          await Api.request("/api/menu/products/" + productId + "/image", { method: "POST", body: form });
          UI.toast("Image uploaded.", "success");
          renderManagement(el);
        } catch (err) {
          UI.toastError(err);
        }
      };
      input.click();
    }

    function openCategoriesModal() {
      const list = categories
        .map(
          (cat) =>
            '<div class="flex items-center justify-between gap-8" style="padding:8px 0;border-bottom:1px dashed var(--border)">' +
            '<div><b class="small">' + UI.esc(cat.name) + '</b><div class="tiny muted">' + UI.esc(cat.description || "") + "</div></div>" +
            (App.isAdmin ? '<button class="btn btn-ghost btn-sm" data-catdel="' + cat.id + '" style="color:var(--red)">' + UI.icon("trash-2") + "</button>" : "") +
            "</div>"
        )
        .join("");
      UI.openModal({
        title: "Menu categories",
        subtitle: "Group products for faster POS navigation",
        body:
          '<div style="max-height:220px;overflow:auto">' + (list || '<p class="muted small">No categories yet.</p>') + "</div>" +
          '<div class="form-grid mt-16"><div class="field"><label>New category</label><input class="input" id="catName" placeholder="e.g. Desserts"></div>' +
          '<div class="field"><label>Description</label><input class="input" id="catDesc" placeholder="Optional"></div></div>',
        footer: '<button class="btn btn-outline" data-role="close">Close</button><button class="btn btn-primary" data-role="add">Add category</button>',
      });
      document.querySelector('#modalRoot [data-role="close"]').addEventListener("click", UI.closeModal);
      document.querySelectorAll("[data-catdel]").forEach((btn) =>
        btn.addEventListener("click", async () => {
          const ok = await UI.confirm({ title: "Delete category?", text: "Only empty categories can be deleted.", danger: true, confirmText: "Delete" });
          if (!ok) return;
          try {
            await Api.del("/api/menu/categories/" + btn.dataset.catdel);
            UI.toast("Category deleted.", "success");
            UI.closeModal();
            renderManagement(el);
          } catch (err) {
            UI.toastError(err);
          }
        })
      );
      document.querySelector('#modalRoot [data-role="add"]').addEventListener("click", async () => {
        const name = document.getElementById("catName").value.trim();
        if (!name) {
          UI.toast("Category name is required.", "warning");
          return;
        }
        try {
          await Api.post("/api/menu/categories", { name, description: document.getElementById("catDesc").value.trim() });
          UI.toast(name + " category created.", "success");
          UI.closeModal();
          renderManagement(el);
        } catch (err) {
          UI.toastError(err);
        }
      });
    }
  }

  window.BizViews.menu = menuView;
})();
