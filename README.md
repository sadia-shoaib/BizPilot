# BizPilot — Autonomous AI Business Operations Manager

BizPilot is a working, full-stack operations platform for a university canteen (and equally
restaurants, cafés or grocery shops). Five cooperating AI agents monitor demand, stock,
suppliers, customer orders and the overall business, then **propose** actions with full
evidence. Anything financial — purchases, payments — stops at a human approval gate.

It is not a static dashboard and not a chat demo: every number is read from the live database,
every agent action is logged, and every mutation flows through the same authorised services the
REST API uses.

> **Core loop:** Detect → Analyse → Decide → Coordinate → Execute → Evaluate.

---

## Highlights

- **Executive dashboard** with live KPIs, revenue/expense charts, category mix, forecasts,
  low-stock alerts and pending approvals.
- **POS & order pipeline** (pending → confirmed → preparing → ready → completed) with stock
  validation against recipes, payment capture, feedback, and inventory deduction on completion.
- **Menu management** with categories, recipes, images and availability derived from stock.
- **Smart inventory** with movements, expiry tracking, waste logging and stock alerts.
- **Procurement & suppliers** with weighted sourcing comparison (price 60%, lead time 25%,
  rating 15%), duplicate-PO prevention and a mandatory owner-approval step.
- **AI Insights** — each recommendation carries problem, evidence, reasoning, suggested action,
  expected impact, confidence and a status (open / accepted / rejected / deferred).
- **Agent Activity Center** — real workflow runs and per-agent event logs.
- **AI assistant** grounded in authorised backend tools only; no raw SQL, no filesystem access.
- **Reports** exported as JSON preview, CSV, XLSX and PDF.
- **RBAC** (admin / manager / staff / customer), JWT auth, audit logging.
- **Demo mode** — deterministic rule-based intelligence, clearly labelled everywhere; no API key
  is ever required to run the app, and simulated output is never presented as a live model.

---

## Tech stack

| Layer | Choices |
| --- | --- |
| Backend | Python 3.11+ (tested on 3.13), FastAPI 0.115, SQLAlchemy 2.0, Pydantic v2 |
| Database | SQLite locally, PostgreSQL in Docker; Alembic migrations |
| AI | LangGraph workflow graph with deterministic fallback, OpenAI or Gemini tool-calling via env keys |
| Data / ML | pandas, NumPy, scikit-learn (Ridge regression), statsmodels |
| Scheduling | APScheduler (forecast refresh every 6 h, daily briefing 07:00 UTC) |
| Frontend | HTML5, CSS3, vanilla ES6 modules-free scripts, Bootstrap 5, Chart.js, Lucide, SweetAlert2, Toastify |
| Tests | pytest + FastAPI TestClient, 95 tests across 14 areas |

---

## Quick start (local, SQLite)

```bash
# 1. Backend
cd backend
python -m venv .venv
# Windows: .venv\Scripts\activate    |    macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env          # optional; demo mode works with no keys
uvicorn app.main:app --reload --port 8000
```

The app seeds itself on first start (users, menu, ingredients, suppliers, orders, forecasts).

Open <http://127.0.0.1:8000> for the landing page, or <http://127.0.0.1:8000/login>.
Interactive API docs: <http://127.0.0.1:8000/docs>.

### Demo accounts

| Role | Email | Password |
| --- | --- | --- |
| Admin (owner) | `admin@bizpilot.app` | `Admin123!` |
| Manager | `manager@bizpilot.app` | `Manager123!` |
| Staff | `staff@bizpilot.app` | `Staff123!` |
| Customer | `customer@bizpilot.app` | `Customer123!` |

Only the **admin** can approve or reject purchase orders; managers, staff and customers are
blocked by the backend, not just the UI.

---

## Docker

```bash
docker compose up --build
# API + UI on http://127.0.0.1:8000, PostgreSQL 16 behind it
```

Set `JWT_SECRET` (and optionally `LLM_PROVIDER` / API keys) in the environment or a root `.env`
file before going live.

---

## AI providers

```
LLM_PROVIDER=demo      # default; deterministic rule engine, always labelled "demo"
LLM_PROVIDER=openai    # requires OPENAI_API_KEY
LLM_PROVIDER=gemini    # requires GEMINI_API_KEY
```

- **No keys** → the provider silently falls back to `demo` and the UI says
  “Demo intelligence (simulated)”. Nothing pretends to be model output.
- **With a key** → the assistant and agents use tool-calling against the authorised registry;
  `/api/ai/status` reports `mode: "live"` and the UI shows a “Live model” badge.

---

## Architecture

```mermaid
flowchart LR
    subgraph Client
        UI[Vanilla JS SPA + landing page]
        ASST[AI Assistant drawer]
    end

    subgraph API["FastAPI (app/main.py)"]
        AUTH[Auth & RBAC]
        ROUTES[REST routers<br/>menu · orders · inventory · procurement<br/>suppliers · finance · insights · agents<br/>reports · dashboard · users · system]
        TOOLS[Tool Registry<br/>authorised, scoped handlers]
        WF[Workflow Engine<br/>LangGraph / sequential]
        AGENTS[5 domain agents]
        SCHED[APScheduler jobs]
    end

    subgraph Services
        ORD[Orders service]
        INV[Inventory service]
        PROC[Procurement service]
        FIN[Finance service]
        RPT[Reports service]
        AI[Demo engine / LLM client]
    end

    DB[(SQLAlchemy 2.0<br/>SQLite · PostgreSQL)]

    UI --> ROUTES
    ASST --> ROUTES
    ROUTES --> AUTH
    ROUTES --> Services
    ROUTES --> TOOLS
    ROUTES --> WF
    WF --> AGENTS
    AGENTS --> TOOLS
    ASST --> TOOLS
    TOOLS --> Services
    Services --> DB
    AGENTS --> AI
    SCHED --> WF
```

### Agents and workflows

| Agent | Responsibility |
| --- | --- |
| Demand Intelligence | Forecasts units per product (Ridge regression on recent sales). |
| Inventory Intelligence | Flags low stock, expiring ingredients and wastage. |
| Procurement | Scores suppliers and drafts purchase orders from projected shortages. |
| Customer Service | Answers menu, availability and order-status questions. |
| Operations Manager | Coordinates runs, writes briefings and summaries. |

Three real workflows execute through the same service layer as the API:

1. **Demand → Procurement** — forecast shortages, propose POs (status `pending_approval`),
   pause until the owner decides; approval resumes the workflow, rejection closes it.
2. **Food Waste Prevention** — find expiring stock and propose usage or discount actions.
3. **Customer Order → Inventory Update** — validate availability, create the order, deduct
   ingredients on completion through audited movements.

Each run writes `workflow_executions` plus per-step `agent_activities`, and creates in-app
notifications. Runs are also visible in the Agent Activity Center with stage-by-stage detail.

### Safety model

- **Tool gateway** — agents may only call registered tools with declared scopes and JSON
  schemas. There is no SQL tool and no filesystem tool.
- **Financial gate** — `create_purchase_order`, `compare_suppliers` and `place_order` are marked
  financial; customers cannot reach them, and POs still need admin approval.
- **Duplicate-PO prevention** — an open PO for the same supplier overlapping ingredients is
  rejected in the service layer.
- **Audited mutations** — inventory changes are always movement rows; approvals, workflow runs
  and order transitions are logged.

---

## Project layout

```
BizPlot/
├─ backend/
│  ├─ app/
│  │  ├─ api/            # 14 REST routers
│  │  ├─ agents/         # 5 agents, LangGraph workflow engine, assistant
│  │  ├─ models/         # 26 SQLAlchemy entities
│  │  ├─ schemas/        # Pydantic v2 request/response models
│  │  ├─ services/       # orders, inventory, procurement, finance, reports, forecasting
│  │  ├─ tools/          # authorised agent tool registry
│  │  ├─ seed/           # deterministic demo dataset
│  │  ├─ config.py       # pydantic-settings
│  │  ├─ database.py     # engine, session, Base
│  │  ├─ main.py         # app factory, static mounts, lifespan
│  │  ├─ scheduler.py    # APScheduler jobs
│  │  └─ security.py     # password hashing, JWT, RBAC deps
│  ├─ migrations/        # Alembic environment + initial revision
│  ├─ tests/             # pytest suite (95 tests)
│  ├─ alembic.ini
│  ├─ pytest.ini
│  └─ requirements.txt
├─ frontend/
│  ├─ index.html         # landing page
│  ├─ login.html
│  ├─ dashboard.html
│  ├─ css/theme.css
│  └─ js/                # api.js, ui.js, app.js, views/*.js
├─ docs/
│  ├─ architecture.md
│  ├─ api-documentation.md
│  └─ setup-guide.md
├─ Dockerfile
├─ docker-compose.yml
└─ .gitignore
```

---

## Tests

```bash
cd backend
pytest
# 95 passed — auth, RBAC, menu, orders, inventory, suppliers, procurement,
# finance, insights, agents, AI, dashboard, reports, tools, system
```

The suite uses an isolated temporary SQLite database, disables the scheduler and seeds a fresh
dataset per run. It has already caught real defects (e.g. a purchase-order payload mismatch).

---

## Schema management: `create_all` vs Alembic

- **Development / tests / demo:** `SEED_ON_STARTUP=true` calls `Base.metadata.create_all()`
  and seeds data. This is the zero-config path used by `docker compose up`.
- **Managed schema migrations:** the Alembic project lives in `backend/migrations/` with an
  initial revision covering all 26 tables:

  ```bash
  cd backend
  alembic upgrade head                     # apply migrations to $DATABASE_URL
  alembic revision --autogenerate -m "add x"  # after changing models
  ```

  `create_all` and Alembic are alternative bootstrap paths, not stacked: for a fresh
  production database either let the app create+seed it once, or run `alembic upgrade head`
  followed by the seed job. Do not run both against the same database.

---

## Documentation

- [docs/architecture.md](docs/architecture.md) — components, data model, agents, workflows, safety.
- [docs/api-documentation.md](docs/api-documentation.md) — every endpoint with roles and examples.
- [docs/setup-guide.md](docs/setup-guide.md) — local, Docker, PostgreSQL and troubleshooting.
