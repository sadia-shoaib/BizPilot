# Setup Guide

BizPilot runs with zero external services in demo mode: Python + SQLite + a browser. The
optional extras are PostgreSQL, Docker and a live LLM key.

## Prerequisites

| Requirement | Notes |
| --- | --- |
| Python 3.11+ | Tested on 3.13 on Windows and Linux. |
| pip / venv | Bundled with Python. |
| Browser | Recent Chrome/Edge/Firefox with ES2019 support. |
| Docker (optional) | For `docker compose` deployment. |
| PostgreSQL 14+ (optional) | Used by the compose stack. |

No API key is required. Demo mode is the default and is labelled in the UI.

## 1. Local setup (SQLite)

```bash
cd backend
python -m venv .venv
# Windows
.venv\Scripts\activate
# macOS / Linux
source .venv/bin/activate

pip install -r requirements.txt
cp .env.example .env     # optional — defaults work
```

Start the server:

```bash
uvicorn app.main:app --reload --port 8000
```

On first start the app:
1. creates tables from the SQLAlchemy metadata (`create_all`),
2. seeds roles, users, menu, recipes, inventory, suppliers, historical sales and forecasts,
3. mounts the frontend and API.

Then open:

- Landing page — <http://127.0.0.1:8000/>
- Login — <http://127.0.0.1:8000/login>
- Dashboard — <http://127.0.0.1:8000/dashboard>
- API docs — <http://127.0.0.1:8000/docs>

### Demo accounts

| Role | Email | Password |
| --- | --- | --- |
| Admin | `admin@bizpilot.app` | `Admin123!` |
| Manager | `manager@bizpilot.app` | `Manager123!` |
| Staff | `staff@bizpilot.app` | `Staff123!` |
| Customer | `customer@bizpilot.app` | `Customer123!` |

## 2. Environment variables

`backend/.env` (copy of `.env.example`):

| Variable | Default | Purpose |
| --- | --- | --- |
| `DATABASE_URL` | `sqlite:///backend/bizpilot.db` | Any SQLAlchemy URL. |
| `SEED_ON_STARTUP` | `true` | Seed demo data on boot. |
| `JWT_SECRET` | dev placeholder | **Change in production.** |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | `720` | Token lifetime. |
| `LLM_PROVIDER` | `demo` | `demo`, `openai`, `gemini`. |
| `OPENAI_API_KEY` / `GEMINI_API_KEY` | empty | Enable live mode. |
| `ENABLE_SCHEDULER` | `false` | Forecast refresh (6 h) + daily briefing (07:00 UTC). |
| `CORS_ORIGINS` | `*` | Comma-separated origins. |

Behaviour notes:

- Selecting `openai`/`gemini` without a key silently falls back to **demo**. `/api/ai/status`
  reports the effective mode and the UI badge follows it.
- Keys live only in the environment — never in the database, frontend or source.

## 3. Running the tests

```bash
cd backend
pytest
```

- 95 tests across auth, RBAC, menu, orders, inventory, suppliers, procurement, finance,
  insights, agents, AI, dashboard, reports, tools and system.
- Uses an isolated temporary SQLite database (`tests/conftest.py`), disables the scheduler,
  forces demo mode and seeds a fresh dataset.
- No external services or API keys are needed.

## 4. Database migrations (Alembic)

```bash
cd backend
alembic upgrade head
alembic revision --autogenerate -m "describe change"
```

- `migrations/env.py` reads `DATABASE_URL` from app settings.
- One initial revision covers all 26 tables and runs cleanly on a fresh SQLite/PostgreSQL DB.
- `create_all` (startup) and Alembic are alternative paths. For a managed production schema,
  run `alembic upgrade head` on an empty database; don't stack both routines on the same DB.

## 5. Docker (API + PostgreSQL)

```bash
# from the repository root
export JWT_SECRET="$(python -c 'import secrets; print(secrets.token_urlsafe(48))')"
docker compose up --build
```

- API/UI: <http://127.0.0.1:8000>
- PostgreSQL 16 is provisioned with a health check; the API waits for it.
- The app seeds on first boot. Data persists in the `pgdata` volume.
- Pass `LLM_PROVIDER`, `OPENAI_API_KEY` or `GEMINI_API_KEY` in the environment to enable live AI.

Build only the image:

```bash
docker build -t bizpilot .
docker run --rm -p 8000:8000 -e JWT_SECRET=dev-secret bizpilot
```

## 6. Switching to PostgreSQL without Docker

1. `pip install psycopg2-binary` (already in `requirements.txt`).
2. Set `DATABASE_URL=postgresql+psycopg2://user:pass@host:5432/bizpilot`.
3. Either start once with `SEED_ON_STARTUP=true`, or run `alembic upgrade head` and seed via the
   app's seed module.

SQLite-specific pragmas only apply when the URL starts with `sqlite`, so the same models run on
both engines.

## 7. Enabling a live model

```bash
# backend/.env
LLM_PROVIDER=openai
OPENAI_API_KEY=sk-...
OPENAI_MODEL=gpt-4o-mini
```

or

```bash
LLM_PROVIDER=gemini
GEMINI_API_KEY=...
GEMINI_MODEL=gemini-1.5-flash
```

Restart the server. `/api/ai/status` switches to `mode: "live"` and the UI shows a “Live model”
badge. Financial guardrails (approval gates, tool scopes) are unchanged.

## 8. Resetting the demo

As admin: **Settings → Reset demo data** or

```bash
curl -X POST http://127.0.0.1:8000/api/admin/reset-demo \
  -H "Authorization: Bearer $ADMIN_TOKEN" -H "Content-Type: application/json" \
  -d '{"confirm": true}'
```

## Troubleshooting

| Symptom | Fix |
| --- | --- |
| `Address already in use` | Another server on 8000 — stop it or use `--port 8001`. |
| Empty dashboard | Confirm seed ran (`SEED_ON_STARTUP=true`) and check the startup log for errors. |
| Login fails | Demo passwords are case-sensitive; use the table above. |
| “Demo intelligence” badge even with a key | Check `LLM_PROVIDER` and that the matching key env var is non-empty. |
| SQLite “database is locked” | Stop extra writers; SQLite is single-writer. Prefer PostgreSQL for concurrency. |
| Alembic can't import app | Run Alembic from `backend/`; `prepend_sys_path = .` is configured. |
| Charts missing | Chart.js loads from CDN — the UI falls back to tables when offline. |
| 403 on approve | Purchase approval is **admin-only**; managers can draft and send but not approve. |
