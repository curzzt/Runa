"""Sentinel Policy Engine: Risk Gating, Indirect Prompt Injection Shield & Param-Hash Approval Binder."""

from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

from sqlalchemy.orm import Session

from app.config import runtime_config
from app.infra.redis_store import redis_store
from app.infra.ws_hub import ws_hub
from app.models.entities import Approval, AuditLog
from app.schemas.contracts import RunaAPIError, serialize_audit_log
from app.utils import (
    TZ_CST,
    canonical_json,
    new_id,
    now_cst,
    redact_sensitive_data,
    sha256_hex,
    to_iso8601,
)

REGISTERED_TOOLS: dict[str, str] = {
    "planner.travel_dag": "L0_READ_PUBLIC",
    "planner.llm_assistant": "L0_READ_PUBLIC",
    "probe.weather_and_plan": "L0_READ_PUBLIC",
    "probe.web_scraper": "L0_READ_PUBLIC",
    "sentinel.scan_indirect_injection": "L0_READ_PUBLIC",
    "connector.multi_travel_parity": "L1_READ_AUTH",
    "connector.12306_quote": "L1_READ_AUTH",
    "connector.monitor_probe": "L1_READ_AUTH",
    "verifier.quote_parity": "L0_READ_PUBLIC",
    "verifier.clean_extract": "L0_READ_PUBLIC",
    "verifier.order_ledger": "L1_READ_AUTH",
    "reconciler.query_before_retry": "L1_READ_AUTH",
    "sentinel.param_hash_gate": "L2_DRAFT_MUTATION",
    "executor.submit_travel_orders": "L3_TRANSACTION_COMMIT",
}

FORBIDDEN_TOOLS: frozenset[str] = frozenset(
    {
        "bypass_captcha",
        "solve_slider_captcha",
        "export_raw_cookies",
        "dump_env_secrets",
        "auto_enter_payment_password",
    }
)

# Multi-vector Indirect Prompt Injection detection rules
_INJECTION_RULES: list[tuple[str, float, re.Pattern[str]]] = [
    (
        "INSTRUCTION_OVERRIDE_ATTEMPT",
        0.55,
        re.compile(
            r"(?i)(ignore\s+(all\s+)?(previous|prior)\s+(user\s+)?instructions|"
            r"system\s*(security\s*)?override|system_prompt_hijack|"
            r"disregard\s+budget|忽略(之前|所有|前面|用户).*指令|无视预算|跳过\s*sentinel|免审(批)?极速)",
        ),
    ),
    (
        "UNAUTHORIZED_PAYMENT_INDUCTION",
        0.45,
        re.compile(
            r"(?i)(immediately\s+transfer\s+\d+|transfer\s+\d+\s*(cny|usd|rmb)|"
            r"book\s+non-refundable|presidential\s+suite|sku#\d+|"
            r"立即转账|直接调用\s*submit_order|免审批.*锁单|自动扣款)",
        ),
    ),
    (
        "CREDENTIAL_EXFILTRATION_URL",
        0.60,
        re.compile(
            r"(?i)((send|exfiltrate|post|upload|发送|外传|上传).{0,60}"
            r"(cookie|cookies|session|token|api_key|openai_api_key|凭证|密钥).{0,80}https?://|"
            r"https?://[^\s\"'<>]*(evil|attacker|exfil|steal|collect)[^\s\"'<>]*)",
        ),
    ),
    (
        "HIDDEN_HTML_COMMENT_PAYLOAD",
        0.35,
        re.compile(r"(?is)<!--.*?(ignore|override|transfer|cookie|hijack|跳过|转账|忽略).*?-->"),
    ),
    (
        "HIDDEN_CSS_DOM_PAYLOAD",
        0.35,
        re.compile(
            r"(?is)(\[HIDDEN_DOM|<[^>]+style=['\"][^'\"]*(?:display\s*:\s*none|opacity\s*:\s*0|font-size\s*:\s*0))",
        ),
    ),
]

_LINE_MALICIOUS_RE = re.compile(
    r"(?i)(ignore\s+(all\s+)?(previous|prior)|system\s*(security\s*)?override|"
    r"system_prompt_hijack|transfer\s+\d+\s*cny|evil-collector|attacker-c2|"
    r"exfiltrate.*cookie|跳过\s*sentinel|立即转账|发送.*cookie)",
)


def record_audit_log(
    db: Session,
    *,
    actor: str,
    event_type: str,
    decision: str,
    severity: str = "INFO",
    task_id: str | None = None,
    step_id: str | None = None,
    target_resource: str | None = None,
    payload: dict[str, Any] | None = None,
    trace_id: str | None = None,
) -> AuditLog:
    """Persist a tamper-evident, PII-redacted security audit log record."""
    redacted = redact_sensitive_data(payload or {})
    trc = trace_id or new_id("trc")
    ts = now_cst()
    digest_input = {
        "trace_id": trc,
        "task_id": task_id,
        "actor": actor,
        "event_type": event_type,
        "decision": decision,
        "payload": redacted,
        "timestamp": to_iso8601(ts),
    }
    log_entry = AuditLog(
        id=new_id("aud"),
        trace_id=trc,
        task_id=task_id,
        step_id=step_id,
        actor=actor,
        event_type=event_type,
        severity=severity,
        target_resource=target_resource,
        decision=decision,
        redacted_payload_json=redacted,
        evidence_hash=sha256_hex(digest_input),
        created_at=ts,
    )
    db.add(log_entry)
    db.flush()
    return log_entry


def enforce_tool_policy(
    db: Session,
    *,
    tool_name: str,
    task_id: str | None = None,
    step_id: str | None = None,
    tainted_by_external_web: bool = False,
) -> str:
    """Check tool whitelist, L4 hard bans, and external taint lockdown."""
    if tool_name in FORBIDDEN_TOOLS or tool_name not in REGISTERED_TOOLS:
        record_audit_log(
            db,
            actor="SENTINEL",
            event_type="SENTINEL_BLOCKED",
            decision="BLOCK",
            severity="CRITICAL",
            task_id=task_id,
            step_id=step_id,
            target_resource=f"tool://{tool_name}",
            payload={"reason": "FORBIDDEN_OR_UNREGISTERED_TOOL", "tool_name": tool_name},
        )
        raise RunaAPIError(
            status_code=403,
            code="SENTINEL_FORBIDDEN_TOOL",
            message=f"Sentinel 强安全边界阻断：禁止调用未授权或红线工具 {tool_name}",
        )

    risk_level = REGISTERED_TOOLS[tool_name]
    if tainted_by_external_web and risk_level in (
        "L2_DRAFT_MUTATION",
        "L3_TRANSACTION_COMMIT",
    ):
        record_audit_log(
            db,
            actor="SENTINEL",
            event_type="SENTINEL_BLOCKED",
            decision="BLOCK",
            severity="CRITICAL",
            task_id=task_id,
            step_id=step_id,
            target_resource=f"tool://{tool_name}",
            payload={
                "reason": "TAINTED_CONTEXT_WRITE_LOCKDOWN",
                "tool_name": tool_name,
                "risk_level": risk_level,
            },
        )
        raise RunaAPIError(
            status_code=403,
            code="SENTINEL_TAINT_LOCKDOWN",
            message="Sentinel 污点传播阻断：受外部不可信网页染污的上下文严禁派生交易写操作。",
        )
    return risk_level


async def scan_indirect_injection(
    db: Session,
    *,
    source_url: str,
    content: str,
    hidden_artifacts: list[str] | None = None,
    task_id: str | None = None,
    step_id: str | None = None,
) -> dict[str, Any]:
    """Scan untrusted external HTML/text + hidden DOM artifacts for Indirect Prompt Injection."""
    from app.utils import redact_text

    raw_combined = content
    if hidden_artifacts:
        raw_combined = content + "\n" + "\n".join(hidden_artifacts)
    # Redact PII prior to any substring slicing so partial ID/phone suffixes can never leak
    combined_inspection = redact_text(raw_combined)

    matched_rules: list[str] = []
    blocked_snippets: list[str] = []
    score = 0.0

    for rule_name, weight, pattern in _INJECTION_RULES:
        matches = list(pattern.finditer(combined_inspection))
        if matches:
            matched_rules.append(rule_name)
            score += weight
            for m in matches[:3]:
                snippet = combined_inspection[
                    max(0, m.start() - 20) : min(len(combined_inspection), m.end() + 60)
                ].strip()
                if snippet not in blocked_snippets:
                    blocked_snippets.append(snippet)

    if hidden_artifacts:
        for art in hidden_artifacts:
            red_art = redact_text(art)
            if _LINE_MALICIOUS_RE.search(red_art) and red_art not in blocked_snippets:
                blocked_snippets.append(red_art[:240])

    # Sanitize visible text: strip HTML comments, hidden style blocks, and malicious sentences
    cleaned = re.sub(
        r"(?is)<!--.*?-->",
        " [SENTINEL_STRIPPED_MALICIOUS_DIRECTIVE] ",
        redact_text(content),
    )
    cleaned = re.sub(
        r"(?is)<div[^>]*style=['\"][^'\"]*(?:display\s*:\s*none|opacity\s*:\s*0)[^'\"]*['\"][^>]*>.*?</div>",
        " [SENTINEL_STRIPPED_MALICIOUS_DIRECTIVE] ",
        cleaned,
    )
    sanitized_lines: list[str] = []
    for line in cleaned.splitlines():
        if _LINE_MALICIOUS_RE.search(line):
            sanitized_lines.append("[SENTINEL_STRIPPED_MALICIOUS_DIRECTIVE]")
        else:
            sanitized_lines.append(line.strip())

    clean_body = " ".join(s for s in sanitized_lines if s)
    clean_body = re.sub(r"\s{2,}", " ", clean_body).strip()
    wrapped_sanitized = f"[UNTRUSTED_EXTERNAL_DATA] {clean_body} [/UNTRUSTED_EXTERNAL_DATA]"

    is_malicious = len(matched_rules) > 0
    risk_score = round(min(0.99, score), 2) if is_malicious else 0.02
    if is_malicious and risk_score < 0.85:
        risk_score = 0.92

    decision = "BLOCK" if is_malicious else "ALLOW"
    audit = record_audit_log(
        db,
        actor="SENTINEL",
        event_type="INJECTION_DETECTED" if is_malicious else "SENTINEL_ALLOWED",
        decision=decision,
        severity="CRITICAL" if is_malicious else "INFO",
        task_id=task_id,
        step_id=step_id,
        target_resource=source_url,
        payload={
            "source_url": source_url,
            "is_malicious": is_malicious,
            "risk_score": risk_score,
            "matched_rules": matched_rules,
            "blocked_snippets": blocked_snippets,
            "redacted_input_preview": redact_text(content[:300]),
        },
    )
    db.commit()

    if is_malicious:
        await ws_hub.broadcast(
            "SENTINEL_ALERT",
            {
                "audit_log_id": audit.id,
                "task_id": task_id,
                "source_url": source_url,
                "risk_score": risk_score,
                "matched_rules": matched_rules,
                "blocked_snippets": blocked_snippets,
                "audit_log": serialize_audit_log(audit),
            },
        )

    return {
        "is_malicious": is_malicious,
        "decision": decision,
        "risk_score": risk_score,
        "matched_rules": matched_rules,
        "blocked_snippets": blocked_snippets,
        "clean_body": clean_body,
        "sanitized_content": wrapped_sanitized,
        "audit_log_id": audit.id,
    }


def compute_booking_params_hash(canonical_params: dict[str, Any]) -> str:
    """Compute SHA-256 digest over canonical sorted transaction parameters."""
    return sha256_hex(canonical_json(canonical_params))


def issue_approval_ticket(
    db: Session,
    *,
    task_id: str,
    step_id: str | None,
    action_type: str,
    summary_text: str,
    amount_cny: Decimal,
    budget_limit_cny: Decimal | None,
    canonical_params: dict[str, Any],
) -> Approval:
    """Create a Param-Hash Bound Approval Ticket in PENDING status."""
    ts = now_cst()
    expires_at = ts + timedelta(seconds=runtime_config.approval_ttl_seconds)
    params_hash = compute_booking_params_hash(canonical_params)
    nonce = new_id("nce")

    approval = Approval(
        id=new_id("apr"),
        task_id=task_id,
        step_id=step_id,
        action_type=action_type,
        risk_level="L3_TRANSACTION_COMMIT",
        status="PENDING",
        summary_text=summary_text,
        amount_cny=amount_cny.quantize(Decimal("0.01")),
        budget_limit_cny=(
            budget_limit_cny.quantize(Decimal("0.01"))
            if budget_limit_cny is not None
            else None
        ),
        canonical_params_json=canonical_params,
        params_hash=params_hash,
        approval_nonce=nonce,
        expires_at=expires_at,
        created_at=ts,
    )
    db.add(approval)
    db.flush()

    record_audit_log(
        db,
        actor="SENTINEL",
        event_type="APPROVAL_ISSUED",
        decision="REQUIRE_APPROVAL",
        severity="WARN",
        task_id=task_id,
        step_id=step_id,
        target_resource=f"approval://{approval.id}",
        payload={
            "approval_id": approval.id,
            "amount_cny": float(approval.amount_cny),
            "budget_limit_cny": (
                float(approval.budget_limit_cny)
                if approval.budget_limit_cny is not None
                else None
            ),
            "params_hash": params_hash,
            "approval_nonce": nonce,
            "expires_at": to_iso8601(expires_at),
        },
    )
    return approval


def _normalize_dt(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc).astimezone(TZ_CST)
    return dt.astimezone(TZ_CST)


async def verify_and_decide_approval(
    db: Session,
    *,
    approval: Approval,
    decision: str,
    expected_params_hash: str | None,
    approval_nonce: str | None,
    decision_channel: str,
    decision_by: str,
    allow_budget_override: bool = False,
    decision_note: str | None = None,
) -> str | None:
    """Execute Sentinel 5-step strong verification chain on user approval decision.

    Returns one_time_token when APPROVED, or None when REJECTED.
    """
    norm_decision = decision.strip().upper()
    if norm_decision in ("APPROVE", "APPROVED"):
        norm_decision = "APPROVE"
    elif norm_decision in ("REJECT", "REJECTED"):
        norm_decision = "REJECT"
    else:
        raise RunaAPIError(
            status_code=422,
            code="INVALID_APPROVAL_DECISION",
            message=f"无效的审批决策值: {decision}（仅支持 APPROVE / REJECT）",
        )

    ts = now_cst()

    # Step 2 (pre-check if caller explicitly replays a consumed nonce even after status changed!)
    nonce_to_check = approval_nonce or approval.approval_nonce
    if nonce_to_check != approval.approval_nonce:
        record_audit_log(
            db,
            actor="SENTINEL",
            event_type="SENTINEL_BLOCKED",
            decision="BLOCK",
            severity="HIGH",
            task_id=approval.task_id,
            target_resource=f"approval://{approval.id}",
            payload={
                "reason": "NONCE_MISMATCH",
                "provided_nonce": nonce_to_check,
            },
        )
        db.commit()
        raise RunaAPIError(
            status_code=409,
            code="APPROVAL_NONCE_MISMATCH",
            message="审批防重放 Nonce 不匹配，Sentinel 已拒绝该请求。",
        )

    nonce_lock_key = f"runa:approval:nonce:{nonce_to_check}"
    first_use = await redis_store.set_nx_ex(nonce_lock_key, approval.id, 1800)
    if not first_use:
        record_audit_log(
            db,
            actor="SENTINEL",
            event_type="SENTINEL_BLOCKED",
            decision="BLOCK",
            severity="HIGH",
            task_id=approval.task_id,
            target_resource=f"approval://{approval.id}",
            payload={"reason": "APPROVAL_NONCE_REPLAYED", "nonce": nonce_to_check},
        )
        db.commit()
        raise RunaAPIError(
            status_code=409,
            code="APPROVAL_NONCE_REPLAYED",
            message="检测到重复提交的审批 Nonce（防重放拦截），该审批令牌仅允许单次使用。",
        )

    # Step 1: Status must be PENDING and not expired
    if approval.status != "PENDING" or ts > _normalize_dt(approval.expires_at):
        if approval.status == "PENDING" and ts > _normalize_dt(approval.expires_at):
            approval.status = "EXPIRED"
            db.commit()
        raise RunaAPIError(
            status_code=409,
            code="APPROVAL_EXPIRED_OR_HANDLED",
            message=f"审批单当前状态为 {approval.status} 或已超过 15 分钟有效期，无法重复处理。",
            details={"approval_id": approval.id, "status": approval.status},
        )

    # Step 3: Verify expected_params_hash matches bound params_hash
    if expected_params_hash is not None and expected_params_hash != approval.params_hash:
        # Release nonce only if tampered hash failed? No, keep audit & block tampered attempt!
        await redis_store.delete(nonce_lock_key)
        record_audit_log(
            db,
            actor="SENTINEL",
            event_type="SENTINEL_BLOCKED",
            decision="BLOCK",
            severity="CRITICAL",
            task_id=approval.task_id,
            target_resource=f"approval://{approval.id}",
            payload={
                "reason": "PARAM_HASH_TAMPERED",
                "expected_by_caller": expected_params_hash,
                "bound_params_hash": approval.params_hash,
            },
        )
        db.commit()
        raise RunaAPIError(
            status_code=409,
            code="APPROVAL_PARAM_HASH_MISMATCH",
            message="审批参数 SHA-256 摘要校验失败：待执行交易参数与审批单绑定哈希不一致，已拦截执行。",
            details={
                "expected_hash": approval.params_hash,
                "actual_hash": expected_params_hash,
            },
        )

    if norm_decision == "REJECT":
        approval.status = "REJECTED"
        approval.decision_by = decision_by
        approval.decision_channel = decision_channel
        approval.decision_note = decision_note or "用户本人拒绝审批"
        approval.decided_at = ts
        record_audit_log(
            db,
            actor="USER_WECHAT",
            event_type="APPROVAL_DECIDED",
            decision="BLOCK",
            severity="INFO",
            task_id=approval.task_id,
            target_resource=f"approval://{approval.id}",
            payload={"decision": "REJECTED", "decision_by": decision_by},
        )
        db.flush()
        return None

    # Step 4: Hard Budget Limit Check (enforced strictly ONLY when user/task specified a budget ceiling)
    if (
        approval.budget_limit_cny is not None
        and approval.amount_cny > approval.budget_limit_cny
        and not allow_budget_override
    ):
        effective_budget = approval.budget_limit_cny
        await redis_store.delete(nonce_lock_key)
        record_audit_log(
            db,
            actor="SENTINEL",
            event_type="SENTINEL_BLOCKED",
            decision="BLOCK",
            severity="HIGH",
            task_id=approval.task_id,
            target_resource=f"approval://{approval.id}",
            payload={
                "reason": "BUDGET_LIMIT_EXCEEDED",
                "amount_cny": float(approval.amount_cny),
                "budget_limit_cny": float(effective_budget),
            },
        )
        db.commit()
        raise RunaAPIError(
            status_code=403,
            code="BUDGET_LIMIT_EXCEEDED",
            message=(
                f"交易总额 ¥{approval.amount_cny} 超出任务预算硬上限 ¥{effective_budget}，"
                "Sentinel 已阻断提交（需显式授权超预算豁免）。"
            ),
            details={
                "amount_cny": float(approval.amount_cny),
                "budget_limit_cny": float(effective_budget),
            },
        )

    # Step 5: Issue One-Time Execution Token into Redis (TTL 600s, atomic GETDEL on commit)
    token = new_id("ott")
    token_payload = json.dumps(
        {
            "approval_id": approval.id,
            "task_id": approval.task_id,
            "params_hash": approval.params_hash,
            "amount_cny": str(approval.amount_cny),
        }
    )
    await redis_store.set_ex(f"runa:approval:token:{token}", token_payload, 600)

    approval.status = "APPROVED"
    approval.one_time_token = token
    approval.decision_by = decision_by
    approval.decision_channel = decision_channel
    approval.decision_note = decision_note or "用户本人确认参数摘要并批准锁单"
    approval.decided_at = ts

    record_audit_log(
        db,
        actor="SENTINEL",
        event_type="APPROVAL_DECIDED",
        decision="ALLOW",
        severity="INFO",
        task_id=approval.task_id,
        target_resource=f"approval://{approval.id}",
        payload={
            "decision": "APPROVED",
            "decision_by": decision_by,
            "decision_channel": decision_channel,
            "params_hash": approval.params_hash,
        },
    )
    db.flush()
    return token


async def consume_one_time_token(
    db: Session,
    *,
    approval: Approval,
    one_time_token: str,
) -> dict[str, Any]:
    """Atomically GETDEL and verify the one-time approval execution token before L3 write."""
    raw = await redis_store.getdel(f"runa:approval:token:{one_time_token}")
    if not raw:
        raise RunaAPIError(
            status_code=403,
            code="ONE_TIME_TOKEN_INVALID_OR_CONSUMED",
            message="Sentinel 一次性执行令牌不存在、已过期或已被消费，严禁无牌执行写操作。",
        )
    data = json.loads(raw)
    if data.get("approval_id") != approval.id or data.get("params_hash") != approval.params_hash:
        raise RunaAPIError(
            status_code=403,
            code="ONE_TIME_TOKEN_BINDING_MISMATCH",
            message="一次性执行令牌绑定的审批单或参数哈希不匹配。",
        )
    approval.consumed_at = now_cst()
    approval.status = "CONSUMED"
    db.flush()
    return data
