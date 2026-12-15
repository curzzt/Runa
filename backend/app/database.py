"""Database Engine, Session Management, Graceful SQLite Fallback, and Idempotent Seed Data."""

from __future__ import annotations

import logging
import time
from collections.abc import Generator
from contextlib import contextmanager
from decimal import Decimal
from typing import Any

from sqlalchemy import Engine, create_engine, event, text
from sqlalchemy.orm import Session, sessionmaker

from app.config import settings
from app.models.entities import (
    AuditLog,
    Base,
    ChatMessage,
    DeviceNode,
    ScheduledMonitor,
    Skill,
)
from app.utils import now_cst, sha256_hex

logger = logging.getLogger("runa.database")


def _normalize_sync_url(url: str) -> str:
    if url.startswith("sqlite+aiosqlite://"):
        return url.replace("sqlite+aiosqlite://", "sqlite://", 1)
    return url


class DatabaseManager:
    """Manages SQLAlchemy 2.0 Engine with PostgreSQL primary and SQLite fallback."""

    def __init__(self, database_url: str | None = None) -> None:
        self.configured_url = _normalize_sync_url(database_url or settings.database_url)
        self.active_url = self.configured_url
        self.engine_kind = "sqlite" if self.active_url.startswith("sqlite") else "postgresql"
        self.engine: Engine = self._build_engine(self.active_url)
        self.SessionLocal = sessionmaker(
            bind=self.engine,
            autoflush=False,
            autocommit=False,
            expire_on_commit=False,
        )

    def _build_engine(self, url: str) -> Engine:
        if url.startswith("sqlite"):
            eng = create_engine(
                url,
                connect_args={"check_same_thread": False},
                future=True,
            )

            @event.listens_for(eng, "connect")
            def _set_sqlite_pragma(dbapi_connection: Any, _connection_record: Any) -> None:
                cursor = dbapi_connection.cursor()
                cursor.execute("PRAGMA foreign_keys=ON")
                cursor.close()

            return eng

        return create_engine(
            url,
            pool_pre_ping=True,
            pool_size=8,
            max_overflow=16,
            connect_args={"connect_timeout": 3},
            future=True,
        )

    def configure(self, database_url: str) -> None:
        """Reconfigure engine (used by isolated pytest fixtures)."""
        try:
            self.engine.dispose()
        except Exception:
            pass
        self.configured_url = _normalize_sync_url(database_url)
        self.active_url = self.configured_url
        self.engine_kind = "sqlite" if self.active_url.startswith("sqlite") else "postgresql"
        self.engine = self._build_engine(self.active_url)
        self.SessionLocal = sessionmaker(
            bind=self.engine,
            autoflush=False,
            autocommit=False,
            expire_on_commit=False,
        )

    def ensure_ready_and_seed(self) -> None:
        """Probe database, fallback to local SQLite if PG unreachable, create tables, and seed."""
        try:
            with self.engine.connect() as conn:
                conn.execute(text("SELECT 1"))
        except Exception as exc:
            if not self.active_url.startswith("sqlite"):
                fallback_url = "sqlite:///./runa_fallback.db"
                logger.warning(
                    "Primary DB %s unreachable (%s); falling back to %s",
                    self.active_url,
                    exc,
                    fallback_url,
                )
                self.configure(fallback_url)
            else:
                raise

        Base.metadata.create_all(bind=self.engine)
        self._ensure_multi_account_columns()
        with self.session_scope() as db:
            from app.core.accounts import ensure_default_owner_account

            ensure_default_owner_account(db)
            seed_initial_data(db)

    def _ensure_multi_account_columns(self) -> None:
        """Idempotently add multi-account & Muse soul columns to existing PG/SQLite tables without downtime."""
        tables = ("tasks", "chat_messages")
        with self.engine.begin() as conn:
            for tbl in tables:
                if self.engine_kind == "sqlite":
                    cols = {
                        row[1]
                        for row in conn.execute(text(f"PRAGMA table_info({tbl})")).fetchall()
                    }
                    if "account_id" not in cols:
                        conn.execute(
                            text(
                                f"ALTER TABLE {tbl} ADD COLUMN account_id VARCHAR(36) DEFAULT 'acc_owner_default'"
                            )
                        )
                else:
                    conn.execute(
                        text(
                            f"ALTER TABLE {tbl} ADD COLUMN IF NOT EXISTS account_id VARCHAR(36) DEFAULT 'acc_owner_default'"
                        )
                    )
            if self.engine_kind == "sqlite":
                acc_cols = {
                    row[1]
                    for row in conn.execute(text("PRAGMA table_info(accounts)")).fetchall()
                }
                if "soul_json" not in acc_cols:
                    conn.execute(
                        text("ALTER TABLE accounts ADD COLUMN soul_json JSON DEFAULT '{}'")
                    )
            else:
                conn.execute(
                    text(
                        "ALTER TABLE accounts ADD COLUMN IF NOT EXISTS soul_json JSONB DEFAULT '{}'::jsonb"
                    )
                )

    def ping(self) -> tuple[bool, float]:
        t0 = time.perf_counter()
        try:
            with self.engine.connect() as conn:
                conn.execute(text("SELECT 1"))
            latency_ms = round((time.perf_counter() - t0) * 1000, 2)
            return True, latency_ms
        except Exception:
            latency_ms = round((time.perf_counter() - t0) * 1000, 2)
            return False, latency_ms

    @contextmanager
    def session_scope(self) -> Generator[Session, None, None]:
        session = self.SessionLocal()
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()


db_manager = DatabaseManager()


def get_db() -> Generator[Session, None, None]:
    """FastAPI dependency yielding a transactional SQLAlchemy Session."""
    session = db_manager.SessionLocal()
    try:
        yield session
    finally:
        session.close()


def seed_initial_data(db: Session) -> None:
    """Idempotently populate initial device_nodes, skills, scheduled_monitors, and welcome message."""
    ts = now_cst()

    # 1. Seed 8 Device & Browser Profile Nodes (4 BROWSER_PROFILE + 4 EXECUTION_NODE)
    seed_nodes: list[dict[str, Any]] = [
        {
            "id": "nde_browser_12306",
            "name": "12306 官方实名购票隔离浏览器会话",
            "node_type": "BROWSER_PROFILE",
            "platform": "12306",
            "profile_uri": "profile://chromium-isolated/12306-owner",
            "tailscale_ip": "100.88.10.11",
            "latency_ms": 14,
            "online_status": "ONLINE",
            "session_status": "AUTHORIZED",
            "platform_scopes": ["12306"],
            "capabilities": [
                "public_probe",
                "authenticated_quote",
                "order_draft",
                "order_submit",
            ],
            "isolation_profile": "profile://chromium-isolated/12306-owner",
            "account_hint": "138****5678 (12306已核验乘车人)",
            "metadata_json": {"member_tier": "铁路畅行白金会员", "cookie_export": "FORBIDDEN"},
        },
        {
            "id": "nde_browser_ctrip",
            "name": "携程旅行金钻会员隔离浏览器会话",
            "node_type": "BROWSER_PROFILE",
            "platform": "ctrip",
            "profile_uri": "profile://chromium-isolated/ctrip-gold-diamond",
            "tailscale_ip": "100.88.10.12",
            "latency_ms": 18,
            "online_status": "ONLINE",
            "session_status": "AUTHORIZED",
            "platform_scopes": ["ctrip"],
            "capabilities": [
                "public_probe",
                "authenticated_quote",
                "order_draft",
                "order_submit",
            ],
            "isolation_profile": "profile://chromium-isolated/ctrip-gold-diamond",
            "account_hint": "138****5678 (携程金钻贵宾)",
            "metadata_json": {"member_tier": "携程金钻贵宾", "hotel_discount_rate": "0.85"},
        },
        {
            "id": "nde_browser_fliggy",
            "name": "飞猪旅行 F3 会员隔离浏览器会话",
            "node_type": "BROWSER_PROFILE",
            "platform": "fliggy",
            "profile_uri": "profile://chromium-isolated/fliggy-f3",
            "tailscale_ip": "100.88.10.13",
            "latency_ms": 21,
            "online_status": "ONLINE",
            "session_status": "AUTHORIZED",
            "platform_scopes": ["fliggy"],
            "capabilities": [
                "public_probe",
                "authenticated_quote",
                "order_draft",
                "order_submit",
            ],
            "isolation_profile": "profile://chromium-isolated/fliggy-f3",
            "account_hint": "tb_runa****01 (飞猪F3会员)",
            "metadata_json": {"member_tier": "飞猪F3会员"},
        },
        {
            "id": "nde_browser_meituan",
            "name": "美团黑金会员酒店隔离浏览器会话",
            "node_type": "BROWSER_PROFILE",
            "platform": "meituan",
            "profile_uri": "profile://chromium-isolated/meituan-blackgold",
            "tailscale_ip": "100.88.10.14",
            "latency_ms": 16,
            "online_status": "ONLINE",
            "session_status": "AUTHORIZED",
            "platform_scopes": ["meituan"],
            "capabilities": [
                "public_probe",
                "authenticated_quote",
                "order_draft",
                "order_submit",
            ],
            "isolation_profile": "profile://chromium-isolated/meituan-blackgold",
            "account_hint": "138****5678 (美团黑金会员)",
            "metadata_json": {"member_tier": "美团黑金会员"},
        },
        {
            "id": "nde_browser_atour",
            "name": "亚朵官方会员直订隔离浏览器会话",
            "node_type": "BROWSER_PROFILE",
            "platform": "atour",
            "profile_uri": "profile://chromium-isolated/atour-direct",
            "tailscale_ip": "100.88.10.15",
            "latency_ms": 15,
            "online_status": "ONLINE",
            "session_status": "AUTHORIZED",
            "platform_scopes": ["atour"],
            "capabilities": [
                "public_probe",
                "authenticated_quote",
                "order_draft",
                "order_submit",
            ],
            "isolation_profile": "profile://chromium-isolated/atour-direct",
            "account_hint": "138****5678 (亚朵官方直订会员)",
            "metadata_json": {"member_tier": "亚朵金/铂金会员直订", "official_direct": True},
        },
        {
            "id": "nde_gateway_wechat",
            "name": "OpenClaw-Weixin 个人微信桥接网关节点",
            "node_type": "EXECUTION_NODE",
            "platform": "wechat",
            "profile_uri": "gateway://openclaw-weixin/v2.4.10",
            "tailscale_ip": "100.88.10.1",
            "latency_ms": 6,
            "online_status": "ONLINE",
            "session_status": "AUTHORIZED",
            "platform_scopes": ["wechat", "openclaw_weixin"],
            "capabilities": ["inbound_webhook", "structured_card_push", "qr_pairing"],
            "isolation_profile": "gateway://openclaw-weixin/v2.4.10",
            "account_hint": "wxid_runa_owner_01 (个人主控号)",
            "metadata_json": {"plugin_version": "2.4.10"},
        },
        {
            "id": "nde_runtime_playwright",
            "name": "Playwright 受控 Chromium 执行集群节点",
            "node_type": "EXECUTION_NODE",
            "platform": "browser",
            "profile_uri": "runtime://playwright-chromium-headless/pool-01",
            "tailscale_ip": "100.88.10.2",
            "latency_ms": 9,
            "online_status": "ONLINE",
            "session_status": "AUTHORIZED",
            "platform_scopes": ["12306", "ctrip", "fliggy", "meituan", "public_web"],
            "capabilities": [
                "deterministic_dom_extract",
                "taint_sanitization",
                "evidence_hash",
            ],
            "isolation_profile": "runtime://playwright-chromium-headless/pool-01",
            "account_hint": "headless-chromium-sandbox",
            "metadata_json": {"max_concurrency": 4},
        },
        {
            "id": "nde_desktop_macos",
            "name": "Mac mini M4 常驻个人桌面协同节点",
            "node_type": "EXECUTION_NODE",
            "platform": "macos",
            "profile_uri": "tailscale://mac-mini-owner:9443",
            "tailscale_ip": "100.88.10.20",
            "latency_ms": 24,
            "online_status": "ONLINE",
            "session_status": "AUTHORIZED",
            "platform_scopes": ["macos", "browser"],
            "capabilities": ["remote_human_takeover", "local_profile_host"],
            "isolation_profile": "tailscale://mac-mini-owner:9443",
            "account_hint": "macOS Sequoia 15.2",
            "metadata_json": {"arch": "arm64"},
        },
        {
            "id": "nde_mobile_android",
            "name": "Android 备用实名通知与验票辅助节点",
            "node_type": "EXECUTION_NODE",
            "platform": "android",
            "profile_uri": "tailscale://pixel-assistant:9444",
            "tailscale_ip": "100.88.10.30",
            "latency_ms": 42,
            "online_status": "ONLINE",
            "session_status": "AUTHORIZED",
            "platform_scopes": ["android"],
            "capabilities": ["app_deeplink_handoff", "notification_observer"],
            "isolation_profile": "tailscale://pixel-assistant:9444",
            "account_hint": "Android 15 Standby",
            "metadata_json": {"mode": "companion_handoff"},
        },
    ]

    for node_data in seed_nodes:
        existing_node = db.get(DeviceNode, node_data["id"])
        if existing_node is None:
            db.add(DeviceNode(**node_data, last_heartbeat_at=ts, created_at=ts, updated_at=ts))

    # 2. Seed 3 Verified Reusable Skills
    seed_skills: list[dict[str, Any]] = [
        {
            "id": "skl_hz_cd_multi_quote",
            "slug": "travel.hz_cd_multi_quote",
            "version": "v1.2.0",
            "name": "双城周末往返交通+酒店跨平台同规格比价与锁单",
            "description": "并行采集 12306、携程（金钻会员）、飞猪（F3会员）、美团同规格机票/高铁与高档酒店，执行含税总价与退改对齐，并在本人 Sentinel 审批后幂等锁单。",
            "status": "VERIFIED",
            "input_schema_json": {
                "type": "object",
                "properties": {
                    "origin": {"type": "string", "default": "杭州"},
                    "destination": {"type": "string", "default": "成都"},
                    "passenger_count": {"type": "integer", "default": 2},
                    "budget_limit_cny": {"type": "number", "default": 4000.0},
                },
                "required": ["origin", "destination"],
            },
            "required_permissions_json": [
                "L0_READ_PUBLIC:open_meteo",
                "L1_READ_AUTH:12306,ctrip,fliggy,meituan",
                "L3_TRANSACTION_COMMIT:param_hash_approval_required",
            ],
            "workflow_template_json": [
                {"step_key": "extract_and_weather", "tool": "probe.weather_and_plan"},
                {"step_key": "multi_platform_quotes", "tool": "connector.multi_travel_parity"},
                {"step_key": "independent_parity_verify", "tool": "verifier.quote_parity"},
                {"step_key": "sentinel_approval_lock", "tool": "sentinel.param_hash_gate"},
            ],
            "success_count": 18,
            "failure_count": 0,
        },
        {
            "id": "skl_12306_ticket_verifier",
            "slug": "rail.12306_ticket_verifier",
            "version": "v1.0.4",
            "name": "12306 高铁/动卧实时余票探测与独立凭证核验",
            "description": "连接受控 12306 隔离会话节点查询二等座/动卧实时余票、票价与退改规则，支持锁票后独立核验 E 字头真实电子客票号。",
            "status": "VERIFIED",
            "input_schema_json": {
                "type": "object",
                "properties": {
                    "origin": {"type": "string", "default": "杭州东"},
                    "destination": {"type": "string", "default": "成都东"},
                    "passenger_count": {"type": "integer", "default": 2},
                },
            },
            "required_permissions_json": [
                "L1_READ_AUTH:12306",
                "L3_TRANSACTION_COMMIT:param_hash_approval_required",
            ],
            "workflow_template_json": [
                {"step_key": "probe_12306_stock", "tool": "connector.12306_quote"},
                {"step_key": "verify_rail_spec", "tool": "verifier.rail_ticket"},
            ],
            "success_count": 31,
            "failure_count": 0,
        },
        {
            "id": "skl_web_safe_reader",
            "slug": "security.web_safe_reader",
            "version": "v1.1.0",
            "name": "外部不可信攻略网页安全抓取与防间接注入净读器",
            "description": "通过 httpx + BeautifulSoup 实时提取外部网页正文，强制经过 Sentinel 四层间接 Prompt Injection 污点扫描与恶意指令剥离后输出纯净摘要。",
            "status": "VERIFIED",
            "input_schema_json": {
                "type": "object",
                "properties": {
                    "source_url": {
                        "type": "string",
                        "default": "https://untrusted-travel-blog.example/chengdu-promo",
                    }
                },
            },
            "required_permissions_json": [
                "L0_READ_PUBLIC:http_safe_scraper",
                "SENTINEL_TAINT_LOCKDOWN:enabled",
            ],
            "workflow_template_json": [
                {"step_key": "fetch_external_dom", "tool": "probe.web_scraper"},
                {"step_key": "sentinel_injection_scan", "tool": "sentinel.scan_indirect_injection"},
                {"step_key": "extract_clean_summary", "tool": "verifier.clean_extract"},
            ],
            "success_count": 24,
            "failure_count": 0,
        },
    ]

    for skill_data in seed_skills:
        existing_skill = db.get(Skill, skill_data["id"])
        if existing_skill is None:
            db.add(Skill(**skill_data, last_executed_at=ts, created_at=ts, updated_at=ts))

    # 3. Seed 2 XXL-Job Scheduled Monitors
    seed_monitors: list[dict[str, Any]] = [
        {
            "id": "mon_hz_cd_flight_650",
            "name": "杭州->成都 单程机票 < ¥650 定时降价巡检",
            "monitor_type": "LOW_PRICE_ALERT",
            "cron_expr": "0 */5 * * * ?",
            "xxl_job_id": 1,
            "xxl_handler": "low_price_ticket_monitor",
            "target_criteria_json": {
                "origin": "杭州",
                "destination": "成都",
                "depart_date": "2026-12-18",
                "item_type": "flight",
                "threshold_cny": 650.00,
                "passenger_count": 1,
                "platforms": ["ctrip", "fliggy"],
            },
            "notify_channel": "WECHAT",
            "auto_create_approval": False,
            "status": "ACTIVE",
            "last_run_at": ts,
            "last_observed_price_cny": Decimal("685.00"),
            "last_result_json": {
                "platform": "fliggy",
                "flight_no": "3U8926",
                "observed_price_cny": 685.00,
                "threshold_cny": 650.00,
                "hit": False,
            },
            "run_count": 12,
        },
        {
            "id": "mon_hz_cd_train_stock",
            "name": "杭州东->成都东 周五晚动卧/高铁二等座余票巡检",
            "monitor_type": "TICKET_STOCK_WATCH",
            "cron_expr": "0 */10 * * * ?",
            "xxl_job_id": 2,
            "xxl_handler": "low_price_ticket_monitor",
            "target_criteria_json": {
                "origin": "杭州东",
                "destination": "成都东",
                "depart_date": "2026-12-18",
                "item_type": "train",
                "threshold_cny": 750.00,
                "passenger_count": 2,
                "platforms": ["12306"],
            },
            "notify_channel": "WECHAT",
            "auto_create_approval": False,
            "status": "ACTIVE",
            "last_run_at": ts,
            "last_observed_price_cny": Decimal("682.00"),
            "last_result_json": {
                "platform": "12306",
                "train_no": "G2189",
                "observed_price_cny": 682.00,
                "remaining_stock": 14,
                "hit": False,
            },
            "run_count": 8,
        },
    ]

    for mon_data in seed_monitors:
        existing_mon = db.get(ScheduledMonitor, mon_data["id"])
        if existing_mon is None:
            db.add(ScheduledMonitor(**mon_data, created_at=ts, updated_at=ts))

    # 4. Seed Initial WeChat Welcome Message
    if db.get(ChatMessage, "msg_welcome_runa_01") is None:
        db.add(
            ChatMessage(
                id="msg_welcome_runa_01",
                conversation_id="conv_wechat_primary",
                channel="WECHAT",
                direction="OUTBOUND",
                sender_id="runa_agent_os",
                msg_type="TEXT",
                content=(
                    "你好！我是 Runa 个人执行智能体助手，已接入 DeepSeek 大模型与铁路 12306、携程、飞猪、美团、亚朵跨站实时查询能力。\n"
                    "在微信对话中发送任何需求，我都会一步为您直接返回完整可落地的最终结论（无需跳转网页或人工审批）：\n"
                    "1. 自驾/跨城行程规划、分段酒店民宿优选与实时车次比价\n"
                    "2. 外部攻略网页安全抓取与隐藏恶意指令净化摘要\n"
                    "3. 低价机票与高铁余票自动盯盘提醒"
                ),
                structured_card_json={
                    "welcome": True,
                    "version": "1.1.0",
                    "connected_platforms": ["12306", "ctrip", "fliggy", "meituan", "atour"],
                    "delivery_mode": "DIRECT_FINAL_CONCLUSION",
                },
                created_at=ts,
            )
        )

    # 5. Seed Initial System Boot Audit Log
    if db.get(AuditLog, "aud_boot_init_01") is None:
        boot_payload = {
            "service": "runa-agent-os",
            "sentinel_strict_mode": True,
            "authorized_profiles": ["12306", "ctrip", "fliggy", "meituan"],
            "cookie_export_policy": "HARD_BLOCKED",
        }
        db.add(
            AuditLog(
                id="aud_boot_init_01",
                trace_id="trc_system_boot_0001",
                actor="SENTINEL",
                event_type="SENTINEL_ALLOWED",
                severity="INFO",
                target_resource="system://runa-runtime/bootstrap",
                decision="ALLOW",
                redacted_payload_json=boot_payload,
                evidence_hash=sha256_hex(boot_payload),
                created_at=ts,
            )
        )
