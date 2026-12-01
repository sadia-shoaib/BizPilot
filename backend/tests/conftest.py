"""Shared pytest fixtures.

The suite runs against a throw-away SQLite database that is seeded once per
session with the same deterministic demo data used by the application. The
DATABASE_URL environment variable must be set before importing app modules.
"""
from __future__ import annotations

import os
import sys
import tempfile
import uuid
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))

_TMP_DIR = Path(tempfile.mkdtemp(prefix="bizpilot-tests-"))
os.environ["DATABASE_URL"] = "sqlite:///" + (_TMP_DIR / "test.db").as_posix()
os.environ["SEED_ON_STARTUP"] = "false"
os.environ["ENABLE_SCHEDULER"] = "false"
os.environ["LLM_PROVIDER"] = "demo"
os.environ["OPENAI_API_KEY"] = ""
os.environ["GEMINI_API_KEY"] = ""
os.environ["JWT_SECRET"] = "test-only-secret"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.database import Base, SessionLocal, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.models.user import User  # noqa: E402
from app.security import create_access_token  # noqa: E402
from app.seed import seed_all  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def seeded_database():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        seed_all(db)
    finally:
        db.close()
    yield


@pytest.fixture(scope="session")
def client(seeded_database):
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture(scope="session")
def tokens(seeded_database):
    db = SessionLocal()
    try:
        return {
            user.role_name: {"Authorization": f"Bearer {create_access_token(user)}"}
            for user in db.query(User).all()
        }
    finally:
        db.close()


@pytest.fixture()
def db(seeded_database):
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture()
def unique():
    return lambda prefix="item": f"{prefix}-{uuid.uuid4().hex[:10]}"
