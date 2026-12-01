# Architecture

BizPilot is a layered FastAPI application with a vanilla-JS SPA in front. The guiding rule:
**the API, the agents and the assistant all go through the same service functions**, so the
browser can never do something the business logic doesn't allow, and an agent can never do
something a human couldn't.

```
Browser (SPA + landing)  ──HTTP/JSON──▶  FastAPI routers ──▶  Services ──▶  SQLAlchemy ──▶ DB
                                              │
                                     Tool registry / workflow engine
                                              │
                                       5 domain agents ──▶ demo engine or LLM
```

## Backend composition

| Module | Purpose |
| --- | --- |
| `app/main.py` | App factory, CORS, rate limiting hooks, static mounts (`/`, `/login`, `/dashboard`, `/css`, `/js`), lifespan (create_all + seed + optional scheduler). |
| `app/config.py` | `Settings` via pydantic-settings; `effective_llm_provider` and `demo_mode` decide AI mode. |
| `app/database.py` | Engine (SQLite FK pragma), `SessionLocal`, `Base`, naive-UTC `utcnow()`. |
| `app/security.py` | PBKDF2-SHA256 hashing, JWT issue/verify, `get_current_user`, `require_roles`. |
| `app/api/*` | 14 routers, Pydantic-validated I/O, role guards, consistent error details. |
| `app/services/*` | Business rules: orders/availability, inventory movements, procurement lifecycle + scoring, finance aggregation, reports, forecasting. |
| `app/agents/*` | Five agents, workflow engine (LangGraph graph when installed, sequential fallback), assistant orchestration. |
| `app/tools/registry.py` | The only bridge between agents and the business layer. |
| `app/seed/` | Deterministic dataset: roles, users, menu, recipes, stock, suppliers, historical sales. |
| `app/scheduler.py` | Forecast refresh every 6 h; daily briefing at 07:00 UTC (opt-in). |
| `migrations/` | Alembic environment and initial revision for all tables. |

## Data model (26 entities)

```mermaid
erDiagram
    roles ||--o{ users : has
    users ||--o{ orders : places
    customers ||--o{ orders : linked
    categories ||--o{ products : groups
    products ||--o{ recipe_items : uses
    ingredients ||--o{ recipe_items : in
    ingredients ||--o{ inventory_movements : moves
    suppliers ||--o{ supplier_products : offers
    ingredients ||--o{ supplier_products : priced
    suppliers ||--o{ purchase_orders : receives
    purchase_orders ||--o{ purchase_order_items : contains
    ingredients ||--o{ purchase_order_items : ordered
    orders ||--o{ order_items : contains
    orders ||--o{ payments : paid_by
    orders ||--o{ sales_records : records
    orders ||--o{ customer_feedback : rates
    products ||--o{ demand_forecasts : predicted
    workflow_executions ||--o{ agent_activities : logs
    workflow_executions ||--o{ approval_requests : awaits
    users ||--o{ ai_recommendations : triaged_by
```

| Group | Tables |
| --- | --- |
| Identity | `roles`, `users`, `customers`, `notifications`, `audit_logs` |
| Catalogue | `categories`, `products`, `recipe_items`, `ingredients` |
| Inventory | `inventory_movements` |
| Sales | `orders`, `order_items`, `payments`, `sales_records`, `customer_feedback` |
| Procurement | `suppliers`, `supplier_products`, `purchase_orders`, `purchase_order_items` |
| Finance | `expenses`, `business_settings` |
| Intelligence | `demand_forecasts`, `ai_recommendations`, `workflow_executions`, `agent_activities`, `approval_requests` |

Indexes are declared on foreign keys and hot filters (order date, ingredient, status).
SQLite foreign keys are enforced at connect time; the same models run unchanged on PostgreSQL.

## Agents

| Agent | Inputs | Produces |
| --- | --- | --- |
| Demand Intelligence | sales history, product recipes | per-product forecast with bounds + confidence |
| Inventory Intelligence | stock levels, reorder points, expiry | low-stock and expiring lists, wastage signals |
| Procurement | forecasts, stock, supplier catalogue | supplier scores and draft POs (`pending_approval`) |
| Customer Service | menu, availability, orders | grounded answers, availability checks |
| Operations Manager | outputs of the above | briefing text, cross-workflow summaries |

Agents never talk to the database directly; they call tools, and tools call services.

## Tool registry

Each tool is declared with a description, JSON schema, allowed channels (`assistant`,
`workflow`, `customer`) and a financial flag. `execute_tool` rejects unknown tools, tools used
from the wrong channel, and financial tools for customers.

| Tool | Channels | Financial |
| --- | --- | --- |
| `get_sales_summary`, `get_product_sales` | assistant, workflow | no |
| `get_demand_forecast`, `search_menu`, `get_menu`, `check_availability`, `get_order_status` | assistant, workflow, customer | no |
| `get_inventory_status`, `get_expiring_ingredients`, `get_pending_purchases`, `get_recent_orders`, `get_financials`, `get_wastage`, `get_suppliers`, `get_recommendations` | assistant, workflow | no |
| `compare_suppliers`, `create_purchase_order` | assistant, workflow | **yes** |
| `place_order` | customer | **yes** |

There is deliberately no SQL tool and no file tool.

## Workflows

Runs are stored in `workflow_executions` with `trigger`, `status`
(`running`/`awaiting_approval`/`completed`/`failed`), shared state and timestamps. Every step
writes an `agent_activities` row (agent, action, channel, summary, success/failure, payload).

**Demand → Procurement** (sequence):

```mermaid
sequenceDiagram
    participant U as Admin
    participant WF as Workflow engine
    participant D as Demand agent
    participant I as Inventory agent
    participant P as Procurement agent
    participant T as Tool registry
    participant DB as Database

    U->>WF: POST /api/agents/run {demand_to_procurement}
    WF->>D: forecast units per product
    D->>T: get_demand_forecast / get_product_sales
    WF->>I: compare coverage vs stock
    I->>T: get_inventory_status
    alt shortage detected
        WF->>P: score suppliers and draft PO
        P->>T: compare_suppliers, create_purchase_order
        T->>DB: purchase_orders (pending_approval)
        WF->>DB: approval_requests + status awaiting_approval
        Note over U,DB: Human gate — nothing is purchased yet
        U->>DB: POST /orders/{id}/approve (admin only)
        WF->>DB: resume → approved, workflow completed
    else sufficient stock
        WF->>DB: workflow completed (no_action)
    end
```

**Waste Prevention** flags expiring ingredients and proposes concrete actions (use today,
discount, adjust). **Order → Inventory** validates availability, creates the customer order and
deducts ingredients via audited movements when the order completes.

Duplicate PO prevention lives in `procurement_service`: a new PO with the same supplier and any
overlapping ingredient as an open PO (draft / pending_approval / approved) is rejected with a
409-style domain error, and the workflow records the skip instead of failing the run.

## AI modes

- **Demo (default):** every agent and the assistant use a deterministic rule engine over live
  data. Responses are labelled “Demo intelligence (simulated)” in the UI and `/api/ai/status`
  returns `mode: "demo"`.
- **Live:** when a provider key is present and `LLM_PROVIDER` is `openai` or `gemini`, agents use
  tool-calling with the same registry. Chat responses still report their mode; the UI changes to
  a “Live model” badge. Missing keys fall back to demo — the app never fabricates a live label.

## Evaluation and observability

- `demand_forecasts` store confidence and bounds; `/api/insights/accuracy` compares predicted vs
  actual units (MAE, MAPE) as days accumulate.
- `agent_activities` provides an audit-style event feed per agent and per workflow.
- `audit_logs` records security-relevant mutations (logins, user changes, resets).
- The dashboard distinguishes actual ledger figures (expenses, sales) from AI estimates
  (`is_estimate`), and labels any simulated metric.

## Extension points

- Add a router in `app/api/` and register it in `app/api/__init__.py`.
- Add a service function first, then expose it as a tool in `TOOLS` — this is the only way
  agents should gain new capabilities.
- Add a workflow in `app/agents/workflows.py` and expose it through `/api/agents/run`; the UI
  picks it up from `/api/agents/workflows`.
- Schema changes: update models, `alembic revision --autogenerate`, then `alembic upgrade head`.
