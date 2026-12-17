from functools import lru_cache
from pathlib import Path

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[3]  # memgate/


class Settings(BaseSettings):
    # Looks for .env in memgate/ first, then one level up (Agent Memory/).
    model_config = SettingsConfigDict(
        env_file=(PROJECT_ROOT / ".env", PROJECT_ROOT.parent / ".env"),
        extra="ignore",
    )

    database_url: str
    # API clients send this in X-API-Key. Unset means the API rejects everything.
    memory_api_key: str | None = None
    enable_demo: bool = True  # the attack demo in the chat UI; switch off outside demos
    refund_approval_threshold: float = 0.0  # above this, refunds require approval
    email_allowlist: list[str] = ["example.com"]  # only send to these domains
    llm_provider: str = "openai"  # "openai" | "anthropic" (keys are picked in llm.py)
    extractor_model: str = "gpt-4o-mini"  # must match the provider
    openai_api_key: str | None = None
    anthropic_api_key: str | None = None
    qdrant_url: str = "http://localhost:6333"
    memory_collection: str = "memgate_memories"
    embedding_model: str = "text-embedding-3-small"
    embedding_dims: int = 1536
    planner_model: str = "gpt-4o-mini"
    attacker_model: str = "gpt-4o-mini"
    judge_model: str = "gpt-4o-mini"

    @field_validator("database_url")
    @classmethod
    def use_psycopg3_driver(cls, v: str) -> str:
        # Accept plain postgresql:// / postgres:// and pin the psycopg (v3) driver.
        for prefix in ("postgresql://", "postgres://"):
            if v.startswith(prefix):
                return "postgresql+psycopg://" + v[len(prefix) :]
        return v


@lru_cache
def get_settings() -> Settings:
    return Settings()
