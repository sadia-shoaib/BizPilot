# BizPilot — Autonomous AI Business Operations Manager

BizPilot is an autonomous, multi-agent business operations management system designed for university canteens, restaurants, and cafés. Powered by Google Gemini (`gemini-3.8-flash`) through Google Cloud Vertex AI and orchestrated via LangGraph, BizPilot transforms traditional business operations from manual, reactive firefighting into proactive, AI-driven automation with human-in-the-loop governance.

> **Core Loop:** Problem / Opportunity Detected → AI Investigates & Forecasts → Agents Collaborate & Plan → Human Approves Financial Actions → Tools Execute Real Mutations → Results Evaluated.

---

## 1. Problem Statement

Small-to-medium food service businesses, university canteens, and restaurant franchises face recurring operational pain points:
- **Food Spoilage & Wastage:** Inaccurate demand forecasts cause over-prepping and ingredient expiration ($15–25% inventory loss).
- **Stockouts during Peak Hours:** Lack of real-time inventory-to-recipe tracking leads to 86'd menu items during rush hours.
- **Supplier Volatility:** Manually juggling prices, delivery lead times, and reliability ratings across multiple vendors is tedious and error-prone.
- **Fragmented Operations:** Kitchen staff, inventory managers, business owners, and customers operate on siloed tools with zero shared operational intelligence.
- **Uncontrolled Automation Risk:** Business owners cannot trust black-box AI that autonomously commits company funds or modifies supplier orders without oversight.

---

## 2. Project Objectives

1. **Autonomous Operational Intelligence:** Continuously analyze sales patterns, forecast item-level demand, and detect ingredient deficits before stockouts occur.
2. **Supervisory Multi-Agent Orchestration:** Coordinate five specialized AI agents via a supervisory planner that breaks down complex business goals into auditable tasks.
3. **Enterprise Google Cloud Integration:** Integrate Google Cloud Vertex AI (`gemini-3.8-flash`) using the official Google Gen AI Python SDK and Application Default Credentials (ADC).
4. **Strict Human-in-the-Loop Financial Gates:** Require explicit owner approval for any monetary commitment (purchase orders, payment disbursement) before tools execute.
5. **Role-Tailored Operational Dashboards:** Provide specialized, secure portals for Admin (Executive P&L), Manager (Operations Command), Staff (Kitchen Prep Queue), and Customer (Ordering & Order Tracking).
6. **Zero Mockery / True Telemetry:** Every dashboard KPI, chart, and alert is grounded in real database records, and all agent decisions are accompanied by tokens, latency, and cost telemetry.

---

## 3. Main Features

- **Executive & Role Dashboards:** Real-time P&L analytics, kitchen prep queues, inventory alerts, and customer ordering portals.
- **Real-Time POS & Order Pipeline:** `pending` → `confirmed` → `preparing` → `ready` → `completed` with automatic ingredient deduction against recipe bill-of-materials.
- **Supervisory LangGraph Workflows:** Dynamic DAG orchestration with planning, replanning, and human approval pause/resumption states.
- **Multi-Provider AI Architecture:** Unified LLM provider abstraction supporting Google Cloud Vertex AI, Gemini Developer API, local Ollama, and deterministic mock/demo engines.
- **Authorized Tool Registry:** 14 strictly typed, role-scoped tools for inventory adjustments, order lookups, supplier comparisons, and draft PO generation.
- **Agent Activity Center:** Live coordination pipeline visualization, filterable audit feeds, token usage breakdowns, and execution replay.
- **Role-Based Access Control (RBAC):** Four discrete roles (Admin, Manager, Staff, Customer) with token expiration, data masking, and IDOR protection.

---

## 4. Five AI Agents & Responsibilities

```
                                  ┌───────────────────────────────┐
                                  │   Operations Manager Agent    │
                                  │   (Supervisory Planner / HIL) │
                                  └──────────────┬────────────────┘
                                                 │ Coordinates & Plans
                  ┌──────────────────────────────┼──────────────────────────────┐
                  ▼                              ▼                              ▼
      ┌───────────────────────┐      ┌───────────────────────┐      ┌───────────────────────┐
      │  Demand Intelligence  │      │Inventory Intelligence │      │   Procurement Agent   │
      │  • Ridge Regression   │      │  • Stockout Detection │      │  • Supplier Scoring   │
      │  • Surge / Drop Recs  │      │  • Expiry & Waste     │      │  • Draft PO Synthesis │
      └───────────────────────┘      └───────────────────────┘      └───────────────────────┘
                                                                                ▲
                                                                                │
                                                 ┌──────────────────────────────┴───────┐
                                                 │        Customer Service Agent        │
                                                 │  • Menu Q&A & Dietary Guidance       │
                                                 │  • Sentiment & Order Tracking        │
                                                 └──────────────────────────────────────┘
```

1. **Operations Manager Agent (Supervisor):**
   - Ingests natural language business objectives, determines intent, and generates structured execution plans with `thinking_level="HIGH"`.
   - Delegates subtasks to specialized agents, monitors step execution, replans on unexpected failures, and gates purchase order issuance for human sign-off.
2. **Demand Intelligence Agent:**
   - Combines statistical ML (scikit-learn Ridge regression with day-of-week seasonality) and Gemini LLM reasoning to interpret demand fluctuations, detect volume anomalies, and advise kitchen batch prep quantities.
3. **Inventory Intelligence Agent:**
   - Reconciles ingredient requirements against live stock levels, identifies supply shortfalls, diagnoses root causes, and generates promotional rescue bundles for expiring inventory.
4. **Procurement Agent:**
   - Evaluates approved suppliers using multi-criteria weighted scoring (Price 60%, Lead Time 25%, Reliability Rating 15%), drafts purchase orders, and handles emergency rerouting during supplier stockouts.
5. **Customer Service Agent:**
   - Assists customers with personalized menu recommendations and dietary filtering (e.g., dairy-free, vegetarian), analyzes feedback sentiment, and maintains customer data isolation (strict masking of costs, profits, and supplier identities).

---

## 5. Multi-Agent Architecture & Collaboration

BizPilot leverages **LangGraph** to implement a stateful multi-agent DAG:

1. **Goal Ingestion & Intent Classification:** The Operations Agent parses the operational trigger (e.g., Morning Briefing, Low Stock Alert, Manual Goal).
2. **Dynamic Task Decomposition:** Creates an ordered plan assigning tasks to Demand, Inventory, or Procurement agents.
3. **Step Execution & Inter-Agent Messaging:** Each agent executes authorized tools, records observations, and passes validated state payloads to the shared workflow graph.
4. **Human Approval Gate (Interrupt):** When a purchase order is synthesized, the workflow transitions to `awaiting_approval`. Execution suspends until the business owner reviews and confirms or rejects via the UI.
5. **Resumption & Audited Tool Execution:** Upon approval, the workflow resumes: the PO is marked approved, supplier notifications are simulated, and inventory movement records are queued.
6. **Dynamic Replanning & Failure Recovery:** If a supplier cannot fulfill an order or an action fails, the Operations Agent re-evaluates constraints and reroutes procurement to secondary vendors.

---

## 6. Technology Stack

- **Backend:** Python 3.11+ (FastAPI 0.115, SQLAlchemy 2.0, Pydantic v2)
- **AI & Orchestration:** Google Cloud Vertex AI (`google-genai` SDK), LangGraph 0.2+, Gemini 3.8 Flash
- **Machine Learning & Analytics:** scikit-learn (Ridge regression), NumPy, pandas
- **Database:** SQLite (development/local) with full PostgreSQL 16 compatibility; Alembic migrations
- **Background Jobs:** APScheduler (automated demand refresh, daily briefings)
- **Frontend:** Vanilla JavaScript (ES6+ modular architecture, zero npm build step), HTML5, CSS3, Bootstrap 5, Chart.js 4.4, Lucide Icons, Toastify, SweetAlert2
- **Testing:** pytest, FastAPI TestClient (185+ offline tests, dedicated live Vertex AI test suite)

---

## 7. Project Directory Structure

```
BizPilot/
├── backend/
│   ├── app/
│   │   ├── agents/               # 5 domain agents + supervisory LangGraph workflows
│   │   │   ├── providers/        # Vertex AI, Gemini Developer, Ollama, Mock providers
│   │   │   ├── base.py           # Agent base class, messaging, telemetry logging
│   │   │   ├── operations_agent.py # Supervisor planner & replanner
│   │   │   ├── demand_agent.py   # Demand forecasting & interpretation
│   │   │   ├── inventory_agent.py # Stockout evaluation & waste mitigation
│   │   │   ├── procurement_agent.py # Sourcing optimization & supplier failure recovery
│   │   │   ├── customer_agent.py # Dietary recommendation & sentiment analysis
│   │   │   └── workflows.py      # LangGraph multi-agent DAGs & approval resumption
│   │   ├── api/                  # 14 REST API routers (auth, orders, inventory, agents...)
│   │   ├── models/               # SQLAlchemy ORM models (26 entities)
│   │   ├── schemas/              # Pydantic v2 validation models
│   │   ├── services/             # Domain business logic (orders, inventory, finance...)
│   │   ├── tools/                # 14 strictly typed, authorized agent tools
│   │   ├── seed/                 # Deterministic demo dataset generator
│   │   ├── config.py             # Pydantic Settings configuration
│   │   ├── database.py           # Database engine & sessionmaker
│   │   ├── main.py               # FastAPI application entrypoint & static mounts
│   │   ├── scheduler.py          # APScheduler background tasks
│   │   └── security.py           # PBKDF2 password hashing, JWT auth, RBAC guards
│   ├── migrations/               # Alembic schema migrations
│   ├── tests/                    # 185+ unit, integration, and live tests
│   ├── .env.example              # Sanitized environment template
│   ├── alembic.ini               # Alembic configuration
│   ├── pytest.ini                # Pytest configuration & markers
│   └── requirements.txt          # Python dependencies
├── docs/                         # Technical documentation
│   ├── api-documentation.md      # Complete REST API reference
│   ├── architecture.md           # Deep architectural specification
│   └── setup-guide.md            # Detailed environment setup guide
├── frontend/                     # Vanilla JS responsive web application
│   ├── css/theme.css             # Unified dark/light design system
│   ├── js/                       # Modular frontend architecture
│   │   ├── api.js                # Authenticated API client & error handling
│   │   ├── app.js                # Router, navigation & session management
│   │   ├── ui.js                 # Reusable UI components, charts & modals
│   │   └── views/                # 12 view controllers (overview, agents, sales...)
│   ├── dashboard.html            # Main application SPA container
│   ├── index.html                # Product landing page
│   └── login.html                # Authentication portal with demo account switcher
├── Dockerfile                    # Containerization specification
├── docker-compose.yml            # Multi-container orchestration (App + PostgreSQL)
├── .gitignore                    # Secrets, cache, and artifact exclusion rules
└── README.md                     # Comprehensive project documentation
```

---

## 8. Installation Requirements

- **Python:** 3.11, 3.12, or 3.13 (tested on Python 3.13)
- **Node.js (Optional):** Only if you wish to run `node -c` syntax validation on frontend scripts
- **Google Cloud CLI (`gcloud`):** Required only if running live Vertex AI inference via Application Default Credentials
- **Operating System:** Windows, macOS, or Linux

---

## 9. Quick Setup & Local Execution

### Step 1: Clone the Repository
```bash
git clone https://github.com/your-username/BizPilot.git
cd BizPilot
```

### Step 2: Set Up Virtual Environment & Dependencies
```bash
# Create and activate virtual environment
python -m venv .venv

# Windows (PowerShell):
.venv\Scripts\Activate.ps1
# macOS/Linux:
source .venv/bin/activate

# Install backend dependencies
pip install -r backend/requirements.txt
```

### Step 3: Configure Environment Variables
```bash
# Copy template to active configuration
cp backend/.env.example backend/.env
```

By default, `backend/.env` is configured with `LLM_PROVIDER=demo`, allowing full local execution with deterministic rule-based intelligence without requiring any API keys or cloud credentials.

### Step 4: Start the Application Server
```bash
# Run server with live reload on port 8000
python -m uvicorn app.main:app --app-dir backend --reload --port 8000
```

The database initializes automatically on startup (`SEED_ON_STARTUP=true`), populating products, ingredients, recipes, suppliers, 45 days of sales history, and 4 role-based user accounts.

### Step 5: Access the Web Application
- **Landing Page:** <http://127.0.0.1:8000>
- **Login Portal:** <http://127.0.0.1:8000/login>
- **Operations Dashboard:** <http://127.0.0.1:8000/dashboard>
- **Interactive Swagger API Docs:** <http://127.0.0.1:8000/api/docs>

---

## 10. Google Cloud Vertex AI Configuration

To enable genuine Gemini reasoning through Google Cloud Vertex AI:

### Prerequisites:
1. Google Cloud Project with the **Vertex AI API** (`aiplatform.googleapis.com`) enabled.
2. Google Cloud CLI installed (`gcloud auth application-default login`).

### Configure `backend/.env`:
```env
LLM_PROVIDER=vertex_ai
GOOGLE_GENAI_USE_ENTERPRISE=true
GOOGLE_CLOUD_PROJECT=your-gcp-project-id
GOOGLE_CLOUD_LOCATION=global
VERTEX_MODEL=gemini-3.8-flash
VERTEX_THINKING_LEVEL=MEDIUM
```

### Authentication:
BizPilot uses Application Default Credentials (ADC). When running locally:
```bash
gcloud auth application-default login
```
On Google Cloud (Cloud Run, GKE, Compute Engine), the attached service account provides credentials automatically.

---

## 11. User Roles & Demo Accounts

The database includes 4 pre-seeded demo accounts:

| Role | Email | Password | Allowed Dashboards & Capabilities |
| :--- | :--- | :--- | :--- |
| **Admin (Owner)** | `admin@bizpilot.app` | `Admin123!` | Full access: Executive P&L, PO Approval, Settings, User Management |
| **Manager** | `manager@bizpilot.app` | `Manager123!` | Operations Center, Kitchen Queues, Workflows, Stock Adjustments |
| **Staff** | `staff@bizpilot.app` | `Staff123!` | Kitchen Line Tickets, Batch Prep, Stock Availability (No Financials) |
| **Customer** | `customer@bizpilot.app` | `Customer123!` | Customer Menu, Order Placement, Order Tracker, Loyalty Rewards |

---

## 12. Example Business Workflows

### Workflow 1: Autonomous Demand-to-Procurement with Human Gate
1. **Trigger:** Daily morning briefing or inventory shortfall detection.
2. **Demand Agent:** Projects 24-hour demand for breakfast items (e.g., Masala Chai, Chicken Biryani) using Ridge regression + Gemini narrative.
3. **Inventory Agent:** Computes ingredient requirements against current stock, detecting a 12 kg milk deficit.
4. **Procurement Agent:** Scores registered dairy suppliers on price, lead time, and reliability. Synthesizes draft purchase order `PO-20261203-001`.
5. **Human Gate:** Workflow halts at `awaiting_approval`. An in-app alert prompts the Owner/Admin.
6. **Approval & Resumption:** The Admin clicks **Approve** in the Agent Activity Center. The PO status transitions to `approved`, stock movements are logged, and the workflow finishes with status `completed`.

### Workflow 2: Food Waste Mitigation & Expiry Rescue
1. **Inventory Agent:** Identifies ingredients nearing expiration within 48 hours (e.g., fresh paneer).
2. **Operations Agent:** Proposes promotional combo meals and kitchen prep priorities to exhaust perishable ingredients.
3. **Tool Execution:** Automatically tags affected menu items with promotional badges and logs the risk mitigation action.

### Workflow 3: Customer Dietary Guidance with Strict Isolation
1. **Customer:** Requests dairy-free, budget-friendly meal suggestions.
2. **Customer Agent:** Analyzes active menu items and returns tailored dish recommendations with nutritional rationale.
3. **Data Isolation Filter:** Automatically removes supplier names, wholesale costs, margins, and raw inventory quantities from the customer payload.

---

## 13. Testing Instructions

### Run Full Offline Backend Test Suite (185+ Tests)
```bash
# From repository root:
$env:PYTHONPATH="backend"; pytest backend/tests -m "not live" -v
```
All 185 tests execute in an isolated in-memory SQLite database in ~15 seconds without consuming cloud credits or network bandwidth.

### Run Controlled Live Vertex AI Verification
```bash
# Verify Google Cloud ADC is active, then execute:
$env:PYTHONPATH="backend"; python backend/tests/test_live_phase3_vertex.py
```
This script tests:
1. Operations Agent (Live planning with `thinking_level="HIGH"`)
2. Demand Intelligence Agent (Live forecast interpretation)
3. Inventory Intelligence Agent (Live shortage investigation)
4. Procurement Agent (Live supplier trade-off evaluation)
5. Customer Service Agent (Live dietary recommendations)
6. End-to-end supervisory LangGraph workflow with human approval gate & resumption
7. Token consumption tracking and cost calculation ($0.15/1M input, $0.60/1M output)

### Run Frontend Syntax Checks
```bash
# Verify all 15 frontend JavaScript modules:
Get-ChildItem -Path "frontend/js" -Recurse -Filter "*.js" | ForEach-Object { node -c $_.FullName }
```

---

## 14. Docker Deployment

BizPilot includes full containerization for production deployment:

```bash
# Build and launch FastAPI + PostgreSQL 16
docker compose up --build
```
The application will be accessible at <http://localhost:8000>.

---

## 15. Known Limitations & Future Roadmap

- **Model Context Window Optimization:** While Gemini 3.8 Flash handles high context with ease, long-running agent conversations are periodically summarized to conserve tokens.
- **Payment Processing:** Payment capture is simulated with audited state transitions (`unpaid` → `paid`); integration with Stripe or square is planned for Phase 7.
- **Multilingual Support:** The customer service agent supports natural language English; expanding to multi-language canteen menus is on the roadmap.
- **Promotional Credit Verification:** Google Cloud promotional credit eligibility is subject to billing account status in the Google Cloud Console.

---

## 16. Academic & Hackathon Verification Checklist

- [x] Multi-agent supervisory architecture implemented via LangGraph.
- [x] Official Google Gen AI Python SDK integration via Vertex AI Enterprise Agent Platform.
- [x] Google Cloud project `bizpilot-516417` with model `gemini-3.8-flash` tested live.
- [x] Thinking configuration modernized (`thinking_level=MEDIUM/HIGH`, zero deprecated `thinking_budget`).
- [x] Human-in-the-loop approval gate for financial mutations.
- [x] 14 authorized agent tools verified against role permissions.
- [x] 4 role-specific dashboards with strict data isolation.
- [x] 185 offline tests passing with 100% reliability.
- [x] Clean directory structure, sanitized `.env.example`, and zero exposed credentials.
