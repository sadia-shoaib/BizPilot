# API Documentation

Base URL: `http://127.0.0.1:8000/api`  
Interactive OpenAPI: `/docs` (Swagger UI) and `/redoc`.

## Authentication

All protected endpoints expect a bearer token:

```
Authorization: Bearer <access_token>
```

Obtain it from `POST /api/auth/login`. Tokens are JWTs (HS256) valid for
`ACCESS_TOKEN_EXPIRE_MINUTES` (default 12 h) and carry the user's role.

### Errors

| Status | Meaning |
| --- | --- |
| 400 | Domain rule violated (invalid transition, duplicate approval, bad workflow). |
| 401 | Missing/expired token or bad credentials. |
| 403 | Authenticated but the role is not allowed. |
| 404 | Entity not found. |
| 409 | Conflict — e.g. duplicate email/supplier/category, duplicate open purchase order, insufficient stock (details include `shortages`). |
| 422 | Pydantic validation failure (wrong types, bounds). |

Error shape: `{ "detail": "message" }`; stock conflicts also return
`{ "detail": { "message": "...", "shortages": [...] } }`.

Rate limits (per IP): 20 login attempts/min, 30 chat calls/min.

---

## Auth

| Method | Path | Roles | Description |
| --- | --- | --- | --- |
| POST | `/auth/login` | public | Returns `{ access_token, token_type, user }`. |
| POST | `/auth/register` | public | Creates a **customer** account. |
| GET | `/auth/me` | any | Current user with role. |
| POST | `/auth/logout` | any | Client-side token disposal (audited). |

```bash
curl -X POST http://127.0.0.1:8000/api/auth/login \
  -H "Content-Type: application/json" \
  -d '{"email":"admin@bizpilot.app","password":"Admin123!"}'
```

---

## Menu

| Method | Path | Roles | Description |
| --- | --- | --- | --- |
| GET | `/menu/public` | public | Available products for the landing page. |
| GET | `/menu/categories` | any | Category list. |
| POST | `/menu/categories` | admin, manager | Create category (409 on duplicate slug). |
| DELETE | `/menu/categories/{id}` | admin, manager | Delete empty category (409 if it has products). |
| GET | `/menu/products` | any | List products; `include_inactive`, `search` supported. |
| GET | `/menu/products/{id}` | any | Product with recipe lines. |
| POST | `/menu/products` | admin, manager | Create product with recipe items. |
| PATCH | `/menu/products/{id}` | admin, manager | Update product / availability / recipe. |
| DELETE | `/menu/products/{id}` | admin | Soft-deactivate product. |
| POST | `/menu/products/{id}/image` | admin, manager | Multipart image upload (validated type). |

Product payload highlights: `name`, `category_id`, `price`, `is_available`,
`recipe: [{ingredient_id, quantity}]`.

---

## Orders & POS

| Method | Path | Roles | Description |
| --- | --- | --- | --- |
| GET | `/orders` | any | Customers see only their own orders; staff/manager/admin see all. Filters: `status`, `search`, `page`, `page_size`, `start`, `end`. |
| POST | `/orders` | any | Create order; validates recipe availability (409 `shortages`). |
| GET | `/orders/{id}` | any* | Order detail (*customers restricted to their own). |
| PATCH | `/orders/{id}/status` | staff, manager, admin | Transition status; customers blocked. Cancelling is restricted to manager/admin. `completed` deducts stock and writes `sales_records`. |
| POST | `/orders/{id}/pay` | staff, manager, admin | Record payment (customers blocked). |
| POST | `/orders/{id}/feedback` | customers | Rating (1–5) and comment. |

```bash
curl -X POST http://127.0.0.1:8000/api/orders \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"items":[{"product_id":1,"quantity":2}],"customer_name":"Ali","payment_method":"cash"}'
```

---

## Inventory

| Method | Path | Roles | Description |
| --- | --- | --- | --- |
| GET | `/inventory` | any authenticated | Ingredients with live stock; `low_only=true` filters. |
| GET | `/inventory/alerts` | any authenticated | Low stock and expiring ingredients. |
| GET | `/inventory/movements` | any authenticated | Movement ledger; filter by `ingredient_id`, `movement_type`. |
| POST | `/inventory` | admin, manager | Create ingredient (initial movement recorded). |
| PATCH | `/inventory/{id}` | admin, manager | Update reorder point, cost, expiry, etc. |
| POST | `/inventory/{id}/adjust` | admin, manager, staff | Adjust stock with type `purchase`, `waste`, `adjustment`. Rejects zero deltas and overdrafts. |

---

## Suppliers

| Method | Path | Roles | Description |
| --- | --- | --- | --- |
| GET | `/suppliers` | any | Directory incl. catalogue and is_active filter. |
| GET | `/suppliers/compare` | any | `?ingredient_id=&quantity=` → ranked options + recommendation + reasoning. |
| POST | `/suppliers` | admin, manager | Create supplier (409 duplicate). |
| PATCH | `/suppliers/{id}` | admin, manager | Update contact/terms/rating. |
| DELETE | `/suppliers/{id}` | admin, manager | Deactivate (keeps history). |
| POST | `/suppliers/{id}/products` | admin, manager | Upsert catalogue price (ingredient, price, MOQ, lead, in_stock). |
| DELETE | `/suppliers/{id}/products/{product_id}` | admin, manager | Remove catalogue line. |

Scoring: `0.60 × price + 0.25 × lead time + 0.15 × rating`, normalised across offers.

```bash
curl "http://127.0.0.1:8000/api/suppliers/compare?ingredient_id=7&quantity=10" \
  -H "Authorization: Bearer $TOKEN"
```

---

## Procurement

| Method | Path | Roles | Description |
| --- | --- | --- | --- |
| GET | `/procurement/orders` | manager, admin | Purchase orders; filter `status`, `supplier_id`. |
| GET | `/procurement/approvals` | manager, admin | Pending owner approvals. |
| POST | `/procurement/orders` | manager, admin | Create PO in `pending_approval`. **409** on duplicate open PO (same supplier + overlapping ingredient). |
| GET | `/procurement/orders/{id}` | manager, admin | PO with items and timeline. |
| POST | `/procurement/orders/{id}/approve` | **admin only** | Human approval gate; resumes awaiting workflows. |
| POST | `/procurement/orders/{id}/reject` | **admin only** | Reject with reason; closes workflows. |
| POST | `/procurement/orders/{id}/order` | manager, admin | Mark sent to supplier (`ordered`). |
| POST | `/procurement/orders/{id}/receive` | manager, admin | Receive stock: adds inventory, records expense, `received`. Not repeatable. |
| PATCH | `/procurement/orders/{id}/status` | manager, admin | Explicit transition with validation. |
| GET | `/procurement/compare` | any | Same engine as suppliers comparison. |

Lifecycle: `draft → pending_approval → approved → ordered → received` (or `cancelled`).

```bash
curl -X POST http://127.0.0.1:8000/api/procurement/orders/5/approve \
  -H "Authorization: Bearer $ADMIN_TOKEN" -H "Content-Type: application/json" \
  -d '{"comment":"Approved for tomorrow service"}'
```

---

## Finance

| Method | Path | Roles | Description |
| --- | --- | --- | --- |
| GET | `/finance/summary` | manager, admin | Actuals vs estimates: revenue, COGS, expenses, `estimated_expenses`. |
| GET | `/finance/series` | manager, admin | Daily revenue/expense series (`days`). |
| GET | `/finance/expenses` | manager, admin | Expense ledger; `category` filter. |
| POST | `/finance/expenses` | manager, admin | Record an expense (`is_estimate` supported). |
| PATCH | `/finance/expenses/{id}` | manager, admin | Update expense. |
| DELETE | `/finance/expenses/{id}` | **admin only** | Delete expense. |

Estimates are always separated from ledger facts; the UI labels simulated figures.

---

## AI Insights

| Method | Path | Roles | Description |
| --- | --- | --- | --- |
| GET | `/insights/recommendations` | staff+ | `status=open|accepted|rejected|deferred|all`. |
| POST | `/insights/recommendations/{id}/action` | manager, admin | `{"action": "accept|reject|defer", "comment": "..."}` — invalid action → 422. |
| GET | `/insights/forecasts` | staff+ | `days_ahead` 1–7; predicted, bounds, confidence, model. |
| GET | `/insights/accuracy` | staff+ | `days` window → MAE, MAPE, predicted-vs-actual series. |
| POST | `/insights/refresh` | manager, admin | Regenerate forecasts, recommendations and expire stale ones. |

Each recommendation includes `problem`, `evidence`, `reasoning`, `suggested_action`,
`expected_impact`, `confidence`, `priority`, `status`.

---

## Agents & workflows

| Method | Path | Roles | Description |
| --- | --- | --- | --- |
| GET | `/agents` | manager, admin | Agent roster with status and counters. |
| GET | `/agents/activity` | manager, admin | Event feed; `agent`, `workflow_id`, `limit`. |
| GET | `/agents/workflows` | manager, admin | Workflow catalogue with descriptions. |
| GET | `/agents/workflows/{id}` | manager, admin | One execution with steps. |
| POST | `/agents/run` | manager, admin | Run a workflow (below). |
| POST | `/agents/briefing` | manager, admin | Daily briefing: text, low stock, expiring, recommendations created. |

```json
POST /api/agents/run
{ "workflow": "demand_to_procurement", "days_ahead": 1, "product_ids": null, "items": null }
```

Workflows: `demand_to_procurement`, `waste_prevention`, `order_to_inventory`.
Responses include status (`running/awaiting_approval/completed/failed`), state and step log.
Unknown workflow → 400.

---

## AI assistant

| Method | Path | Roles | Description |
| --- | --- | --- | --- |
| POST | `/ai/chat` | any | `{"message": "...", "history": []}`; grounded via tool registry. |
| GET | `/ai/status` | any | `{ mode: "demo" | "live", provider, model, note }`. |

Chat responses report `mode` (`demo` or `llm`), `provider`, `tools_used` and optional
`suggestions`. Customers reach only customer-scoped tools (menu, availability, own order
status); no financial tool is exposed to customer sessions.

```bash
curl -X POST http://127.0.0.1:8000/api/ai/chat \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"message":"What is on the menu today?"}'
```

---

## Dashboard

| Method | Path | Roles | Description |
| --- | --- | --- | --- |
| GET | `/dashboard/summary` | manager, admin | KPIs, revenue series, category sales, top products, forecast, low stock, recommendations, recent orders, today, pending approvals, inventory value, wastage. |
| GET | `/dashboard/analytics` | manager, admin | `days` 7–90 → series, top lists, `status_counts`. |

Both accept `start`/`end` ISO dates for the summary range.

---

## Reports

| Method | Path | Roles | Description |
| --- | --- | --- | --- |
| GET | `/reports` | manager, admin | Catalogue + supported formats. |
| GET | `/reports/{type}` | manager, admin | `type ∈ sales, financial, inventory, wastage, procurement, agents`; `format=json|csv|xlsx|pdf`; optional `start`, `end`. |

CSV returns `text/csv` attachment, XLSX an Office workbook, PDF via reportlab.

---

## System & users

| Method | Path | Roles | Description |
| --- | --- | --- | --- |
| GET | `/health` | public | Liveness probe (`status`, app name, environment). |
| GET | `/notifications` | any | In-app notifications; `unread` count. |
| POST | `/notifications/{id}/read` | any | Mark read. |
| POST | `/notifications/read-all` | any | Mark all read. |
| GET | `/settings` | any | Business settings (currency, hour rate, etc.). |
| PUT | `/settings` | **admin** | Update settings; unknown key → 400. |
| GET | `/system/info` | any | Mode (demo/live), providers, counts. |
| POST | `/admin/reset-demo` | **admin** | Re-seed the demo dataset (`confirm: true` required). |
| GET | `/users` | manager, admin | User directory. |
| POST | `/users` | **admin** | Create user (409 duplicate email, 400 invalid role). |
| PATCH | `/users/{id}` | **admin** | Change role, name, or active flag (cannot deactivate self). |
| DELETE | `/users/{id}` | **admin** | Deactivate user. |
