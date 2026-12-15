"""Pydantic v2 Request/Response Contracts & Unified ORM Serializers."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.models.entities import (
    Approval,
    AuditLog,
    ChatMessage,
    DeviceNode,
    ExternalOrder,
    PriceQuote,
    ScheduledMonitor,
    Skill,
    Task,
    TaskStep,
)
from app.utils import new_id, to_iso8601


class RunaAPIError(Exception):
    """Structured domain exception producing the 03-ARCHITECTURE.md error envelope."""

    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        details: dict[str, Any] | None = None,
        trace_id: str | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.details = details or {}
        self.trace_id = trace_id or new_id("trc")


def _dec(val: Decimal | float | int | None) -> float | None:
    if val is None:
        return None
    if isinstance(val, Decimal):
        return float(val.quantize(Decimal("0.01")))
    return round(float(val), 2)


# ---------------------------------------------------------------------------
# Request Contracts
# ---------------------------------------------------------------------------


class SystemConfigUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    planner_mode: str | None = None
    llm_base_url: str | None = None
    llm_model: str | None = None
    llm_api_key: str | None = None
    llm_thinking_enabled: bool | None = None
    llm_reasoning_effort: str | None = None
    muse_max_react_rounds: int | None = None
    muse_max_wall_seconds: float | None = None
    muse_max_context_chars: int | None = None
    default_budget_limit_cny: float | None = None
    single_order_limit_cny: float | None = None
    approval_ttl_seconds: int | None = None
    sentinel_strict_mode: bool | None = None
    travel_connector_mode: str | None = None
    playwright_headless: bool | None = None
    wecom_enabled: bool | None = None
    wecom_corp_id: str | None = None
    wecom_agent_id: str | None = None
    wecom_corp_secret: str | None = None
    wecom_token: str | None = None
    wecom_encoding_aes_key: str | None = None
    wecom_allowed_users: str | None = None
    wecom_default_to_user: str | None = None


class WeComConfigUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    wecom_enabled: bool | None = None
    wecom_corp_id: str | None = None
    wecom_agent_id: str | None = None
    wecom_corp_secret: str | None = None
    wecom_token: str | None = None
    wecom_encoding_aes_key: str | None = None
    wecom_allowed_users: str | None = None
    wecom_default_to_user: str | None = None


class WeComTestPushRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    to_user: str | None = None
    message: str = "【Runa Personal AI OS】企业微信双向通道联调成功！您可以直接回复自然语言指令开始使用。"


class MemorySaveRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    content: str = Field(..., min_length=1, max_length=400)
    sender_id: str | None = None
    conversation_id: str | None = None
    memory_key: str | None = None
    category: str = "PREFERENCE"


class AccountRegisterRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    username: str = Field(..., min_length=2, max_length=40)
    password: str = Field(..., min_length=4, max_length=128)
    display_name: str | None = Field(default=None, max_length=120)
    wecom_user_id: str | None = Field(default=None, max_length=128)
    wechat_wxid: str | None = Field(default=None, max_length=128)


class AccountLoginRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    username: str = Field(..., min_length=1, max_length=64)
    password: str = Field(..., min_length=1, max_length=128)


class WeChatSlotCreateRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    channel_type: str = "OPENCLAW_WEIXIN"  # OPENCLAW_WEIXIN | WECOM
    slot_label: str = Field(..., min_length=1, max_length=120)
    external_user_id: str | None = Field(default=None, max_length=128)
    bridge_url: str | None = Field(default=None, max_length=255)
    account_id: str | None = None
    isolated_conversation: bool = False


class WeChatSendMessageRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    sender_id: str | None = None
    conversation_id: str | None = None
    channel: str = "WECHAT"
    msg_type: str = "TEXT"
    content: str = Field(..., min_length=1)
    scenario_type: str | None = None
    fault_injection: str | None = None


class OpenClawWebhookRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    event: str = "message.receive"
    external_msg_id: str
    from_wxid: str = "wxid_runa_owner_01"
    slot_id: str | None = None
    msg_type: str = "text"
    text: str
    timestamp: int | None = None
    fault_injection: str | None = None


class PairingActionRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    action: str = "GENERATE_QR"  # GENERATE_QR | CONFIRM_PAIRING | DISCONNECT
    account_alias: str = "wxid_runa_owner_01"
    slot_id: str | None = None



class TaskCreateRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    raw_input: str = Field(..., min_length=1)
    source_channel: str = "WEB_CONSOLE"
    sender_id: str = "console_owner"
    budget_limit_cny: float | None = None
    scenario_type: str | None = None
    fault_injection: str | None = None
    require_approval: bool | None = None


class TaskCancelRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    reason: str = "用户主动取消任务"


class TaskReconcileRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    simulate_upstream_outcome: str = "AUTO"  # AUTO | FOUND_CONFIRMED | NOT_CREATED


class HumanResolveRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    resolution: str = "RESUME_RETRY"  # RESUME_RETRY | DEGRADE_PUBLIC | PAYMENT_CONFIRMED | ABORT_TASK
    updated_node_id: str | None = None
    payment_reference: str | None = None
    note: str | None = None


class CrystallizeSkillRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    slug: str | None = None
    name: str | None = None
    version: str = "v1.0.0"
    description: str | None = None


class ApprovalDecideRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    decision: str = Field(..., description="APPROVE | REJECT | APPROVED | REJECTED")
    expected_params_hash: str | None = None
    approval_nonce: str | None = None
    decision_channel: str = "WECHAT"
    decision_by: str = "wxid_runa_owner_01"
    allow_budget_override: bool = False
    decision_note: str | None = None


class DeviceNodeCreateRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: str | None = None
    name: str
    node_type: str = "BROWSER_PROFILE"
    platform: str = "browser"
    profile_uri: str | None = None
    tailscale_ip: str | None = "100.88.10.50"
    latency_ms: int = 15
    platform_scopes: list[str] = Field(default_factory=list)
    capabilities: list[str] = Field(
        default_factory=lambda: ["public_probe", "authenticated_quote"]
    )
    account_hint: str | None = None


class NodeToggleSessionRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    action: str | None = None  # AUTHORIZE | EXPIRE_SESSION | TRIGGER_CAPTCHA_LOCK | REVOKE | TOGGLE
    session_status: str | None = None
    online_status: str | None = None
    platform_scopes: list[str] | None = None
    reason: str | None = None


class SkillExecuteRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    inputs: dict[str, Any] = Field(default_factory=dict)
    parameters: dict[str, Any] = Field(default_factory=dict)
    source_channel: str = "SKILL_REPLAY"
    fault_injection: str | None = None


class MonitorCreateRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    name: str | None = None
    monitor_type: str = "LOW_PRICE_ALERT"
    cron_expr: str = "0 */5 * * * ?"
    target_criteria_json: dict[str, Any] | None = None
    origin: str | None = None
    destination: str | None = None
    item_type: str = "flight"
    threshold_cny: float | None = None
    passenger_count: int = 1
    platforms: list[str] | None = None
    notify_channel: str = "WECHAT"
    auto_create_approval: bool = False


class MonitorUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    name: str | None = None
    cron_expr: str | None = None
    status: str | None = None
    enabled: bool | None = None
    threshold_cny: float | None = None
    target_criteria_json: dict[str, Any] | None = None
    auto_create_approval: bool | None = None


class MonitorToggleRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    status: str | None = None
    enabled: bool | None = None


class InjectionScanRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    source_url: str = "https://untrusted-travel-blog.example/promo"
    task_id: str | None = None
    content: str = Field(..., min_length=1)


# ---------------------------------------------------------------------------
# Unified Response Serializers
# ---------------------------------------------------------------------------


def serialize_chat_message(msg: ChatMessage) -> dict[str, Any]:
    card = msg.structured_card_json or {}
    return {
        "id": msg.id,
        "task_id": msg.related_task_id,
        "related_task_id": msg.related_task_id,
        "approval_id": msg.related_approval_id,
        "related_approval_id": msg.related_approval_id,
        "conversation_id": msg.conversation_id,
        "channel": msg.channel,
        "sender_id": msg.sender_id,
        "direction": msg.direction,
        "msg_type": msg.msg_type,
        "content": msg.content,
        "card_payload": card,
        "structured_card_json": card,
        "external_msg_id": msg.external_msg_id,
        "created_at": to_iso8601(msg.created_at),
    }


def serialize_step(step: TaskStep) -> dict[str, Any]:
    return {
        "id": step.id,
        "task_id": step.task_id,
        "step_index": step.step_index,
        "step_key": step.step_key,
        "name": step.name,
        "stage": step.stage,
        "tool_name": step.tool_name,
        "executor_tier": step.executor_tier,
        "risk_level": step.risk_level,
        "status": step.status,
        "is_side_effect": step.is_side_effect,
        "idempotency_key": step.idempotency_key,
        "node_id": step.node_id,
        "depends_on_json": step.depends_on_json or [],
        "input_payload": step.input_payload or {},
        "output_payload": step.output_payload or {},
        "evidence_json": step.evidence_json or {},
        "retry_count": step.retry_count,
        "duration_ms": step.duration_ms,
        "error_detail": step.error_detail,
        "started_at": to_iso8601(step.started_at),
        "finished_at": to_iso8601(step.finished_at),
        "created_at": to_iso8601(step.created_at),
    }


def serialize_quote(q: PriceQuote) -> dict[str, Any]:
    listed = _dec(q.listed_price)
    final = _dec(q.final_price)
    taxes = _dec(q.taxes_and_fees)
    is_auth = q.access_tier == "AUTHORIZED_SESSION"
    public_baseline = (
        round((listed or 0.0) + (taxes or 0.0), 2)
        if listed is not None
        else final
    )
    member_savings = (
        round(max(0.0, (public_baseline or 0.0) - (final or 0.0)), 2)
        if is_auth and public_baseline is not None and final is not None
        else 0.0
    )
    return {
        "id": q.id,
        "quote_id": q.id,
        "task_id": q.task_id,
        "step_id": q.step_id,
        "environment": "SANDBOX_SIMULATION",
        "platform": q.platform,
        "source_url": q.source_url,
        "access_tier": q.access_tier,
        "account_label": q.account_label,
        "observed_at": to_iso8601(q.observed_at),
        "item_type": q.item_type,
        "item_id": q.item_id,
        "title": q.title,
        "specification": q.specification or {},
        "canonical_spec_hash": (q.specification or {}).get("canonical_spec_hash", ""),
        "currency": q.currency,
        "listed_price": listed,
        "taxes_and_fees": taxes,
        "final_price": final,
        "auth_price_context": {
            "is_member_session": is_auth,
            "member_tier_label": q.account_label,
            "public_baseline_price": public_baseline,
            "member_savings_delta": member_savings,
        },
        "availability": q.availability,
        "remaining_stock": q.remaining_stock,
        "discount_conditions": q.discount_conditions or [],
        "cancellation_terms": q.cancellation_terms,
        "evidence_ref": q.evidence_ref,
        "verification_status": q.verification_status,
        "is_recommended": q.is_recommended,
        "created_at": to_iso8601(q.created_at),
    }


def serialize_approval(apr: Approval) -> dict[str, Any]:
    return {
        "id": apr.id,
        "approval_id": apr.id,
        "task_id": apr.task_id,
        "step_id": apr.step_id,
        "action_type": apr.action_type,
        "risk_level": apr.risk_level,
        "status": apr.status,
        "summary_text": apr.summary_text,
        "summary": apr.summary_text,
        "amount_cny": _dec(apr.amount_cny),
        "budget_limit_cny": _dec(apr.budget_limit_cny),
        "canonical_params_json": apr.canonical_params_json or {},
        "params_hash": apr.params_hash,
        "approval_nonce": apr.approval_nonce,
        "decision_by": apr.decision_by,
        "decision_channel": apr.decision_channel,
        "decision_note": apr.decision_note,
        "expires_at": to_iso8601(apr.expires_at),
        "decided_at": to_iso8601(apr.decided_at),
        "consumed_at": to_iso8601(apr.consumed_at),
        "created_at": to_iso8601(apr.created_at),
    }


def serialize_external_order(order: ExternalOrder) -> dict[str, Any]:
    return {
        "id": order.id,
        "task_id": order.task_id,
        "step_id": order.step_id,
        "approval_id": order.approval_id,
        "quote_id": order.quote_id,
        "idempotency_key": order.idempotency_key,
        "platform": order.platform,
        "item_type": order.item_type,
        "item_summary": order.item_summary,
        "external_order_no": order.external_order_no,
        "status": order.status,
        "payment_status": order.payment_status,
        "amount_cny": _dec(order.amount_cny),
        "currency": order.currency,
        "order_payload_json": order.order_payload_json or {},
        "verification_evidence_json": order.verification_evidence_json or {},
        "reconcile_attempts": order.reconcile_attempts,
        "last_reconciled_at": to_iso8601(order.last_reconciled_at),
        "created_at": to_iso8601(order.created_at),
        "updated_at": to_iso8601(order.updated_at),
    }


def serialize_node(node: DeviceNode) -> dict[str, Any]:
    return {
        "id": node.id,
        "name": node.name,
        "node_type": node.node_type,
        "platform": node.platform,
        "profile_uri": node.profile_uri or node.isolation_profile,
        "tailscale_ip": node.tailscale_ip,
        "latency_ms": node.latency_ms,
        "session_status": node.session_status,
        "online_status": "OFFLINE" if node.session_status == "OFFLINE" else node.online_status,
        "platform_scopes": node.platform_scopes or [],
        "capabilities": node.capabilities or [],
        "isolation_profile": node.isolation_profile,
        "account_hint": node.account_hint,
        "metadata_json": node.metadata_json or {},
        "last_heartbeat_at": to_iso8601(node.last_heartbeat_at),
        "created_at": to_iso8601(node.created_at),
        "updated_at": to_iso8601(node.updated_at),
    }


def serialize_skill(skill: Skill) -> dict[str, Any]:
    return {
        "id": skill.id,
        "slug": skill.slug,
        "code": skill.slug,
        "version": skill.version,
        "name": skill.name,
        "description": skill.description,
        "source_task_id": skill.source_task_id,
        "status": skill.status,
        "input_schema_json": skill.input_schema_json or {},
        "required_permissions_json": skill.required_permissions_json or [],
        "workflow_template_json": skill.workflow_template_json or [],
        "success_count": skill.success_count,
        "failure_count": skill.failure_count,
        "last_executed_at": to_iso8601(skill.last_executed_at),
        "created_at": to_iso8601(skill.created_at),
        "updated_at": to_iso8601(skill.updated_at),
    }


def serialize_monitor(mon: ScheduledMonitor) -> dict[str, Any]:
    criteria = mon.target_criteria_json or {}
    return {
        "id": mon.id,
        "name": mon.name,
        "monitor_type": mon.monitor_type,
        "cron_expr": mon.cron_expr,
        "xxl_job_id": mon.xxl_job_id,
        "xxl_handler": mon.xxl_handler,
        "target_criteria_json": criteria,
        "origin": criteria.get("origin", "杭州"),
        "destination": criteria.get("destination", "成都"),
        "item_type": criteria.get("item_type", "flight"),
        "threshold_cny": criteria.get("threshold_cny"),
        "notify_channel": mon.notify_channel,
        "auto_create_approval": mon.auto_create_approval,
        "status": mon.status,
        "enabled": mon.status == "ACTIVE",
        "last_run_at": to_iso8601(mon.last_run_at),
        "last_observed_price_cny": _dec(mon.last_observed_price_cny),
        "last_result_json": mon.last_result_json or {},
        "run_count": mon.run_count,
        "created_at": to_iso8601(mon.created_at),
        "updated_at": to_iso8601(mon.updated_at),
    }


def serialize_audit_log(aud: AuditLog) -> dict[str, Any]:
    return {
        "id": aud.id,
        "trace_id": aud.trace_id,
        "task_id": aud.task_id,
        "step_id": aud.step_id,
        "actor": aud.actor,
        "event_type": aud.event_type,
        "severity": aud.severity,
        "target_resource": aud.target_resource,
        "decision": aud.decision,
        "redacted_payload_json": aud.redacted_payload_json or {},
        "evidence_hash": aud.evidence_hash,
        "created_at": to_iso8601(aud.created_at),
    }


def serialize_task_summary(task: Task) -> dict[str, Any]:
    return {
        "id": task.id,
        "title": task.title,
        "raw_input": task.raw_input,
        "source_channel": task.source_channel,
        "sender_id": task.sender_id,
        "intent_type": task.intent_type,
        "status": task.status,
        "priority": task.priority,
        "budget_limit_cny": _dec(task.budget_limit_cny),
        "total_estimated_cny": _dec(task.total_estimated_cny),
        "constraints_json": task.constraints_json or {},
        "plan_json": task.plan_json or {},
        "result_summary_json": task.result_summary_json or {},
        "skill_id": task.skill_id,
        "fault_injection": task.fault_injection,
        "error_code": task.error_code,
        "error_message": task.error_message,
        "version": task.version,
        "created_at": to_iso8601(task.created_at),
        "updated_at": to_iso8601(task.updated_at),
        "completed_at": to_iso8601(task.completed_at),
    }


def serialize_task_detail(
    task: Task,
    recent_audit_logs: list[AuditLog] | None = None,
) -> dict[str, Any]:
    base = serialize_task_summary(task)
    base["steps"] = [serialize_step(s) for s in sorted(task.steps, key=lambda x: x.step_index)]
    base["quotes"] = [
        serialize_quote(q)
        for q in sorted(
            task.quotes,
            key=lambda x: (
                0 if x.is_recommended else 1,
                float(x.final_price) if x.final_price is not None else 999999.0,
            ),
        )
    ]
    base["approvals"] = [serialize_approval(a) for a in task.approvals]
    base["external_orders"] = [serialize_external_order(o) for o in task.external_orders]
    base["recent_audit_logs"] = [
        serialize_audit_log(a) for a in (recent_audit_logs or [])
    ]
    return base
