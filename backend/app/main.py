"""BizPilot FastAPI application entrypoint."""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app import __version__
from app.api import api_router
from app.config import settings
from app.database import Base, engine

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger("bizpilot")


@asynccontextmanager
async def lifespan(app: FastAPI):
    Base.metadata.create_all(bind=engine)
    if settings.seed_on_startup:
        from app.seed import seed_if_empty

        if seed_if_empty():
            logger.info("Demo data seeded. Login with admin@bizpilot.app / Admin123!")
    if settings.enable_scheduler:
        from app.scheduler import shutdown_scheduler, start_scheduler

        start_scheduler()
    logger.info("BizPilot started in %s mode (AI: %s)", settings.environment, settings.effective_llm_provider)
    yield
    if settings.enable_scheduler:
        from app.scheduler import shutdown_scheduler

        shutdown_scheduler()


app = FastAPI(
    title="BizPilot API",
    description=(
        "Autonomous AI business operations manager for a university canteen. "
        "Five specialised agents coordinate through authorised tools and workflows."
    ),
    version=__version__,
    lifespan=lifespan,
    docs_url="/api/docs",
    redoc_url="/api/redoc",
    openapi_url="/api/openapi.json",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception):
    logger.exception("Unhandled error on %s %s", request.method, request.url.path)
    return JSONResponse(
        status_code=500,
        content={"detail": "An internal error occurred. Please try again."},
    )


app.include_router(api_router, prefix=settings.api_prefix)


FRONTEND_DIR = Path(settings.frontend_dir)


@app.get("/", include_in_schema=False)
def landing():
    return FileResponse(FRONTEND_DIR / "index.html")


@app.get("/login", include_in_schema=False)
def login_page():
    return FileResponse(FRONTEND_DIR / "login.html")


@app.get("/dashboard", include_in_schema=False)
def dashboard_page():
    return FileResponse(FRONTEND_DIR / "dashboard.html")


if FRONTEND_DIR.exists():
    app.mount("/", StaticFiles(directory=str(FRONTEND_DIR), html=True), name="frontend")
