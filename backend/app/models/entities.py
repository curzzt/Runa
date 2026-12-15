"""10 Production SQLAlchemy 2.0 ORM Tables matching 03-ARCHITECTURE.md & Frontend Contracts."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

from app.utils import now_cst

JSONVariant = JSON().with_variant(JSONB(), "postgresql")


class Base(DeclarativeBase):
    """Base declarative class for all Runa ORM models."""


class Task(Base):
    __tablename__ = "tasks"
    __table_args__ = (
        CheckConstraint(
            "status IN ('CREATED', 'PLANNING', 'EXECUTING', 'WAITING_APPROVAL', "
            "'WAITING_HUMAN', 'VERIFYING', 'UNKNOWN_OUTCOME', 'RECONCILING', "
            "'SUCCEEDED', 'PARTIAL', 'FAILED', 'CANCELLED')",
            name="chk_tasks_status",
        ),
        Index("idx_tasks_status_updated", "status", "updated_at"),
        Index("idx_tasks_sender_created", "sender_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    raw_input: Mapped[str] = mapped_column(Text, nullable=False)
    source_channel: Mapped[str] = mapped_column(
        String(32), nullable=False, default="WECHAT"
    )
    sender_id: Mapped[str] = mapped_column(
        String(128), nullable=False, default="wxid_runa_owner_01"
    )
    account_id: Mapped[str | None] = mapped_column(
        String(36), nullable=True, index=True, default="acc_owner_default"
    )
    intent_type: Mapped[str] = mapped_column(
        String(64), nullable=False, default="GENERAL"
    )
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="CREATED")
    priority: Mapped[str] = mapped_column(String(16), nullable=False, default="NORMAL")
    constraints_json: Mapped[dict[str, Any]] = mapped_column(
        JSONVariant, nullable=False, default=dict
    )
    plan_json: Mapped[dict[str, Any]] = mapped_column(
        JSONVariant, nullable=False, default=dict
    )
    result_summary_json: Mapped[dict[str, Any]] = mapped_column(
        JSONVariant, nullable=False, default=dict
    )
    budget_limit_cny: Mapped[Decimal | None] = mapped_column(
        Numeric(12, 2), nullable=True
    )
    total_estimated_cny: Mapped[Decimal | None] = mapped_column(
        Numeric(12, 2), nullable=True
    )
    skill_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    fault_injection: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=now_cst
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=now_cst, onupdate=now_cst
    )
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    steps: Mapped[list[TaskStep]] = relationship(
        "TaskStep",
        back_populates="task",
        cascade="all, delete-orphan",
        order_by="TaskStep.step_index",
    )
    quotes: Mapped[list[PriceQuote]] = relationship(
        "PriceQuote", back_populates="task"
    )
    approvals: Mapped[list[Approval]] = relationship(
        "Approval",
        back_populates="task",
        cascade="all, delete-orphan",
        order_by="Approval.created_at.desc()",
    )
    external_orders: Mapped[list[ExternalOrder]] = relationship(
        "ExternalOrder",
        back_populates="task",
        cascade="all, delete-orphan",
        order_by="ExternalOrder.created_at",
    )


class TaskStep(Base):
    __tablename__ = "task_steps"
    __table_args__ = (
        UniqueConstraint("task_id", "step_key", name="uq_task_steps_task_key"),
        Index("idx_task_steps_task_idx", "task_id", "step_index"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    task_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("tasks.id", ondelete="CASCADE"), nullable=False
    )
    step_index: Mapped[int] = mapped_column(Integer, nullable=False)
    step_key: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    stage: Mapped[str] = mapped_column(String(32), nullable=False)
    tool_name: Mapped[str] = mapped_column(String(128), nullable=False)
    executor_tier: Mapped[str] = mapped_column(
        String(32), nullable=False, default="TIER1_API"
    )
    risk_level: Mapped[str] = mapped_column(
        String(32), nullable=False, default="L0_READ_PUBLIC"
    )
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="PENDING")
    is_side_effect: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    idempotency_key: Mapped[str | None] = mapped_column(String(128), nullable=True)
    node_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    depends_on_json: Mapped[list[str]] = mapped_column(
        JSONVariant, nullable=False, default=list
    )
    input_payload: Mapped[dict[str, Any]] = mapped_column(
        JSONVariant, nullable=False, default=dict
    )
    output_payload: Mapped[dict[str, Any]] = mapped_column(
        JSONVariant, nullable=False, default=dict
    )
    evidence_json: Mapped[dict[str, Any]] = mapped_column(
        JSONVariant, nullable=False, default=dict
    )
    retry_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    error_detail: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    finished_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=now_cst
    )

    task: Mapped[Task] = relationship("Task", back_populates="steps")


class PriceQuote(Base):
    __tablename__ = "price_quotes"
    __table_args__ = (
        CheckConstraint(
            "item_type IN ('flight', 'train', 'hotel', 'bundle', 'other')",
            name="chk_quotes_item_type",
        ),
        CheckConstraint(
            "availability IN ('unknown', 'available', 'tight', 'unavailable')",
            name="chk_quotes_availability",
        ),
        CheckConstraint(
            "verification_status IN ('unverified', 'verified', 'stale', 'failed')",
            name="chk_quotes_verification",
        ),
        Index("idx_price_quotes_task", "task_id", "item_type", "final_price"),
        Index("idx_price_quotes_item", "item_type", "item_id", "observed_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    task_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("tasks.id", ondelete="SET NULL"), nullable=True
    )
    step_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("task_steps.id", ondelete="SET NULL"), nullable=True
    )
    platform: Mapped[str] = mapped_column(String(64), nullable=False)
    source_url: Mapped[str] = mapped_column(Text, nullable=False)
    access_tier: Mapped[str] = mapped_column(
        String(32), nullable=False, default="PUBLIC_API"
    )
    account_label: Mapped[str | None] = mapped_column(String(128), nullable=True)
    observed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=now_cst
    )
    item_type: Mapped[str] = mapped_column(String(32), nullable=False)
    item_id: Mapped[str] = mapped_column(String(128), nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    specification: Mapped[dict[str, Any]] = mapped_column(
        JSONVariant, nullable=False, default=dict
    )
    currency: Mapped[str] = mapped_column(String(8), nullable=False, default="CNY")
    listed_price: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    final_price: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    taxes_and_fees: Mapped[Decimal | None] = mapped_column(
        Numeric(12, 2), nullable=True
    )
    availability: Mapped[str] = mapped_column(
        String(32), nullable=False, default="unknown"
    )
    remaining_stock: Mapped[int | None] = mapped_column(Integer, nullable=True)
    discount_conditions: Mapped[list[str]] = mapped_column(
        JSONVariant, nullable=False, default=list
    )
    cancellation_terms: Mapped[str | None] = mapped_column(Text, nullable=True)
    evidence_ref: Mapped[str] = mapped_column(String(255), nullable=False)
    verification_status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="unverified"
    )
    is_recommended: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=now_cst
    )

    task: Mapped[Task | None] = relationship("Task", back_populates="quotes")


class Approval(Base):
    __tablename__ = "approvals"
    __table_args__ = (
        CheckConstraint(
            "status IN ('PENDING', 'APPROVED', 'REJECTED', 'EXPIRED', "
            "'CONSUMED', 'INVALIDATED_PARAM_DRIFT')",
            name="chk_approvals_status",
        ),
        Index("idx_approvals_status_expires", "status", "expires_at"),
        Index("idx_approvals_task", "task_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    task_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("tasks.id", ondelete="CASCADE"), nullable=False
    )
    step_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("task_steps.id", ondelete="SET NULL"), nullable=True
    )
    action_type: Mapped[str] = mapped_column(String(64), nullable=False)
    risk_level: Mapped[str] = mapped_column(
        String(32), nullable=False, default="L3_TRANSACTION_COMMIT"
    )
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="PENDING")
    summary_text: Mapped[str] = mapped_column(Text, nullable=False)
    amount_cny: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, default=Decimal("0.00")
    )
    budget_limit_cny: Mapped[Decimal | None] = mapped_column(
        Numeric(12, 2), nullable=True
    )
    canonical_params_json: Mapped[dict[str, Any]] = mapped_column(
        JSONVariant, nullable=False
    )
    params_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    approval_nonce: Mapped[str] = mapped_column(
        String(64), nullable=False, unique=True
    )
    one_time_token: Mapped[str | None] = mapped_column(
        String(128), nullable=True, unique=True
    )
    decision_by: Mapped[str | None] = mapped_column(String(128), nullable=True)
    decision_channel: Mapped[str | None] = mapped_column(String(32), nullable=True)
    decision_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    decided_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    consumed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=now_cst
    )

    task: Mapped[Task] = relationship("Task", back_populates="approvals")


class ExternalOrder(Base):
    __tablename__ = "external_orders"
    __table_args__ = (
        CheckConstraint(
            "status IN ('INITIATED', 'UNKNOWN_OUTCOME', 'RECONCILING', "
            "'PENDING_USER_PAYMENT', 'CONFIRMED', 'FAILED_NOT_CREATED', 'CANCELLED')",
            name="chk_ext_orders_status",
        ),
        CheckConstraint(
            "payment_status IN ('UNPAID', 'AWAITING_USER_CONFIRM', 'PAID_VERIFIED', 'REFUNDED')",
            name="chk_ext_orders_payment",
        ),
        Index("idx_external_orders_status", "status", "updated_at"),
        Index("idx_external_orders_task", "task_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    task_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("tasks.id", ondelete="CASCADE"), nullable=False
    )
    step_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("task_steps.id", ondelete="SET NULL"), nullable=True
    )
    approval_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("approvals.id", ondelete="SET NULL"), nullable=True
    )
    quote_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("price_quotes.id", ondelete="SET NULL"), nullable=True
    )
    idempotency_key: Mapped[str] = mapped_column(
        String(128), nullable=False, unique=True
    )
    platform: Mapped[str] = mapped_column(String(64), nullable=False)
    item_type: Mapped[str] = mapped_column(String(32), nullable=False)
    item_summary: Mapped[str] = mapped_column(String(255), nullable=False)
    external_order_no: Mapped[str | None] = mapped_column(String(128), nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="INITIATED")
    payment_status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="UNPAID"
    )
    amount_cny: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(8), nullable=False, default="CNY")
    order_payload_json: Mapped[dict[str, Any]] = mapped_column(
        JSONVariant, nullable=False, default=dict
    )
    verification_evidence_json: Mapped[dict[str, Any]] = mapped_column(
        JSONVariant, nullable=False, default=dict
    )
    reconcile_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_reconciled_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=now_cst
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=now_cst, onupdate=now_cst
    )

    task: Mapped[Task] = relationship("Task", back_populates="external_orders")


class DeviceNode(Base):
    __tablename__ = "device_nodes"
    __table_args__ = (
        CheckConstraint(
            "session_status IN ('AUTHORIZED', 'EXPIRED', 'LOCKED_CAPTCHA', 'REVOKED', 'OFFLINE')",
            name="chk_device_nodes_status",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    node_type: Mapped[str] = mapped_column(String(32), nullable=False)
    platform: Mapped[str] = mapped_column(String(32), nullable=False, default="browser")
    profile_uri: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    tailscale_ip: Mapped[str | None] = mapped_column(String(64), nullable=True)
    latency_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=15)
    online_status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="ONLINE"
    )
    platform_scopes: Mapped[list[str]] = mapped_column(
        JSONVariant, nullable=False, default=list
    )
    capabilities: Mapped[list[str]] = mapped_column(
        JSONVariant, nullable=False, default=list
    )
    session_status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="AUTHORIZED"
    )
    isolation_profile: Mapped[str] = mapped_column(String(255), nullable=False)
    account_hint: Mapped[str | None] = mapped_column(String(128), nullable=True)
    last_heartbeat_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, default=now_cst
    )
    metadata_json: Mapped[dict[str, Any]] = mapped_column(
        JSONVariant, nullable=False, default=dict
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=now_cst
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=now_cst, onupdate=now_cst
    )


class Skill(Base):
    __tablename__ = "skills"
    __table_args__ = (
        UniqueConstraint("slug", "version", name="uq_skills_slug_version"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    slug: Mapped[str] = mapped_column(String(128), nullable=False)
    version: Mapped[str] = mapped_column(String(32), nullable=False, default="v1.0.0")
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    source_task_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("tasks.id", ondelete="SET NULL"), nullable=True
    )
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="VERIFIED")
    input_schema_json: Mapped[dict[str, Any]] = mapped_column(
        JSONVariant, nullable=False, default=dict
    )
    required_permissions_json: Mapped[list[str]] = mapped_column(
        JSONVariant, nullable=False, default=list
    )
    workflow_template_json: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONVariant, nullable=False, default=list
    )
    success_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    failure_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_executed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=now_cst
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=now_cst, onupdate=now_cst
    )


class ScheduledMonitor(Base):
    __tablename__ = "scheduled_monitors"
    __table_args__ = (
        Index("idx_monitors_status", "status", "updated_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    monitor_type: Mapped[str] = mapped_column(
        String(64), nullable=False, default="LOW_PRICE_ALERT"
    )
    cron_expr: Mapped[str] = mapped_column(
        String(64), nullable=False, default="0 */5 * * * ?"
    )
    xxl_job_id: Mapped[int | None] = mapped_column(Integer, nullable=True, default=1)
    xxl_handler: Mapped[str] = mapped_column(
        String(128), nullable=False, default="low_price_ticket_monitor"
    )
    target_criteria_json: Mapped[dict[str, Any]] = mapped_column(
        JSONVariant, nullable=False
    )
    notify_channel: Mapped[str] = mapped_column(
        String(32), nullable=False, default="WECHAT"
    )
    auto_create_approval: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="ACTIVE")
    last_run_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_observed_price_cny: Mapped[Decimal | None] = mapped_column(
        Numeric(12, 2), nullable=True
    )
    last_result_json: Mapped[dict[str, Any]] = mapped_column(
        JSONVariant, nullable=False, default=dict
    )
    run_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=now_cst
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=now_cst, onupdate=now_cst
    )


class ChatMessage(Base):
    __tablename__ = "chat_messages"
    __table_args__ = (
        Index("idx_chat_messages_conv_time", "conversation_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    account_id: Mapped[str | None] = mapped_column(
        String(36), nullable=True, index=True, default="acc_owner_default"
    )
    conversation_id: Mapped[str] = mapped_column(
        String(64), nullable=False, default="conv_wechat_primary"
    )
    channel: Mapped[str] = mapped_column(String(32), nullable=False, default="WECHAT")
    direction: Mapped[str] = mapped_column(String(16), nullable=False)
    sender_id: Mapped[str] = mapped_column(String(128), nullable=False)
    msg_type: Mapped[str] = mapped_column(String(32), nullable=False, default="TEXT")
    content: Mapped[str] = mapped_column(Text, nullable=False)
    structured_card_json: Mapped[dict[str, Any]] = mapped_column(
        JSONVariant, nullable=False, default=dict
    )
    related_task_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("tasks.id", ondelete="SET NULL"), nullable=True
    )
    related_approval_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("approvals.id", ondelete="SET NULL"), nullable=True
    )
    external_msg_id: Mapped[str | None] = mapped_column(
        String(128), nullable=True, unique=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=now_cst
    )


class AuditLog(Base):
    __tablename__ = "audit_logs"
    __table_args__ = (
        Index("idx_audit_logs_task_time", "task_id", "created_at"),
        Index("idx_audit_logs_type_sev", "event_type", "severity", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    trace_id: Mapped[str] = mapped_column(String(64), nullable=False)
    task_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    step_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    actor: Mapped[str] = mapped_column(String(64), nullable=False)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    severity: Mapped[str] = mapped_column(String(16), nullable=False, default="INFO")
    target_resource: Mapped[str | None] = mapped_column(String(255), nullable=True)
    decision: Mapped[str] = mapped_column(String(32), nullable=False)
    redacted_payload_json: Mapped[dict[str, Any]] = mapped_column(
        JSONVariant, nullable=False, default=dict
    )
    evidence_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=now_cst
    )


class UserMemory(Base):
    """Persistent user preference memory & per-conversation context reset checkpoints."""

    __tablename__ = "user_memories"
    __table_args__ = (
        UniqueConstraint(
            "user_key", "category", "memory_key", name="uq_user_memory_scope_key"
        ),
        Index("idx_user_memories_user_cat", "user_key", "category", "updated_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_key: Mapped[str] = mapped_column(String(128), nullable=False)
    category: Mapped[str] = mapped_column(
        String(32), nullable=False, default="PREFERENCE"
    )  # PREFERENCE | FACT | CONTEXT_RESET
    memory_key: Mapped[str] = mapped_column(String(128), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    source_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=now_cst
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=now_cst, onupdate=now_cst
    )


class Account(Base):
    """Multi-account user principal with isolated conversations, memory, tasks, and platform profiles."""

    __tablename__ = "accounts"
    __table_args__ = (
        CheckConstraint("role IN ('OWNER', 'MEMBER')", name="chk_accounts_role"),
        Index("idx_accounts_username", "username"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    username: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    display_name: Mapped[str] = mapped_column(String(128), nullable=False)
    password_hash: Mapped[str] = mapped_column(String(256), nullable=False)
    role: Mapped[str] = mapped_column(String(16), nullable=False, default="MEMBER")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    default_conversation_id: Mapped[str] = mapped_column(
        String(64), nullable=False, unique=True
    )
    soul_json: Mapped[dict[str, Any]] = mapped_column(
        JSONVariant, nullable=False, default=dict
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=now_cst
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=now_cst, onupdate=now_cst
    )


class WeChatChannelBinding(Base):
    """Multi-slot WeChat / WeCom channel binding mapping external IDs & OpenClaw slots to Accounts."""

    __tablename__ = "wechat_channel_bindings"
    __table_args__ = (
        UniqueConstraint(
            "channel_type", "external_user_id", name="uq_wechat_channel_ext_user"
        ),
        Index("idx_wechat_bindings_account", "account_id", "channel_type"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    account_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("accounts.id", ondelete="CASCADE"), nullable=False
    )
    channel_type: Mapped[str] = mapped_column(
        String(32), nullable=False, default="OPENCLAW_WEIXIN"
    )  # OPENCLAW_WEIXIN | WECOM | WECHAT_SANDBOX
    external_user_id: Mapped[str] = mapped_column(String(128), nullable=False)
    slot_label: Mapped[str] = mapped_column(String(128), nullable=False, default="微信通道")
    bridge_url: Mapped[str | None] = mapped_column(String(255), nullable=True)
    pairing_status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="DISCONNECTED"
    )  # CONNECTED | AWAITING_SCAN | DISCONNECTED
    bound_account: Mapped[str | None] = mapped_column(String(128), nullable=True)
    qr_session_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    qr_code_url: Mapped[str | None] = mapped_column(String(512), nullable=True)
    qr_image_data_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    conversation_id: Mapped[str] = mapped_column(String(64), nullable=False)
    last_heartbeat_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=now_cst
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=now_cst, onupdate=now_cst
    )


class Artifact(Base):
    """Rich interactive deliverables created by the Muse agent (HTML apps/Spaces, Markdown docs, CSV tables, JSON reports)."""

    __tablename__ = "artifacts"
    __table_args__ = (
        CheckConstraint(
            "artifact_type IN ('HTML_APP', 'MARKDOWN_DOC', 'CSV_TABLE', 'JSON_DATA')",
            name="chk_artifacts_type",
        ),
        Index("idx_artifacts_account_created", "account_id", "created_at"),
        Index("idx_artifacts_task", "task_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    account_id: Mapped[str] = mapped_column(
        String(36), nullable=False, default="acc_owner_default"
    )
    task_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("tasks.id", ondelete="SET NULL"), nullable=True
    )
    conversation_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    artifact_type: Mapped[str] = mapped_column(
        String(32), nullable=False, default="MARKDOWN_DOC"
    )  # HTML_APP | MARKDOWN_DOC | CSV_TABLE | JSON_DATA
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    summary: Mapped[str] = mapped_column(Text, nullable=False, default="")
    content: Mapped[str] = mapped_column(Text, nullable=False)
    mime_type: Mapped[str] = mapped_column(
        String(64), nullable=False, default="text/markdown"
    )
    metadata_json: Mapped[dict[str, Any]] = mapped_column(
        JSONVariant, nullable=False, default=dict
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=now_cst
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=now_cst, onupdate=now_cst
    )



