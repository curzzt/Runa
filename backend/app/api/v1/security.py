"""Sentinel Security Injection Scanner & Tamper-Evident Audit Log Endpoints."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.sentinel import scan_indirect_injection
from app.database import get_db
from app.models.entities import AuditLog
from app.schemas.contracts import InjectionScanRequest, serialize_audit_log

router = APIRouter(tags=["Sentinel Security & Audit Logs"])


@router.post("/security/scan-injection")
async def scan_injection_endpoint(
    req: InjectionScanRequest,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return await scan_indirect_injection(
        db,
        source_url=req.source_url,
        content=req.content,
        task_id=req.task_id,
    )


@router.get("/audit-logs")
async def list_audit_logs(
    task_id: str | None = Query(default=None),
    event_type: str | None = Query(default=None),
    severity: str | None = Query(default=None),
    limit: int = Query(default=80, ge=1, le=500),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    stmt = select(AuditLog)
    if task_id:
        stmt = stmt.where(AuditLog.task_id == task_id)
    if event_type:
        stmt = stmt.where(AuditLog.event_type == event_type)
    if severity:
        stmt = stmt.where(AuditLog.severity == severity)
    stmt = stmt.order_by(AuditLog.created_at.desc()).limit(limit)
    rows = list(db.scalars(stmt).all())
    return [serialize_audit_log(a) for a in rows]
