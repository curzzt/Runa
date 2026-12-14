"""Sentinel Transaction Approvals Endpoints (/api/v1/approvals/*)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.orchestrator import handle_approval_decision
from app.database import get_db
from app.models.entities import Approval
from app.schemas.contracts import (
    ApprovalDecideRequest,
    RunaAPIError,
    serialize_approval,
)

router = APIRouter(prefix="/approvals", tags=["Sentinel Approvals"])


@router.get("")
async def list_approvals(
    status_filter: str | None = Query(default=None, alias="status"),
    task_id: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    stmt = select(Approval)
    if status_filter:
        stmt = stmt.where(Approval.status == status_filter)
    if task_id:
        stmt = stmt.where(Approval.task_id == task_id)
    stmt = stmt.order_by(Approval.created_at.desc()).limit(limit)
    rows = list(db.scalars(stmt).all())
    return [serialize_approval(a) for a in rows]


@router.post("/{approval_id}/decide")
async def decide_approval(
    approval_id: str,
    req: ApprovalDecideRequest,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    approval = db.get(Approval, approval_id)
    if approval is None:
        raise RunaAPIError(
            status_code=404,
            code="APPROVAL_NOT_FOUND",
            message=f"未找到审批单 {approval_id}",
        )
    return await handle_approval_decision(
        db,
        approval=approval,
        decision=req.decision,
        expected_params_hash=req.expected_params_hash,
        approval_nonce=req.approval_nonce,
        decision_channel=req.decision_channel,
        decision_by=req.decision_by,
        allow_budget_override=req.allow_budget_override,
        decision_note=req.decision_note,
    )
