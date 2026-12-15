"""Task Lifecycle, State Machine, Reconcile, Human Takeover & Skill Crystallize Endpoints (/api/v1/tasks/*)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Depends, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.accounts import get_current_account
from app.core.orchestrator import (
    _update_approval_cards_in_chat,
    create_and_run_task,
    crystallize_skill_from_task,
    resolve_human_takeover,
)
from app.core.reconciler import reconcile_unknown_outcome_task
from app.core.sentinel import record_audit_log
from app.core.state_machine import transition_task_atomic
from app.database import get_db
from app.infra.ws_hub import ws_hub
from app.models.entities import Account, AuditLog, Task
from app.schemas.contracts import (
    CrystallizeSkillRequest,
    HumanResolveRequest,
    RunaAPIError,
    TaskCancelRequest,
    TaskCreateRequest,
    TaskReconcileRequest,
    serialize_skill,
    serialize_task_detail,
    serialize_task_summary,
)

router = APIRouter(prefix="/tasks", tags=["Tasks & State Machine"])


@router.get("")
async def list_tasks(
    status_filter: str | None = Query(default=None, alias="status"),
    source_channel: str | None = Query(default=None),
    scope: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    current: Account = Depends(get_current_account),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    stmt = select(Task)
    # Multi-account isolation: each account sees its own tasks; owner can pass ?scope=all for global view
    if not (current.role == "OWNER" and scope == "all"):
        stmt = stmt.where(Task.account_id == current.id)
    if status_filter:
        stmt = stmt.where(Task.status == status_filter)
    if source_channel:
        stmt = stmt.where(Task.source_channel == source_channel)
    stmt = stmt.order_by(Task.created_at.desc()).offset(offset).limit(limit)
    tasks = list(db.scalars(stmt).all())
    return [serialize_task_summary(t) for t in tasks]


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_task(
    req: TaskCreateRequest,
    current: Account = Depends(get_current_account),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    is_wx = (req.source_channel or "").strip().upper() in (
        "WECHAT",
        "OPENCLAW_WEIXIN",
        "WECOM",
    )
    direct_mode = False if req.require_approval else (True if is_wx and not req.fault_injection else False)
    task, _, _ = await create_and_run_task(
        db,
        raw_input=req.raw_input,
        source_channel=req.source_channel,
        sender_id=req.sender_id or current.id,
        conversation_id=current.default_conversation_id,
        account_id=current.id,
        explicit_budget=req.budget_limit_cny,
        scenario_type=req.scenario_type,
        fault_injection=req.fault_injection,
        emit_wechat_cards=is_wx,
        direct_conclusion_mode=direct_mode,
    )
    audits = list(
        db.scalars(
            select(AuditLog)
            .where(AuditLog.task_id == task.id)
            .order_by(AuditLog.created_at.desc())
            .limit(25)
        ).all()
    )
    return serialize_task_detail(task, recent_audit_logs=audits)


@router.get("/{task_id}")
async def get_task_detail(
    task_id: str,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    task = db.get(Task, task_id)
    if task is None:
        raise RunaAPIError(
            status_code=404,
            code="TASK_NOT_FOUND",
            message=f"未找到任务 {task_id}",
        )
    audits = list(
        db.scalars(
            select(AuditLog)
            .where(AuditLog.task_id == task.id)
            .order_by(AuditLog.created_at.desc())
            .limit(30)
        ).all()
    )
    return serialize_task_detail(task, recent_audit_logs=audits)


@router.post("/{task_id}/cancel")
async def cancel_task(
    task_id: str,
    req: TaskCancelRequest = Body(default_factory=TaskCancelRequest),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    task = db.get(Task, task_id)
    if task is None:
        raise RunaAPIError(status_code=404, code="TASK_NOT_FOUND", message=f"未找到任务 {task_id}")

    prev = transition_task_atomic(db, task, "CANCELLED", error_message=req.reason)
    for apr in task.approvals:
        if apr.status == "PENDING":
            apr.status = "REJECTED"
            apr.decision_note = req.reason
            _update_approval_cards_in_chat(db, approval_id=apr.id, new_status="REJECTED")

    record_audit_log(
        db,
        actor="USER_WECHAT",
        event_type="SENTINEL_BLOCKED",
        decision="BLOCK",
        severity="INFO",
        task_id=task.id,
        payload={"action": "CANCEL_TASK", "reason": req.reason, "previous_status": prev},
    )
    db.commit()
    await ws_hub.broadcast(
        "TASK_STATE_CHANGED",
        {"task_id": task.id, "previous_status": prev, "current_status": "CANCELLED"},
    )
    return {
        "task_id": task.id,
        "previous_status": prev,
        "status": "CANCELLED",
        "reason": req.reason,
    }


@router.post("/{task_id}/reconcile")
async def reconcile_task(
    task_id: str,
    req: TaskReconcileRequest = Body(default_factory=TaskReconcileRequest),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    task = db.get(Task, task_id)
    if task is None:
        raise RunaAPIError(status_code=404, code="TASK_NOT_FOUND", message=f"未找到任务 {task_id}")
    return await reconcile_unknown_outcome_task(
        db,
        task=task,
        simulate_upstream_outcome=req.simulate_upstream_outcome,
    )


@router.post("/{task_id}/human-resolve")
async def human_resolve_task(
    task_id: str,
    req: HumanResolveRequest,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    task = db.get(Task, task_id)
    if task is None:
        raise RunaAPIError(status_code=404, code="TASK_NOT_FOUND", message=f"未找到任务 {task_id}")
    return await resolve_human_takeover(
        db,
        task=task,
        resolution=req.resolution,
        updated_node_id=req.updated_node_id,
        note=req.note,
    )


@router.post("/{task_id}/crystallize-skill", status_code=status.HTTP_201_CREATED)
async def crystallize_task_skill(
    task_id: str,
    req: CrystallizeSkillRequest = Body(default_factory=CrystallizeSkillRequest),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    task = db.get(Task, task_id)
    if task is None:
        raise RunaAPIError(status_code=404, code="TASK_NOT_FOUND", message=f"未找到任务 {task_id}")
    skill = crystallize_skill_from_task(
        db,
        task=task,
        slug=req.slug,
        name=req.name,
        version=req.version,
        description=req.description,
    )
    return serialize_skill(skill)
