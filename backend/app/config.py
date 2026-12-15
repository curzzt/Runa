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

    # Pluggable LLM Planner (DeepSeek-V4.1-Flash-1214 latest default + OpenAI-Compatible + Deterministic Fallback)
    planner_mode: str = Field(default="auto", alias="PLANNER_MODE")
    openai_base_url: str = Field(
        default="https://api.deepseek.com/v1",
        validation_alias=AliasChoices("DEEPSEEK_BASE_URL", "OPENAI_BASE_URL", "LLM_BASE_URL"),
    )
    openai_api_key: str = Field(
        default="",
        validation_alias=AliasChoices("DEEPSEEK_API_KEY", "OPENAI_API_KEY", "LLM_API_KEY"),
    )
    openai_model: str = Field(
        default="deepseek-flash",
        validation_alias=AliasChoices("DEEPSEEK_MODEL", "OPENAI_MODEL", "LLM_MODEL"),
    )
    llm_thinking_enabled: bool = Field(
        default=True,
        validation_alias=AliasChoices("DEEPSEEK_THINKING_ENABLED", "LLM_THINKING_ENABLED"),
    )
    llm_reasoning_effort: str = Field(
        default="high",
        validation_alias=AliasChoices("DEEPSEEK_REASONING_EFFORT", "LLM_REASONING_EFFORT"),
    )
    memory_max_history_messages: int = Field(
        default=16,
        validation_alias=AliasChoices("MEMORY_MAX_HISTORY_MESSAGES", "LLM_CONTEXT_WINDOW_MESSAGES"),
    )
    muse_max_react_rounds: int = Field(
        default=20,
        validation_alias=AliasChoices("MUSE_MAX_REACT_ROUNDS", "AGENT_MAX_REACT_ROUNDS"),
    )
    muse_max_wall_seconds: float = Field(
        default=150.0,
        validation_alias=AliasChoices("MUSE_MAX_WALL_SECONDS", "AGENT_MAX_WALL_SECONDS"),
    )
    muse_max_context_chars: int = Field(
        default=96000,
        validation_alias=AliasChoices("MUSE_MAX_CONTEXT_CHARS", "AGENT_MAX_CONTEXT_CHARS"),
    )

    # Multi-Account Auth & Session Signing
    auth_secret_key: str = Field(
        default="runa_multi_account_hmac_secret_2026",
        alias="RUNA_AUTH_SECRET_KEY",
    )
    default_owner_password: str = Field(
        default="runa123456",
        alias="RUNA_DEFAULT_OWNER_PASSWORD",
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
    wechat_allowed_users: str = Field(
        default="", alias="WECHAT_ALLOWED_USERS"
    )

    # Enterprise WeChat (WeCom / 企业微信自建应用 — Route A)
    wecom_enabled: bool = Field(default=False, alias="WECOM_ENABLED")
    wecom_corp_id: str = Field(default="", alias="WECOM_CORP_ID")
    wecom_agent_id: str = Field(default="", alias="WECOM_AGENT_ID")
    wecom_corp_secret: str = Field(default="", alias="WECOM_CORP_SECRET")
    wecom_token: str = Field(default="", alias="WECOM_TOKEN")
    wecom_encoding_aes_key: str = Field(default="", alias="WECOM_ENCODING_AES_KEY")
    wecom_allowed_users: str = Field(default="", alias="WECOM_ALLOWED_USERS")
    wecom_default_to_user: str = Field(default="", alias="WECOM_DEFAULT_TO_USER")

    # Live Travel Connectors (12306, Ctrip, Fliggy, Meituan, Atour)
    # Modes: "live" (real HTTP/Playwright/API, never fake data), "hybrid" (real first), "simulation" (test/demo sandbox)
    travel_connector_mode: str = Field(default="live", alias="TRAVEL_CONNECTOR_MODE")
    runa_browser_profiles_dir: str = Field(
        default="~/.runa/profiles", alias="RUNA_BROWSER_PROFILES_DIR"
    )
    playwright_headless: bool = Field(default=True, alias="PLAYWRIGHT_HEADLESS")
    travel_fetch_timeout_sec: float = Field(default=18.0, alias="TRAVEL_FETCH_TIMEOUT_SEC")
    ctrip_api_base_url: str = Field(default="", alias="CTRIP_API_BASE_URL")
    ctrip_api_key: str = Field(default="", alias="CTRIP_API_KEY")
    fliggy_api_base_url: str = Field(default="", alias="FLIGGY_API_BASE_URL")
    fliggy_api_key: str = Field(default="", alias="FLIGGY_API_KEY")
    meituan_api_base_url: str = Field(default="", alias="MEITUAN_API_BASE_URL")
    meituan_api_key: str = Field(default="", alias="MEITUAN_API_KEY")
    atour_api_base_url: str = Field(default="", alias="ATOUR_API_BASE_URL")
    atour_api_key: str = Field(default="", alias="ATOUR_API_KEY")

    runa_static_dir: str = Field(
        default="", alias="RUNA_STATIC_DIR"
    )
    runa_public_base_url: str = Field(
        default="", alias="RUNA_PUBLIC_BASE_URL"
    )
    wechat_card_images_enabled: bool = Field(
        default=True, alias="WECHAT_CARD_IMAGES_ENABLED"
    )


def _mask_secret(raw: str | None) -> str | None:
    key = (raw or "").strip()
    if not key:
        return None
    if len(key) <= 8:
        return "****"
    return f"{key[:3]}-****...{key[-4:]}"


def _parse_csv_users(raw: str | None) -> list[str]:
    if not raw:
        return []
    return [u.strip() for u in raw.replace(";", ",").split(",") if u.strip()]


class RuntimeConfigManager:
    """Thread-safe runtime configuration overlay supporting hot updates via API."""

    def __init__(self, base: Settings) -> None:
        self._base = base
        self.planner_mode: str = base.planner_mode
        self.llm_base_url: str = base.openai_base_url
        self.llm_model: str = base.openai_model
        self.llm_api_key: str = base.openai_api_key
        self.llm_thinking_enabled: bool = base.llm_thinking_enabled
        effort = (base.llm_reasoning_effort or "high").strip().lower()
        self.llm_reasoning_effort: str = effort if effort in ("low", "high", "max") else "high"
        self.muse_max_react_rounds: int = max(3, min(40, int(base.muse_max_react_rounds)))
        self.muse_max_wall_seconds: float = max(15.0, min(600.0, float(base.muse_max_wall_seconds)))
        self.muse_max_context_chars: int = max(16000, min(400000, int(base.muse_max_context_chars)))
        self.default_budget_limit_cny: Decimal = base.default_budget_limit_cny
        self.single_order_limit_cny: Decimal = base.single_order_limit_cny
        self.approval_ttl_seconds: int = base.approval_ttl_seconds
        self.sentinel_strict_mode: bool = base.sentinel_strict_mode

        # WeCom (Route A) runtime settings
        self.wecom_enabled: bool = base.wecom_enabled
        self.wecom_corp_id: str = base.wecom_corp_id
        self.wecom_agent_id: str = base.wecom_agent_id
        self.wecom_corp_secret: str = base.wecom_corp_secret
        self.wecom_token: str = base.wecom_token
        self.wecom_encoding_aes_key: str = base.wecom_encoding_aes_key
        self.wecom_allowed_users: str = base.wecom_allowed_users
        self.wecom_default_to_user: str = base.wecom_default_to_user
        self.wechat_allowed_users: str = base.wechat_allowed_users

        # Live Travel Connector runtime mode
        self.travel_connector_mode: str = base.travel_connector_mode.strip().lower() or "live"
        self.runa_browser_profiles_dir: str = base.runa_browser_profiles_dir
        self.playwright_headless: bool = base.playwright_headless
        self.travel_fetch_timeout_sec: float = base.travel_fetch_timeout_sec

    @property
    def wecom_allowed_users_list(self) -> list[str]:
        return _parse_csv_users(self.wecom_allowed_users)

    @property
    def wechat_allowed_users_list(self) -> list[str]:
        return _parse_csv_users(self.wechat_allowed_users)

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
        return _mask_secret(self.llm_api_key)

    @property
    def llm_model_display_name(self) -> str:
        m = (self.llm_model or "").strip().lower()
        if m == "deepseek-flash":
            return "DeepSeek-V4.1-Flash-1214 (deepseek-flash)"
        if m == "deepseek-v4-pro":
            return "DeepSeek-V4-Pro-0813 (deepseek-v4-pro)"
        return self.llm_model

    def update(self, updates: dict[str, Any]) -> dict[str, Any]:
        if "planner_mode" in updates and updates["planner_mode"] is not None:
            self.planner_mode = str(updates["planner_mode"])
        if "llm_base_url" in updates and updates["llm_base_url"] is not None:
            self.llm_base_url = str(updates["llm_base_url"]).rstrip("/")
        if "llm_model" in updates and updates["llm_model"] is not None:
            self.llm_model = str(updates["llm_model"]).strip()
        if "llm_api_key" in updates and updates["llm_api_key"] is not None:
            self.llm_api_key = str(updates["llm_api_key"]).strip()
        if "llm_thinking_enabled" in updates and updates["llm_thinking_enabled"] is not None:
            self.llm_thinking_enabled = bool(updates["llm_thinking_enabled"])
        if "llm_reasoning_effort" in updates and updates["llm_reasoning_effort"] is not None:
            effort = str(updates["llm_reasoning_effort"]).strip().lower()
            if effort in ("low", "high", "max"):
                self.llm_reasoning_effort = effort
        if "muse_max_react_rounds" in updates and updates["muse_max_react_rounds"] is not None:
            self.muse_max_react_rounds = max(3, min(40, int(updates["muse_max_react_rounds"])))
        if "muse_max_wall_seconds" in updates and updates["muse_max_wall_seconds"] is not None:
            self.muse_max_wall_seconds = max(15.0, min(600.0, float(updates["muse_max_wall_seconds"])))
        if "muse_max_context_chars" in updates and updates["muse_max_context_chars"] is not None:
            self.muse_max_context_chars = max(16000, min(400000, int(updates["muse_max_context_chars"])))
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

        # WeCom hot-update fields
        if "wecom_enabled" in updates and updates["wecom_enabled"] is not None:
            self.wecom_enabled = bool(updates["wecom_enabled"])
        if "wecom_corp_id" in updates and updates["wecom_corp_id"] is not None:
            self.wecom_corp_id = str(updates["wecom_corp_id"]).strip()
        if "wecom_agent_id" in updates and updates["wecom_agent_id"] is not None:
            self.wecom_agent_id = str(updates["wecom_agent_id"]).strip()
        if "wecom_corp_secret" in updates and updates["wecom_corp_secret"] is not None:
            self.wecom_corp_secret = str(updates["wecom_corp_secret"]).strip()
        if "wecom_token" in updates and updates["wecom_token"] is not None:
            self.wecom_token = str(updates["wecom_token"]).strip()
        if "wecom_encoding_aes_key" in updates and updates["wecom_encoding_aes_key"] is not None:
            self.wecom_encoding_aes_key = str(updates["wecom_encoding_aes_key"]).strip()
        if "wecom_allowed_users" in updates and updates["wecom_allowed_users"] is not None:
            self.wecom_allowed_users = str(updates["wecom_allowed_users"]).strip()
        if "wecom_default_to_user" in updates and updates["wecom_default_to_user"] is not None:
            self.wecom_default_to_user = str(updates["wecom_default_to_user"]).strip()
        if "wechat_allowed_users" in updates and updates["wechat_allowed_users"] is not None:
            self.wechat_allowed_users = str(updates["wechat_allowed_users"]).strip()

        # Travel connector hot-update fields
        if "travel_connector_mode" in updates and updates["travel_connector_mode"] is not None:
            mode = str(updates["travel_connector_mode"]).strip().lower()
            if mode in ("live", "hybrid", "simulation"):
                self.travel_connector_mode = mode
        if "playwright_headless" in updates and updates["playwright_headless"] is not None:
            self.playwright_headless = bool(updates["playwright_headless"])

        return self.to_public_dict()

    def to_wecom_public_dict(self) -> dict[str, Any]:
        return {
            "wecom_enabled": self.wecom_enabled,
            "wecom_corp_id": self.wecom_corp_id,
            "wecom_agent_id": self.wecom_agent_id,
            "wecom_corp_secret_configured": bool(self.wecom_corp_secret),
            "wecom_corp_secret_masked": _mask_secret(self.wecom_corp_secret),
            "wecom_token_configured": bool(self.wecom_token),
            "wecom_encoding_aes_key_configured": len(self.wecom_encoding_aes_key.strip()) == 43,
            "wecom_callback_ready": bool(
                self.wecom_corp_id
                and self.wecom_token
                and len(self.wecom_encoding_aes_key.strip()) == 43
            ),
            "wecom_push_ready": bool(
                self.wecom_enabled
                and self.wecom_corp_id
                and self.wecom_agent_id
                and self.wecom_corp_secret
            ),
            "wecom_allowed_users": self.wecom_allowed_users_list,
            "wecom_default_to_user": self.wecom_default_to_user,
        }

    def to_public_dict(self) -> dict[str, Any]:
        return {
            "planner_mode": self.planner_mode,
            "effective_planner": self.effective_planner,
            "llm_base_url": self.llm_base_url,
            "llm_model": self.llm_model,
            "llm_model_display_name": self.llm_model_display_name,
            "llm_thinking_enabled": self.llm_thinking_enabled,
            "llm_reasoning_effort": self.llm_reasoning_effort,
            "muse_max_react_rounds": self.muse_max_react_rounds,
            "muse_max_wall_seconds": self.muse_max_wall_seconds,
            "muse_max_context_chars": self.muse_max_context_chars,
            "llm_api_key_configured": self.llm_api_key_configured,
            "llm_api_key_masked": self.llm_api_key_masked,
            "default_budget_limit_cny": float(self.default_budget_limit_cny),
            "single_order_limit_cny": float(self.single_order_limit_cny),
            "approval_ttl_seconds": self.approval_ttl_seconds,
            "sentinel_strict_mode": self.sentinel_strict_mode,
            "travel_connector_mode": self.travel_connector_mode,
            "playwright_headless": self.playwright_headless,
            **self.to_wecom_public_dict(),
        }


settings = Settings()
runtime_config = RuntimeConfigManager(settings)

