"""Application configuration loaded from environment variables."""
from functools import lru_cache
from pathlib import Path
from typing import List

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent
PROJECT_DIR = BACKEND_DIR.parent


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

    database_url: str = f"sqlite:///{(BACKEND_DIR / 'bizpilot.db').as_posix()}"
    seed_on_startup: bool = True

    jwt_secret: str = "change-me-in-production-6f2b1c9a7e"
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 60 * 12

    # LLM: demo | openai | gemini. Demo mode never calls an external model and is
    # always labelled as rule-based simulated intelligence in the UI.
    llm_provider: str = "demo"
    openai_api_key: str = ""
    openai_model: str = "gpt-4o-mini"
    openai_base_url: str = "https://api.openai.com/v1"
    gemini_api_key: str = ""
    gemini_model: str = "gemini-1.5-flash"
    llm_timeout_seconds: float = 30.0
    llm_max_tool_rounds: int = 4

    enable_scheduler: bool = False
    cors_origins: List[str] = ["*"]

    login_rate_limit_per_minute: int = 20
    chat_rate_limit_per_minute: int = 30
    agent_timeout_seconds: int = 60

    frontend_dir: str = str(PROJECT_DIR / "frontend")

    @field_validator("cors_origins", mode="before")
    @classmethod
    def split_origins(cls, value):
        if isinstance(value, str):
            return [origin.strip() for origin in value.split(",") if origin.strip()]
        return value

    @property
    def effective_llm_provider(self) -> str:
        provider = self.llm_provider.strip().lower()
        if provider == "openai" and not self.openai_api_key:
            return "demo"
        if provider == "gemini" and not self.gemini_api_key:
            return "demo"
        if provider not in {"openai", "gemini", "demo"}:
            return "demo"
        return provider

    @property
    def demo_mode(self) -> bool:
        return self.effective_llm_provider == "demo"


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
