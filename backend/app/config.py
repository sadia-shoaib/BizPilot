"""Application configuration loaded from environment variables."""
import os
from functools import lru_cache
from pathlib import Path
from typing import Annotated, List

from pydantic import field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent
PROJECT_DIR = BACKEND_DIR.parent


def _normalize_database_url(url: str) -> str:
    # SQLAlchemy 2 no longer accepts the legacy postgres:// scheme used by some providers.
    if url.startswith("postgres://"):
        return "postgresql://" + url[len("postgres://"):]
    return url


def _default_database_url() -> str:
    # DATABASE_URL wins when set (pydantic also reads it); POSTGRES_URL is the name
    # injected by the Vercel Postgres/Neon integration.
    for key in ("DATABASE_URL", "POSTGRES_URL"):
        url = os.environ.get(key)
        if url:
            return _normalize_database_url(url)
    # Serverless platforms (e.g. Vercel) mount the bundle read-only; SQLite must live in /tmp.
    if os.environ.get("VERCEL"):
        return "sqlite:////tmp/bizpilot.db"
    return f"sqlite:///{(BACKEND_DIR / 'bizpilot.db').as_posix()}"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(BACKEND_DIR / ".env", PROJECT_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "BizPilot"
    environment: str = "development"  # development | production
    debug: bool = True
    api_prefix: str = "/api"

    # Serverless platforms (e.g. Vercel) mount the bundle read-only; SQLite must live in /tmp.
    database_url: str = _default_database_url()
    seed_on_startup: bool = True

    jwt_secret: str = "change-me-in-production-6f2b1c9a7e"
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 60 * 12

    # LLM Providers: "mock" (or "demo") | "gemini" | "vertex_ai" | "ollama" | "openai"
    # Default is "mock" for guaranteed offline, deterministic testing.
    llm_provider: str = "demo"
    openai_api_key: str = ""
    openai_model: str = "gpt-4o-mini"
    openai_base_url: str = "https://api.openai.com/v1"

    # Google Gemini Developer API
    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.5-flash"

    # Google Cloud Vertex AI / Enterprise Agent Platform
    google_genai_use_enterprise: bool = False
    google_cloud_project: str = "bizpilot-516417"
    google_cloud_location: str = "global"
    vertex_model: str = "gemini-3.8-flash"
    vertex_thinking_level: str = "MEDIUM"

    # Ollama Local Models
    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "llama3.2"

    llm_timeout_seconds: float = 30.0
    llm_max_tool_rounds: int = 4

    enable_scheduler: bool = False
    cors_origins: Annotated[List[str], NoDecode] = ["*"]

    login_rate_limit_per_minute: int = 20
    chat_rate_limit_per_minute: int = 30
    agent_timeout_seconds: int = 60

    frontend_dir: str = str(PROJECT_DIR / "frontend")

    @field_validator("cors_origins", mode="before")
    @classmethod
    def split_origins(cls, value):
        if isinstance(value, str):
            stripped = value.strip()
            if stripped.startswith("["):
                import json

                return json.loads(stripped)
            return [origin.strip() for origin in stripped.split(",") if origin.strip()]
        return value

    @property
    def effective_llm_provider(self) -> str:
        provider = self.llm_provider.strip().lower()
        if provider == "demo":
            return "demo"
        if provider == "mock":
            return "mock"
        if provider in {"vertex_ai", "vertex", "enterprise"}:
            return "vertex_ai"
        if provider in {"gemini", "gemini_developer"}:
            return "gemini"
        if provider in {"ollama", "local"}:
            return "ollama"
        if provider == "openai":
            return "openai"
        return "demo"

    @property
    def active_llm_model(self) -> str:
        prov = self.effective_llm_provider
        if prov == "gemini":
            return self.gemini_model
        if prov == "vertex_ai":
            return self.vertex_model
        if prov == "ollama":
            return self.ollama_model
        if prov == "openai":
            return self.openai_model
        if prov == "mock":
            return "mock-agent-brain-v1"
        return "rule-based demo engine"

    @property
    def demo_mode(self) -> bool:
        return self.effective_llm_provider == "demo"


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
