"""12-State Persistent Finite State Machine with Optimistic Locking & Deterministic Idempotency Key."""

from __future__ import annotations

from typing import Any

from sqlalchemy import update
from sqlalchemy.orm import Session

from app.models.entities import Task
from app.schemas.contracts import RunaAPIError
from app.utils import canonical_json, now_cst, sha256_hex

TERMINAL_STATES: frozenset[str] = frozenset(
    {"SUCCEEDED", "PARTIAL", "FAILED", "CANCELLED"}
)

ALLOWED_TRANSITIONS: dict[str, frozenset[str]] = {
    "CREATED": frozenset({"PLANNING", "CANCELLED"}),
    "PLANNING": frozenset({"EXECUTING", "FAILED", "CANCELLED"}),
    "EXECUTING": frozenset(
        {
            "WAITING_APPROVAL",
            "WAITING_HUMAN",
            "VERIFYING",
            "UNKNOWN_OUTCOME",
            "FAILED",
            "CANCELLED",
        }
    ),
    "WAITING_APPROVAL": frozenset({"EXECUTING", "WAITING_APPROVAL", "CANCELLED"}),
    "WAITING_HUMAN": frozenset({"EXECUTING", "VERIFYING", "PARTIAL", "CANCELLED"}),
    "UNKNOWN_OUTCOME": frozenset({"RECONCILING"}),
    "RECONCILING": frozenset(
        {"VERIFYING", "EXECUTING", "WAITING_APPROVAL", "PARTIAL", "FAILED"}
    ),
    "VERIFYING": frozenset({"SUCCEEDED", "WAITING_HUMAN", "PARTIAL", "FAILED"}),
    "SUCCEEDED": frozenset(),
    "PARTIAL": frozenset(),
    "FAILED": frozenset(),
    "CANCELLED": frozenset(),
}


def validate_transition(current_status: str, target_status: str) -> None:
    """Enforce strict 12-state transition rules and UNKNOWN_OUTCOME non-cancellation invariant."""
    if current_status in ("UNKNOWN_OUTCOME", "RECONCILING") and target_status == "CANCELLED":
        raise RunaAPIError(
            status_code=409,
            code="CANNOT_CANCEL_UNKNOWN_OUTCOME",
            message=(
                f"任务当前处于 {current_status} 状态（外部写操作结果未明），"
                "为防止遗漏已成交订单，严禁直接取消，请先执行 /reconcile 先查后试对账。"
            ),
            details={"current_status": current_status, "target_status": target_status},
        )

    allowed = ALLOWED_TRANSITIONS.get(current_status, frozenset())
    if target_status not in allowed:
        raise RunaAPIError(
            status_code=409,
            code="INVALID_STATE_TRANSITION",
            message=f"非法状态机跃迁: {current_status} -> {target_status}",
            details={
                "current_status": current_status,
                "target_status": target_status,
                "allowed_targets": sorted(allowed),
            },
        )


def transition_task_atomic(
    db: Session,
    task: Task,
    target_status: str,
    *,
    error_code: str | None = None,
    error_message: str | None = None,
) -> str:
    """Atomically advance task status with SQL optimistic lock (version = version + 1)."""
    previous_status = task.status
    validate_transition(previous_status, target_status)

    ts = now_cst()
    values: dict[str, Any] = {
        "status": target_status,
        "version": task.version + 1,
        "updated_at": ts,
    }
    if error_code is not None:
        values["error_code"] = error_code
    if error_message is not None:
        values["error_message"] = error_message
    if target_status in TERMINAL_STATES:
        values["completed_at"] = ts

    stmt = (
        update(Task)
        .where(
            Task.id == task.id,
            Task.status == previous_status,
            Task.version == task.version,
        )
        .values(**values)
    )
    result = db.execute(stmt)
    if result.rowcount != 1:
        raise RunaAPIError(
            status_code=409,
            code="OPTIMISTIC_LOCK_CONFLICT",
            message=f"任务 {task.id} 状态并发更新冲突（期望版本 v{task.version}），请刷新后重试。",
            details={"task_id": task.id, "expected_version": task.version},
        )

    task.status = target_status
    task.version = values["version"]
    task.updated_at = ts
    if error_code is not None:
        task.error_code = error_code
    if error_message is not None:
        task.error_message = error_message
    if target_status in TERMINAL_STATES:
        task.completed_at = ts
    db.flush()
    return previous_status


def build_idempotency_key(
    *,
    task_id: str,
    step_key: str,
    platform: str,
    item_id: str,
    passengers_or_guests: list[str],
    service_date: str,
) -> str:
    """Compute deterministic idempotency key per 03-ARCHITECTURE.md Section 3.3."""
    payload = {
        "task_id": task_id,
        "step_key": step_key,
        "platform": platform,
        "item_id": item_id,
        "passengers_or_guests": sorted(passengers_or_guests),
        "depart_or_checkin_date": service_date,
    }
    digest = sha256_hex(canonical_json(payload))
    return f"idem_{digest[:32]}"
