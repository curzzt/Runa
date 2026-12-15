"""System Health & Hot-Swappable Runtime Config Endpoints (/api/v1/system/*)."""

from __future__ import annotations

import time
from typing import Any

import httpx
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.config import runtime_config, settings
from app.core.sentinel import record_audit_log
from app.database import db_manager, get_db
from app.infra.kafka_bus import kafka_bus
from app.infra.redis_store import redis_store
from app.infra.xxl_executor import xxl_runtime
from app.executors.browser_pool import playwright_availability
from app.schemas.contracts import SystemConfigUpdateRequest
from app.utils import now_cst, to_iso8601

router = APIRouter(prefix="/system", tags=["System & Config"])


def _playwright_health() -> dict[str, Any]:
    return playwright_availability()



@router.get("/health")
async def get_system_health() -> dict[str, Any]:
    db_ok, db_latency = db_manager.ping()
    redis_ok, redis_mode, redis_latency = await redis_store.ping()
    kafka_info = kafka_bus.health_snapshot()

    t_xxl = time.perf_counter()
    xxl_up = xxl_runtime.admin_reachable
    try:
        async with httpx.AsyncClient(timeout=1.2) as client:
            resp = await client.get(f"{settings.xxl_job_admin_url.rstrip('/')}/toLogin")
            xxl_up = resp.status_code == 200
            xxl_runtime.admin_reachable = xxl_up
            if xxl_up and not xxl_runtime.xxl_registered:
                await xxl_runtime.register_once()
    except Exception:
        xxl_up = False
    xxl_latency = round((time.perf_counter() - t_xxl) * 1000, 2)

    overall = "healthy" if db_ok else "degraded"
    return {
        "status": overall,
        "service": "runa-agent-os",
        "version": "1.0.0",
        "timestamp": to_iso8601(now_cst()),
        "components": {
            "database": {
                "status": "up" if db_ok else "down",
                "engine": db_manager.engine_kind,
                "latency_ms": db_latency,
            },
            "redis": {
                "status": "up" if redis_ok else "degraded",
                "mode": redis_mode,
                "latency_ms": redis_latency,
            },
            "kafka": kafka_info,
            "scheduler": {
                "status": "up",
                "primary": "xxl_job_admin" if xxl_up else "apscheduler_active",
                "fallback": "apscheduler_standby",
                "xxl_admin_up": xxl_up,
                "xxl_registered": xxl_runtime.xxl_registered,
                "latency_ms": xxl_latency,
            },
            "planner": {
                "status": "up",
                "active_mode": runtime_config.effective_planner,
                "configured_mode": runtime_config.planner_mode,
                "fallback_ready": True,
                "model": runtime_config.llm_model,
                "model_display_name": runtime_config.llm_model_display_name,
                "thinking_enabled": runtime_config.llm_thinking_enabled,
                "reasoning_effort": runtime_config.llm_reasoning_effort,
                "muse_max_react_rounds": runtime_config.muse_max_react_rounds,
                "muse_max_wall_seconds": runtime_config.muse_max_wall_seconds,
            },
            "playwright": _playwright_health(),
            "travel_connectors": {
                "mode": runtime_config.travel_connector_mode,
                "platforms": ["12306", "ctrip", "fliggy", "meituan", "atour"],
            },
            "wecom": runtime_config.to_wecom_public_dict(),
        },
    }



@router.get("/config")
async def get_system_config() -> dict[str, Any]:
    return runtime_config.to_public_dict()


@router.put("/config")
async def update_system_config(
    req: SystemConfigUpdateRequest,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    updates = req.model_dump(exclude_none=True)
    updated = runtime_config.update(updates)
    record_audit_log(
        db,
        actor="USER_WECHAT",
        event_type="SENTINEL_ALLOWED",
        decision="ALLOW",
        severity="INFO",
        target_resource="system://config",
        payload=updates,
    )
    db.commit()
    return updated
