"""XXL-Job Scheduled Monitors Endpoints (/api/v1/monitors/*)."""

from __future__ import annotations

import re
from typing import Any

from fastapi import APIRouter, Body, Depends, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.orchestrator import execute_monitor_probe
from app.database import get_db
from app.infra.ws_hub import ws_hub
from app.models.entities import ScheduledMonitor
from app.schemas.contracts import (
    MonitorCreateRequest,
    MonitorToggleRequest,
    MonitorUpdateRequest,
    RunaAPIError,
    serialize_monitor,
)
from app.utils import new_id, now_cst

router = APIRouter(prefix="/monitors", tags=["XXL-Job Scheduled Monitors"])


def _enforce_compliant_cron(cron_expr: str) -> str:
    """Enforce Sentinel anti-abuse minimum 5-minute polling interval."""
    m_sec = re.match(r"^\s*\*/(\d+)\s+\*", cron_expr)
    if m_sec:
        return "0 */5 * * * ?"
    m_min = re.match(r"^\s*\d+\s+\*/(\d+)\s+", cron_expr)
    if m_min and int(m_min.group(1)) < 5:
        return "0 */5 * * * ?"
    return cron_expr


@router.get("")
async def list_monitors(db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    stmt = select(ScheduledMonitor).order_by(ScheduledMonitor.created_at.asc())
    rows = list(db.scalars(stmt).all())
    return [serialize_monitor(m) for m in rows]


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_monitor(
    req: MonitorCreateRequest,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    criteria = dict(req.target_criteria_json or {})
    monitor_type = (req.monitor_type or "LOW_PRICE_ALERT").strip().upper()
    item_type = str(criteria.get("item_type") or req.item_type or ("reminder" if monitor_type == "REMINDER" else "flight"))
    is_reminder = monitor_type == "REMINDER" or item_type.lower() == "reminder"

    if is_reminder:
        monitor_type = "REMINDER"
        criteria["item_type"] = "reminder"
        criteria.pop("threshold_cny", None)
        name = req.name or "后台定时提醒"
        handler = "scheduled_reminder"
    else:
        origin = req.origin or criteria.get("origin") or "杭州"
        destination = req.destination or criteria.get("destination") or "成都"
        threshold = (
            req.threshold_cny
            if req.threshold_cny is not None
            else float(criteria.get("threshold_cny", 650.0))
        )
        platforms = (
            req.platforms
            or criteria.get("platforms")
            or (["12306"] if item_type == "train" else ["ctrip", "fliggy"])
        )
        criteria.update(
            {
                "origin": origin,
                "destination": destination,
                "item_type": item_type,
                "threshold_cny": threshold,
                "passenger_count": int(criteria.get("passenger_count", req.passenger_count)),
                "platforms": platforms,
            }
        )
        name = (
            req.name
            or f"{origin}->{destination} {'高铁余票' if item_type == 'train' else '单程机票'} < ¥{threshold:.0f} 定时降价巡检"
        )
        handler = "low_price_ticket_monitor"

    cron_expr = _enforce_compliant_cron(req.cron_expr)
    ts = now_cst()

    mon = ScheduledMonitor(
        id=new_id("mon"),
        name=name,
        monitor_type=monitor_type,
        cron_expr=cron_expr,
        xxl_job_id=1,
        xxl_handler=handler,
        target_criteria_json=criteria,
        notify_channel=req.notify_channel,
        auto_create_approval=req.auto_create_approval,
        status="ACTIVE",
        created_at=ts,
        updated_at=ts,
    )
    db.add(mon)
    db.commit()
    db.refresh(mon)
    await ws_hub.broadcast("MONITOR_TRIGGERED", serialize_monitor(mon))
    return serialize_monitor(mon)


@router.put("/{monitor_id}")
async def update_monitor(
    monitor_id: str,
    req: MonitorUpdateRequest,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    mon = db.get(ScheduledMonitor, monitor_id)
    if mon is None:
        raise RunaAPIError(
            status_code=404,
            code="MONITOR_NOT_FOUND",
            message=f"未找到定时巡检监控 {monitor_id}",
        )

    if req.name is not None:
        mon.name = req.name
    if req.cron_expr is not None:
        mon.cron_expr = _enforce_compliant_cron(req.cron_expr)
    if req.status is not None:
        mon.status = req.status.strip().upper()
    elif req.enabled is not None:
        mon.status = "ACTIVE" if req.enabled else "PAUSED"
    if req.auto_create_approval is not None:
        mon.auto_create_approval = req.auto_create_approval

    criteria = dict(mon.target_criteria_json or {})
    if req.target_criteria_json is not None:
        criteria.update(req.target_criteria_json)
    if req.threshold_cny is not None:
        criteria["threshold_cny"] = req.threshold_cny
    mon.target_criteria_json = criteria
    mon.updated_at = now_cst()

    db.commit()
    db.refresh(mon)
    await ws_hub.broadcast("MONITOR_TRIGGERED", serialize_monitor(mon))
    return serialize_monitor(mon)


@router.post("/{monitor_id}/toggle")
async def toggle_monitor(
    monitor_id: str,
    req: MonitorToggleRequest = Body(default_factory=MonitorToggleRequest),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    mon = db.get(ScheduledMonitor, monitor_id)
    if mon is None:
        raise RunaAPIError(
            status_code=404,
            code="MONITOR_NOT_FOUND",
            message=f"未找到定时巡检监控 {monitor_id}",
        )

    if req.status is not None:
        mon.status = req.status.strip().upper()
    elif req.enabled is not None:
        mon.status = "ACTIVE" if req.enabled else "PAUSED"
    else:
        mon.status = "PAUSED" if mon.status == "ACTIVE" else "ACTIVE"

    mon.updated_at = now_cst()
    db.commit()
    db.refresh(mon)
    await ws_hub.broadcast("MONITOR_TRIGGERED", serialize_monitor(mon))
    return serialize_monitor(mon)


@router.post("/{monitor_id}/trigger")
async def trigger_monitor_now(
    monitor_id: str,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    mon = db.get(ScheduledMonitor, monitor_id)
    if mon is None:
        raise RunaAPIError(
            status_code=404,
            code="MONITOR_NOT_FOUND",
            message=f"未找到定时巡检监控 {monitor_id}",
        )
    return await execute_monitor_probe(db, monitor=mon, trigger_flash_drop=True)
