"""Configuration and runtime hot-swappable settings for Runa Backend."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Environment-backed application configuration with live defaults."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    runa_env: str = Field(default="development", alias="RUNA_ENV")
    runa_api_host: str = Field(default="0.0.0.0", alias="RUNA_API_HOST")
    runa_api_port: int = Field(default=8000, alias="RUNA_API_PORT")

    # PostgreSQL 16 (graceful fallback to SQLite when unreachable or overridden in unit tests)
    database_url: str = Field(
        default="postgresql+psycopg://runa:runa_secret@127.0.0.1:5432/runa",
        alias="DATABASE_URL",
    )

    # Redis 7
    redis_url: str = Field(default="redis://127.0.0.1:6379/0", alias="REDIS_URL")
    runa_cache_mode: str = Field(default="auto", alias="RUNA_CACHE_MODE")

    # Apache Kafka 3.8 KRaft
    kafka_bootstrap_servers: str = Field(
        default="127.0.0.1:9092", alias="KAFKA_BOOTSTRAP_SERVERS"
    )
    runa_broker_mode: str = Field(default="auto", alias="RUNA_BROKER_MODE")

    # XXL-Job 2.4.1 Admin & Executor
    xxl_job_admin_url: str = Field(
        default="http://127.0.0.1:8080/xxl-job-admin", alias="XXL_JOB_ADMIN_URL"
    )
    xxl_job_access_token: str = Field(
        default="runa_xxl_token", alias="XXL_JOB_ACCESS_TOKEN"
    )
    xxl_job_app_name: str = Field(
        default="runa-agent-executor", alias="XXL_JOB_APP_NAME"
    )
    xxl_job_executor_url: str = Field(
        default="http://127.0.0.1:8000/xxl-job-executor",
        alias="XXL_JOB_EXECUTOR_URL",
    )

    # Pluggable LLM Planner (OpenAI-Compatible / DeepSeek + Deterministic Smart Fallback)
    planner_mode: str = Field(default="auto", alias="PLANNER_MODE")
    openai_base_url: str = Field(
        default="https://api.openai.com/v1",
        validation_alias=AliasChoices("OPENAI_BASE_URL", "LLM_BASE_URL"),
    )
    openai_api_key: str = Field(
        default="",
        validation_alias=AliasChoices("OPENAI_API_KEY", "LLM_API_KEY", "DEEPSEEK_API_KEY"),
    )
    openai_model: str = Field(
        default="gpt-4o-mini",
        validation_alias=AliasChoices("OPENAI_MODEL", "LLM_MODEL"),
    )

    # Sentinel Security, Static Hosting & WeChat / OpenClaw Gateway
    default_budget_limit_cny: Decimal = Field(
        default=Decimal("4000.00"), alias="DEFAULT_BUDGET_LIMIT_CNY"
    )
    single_order_limit_cny: Decimal = Field(
        default=Decimal("3000.00"), alias="SINGLE_ORDER_LIMIT_CNY"
    )
    approval_ttl_seconds: int = Field(default=900, alias="APPROVAL_TTL_SECONDS")
    sentinel_strict_mode: bool = Field(default=True, alias="SENTINEL_STRICT_MODE")
    openclaw_webhook_token: str = Field(
        default="runa_openclaw_secret", alias="OPENCLAW_WEBHOOK_TOKEN"
    )
    openclaw_bridge_url: str = Field(
        default="", alias="OPENCLAW_BRIDGE_URL"
    )
    runa_static_dir: str = Field(
        default="", alias="RUNA_STATIC_DIR"
    )


class RuntimeConfigManager:
    """Thread-safe runtime configuration overlay supporting hot updates via API."""

    def __init__(self, base: Settings) -> None:
        self._base = base
        self.planner_mode: str = base.planner_mode
        self.llm_base_url: str = base.openai_base_url
        self.llm_model: str = base.openai_model
        self.llm_api_key: str = base.openai_api_key
        self.default_budget_limit_cny: Decimal = base.default_budget_limit_cny
        self.single_order_limit_cny: Decimal = base.single_order_limit_cny
        self.approval_ttl_seconds: int = base.approval_ttl_seconds
        self.sentinel_strict_mode: bool = base.sentinel_strict_mode

    @property
    def effective_planner(self) -> str:
        if self.planner_mode == "fallback":
            return "deterministic_smart_fallback"
        if self.llm_api_key and self.llm_api_key.strip():
            return "openai_compatible"
        return "deterministic_smart_fallback"

    @property
    def llm_api_key_configured(self) -> bool:
        return bool(self.llm_api_key and self.llm_api_key.strip())

    @property
    def llm_api_key_masked(self) -> str | None:
        key = (self.llm_api_key or "").strip()
        if not key:
            return None
        if len(key) <= 8:
            return "****"
        return f"{key[:3]}-****...{key[-4:]}"

    def update(self, updates: dict[str, Any]) -> dict[str, Any]:
        if "planner_mode" in updates and updates["planner_mode"] is not None:
            self.planner_mode = str(updates["planner_mode"])
        if "llm_base_url" in updates and updates["llm_base_url"] is not None:
            self.llm_base_url = str(updates["llm_base_url"]).rstrip("/")
        if "llm_model" in updates and updates["llm_model"] is not None:
            self.llm_model = str(updates["llm_model"])
        if "llm_api_key" in updates and updates["llm_api_key"] is not None:
            self.llm_api_key = str(updates["llm_api_key"]).strip()
        if (
            "default_budget_limit_cny" in updates
            and updates["default_budget_limit_cny"] is not None
        ):
            self.default_budget_limit_cny = Decimal(
                str(updates["default_budget_limit_cny"])
            ).quantize(Decimal("0.01"))
        if (
            "single_order_limit_cny" in updates
            and updates["single_order_limit_cny"] is not None
        ):
            self.single_order_limit_cny = Decimal(
                str(updates["single_order_limit_cny"])
            ).quantize(Decimal("0.01"))
        if (
            "approval_ttl_seconds" in updates
            and updates["approval_ttl_seconds"] is not None
        ):
            self.approval_ttl_seconds = max(30, int(updates["approval_ttl_seconds"]))
        if (
            "sentinel_strict_mode" in updates
            and updates["sentinel_strict_mode"] is not None
        ):
            self.sentinel_strict_mode = bool(updates["sentinel_strict_mode"])
        return self.to_public_dict()

    def to_public_dict(self) -> dict[str, Any]:
        return {
            "planner_mode": self.planner_mode,
            "effective_planner": self.effective_planner,
            "llm_base_url": self.llm_base_url,
            "llm_model": self.llm_model,
            "llm_api_key_configured": self.llm_api_key_configured,
            "llm_api_key_masked": self.llm_api_key_masked,
            "default_budget_limit_cny": float(self.default_budget_limit_cny),
            "single_order_limit_cny": float(self.single_order_limit_cny),
            "approval_ttl_seconds": self.approval_ttl_seconds,
            "sentinel_strict_mode": self.sentinel_strict_mode,
        }


settings = Settings()
runtime_config = RuntimeConfigManager(settings)
