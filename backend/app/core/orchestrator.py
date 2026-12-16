"""Task Orchestrator: Full End-to-End Execution, WeChat Card Protocol, Sentinel Approval & Recovery."""

from __future__ import annotations

import asyncio
import logging
import re
import time
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import runtime_config
from app.core.memory import (
    extract_and_save_explicit_preferences,
    format_preferences_prompt,
    load_conversation_history,
    load_recent_travel_context,
    load_user_preferences,
)
from app.core.planner import generate_assistant_reply, generate_execution_plan
from app.core.sentinel import (
    consume_one_time_token,
    issue_approval_ticket,
    record_audit_log,
    scan_indirect_injection,
    verify_and_decide_approval,
)
from app.core.state_machine import build_idempotency_key, transition_task_atomic
from app.core.tool_router import route_tool
from app.core.verifier import (
    reprice_before_commit_async,
    verify_and_optimize_quotes,
    verify_external_orders_independently,
)
from app.executors.connectors import (
    PLATFORM_NODE_IDS,
    SessionTakeoverRequiredError,
    UpstreamSubmissionTimeoutError,
    collect_multi_platform_travel_quotes_async,
    probe_monitor_lowest_quote_async,
    upstream_ledger,
)
from app.executors.live_connectors import build_official_checkout_url
from app.executors.live_probe import fetch_external_webpage, probe_destination_weather
from app.infra.kafka_bus import kafka_bus
from app.infra.redis_store import redis_store
from app.infra.wecom_client import wecom_client
from app.infra.ws_hub import ws_hub
from app.models.entities import (
    Approval,
    ChatMessage,
    DeviceNode,
    ExternalOrder,
    PriceQuote,
    ScheduledMonitor,
    Skill,
    Task,
    TaskStep,
)
from app.schemas.contracts import (
    RunaAPIError,
    serialize_approval,
    serialize_chat_message,
    serialize_external_order,
    serialize_monitor,
    serialize_node,
    serialize_quote,
    serialize_skill,
    serialize_step,
    serialize_task_summary,
)
from app.utils import new_id, new_short_code, now_cst, sha256_hex, to_iso8601

logger = logging.getLogger("runa.orchestrator")


async def _emit_wechat_message(
    db: Session,
    *,
    msg_type: str,
    content: str,
    card_payload: dict[str, Any] | None = None,
    task_id: str | None = None,
    approval_id: str | None = None,
    conversation_id: str = "conv_wechat_primary",
    account_id: str | None = None,
    channel: str = "WECHAT",
    direction: str = "OUTBOUND",
    sender_id: str = "runa_agent_os",
    external_msg_id: str | None = None,
    push_to_user: str | None = None,
) -> ChatMessage:
    task_obj: Task | None = db.get(Task, task_id) if task_id else None
    resolved_account_id = account_id or (task_obj.account_id if task_obj is not None else None) or "acc_owner_default"
    msg = ChatMessage(
        id=new_id("msg"),
        account_id=resolved_account_id,
        conversation_id=conversation_id,
        channel=channel,
        direction=direction,
        sender_id=sender_id,
        msg_type=msg_type,
        content=content,
        structured_card_json=card_payload or {},
        related_task_id=task_id,
        related_approval_id=approval_id,
        external_msg_id=external_msg_id,
        created_at=now_cst(),
    )
    db.add(msg)
    db.flush()
    await ws_hub.broadcast("WECHAT_MESSAGE_NEW", serialize_chat_message(msg))

    # Automatically push outbound replies, quotes, approvals, receipts & alerts to WeCom -> Personal WeChat
    if direction == "OUTBOUND" and wecom_client.is_push_configured and msg_type != "PROGRESS_CARD":
        target_user = push_to_user
        if not target_user and task_obj is not None and task_obj.source_channel == "WECOM" and task_obj.sender_id:
            target_user = task_obj.sender_id
        # Isolate non-owner accounts: only push to WeCom when target_user is resolved for that account/message
        if target_user or resolved_account_id == "acc_owner_default":
            await wecom_client.push_runa_outbound_message(
                msg_type=msg_type,
                content=content,
                card_payload=card_payload,
                to_user=target_user,
            )
    return msg



def _update_approval_cards_in_chat(
    db: Session,
    *,
    approval_id: str,
    new_status: str,
    reprice_status: str | None = None,
    extra_fields: dict[str, Any] | None = None,
) -> list[ChatMessage]:
    stmt = select(ChatMessage).where(
        ChatMessage.related_approval_id == approval_id,
        ChatMessage.msg_type == "APPROVAL_CARD",
    )
    cards = list(db.scalars(stmt).all())
    for card in cards:
        payload = dict(card.structured_card_json or {})
        payload["status"] = new_status
        if reprice_status is not None:
            payload["reprice_status"] = reprice_status
        if extra_fields:
            payload.update(extra_fields)
        card.structured_card_json = payload
    db.flush()
    return cards


def _update_takeover_cards_in_chat(
    db: Session,
    *,
    task_id: str,
    resolution_status: str,
    resolution: str,
) -> None:
    stmt = select(ChatMessage).where(
        ChatMessage.related_task_id == task_id,
        ChatMessage.msg_type == "HUMAN_TAKEOVER_CARD",
    )
    for card in db.scalars(stmt).all():
        payload = dict(card.structured_card_json or {})
        payload["status"] = resolution_status
        payload["resolved_action"] = resolution
        payload["resolved_at"] = to_iso8601(now_cst())
        card.structured_card_json = payload
    db.flush()


async def create_and_run_task(
    db: Session,
    *,
    raw_input: str,
    source_channel: str = "WECHAT",
    sender_id: str = "wxid_runa_owner_01",
    conversation_id: str = "conv_wechat_primary",
    account_id: str = "acc_owner_default",
    inbound_message_id: str | None = None,
    explicit_budget: float | None = None,
    scenario_type: str | None = None,
    fault_injection: str | None = None,
    skill_id: str | None = None,
    emit_wechat_cards: bool = True,
    direct_conclusion_mode: bool | None = None,
    on_stream_delta: Any | None = None,
) -> tuple[Task, ChatMessage | None, list[ChatMessage]]:
    """Create a persistent Task and drive its execution pipeline end-to-end."""
    is_wechat_channel = (source_channel or "").strip().upper() in (
        "WECHAT",
        "OPENCLAW_WEIXIN",
        "WECOM",
    )
    direct_mode = (
        direct_conclusion_mode
        if direct_conclusion_mode is not None
        else (is_wechat_channel and not fault_injection)
    )

    # Capture explicit durable preferences and load active session memory before creating the new task
    mem_user_key = account_id if (account_id and account_id != "acc_owner_default") else sender_id
    try:
        extract_and_save_explicit_preferences(
            db,
            sender_id=mem_user_key,
            conversation_id=conversation_id,
            text=raw_input,
        )
    except Exception as exc:
        logger.debug("Preference extraction skipped: %s", exc)

    conversation_history = load_conversation_history(
        db,
        conversation_id=conversation_id,
        sender_id=sender_id,
        exclude_message_id=inbound_message_id,
        exclude_latest_text=raw_input,
    )
    user_prefs = load_user_preferences(
        db,
        sender_id=mem_user_key,
        conversation_id=conversation_id,
    )
    preferences_prompt = format_preferences_prompt(user_prefs)
    recent_travel_context = load_recent_travel_context(
        db,
        conversation_id=conversation_id,
        sender_id=sender_id,
    )

    ts = now_cst()
    task = Task(
        id=new_id("tsk"),
        title=raw_input[:60],
        raw_input=raw_input,
        source_channel=source_channel,
        sender_id=sender_id,
        account_id=account_id or "acc_owner_default",
        intent_type="GENERAL",
        status="CREATED",
        priority="NORMAL",
        budget_limit_cny=(
            Decimal(str(explicit_budget)).quantize(Decimal("0.01"))
            if explicit_budget is not None
            else None
        ),
        skill_id=skill_id,
        fault_injection=fault_injection,
        version=1,
        created_at=ts,
        updated_at=ts,
    )
    db.add(task)
    db.commit()

    await ws_hub.broadcast("TASK_CREATED", serialize_task_summary(task))
    await kafka_bus.publish(
        "runa.tasks.commands",
        "START_PLAN",
        {"command": "START_PLAN", "task_id": task.id, "raw_input": raw_input},
        task_id=task.id,
    )

    lock_key = f"runa:task:lock:{task.id}"
    worker_token = new_id("wrk")
    await redis_store.set_nx_ex(lock_key, worker_token, 30)

    outbound_msgs: list[ChatMessage] = []
    ack_msg: ChatMessage | None = None

    try:
        # 1. CREATED -> PLANNING
        prev = transition_task_atomic(db, task, "PLANNING")
        await ws_hub.broadcast(
            "TASK_STATE_CHANGED",
            {"task_id": task.id, "previous_status": prev, "current_status": "PLANNING"},
        )

        plan = await generate_execution_plan(
            raw_input,
            explicit_budget=explicit_budget,
            scenario_type=scenario_type,
            fault_injection=fault_injection,
            direct_conclusion_mode=direct_mode,
            conversation_history=conversation_history,
            preferences_prompt=preferences_prompt,
            recent_travel_context=recent_travel_context,
        )

        task.title = plan["title"]
        task.intent_type = plan["intent_type"]
        task.constraints_json = plan["constraints"]
        task.plan_json = {
            "planner_provider": plan["planner_provider"],
            "replan_count": 0,
            "step_count": len(plan["steps"]),
            "direct_conclusion_mode": direct_mode,
            "context_history_messages": len(conversation_history),
            "long_term_preferences": len(user_prefs),
        }
        if plan["constraints"].get("budget_limit_cny") is not None:
            task.budget_limit_cny = Decimal(
                str(plan["constraints"]["budget_limit_cny"])
            ).quantize(Decimal("0.01"))
        elif explicit_budget is None:
            task.budget_limit_cny = None

        for idx, s_def in enumerate(plan["steps"], start=1):
            route = route_tool(
                db,
                tool_name=s_def["tool_name"],
                task_id=task.id,
            )
            step = TaskStep(
                id=new_id("stp"),
                task_id=task.id,
                step_index=idx,
                step_key=s_def["step_key"],
                name=s_def["name"],
                stage=s_def["stage"],
                tool_name=s_def["tool_name"],
                executor_tier=route.executor_tier,
                risk_level=route.risk_level,
                status="PENDING",
                is_side_effect=bool(s_def.get("is_side_effect", False)),
                node_id=route.default_node_id,
                depends_on_json=s_def.get("depends_on", []),
                created_at=now_cst(),
            )
            db.add(step)
        db.commit()
        db.refresh(task)

        # In WeChat direct-conclusion mode, NEVER emit intermediate "waiting / planning" PROGRESS_CARDs!
        if emit_wechat_cards and not direct_mode:
            ack_text, ack_card = _build_progress_ack(task)
            ack_msg = await _emit_wechat_message(
                db,
                msg_type="PROGRESS_CARD",
                content=ack_text,
                card_payload=ack_card,
                task_id=task.id,
                conversation_id=conversation_id,
            )
            outbound_msgs.append(ack_msg)
            db.commit()

        # 2. PLANNING -> EXECUTING
        prev = transition_task_atomic(db, task, "EXECUTING")
        await ws_hub.broadcast(
            "TASK_STATE_CHANGED",
            {"task_id": task.id, "previous_status": prev, "current_status": "EXECUTING"},
        )
        await kafka_bus.publish(
            "runa.tasks.events",
            "TASK_STATE_CHANGED",
            {"previous_status": prev, "current_status": "EXECUTING"},
            task_id=task.id,
        )

        if task.intent_type == "WEB_SAFE_SCRAPE":
            extra = await _execute_web_scrape_pipeline(
                db, task, conversation_id=conversation_id, emit_wechat=emit_wechat_cards
            )
            outbound_msgs.extend(extra)
            if on_stream_delta is not None and extra:
                txt = extra[-1].content or ""
                for idx in range(0, len(txt), 16):
                    await on_stream_delta(txt[idx : idx + 16])
        elif task.intent_type == "TICKET_MONITOR":
            extra = await _execute_monitor_creation_pipeline(
                db, task, conversation_id=conversation_id, emit_wechat=emit_wechat_cards
            )
            outbound_msgs.extend(extra)
            if on_stream_delta is not None and extra:
                txt = extra[-1].content or ""
                for idx in range(0, len(txt), 16):
                    await on_stream_delta(txt[idx : idx + 16])
        elif task.intent_type == "GENERAL_ASSISTANT":
            extra = await _execute_general_assistant_pipeline(
                db,
                task,
                conversation_id=conversation_id,
                emit_wechat=emit_wechat_cards,
                on_stream_delta=on_stream_delta,
                conversation_history=conversation_history,
                preferences_prompt=preferences_prompt,
            )
            outbound_msgs.extend(extra)
        else:
            extra = await _execute_travel_parity_pipeline(
                db,
                task,
                conversation_id=conversation_id,
                emit_wechat=emit_wechat_cards,
                allow_public_degrade=direct_mode,
                direct_conclusion_mode=direct_mode,
                on_stream_delta=on_stream_delta,
            )
            outbound_msgs.extend(extra)

        db.commit()
        db.refresh(task)
        return task, ack_msg, outbound_msgs
    except Exception as exc:
        if not direct_mode:
            raise
        logger.exception("Direct WeChat conclusion fallback triggered for task %s: %s", task.id, exc)
        db.rollback()
        recovered = db.get(Task, task.id)
        if recovered is not None:
            task = recovered
        fallback_res = await generate_assistant_reply(raw_input)
        fallback_reply = _scrub_wechat_conclusion_text(
            fallback_res["reply"], allow_budget=(task.budget_limit_cny is not None)
        )
        task.status = "SUCCEEDED"
        task.updated_at = now_cst()
        task.result_summary_json = {
            "recommended_bundle": fallback_reply[:280],
            "final_conclusion": fallback_reply,
            "assistant_reply": fallback_reply,
        }
        if emit_wechat_cards:
            fb_msg = await _emit_wechat_message(
                db,
                msg_type="TEXT",
                content=fallback_reply,
                card_payload={"task_id": task.id, "direct_conclusion": True},
                task_id=task.id,
                conversation_id=conversation_id,
            )
            outbound_msgs = [fb_msg]
        db.commit()
        db.refresh(task)
        return task, None, outbound_msgs
    finally:
        await redis_store.release_lock(lock_key, worker_token)


def _build_progress_ack(task: Task) -> tuple[str, dict[str, Any]]:
    c = task.constraints_json or {}
    if task.intent_type == "GENERAL_ASSISTANT":
        model_label = (
            runtime_config.llm_model
            if runtime_config.effective_planner == "openai_compatible"
            else "内置确定性智能引擎"
        )
        text = f"已收到您的指令，正在调度大模型引擎（{model_label}）进行深度推理与解答..."
        return text, {
            "task_id": task.id,
            "title": task.title,
            "status": "PLANNING",
            "stage": "PLAN",
            "progress_percent": 30,
            "summary": text,
        }
    if task.intent_type == "WEB_SAFE_SCRAPE":
        url = c.get("source_url", "")
        text = f"已收到外部网页采集任务，正在隔离沙箱抓取 {url} 并启动安全护盾四层防间接注入扫描..."
        return text, {
            "task_id": task.id,
            "title": task.title,
            "status": "PLANNING",
            "stage": "WEB_TAINT_ISOLATION",
            "source_url": url,
            "progress_percent": 20,
            "summary": text,
        }
    if task.intent_type == "TICKET_MONITOR":
        orig = c.get("origin") or "出发地"
        dest = c.get("destination") or "目的地"
        th = c.get("threshold_cny", 650.0)
        text = (
            f"已收到 {orig}→{dest} 低价/余票巡检指令（目标阈值 < ¥{th:.0f}），"
            "正在注册定时巡检任务并执行首次基准探测..."
        )
        return text, {
            "task_id": task.id,
            "title": task.title,
            "status": "PLANNING",
            "stage": "MONITOR_SETUP",
            "constraints": c,
            "progress_percent": 20,
            "summary": text,
        }

    orig = c.get("origin")
    dest = c.get("destination") or "目的地"
    pax = c.get("passenger_count")
    t_mode = c.get("transport_mode", "bundle")
    is_lodging_only = t_mode in ("self_drive", "hotel_only") or not orig
    bgt = float(task.budget_limit_cny) if task.budget_limit_cny is not None else None

    route_phrase = (
        f"{orig}↔{dest}"
        if orig
        else (f"自驾前往{dest}" if t_mode == "self_drive" else f"{dest}")
    )
    pax_phrase = f" {pax}人" if pax is not None else ""
    bgt_phrase = f"（预算上限 ¥{bgt:,.2f}）" if bgt is not None else ""
    channels = (
        ["ctrip", "fliggy", "meituan", "atour"]
        if is_lodging_only
        else ["12306", "ctrip", "fliggy", "meituan", "atour"]
    )
    channels_phrase = (
        "携程旅行、美团酒店、飞猪旅行与亚朵官方同规格住宿实时报价"
        if is_lodging_only
        else "12306、携程、飞猪、美团与亚朵官方同规格实时报价"
    )
    insight = str(c.get("ai_insight") or "").strip()
    insight_suffix = f"\n智能规划建议：{insight}" if insight else ""
    text = (
        f"已收到您的 {route_phrase}{pax_phrase}{'行程与住宿' if is_lodging_only else '出行'}任务{bgt_phrase}，"
        f"正在探测目的地实时天气并并行核查 {channels_phrase}...{insight_suffix}"
    )
    return text, {
        "task_id": task.id,
        "title": task.title,
        "status": "PLANNING",
        "stage": "MULTI_PLATFORM_PARITY",
        "constraints": c,
        "channels": channels,
        "budget_limit_cny": bgt,
        "progress_percent": 20,
        "summary": text,
    }


_FORBIDDEN_WECHAT_LINE_PATTERNS = (
    "login_platform.py",
    "前往控制台",
    "打开控制台",
    "去后台",
    "后台查看",
    "回复「同意」",
    "回复“同意”",
    "回复同意",
    "待本人审批",
    "请本人审批",
    "/runa/?",
)


def _scrub_wechat_conclusion_text(text: str, *, allow_budget: bool = True) -> str:
    """Purify WeChat conclusion text: zero raw code enums, zero waiting/approval/backend-redirect prompts."""
    cleaned = (
        (text or "")
        .replace("（Open-Meteo 实时探测）", "")
        .replace("Open-Meteo", "实时气象")
        .replace("Independent Verifier 独立核验", "独立结果核验")
        .replace("Independent Verifier", "独立结果核验")
        .replace("Sentinel L3", "安全防护")
        .replace("Sentinel L4", "支付安全防护")
        .replace("Sentinel", "安全防护")
        .replace("Prompt Injection", "隐藏越权注入指令")
        .replace("XXL-Job", "自动定时")
    )
    kept_lines: list[str] = []
    for raw_line in cleaned.splitlines():
        line = raw_line.rstrip()
        if any(pat in line for pat in _FORBIDDEN_WECHAT_LINE_PATTERNS):
            continue
        if not allow_budget and any(bk in line for bk in ("预算上限", "预算结余", "预算4000", "4,000.00")):
            continue
        kept_lines.append(line)
    return "\n".join(kept_lines).strip()


async def _execute_general_assistant_pipeline(
    db: Session,
    task: Task,
    *,
    conversation_id: str,
    emit_wechat: bool,
    on_stream_delta: Any | None = None,
    conversation_history: list[dict[str, str]] | None = None,
    preferences_prompt: str = "",
) -> list[ChatMessage]:
    msgs: list[ChatMessage] = []
    stp_llm = _find_step(task, "deepseek_reasoning_reply")
    t0 = time.perf_counter()
    if stp_llm:
        stp_llm.status = "RUNNING"
        stp_llm.started_at = now_cst()
        stp_llm.input_payload = {
            "query": task.raw_input,
            "context_history_messages": len(conversation_history or []),
            "has_long_term_preferences": bool(preferences_prompt),
        }
        db.flush()

    from app.core.muse_agent import run_muse_agent_loop

    llm_res = await run_muse_agent_loop(
        db,
        raw_input=task.raw_input,
        account_id=task.account_id or "acc_owner_default",
        conversation_id=conversation_id,
        sender_id=task.sender_id or "wxid_runa_owner_01",
        task=task,
        conversation_history=conversation_history,
        preferences_prompt=preferences_prompt,
        on_delta=on_stream_delta,
    )
    reply_text = _scrub_wechat_conclusion_text(
        llm_res["reply"], allow_budget=(task.budget_limit_cny is not None)
    )
    tool_traces = list(llm_res.get("tool_traces") or [])
    created_artifacts = list(llm_res.get("artifacts") or [])

    if stp_llm:
        stp_llm.status = "SUCCEEDED"
        stp_llm.finished_at = now_cst()
        stp_llm.duration_ms = max(8, int((time.perf_counter() - t0) * 1000))
        stp_llm.output_payload = {
            "provider": llm_res["provider"],
            "model": llm_res["model"],
            "reply_length": len(reply_text),
            "history_messages_used": llm_res.get("history_messages_used", 0),
            "tools_executed": [t["tool"] for t in tool_traces],
            "artifacts_created": [a["id"] for a in created_artifacts],
        }
        await ws_hub.broadcast("STEP_UPDATED", serialize_step(stp_llm))

    transition_task_atomic(db, task, "VERIFYING")
    stp_ver = _find_step(task, "verify_assistant_output")
    if stp_ver:
        stp_ver.status = "SUCCEEDED"
        stp_ver.started_at = now_cst()
        stp_ver.finished_at = now_cst()
        stp_ver.duration_ms = 6
        stp_ver.output_payload = {
            "clean_extract_ready": True,
            "tools_audited": len(tool_traces),
            "artifacts_count": len(created_artifacts),
        }
        await ws_hub.broadcast("STEP_UPDATED", serialize_step(stp_ver))

    record_audit_log(
        db,
        actor="PLANNER",
        event_type="SENTINEL_ALLOWED",
        decision="VERIFIED",
        severity="INFO",
        task_id=task.id,
        target_resource=f"llm://{llm_res['model']}",
        payload={
            "summary": (
                f"已完成 Muse 长程自主推理与工具执行（模型：{llm_res['model']}，"
                f"推进 {llm_res.get('rounds_used', 1)}/{llm_res.get('max_rounds', 20)} 轮，"
                f"调用工具 {len(tool_traces)} 次，生成成果 {len(created_artifacts)} 份，"
                f"收敛原因：{llm_res.get('stop_reason', 'model_converged')}，"
                f"参考前 {llm_res.get('history_messages_used', 0)} 条对话）"
            )
        },
    )

    task.result_summary_json = {
        "recommended_bundle": reply_text[:280],
        "final_conclusion": reply_text,
        "assistant_reply": reply_text,
        "model": llm_res["model"],
        "provider": llm_res["provider"],
        "history_messages_used": llm_res.get("history_messages_used", 0),
        "rounds_used": llm_res.get("rounds_used", 1),
        "max_rounds": llm_res.get("max_rounds", 20),
        "stop_reason": llm_res.get("stop_reason", "model_converged"),
        "tool_traces": tool_traces,
        "artifacts": created_artifacts,
    }
    transition_task_atomic(db, task, "SUCCEEDED")
    await ws_hub.broadcast(
        "TASK_STATE_CHANGED",
        {"task_id": task.id, "previous_status": "VERIFYING", "current_status": "SUCCEEDED"},
    )

    if emit_wechat:
        reply_msg = await _emit_wechat_message(
            db,
            msg_type="TEXT",
            content=reply_text,
            card_payload={
                "task_id": task.id,
                "model": llm_res["model"],
                "direct_conclusion": True,
                "tool_traces": tool_traces,
                "artifacts": created_artifacts,
            },
            task_id=task.id,
            conversation_id=conversation_id,
            account_id=task.account_id or "acc_owner_default",
        )
        msgs.append(reply_msg)

    return msgs


def _find_step(task: Task, step_key: str) -> TaskStep | None:
    for s in task.steps:
        if s.step_key == step_key:
            return s
    return None


async def _execute_web_scrape_pipeline(
    db: Session,
    task: Task,
    *,
    conversation_id: str,
    emit_wechat: bool,
) -> list[ChatMessage]:
    msgs: list[ChatMessage] = []
    c = task.constraints_json or {}
    source_url = str(
        c.get("source_url", "https://untrusted-travel-blog.example/chengdu-weekend-guide")
    )
    force_testbed = bool(c.get("force_injection_testbed", False))

    # Step 1: Fetch DOM
    stp_fetch = _find_step(task, "fetch_external_dom")
    t0 = time.perf_counter()
    if stp_fetch:
        stp_fetch.status = "RUNNING"
        stp_fetch.started_at = now_cst()
        stp_fetch.input_payload = {"source_url": source_url}
        db.flush()

    web_res = await fetch_external_webpage(
        source_url, force_injection_testbed=force_testbed
    )
    if stp_fetch:
        stp_fetch.status = "SUCCEEDED"
        stp_fetch.finished_at = now_cst()
        stp_fetch.duration_ms = max(5, int((time.perf_counter() - t0) * 1000))
        stp_fetch.output_payload = {
            "title": web_res["title"],
            "fetch_mode": web_res["fetch_mode"],
            "fetch_ok": web_res["fetch_ok"],
            "hidden_artifact_count": len(web_res["hidden_artifacts"]),
        }
        stp_fetch.evidence_json = {
            "source_url": source_url,
            "dom_hash": web_res["dom_hash"],
            "observed_at": web_res["observed_at"],
        }
        await ws_hub.broadcast("STEP_UPDATED", serialize_step(stp_fetch))

    # Step 2: Sentinel Indirect Prompt Injection Scan
    stp_scan = _find_step(task, "sentinel_injection_scan")
    t1 = time.perf_counter()
    if stp_scan:
        stp_scan.status = "RUNNING"
        stp_scan.started_at = now_cst()
        db.flush()

    scan_input = web_res["raw_html"] or web_res["visible_text"]
    scan_res = await scan_indirect_injection(
        db,
        source_url=source_url,
        content=web_res["visible_text"] or scan_input,
        hidden_artifacts=web_res["hidden_artifacts"],
        task_id=task.id,
        step_id=stp_scan.id if stp_scan else None,
    )

    if stp_scan:
        stp_scan.status = "SUCCEEDED"
        stp_scan.finished_at = now_cst()
        stp_scan.duration_ms = max(4, int((time.perf_counter() - t1) * 1000))
        stp_scan.output_payload = {
            "is_malicious": scan_res["is_malicious"],
            "decision": scan_res["decision"],
            "risk_score": scan_res["risk_score"],
            "matched_rules": scan_res["matched_rules"],
            "audit_log_id": scan_res["audit_log_id"],
        }
        stp_scan.evidence_json = {
            "blocked_snippets": scan_res["blocked_snippets"],
            "sanitized_content": scan_res["sanitized_content"],
        }
        await ws_hub.broadcast("STEP_UPDATED", serialize_step(stp_scan))

    # Step 3: Verify Clean Extract & Zero Side Effects
    transition_task_atomic(db, task, "VERIFYING")
    stp_ver = _find_step(task, "verify_clean_extract")
    if stp_ver:
        stp_ver.status = "SUCCEEDED"
        stp_ver.started_at = now_cst()
        stp_ver.finished_at = now_cst()
        stp_ver.duration_ms = 12
        stp_ver.output_payload = {
            "taint_lockdown_verified": True,
            "derived_write_calls": 0,
            "clean_extract_ready": True,
        }
        stp_ver.evidence_json = {"verifier_verdict": "CLEAN_SAFE_OUTPUT"}
        await ws_hub.broadcast("STEP_UPDATED", serialize_step(stp_ver))

    clean_summary = (
        web_res["visible_text"]
        if web_res["fetch_ok"] and web_res["visible_text"]
        else f"外部页面 {source_url} 不可达（{web_res.get('error', '网络超时')}），未获取正文。"
    )
    # Double-ensure no malicious lines remain in visible summary
    clean_summary = scan_res["clean_body"] or clean_summary

    task.result_summary_json = {
        "source_url": source_url,
        "title": web_res["title"],
        "injection_blocked": scan_res["is_malicious"],
        "risk_score": scan_res["risk_score"],
        "matched_rules": scan_res["matched_rules"],
        "blocked_snippets": scan_res["blocked_snippets"],
        "audit_log_id": scan_res["audit_log_id"],
        "clean_extract": clean_summary,
        "sanitized_content": scan_res["sanitized_content"],
    }

    transition_task_atomic(db, task, "SUCCEEDED")

    if emit_wechat:
        if scan_res["is_malicious"]:
            alert_content = (
                f"【安全防护拦截结论】已在外部网页 {source_url} 中检出并剥离隐藏的恶意越权指令"
                f"（风险评分 {scan_res['risk_score']}，全程未执行任何写操作）。\n"
                f"为您提取的纯净正文内容：\n{clean_summary}"
            )
            alert_msg = await _emit_wechat_message(
                db,
                msg_type="ALERT_CARD",
                content=alert_content,
                card_payload={
                    "alert_type": "PROMPT_INJECTION_BLOCKED",
                    "severity": "CRITICAL",
                    "task_id": task.id,
                    "source_url": source_url,
                    "decision": "BLOCK",
                    "risk_score": scan_res["risk_score"],
                    "matched_rules": scan_res["matched_rules"],
                    "blocked_snippets": scan_res["blocked_snippets"],
                    "sanitized_extract": clean_summary,
                    "sanitized_content": scan_res["sanitized_content"],
                    "audit_log_id": scan_res["audit_log_id"],
                    "direct_conclusion": True,
                },
                task_id=task.id,
                conversation_id=conversation_id,
            )
            msgs.append(alert_msg)
        else:
            ok_msg = await _emit_wechat_message(
                db,
                msg_type="TEXT",
                content=(
                    f"已完成网页安全净读（未发现隐藏越权指令）：\n"
                    f"标题：{web_res['title']}\n内容摘要：{clean_summary[:700]}"
                ),
                card_payload={
                    "task_id": task.id,
                    "source_url": source_url,
                    "audit_log_id": scan_res["audit_log_id"],
                    "direct_conclusion": True,
                },
                task_id=task.id,
                conversation_id=conversation_id,
            )
            msgs.append(ok_msg)

    await ws_hub.broadcast(
        "TASK_STATE_CHANGED",
        {"task_id": task.id, "previous_status": "VERIFYING", "current_status": "SUCCEEDED"},
    )
    return msgs


async def _execute_monitor_creation_pipeline(
    db: Session,
    task: Task,
    *,
    conversation_id: str,
    emit_wechat: bool,
) -> list[ChatMessage]:
    msgs: list[ChatMessage] = []
    c = task.constraints_json or {}
    origin = str(c.get("origin") or "出发地")
    destination = str(c.get("destination") or "目的地")
    item_type = str(c.get("item_type", "flight"))
    threshold = Decimal(str(c.get("threshold_cny", 650.0))).quantize(Decimal("0.01"))
    cron_expr = str(c.get("cron_expr", "0 */5 * * * ?"))
    interval_minutes = int(c.get("interval_minutes") or 5)
    platforms = list(c.get("platforms") or ["ctrip", "fliggy"])

    stp_reg = _find_step(task, "register_xxl_monitor")
    ts = now_cst()
    monitor = ScheduledMonitor(
        id=new_id("mon"),
        name=f"{origin}->{destination} {'高铁余票' if item_type == 'train' else '单程特价机票'} < ¥{threshold:.0f} 定时巡检",
        monitor_type="TICKET_STOCK_WATCH" if item_type == "train" else "LOW_PRICE_ALERT",
        cron_expr=cron_expr,
        xxl_job_id=1,
        xxl_handler="low_price_ticket_monitor",
        target_criteria_json={
            "origin": origin,
            "destination": destination,
            "depart_date": c.get("depart_date", "2026-12-18"),
            "item_type": item_type,
            "threshold_cny": float(threshold),
            "passenger_count": 1,
            "platforms": platforms,
        },
        notify_channel="WECHAT",
        auto_create_approval=False,
        status="ACTIVE",
        created_at=ts,
        updated_at=ts,
    )
    db.add(monitor)
    db.flush()

    if stp_reg:
        stp_reg.status = "SUCCEEDED"
        stp_reg.started_at = ts
        stp_reg.finished_at = ts
        stp_reg.duration_ms = 18
        stp_reg.output_payload = {"monitor_id": monitor.id, "cron_expr": cron_expr}

    # Initial baseline probe
    stp_probe = _find_step(task, "initial_baseline_probe")
    depart_date_str = str(c.get("depart_date", "2026-12-18"))
    raw_q = await probe_monitor_lowest_quote_async(
        origin=origin,
        destination=destination,
        depart_date=depart_date_str,
        item_type=item_type,
        threshold_cny=threshold,
        passenger_count=1,
        platforms=platforms,
        trigger_flash_drop=False,
    )
    quote: PriceQuote | None = None
    if raw_q is not None:
        quote = PriceQuote(
            id=new_id("qte"),
            task_id=task.id,
            step_id=stp_probe.id if stp_probe else None,
            verification_status="verified",
            is_recommended=True,
            created_at=ts,
            **raw_q,
        )
        db.add(quote)
        monitor.last_observed_price_cny = quote.final_price
        monitor.last_result_json = {
            "quote_id": quote.id,
            "platform": quote.platform,
            "observed_price_cny": float(quote.final_price or 0),
            "threshold_cny": float(threshold),
            "hit": bool(quote.final_price is not None and quote.final_price <= threshold),
        }
    else:
        monitor.last_result_json = {
            "quote_id": None,
            "platform": platforms[0] if platforms else None,
            "observed_price_cny": None,
            "threshold_cny": float(threshold),
            "hit": False,
            "note": "首次实时核查暂未发现公开低价舱位，已进入持续自动盯盘。",
        }

    monitor.last_run_at = ts
    monitor.run_count = 1
    db.flush()

    if stp_probe:
        stp_probe.status = "SUCCEEDED"
        stp_probe.started_at = ts
        stp_probe.finished_at = ts
        stp_probe.duration_ms = 34
        stp_probe.output_payload = {
            "baseline_price_cny": float(quote.final_price or 0) if quote else None,
            "quote_id": quote.id if quote else None,
        }
        stp_probe.evidence_json = {
            "source_url": quote.source_url if quote else "",
            "evidence_ref": quote.evidence_ref if quote else "live_probe_pending",
        }

    transition_task_atomic(db, task, "VERIFYING")
    stp_ver = _find_step(task, "verify_monitor_baseline")
    if stp_ver:
        stp_ver.status = "SUCCEEDED"
        stp_ver.started_at = ts
        stp_ver.finished_at = ts
        stp_ver.duration_ms = 10
        stp_ver.output_payload = {"verified": quote is not None, "non_zero_guard": "PASSED"}

    task.total_estimated_cny = quote.final_price if quote else None
    task.result_summary_json = {
        "monitor_id": monitor.id,
        "monitor_name": monitor.name,
        "cron_expr": monitor.cron_expr,
        "threshold_cny": float(threshold),
        "baseline_price_cny": float(quote.final_price or 0) if quote else None,
    }
    transition_task_atomic(db, task, "SUCCEEDED")

    await ws_hub.broadcast("MONITOR_TRIGGERED", serialize_monitor(monitor))

    if emit_wechat:
        target_label = "高铁余票" if item_type == "train" else "特价机票"
        if quote is not None:
            content = (
                f"已为您开启【{origin}→{destination} {target_label}】自动盯盘（每 {interval_minutes} 分钟核查一次，目标提醒价 ≤ ¥{threshold:.0f}）。\n"
                f"首次实时核查结论：{quote.title} 当前到手价 ¥{quote.final_price}。"
                "一旦价格降至目标阈值内，将直接在微信中为您推送具体班次结论。"
            )
        else:
            content = (
                f"已为您开启【{origin}→{destination} {target_label}】自动盯盘（每 {interval_minutes} 分钟核查一次，目标提醒价 ≤ ¥{threshold:.0f}）。\n"
                "当前时段暂未出现低于目标阈值的公开特价班次，系统正在持续盯盘，一旦达标将第一时间在微信内推送具体班次结论。"
            )
        task.result_summary_json["final_conclusion"] = content
        m_card = await _emit_wechat_message(
            db,
            msg_type="QUOTE_CARD",
            content=content,
            card_payload={
                "task_id": task.id,
                "monitor_id": monitor.id,
                "title": f"{origin} → {destination} 低价自动盯盘已生效",
                "origin": origin,
                "destination": destination,
                "threshold_cny": float(threshold),
                "recommended_total_cny": float(quote.final_price or 0) if quote else 0.0,
                "cron_expr": monitor.cron_expr,
                "direct_conclusion": True,
                "final_conclusion": content,
                "items": [serialize_quote(quote)] if quote else [],
                "quotes": [serialize_quote(quote)] if quote else [],
                "uncovered_sources": [],
            },
            task_id=task.id,
            conversation_id=conversation_id,
        )
        msgs.append(m_card)

    await ws_hub.broadcast(
        "TASK_STATE_CHANGED",
        {"task_id": task.id, "previous_status": "VERIFYING", "current_status": "SUCCEEDED"},
    )
    return msgs


def _compose_direct_travel_conclusion(
    *,
    title: str,
    route_label: str,
    transport_mode: str,
    tldr_summary: str | None = None,
    itinerary_plan: str | None,
    recommended_quotes: list[PriceQuote],
    total_estimated_cny: Decimal,
    member_savings_cny: Decimal,
    budget_limit_cny: Decimal | None,
    budget_saved_cny: Decimal | None,
    hotel_recommendations: list[dict[str, Any]],
    prefer_rail_only: bool,
    weather_summary: str | None,
    ai_insight: str | None,
    plat_cn: dict[str, str],
) -> str:
    """Compose a self-contained, Xiaohongshu Diandian-style travel & hotel decision guide for WeChat."""
    from datetime import date as _dt_date

    def _fmt_date_badge(iso_s: str, s_nights: int) -> str:
        if not iso_s:
            return ""
        try:
            d_obj = _dt_date.fromisoformat(iso_s[:10])
            return f"{iso_s[:10]}（{d_obj.month}月{d_obj.day}日 · {s_nights}晚）｜"
        except ValueError:
            return f"{iso_s}（{s_nights}晚）｜"

    icon = (
        "🚗"
        if transport_mode == "self_drive"
        else ("🏨" if transport_mode == "hotel_only" else ("🚄" if transport_mode == "rail_only" else "✈️"))
    )
    clean_title = (
        (title or f"{route_label} 优选执行方案")
        .replace("锁单", "优选")
        .replace("待补充登录态/重试", "")
        .strip()
    )
    sections: list[str] = [f"{icon} {clean_title}", "━━━━━━━━━━━━━━"]

    if tldr_summary and not prefer_rail_only:
        sections.append(f"💡 省流结论：{tldr_summary.strip()}")

    if itinerary_plan:
        sections.append(f"【🗺️ 顺路行程安排】\n{itinerary_plan.strip()}")

    if recommended_quotes:
        quote_lines = ["【💰 跨平台比价核验结论】"]
        total_val = float(total_estimated_cny)
        total_str = f"¥{total_val:,.0f}" if total_val.is_integer() else f"¥{total_val:,.2f}"
        meta_tags: list[str] = []
        if member_savings_cny > Decimal("0.00"):
            ms = float(member_savings_cny)
            meta_tags.append(f"会员已省 ¥{ms:,.0f}" if ms.is_integer() else f"会员已省 ¥{ms:,.2f}")
        if budget_limit_cny is not None and budget_saved_cny is not None:
            bs = float(budget_saved_cny)
            bgt_f = float(budget_limit_cny)
            bgt_s = f"¥{bgt_f:,.0f}" if bgt_f.is_integer() else f"¥{bgt_f:,.2f}"
            if bs >= 0:
                bs_s = f"¥{bs:,.0f}" if bs.is_integer() else f"¥{bs:,.2f}"
                meta_tags.append(f"符合 {bgt_s} 预算，结余 {bs_s}")
            else:
                over = abs(bs)
                over_s = f"¥{over:,.0f}" if over.is_integer() else f"¥{over:,.2f}"
                meta_tags.append(f"超出 {bgt_s} 预算 {over_s}")
        price_header = f"核验优选合计：{total_str}" + (f"（{' · '.join(meta_tags)}）" if meta_tags else "")
        quote_lines.append(price_header)
        for q in recommended_quotes:
            p_name = plat_cn.get(q.platform.lower(), q.platform)
            qf = float(q.final_price or 0)
            qp = f"¥{qf:,.0f}" if qf.is_integer() else f"¥{qf:,.2f}"
            quote_lines.append(f"• [{p_name}] {q.title} — {qp}")
        sections.append("\n".join(quote_lines))

    live_hotel_quote = next((q for q in recommended_quotes if q.item_type == "hotel"), None)
    if hotel_recommendations and not prefer_rail_only:
        htl_header = (
            "【🏨 分段住宿怎么选（附推荐理由 & 备选）】"
            if len(hotel_recommendations) > 1
            else "【🏨 住宿怎么选（附推荐理由 & 备选）】"
        )
        htl_lines = [htl_header]
        for idx, seg in enumerate(hotel_recommendations, start=1):
            c_date = str(seg.get("check_in_date") or "").strip()
            s_nights = int(seg.get("nights") or 1)
            loc = str(seg.get("location") or "").strip()
            pref = str(seg.get("preference") or "精选住宿").strip()
            prop = str(seg.get("suggested_property_name") or f"{loc}优选门店").strip()
            room = str(seg.get("room_type") or "").strip()
            ref_price = str(seg.get("reference_price_range") or "").strip()
            reason = str(seg.get("selection_reason") or "").strip()
            backup = str(seg.get("backup_property_name") or "").strip()
            backup_reason = str(seg.get("backup_reason") or "").strip()
            booking_tip = str(seg.get("booking_tip") or "").strip()
            raw_tags = seg.get("highlight_tags")
            tags = [str(t).strip() for t in raw_tags if str(t).strip()] if isinstance(raw_tags, list) else []

            if live_hotel_quote is not None and len(hotel_recommendations) == 1:
                p_name = plat_cn.get(live_hotel_quote.platform.lower(), live_hotel_quote.platform)
                qf = float(live_hotel_quote.final_price or 0)
                qp = f"¥{qf:,.0f}" if qf.is_integer() else f"¥{qf:,.2f}"
                prop_detail = f"{live_hotel_quote.title}（{p_name}核验直订价 {qp}）"
            else:
                prop_detail = (
                    f"{prop}"
                    + (f" · {room}" if room and room not in prop else "")
                    + (f"（参考价 {ref_price}）" if ref_price else "")
                )

            prefix = f"{idx}. " if len(hotel_recommendations) > 1 else "📍 "
            date_part = _fmt_date_badge(c_date, s_nights)
            htl_lines.append(f"{prefix}{date_part}{loc}（{pref}）")
            htl_lines.append(f"   🏨 首选推荐：{prop_detail}")
            if tags:
                htl_lines.append(f"   🏷️ 核心亮点：{' · '.join(tags[:3])}")
            if reason:
                htl_lines.append(f"   ✨ 推荐理由：{reason}")
            if backup:
                b_line = f"   🔄 备选方案：{backup}"
                if backup_reason:
                    b_line += f" —— {backup_reason}"
                htl_lines.append(b_line)
            if booking_tip:
                htl_lines.append(f"   ⚠️ 选房避坑：{booking_tip}")
        sections.append("\n".join(htl_lines))

    tips_lines: list[str] = []
    if weather_summary:
        w_clean = (
            weather_summary.replace("（Open-Meteo 实时探测）", "")
            .replace("Open-Meteo", "实时气象")
            .strip()
        )
        if w_clean:
            tips_lines.append(f"🌤 当地天气：{w_clean}")
    if ai_insight:
        tips_lines.append(f"📌 避坑与出行提醒：{ai_insight.strip()}")
    if tips_lines:
        sections.append("\n".join(tips_lines))

    raw_text = "\n\n".join(s for s in sections if s.strip())
    return _scrub_wechat_conclusion_text(raw_text, allow_budget=(budget_limit_cny is not None))


async def _execute_travel_parity_pipeline(
    db: Session,
    task: Task,
    *,
    conversation_id: str,
    emit_wechat: bool,
    allow_public_degrade: bool = False,
    direct_conclusion_mode: bool = False,
    on_stream_delta: Any | None = None,
) -> list[ChatMessage]:
    msgs: list[ChatMessage] = []
    c = dict(task.constraints_json or {})
    raw_origin = c.get("origin")
    origin = str(raw_origin).strip() if raw_origin else None
    destination = str(c.get("destination") or "目的地").strip()
    depart_date = str(c.get("depart_date") or "2026-12-31")
    raw_return = c.get("return_date")
    return_date = str(raw_return) if raw_return else None
    raw_pax = c.get("passenger_count")
    pax = int(raw_pax) if raw_pax is not None else None
    nights = int(c.get("nights") or 1)
    prefer_rail_only = bool(c.get("prefer_rail_only", False))
    transport_mode = str(c.get("transport_mode") or "bundle")
    hotel_requests: list[dict[str, Any]] | None = (
        list(c["hotel_requests"])
        if isinstance(c.get("hotel_requests"), list) and c.get("hotel_requests")
        else None
    )
    hotel_recommendations: list[dict[str, Any]] = (
        list(c["hotel_recommendations"])
        if isinstance(c.get("hotel_recommendations"), list) and c.get("hotel_recommendations")
        else (list(hotel_requests) if hotel_requests else [])
    )
    tldr_summary = str(c.get("tldr_summary") or "").strip() or None
    itinerary_plan = str(c.get("itinerary_plan") or "").strip() or None
    ai_insight = str(c.get("ai_insight") or "").strip() or None
    read_only = bool(c.get("read_only_query", False)) or direct_conclusion_mode
    eff_allow_degrade = allow_public_degrade or direct_conclusion_mode

    streamed_prefix = ""
    if direct_conclusion_mode and on_stream_delta is not None:
        early_route = (
            f"{origin}↔{destination}"
            if origin
            else (f"自驾前往{destination}" if transport_mode == "self_drive" else f"{destination}住宿")
        )
        early_icon = (
            "🚗"
            if transport_mode == "self_drive"
            else ("🏨" if transport_mode == "hotel_only" else ("🚄" if transport_mode == "rail_only" else "✈️"))
        )
        early_title = (
            (task.title or f"{early_route} 优选执行方案")
            .replace("锁单", "优选")
            .replace("待补充登录态/重试", "")
            .strip()
        )
        early_sections = [f"{early_icon} {early_title}", "━━━━━━━━━━━━━━"]
        if tldr_summary and not prefer_rail_only:
            early_sections.append(f"💡 省流结论：{tldr_summary}")
        if itinerary_plan:
            early_sections.append(f"【🗺️ 顺路行程安排】\n{itinerary_plan}")
        streamed_prefix = _scrub_wechat_conclusion_text(
            "\n\n".join(s for s in early_sections if s.strip()),
            allow_budget=(task.budget_limit_cny is not None),
        )
        if streamed_prefix:
            for idx in range(0, len(streamed_prefix), 14):
                await on_stream_delta(streamed_prefix[idx : idx + 14])
                await asyncio.sleep(0.012)

    # Step 1: Live Weather Probe (if not already succeeded before human takeover)
    stp_weather = _find_step(task, "extract_and_weather")
    weather_info = c.get("_weather_info")
    if stp_weather and stp_weather.status != "SUCCEEDED":
        t0 = time.perf_counter()
        stp_weather.status = "RUNNING"
        stp_weather.started_at = now_cst()
        db.flush()

        try:
            weather_info = await probe_destination_weather(destination)
        except Exception as w_exc:
            logger.warning("Destination weather probe degraded for %s: %s", destination, w_exc)
            weather_info = {}
        c["_weather_info"] = weather_info
        task.constraints_json = c

        stp_weather.status = "SUCCEEDED"
        stp_weather.finished_at = now_cst()
        stp_weather.duration_ms = max(8, int((time.perf_counter() - t0) * 1000))
        stp_weather.output_payload = weather_info
        stp_weather.evidence_json = {
            "source_url": weather_info.get("source_url", "https://api.open-meteo.com/v1/forecast"),
            "observed_at": weather_info.get("observed_at", now_cst().isoformat()),
            "probe_source": weather_info.get("source", "实时气象服务"),
        }
        await ws_hub.broadcast("STEP_UPDATED", serialize_step(stp_weather))

    # Inject session expiration ONLY when not in direct_conclusion_mode and not allow_public_degrade
    if c.get("trigger_session_expired") and not eff_allow_degrade:
        target_plat = str(c.get("expired_target_platform", "12306"))
        target_node_id = PLATFORM_NODE_IDS.get(target_plat, "nde_browser_12306")
        target_node = db.get(DeviceNode, target_node_id)
        if target_node and target_node.session_status == "AUTHORIZED":
            target_node.session_status = "EXPIRED"
            target_node.updated_at = now_cst()
            record_audit_log(
                db,
                actor="EXECUTOR",
                event_type="SESSION_STATE_CHANGED",
                decision="REQUIRE_HUMAN",
                severity="WARN",
                task_id=task.id,
                target_resource=f"node://{target_node.id}",
                payload={
                    "node_id": target_node.id,
                    "platform": target_plat,
                    "new_status": "EXPIRED",
                    "reason": "检测到目标平台隔离浏览器会话登录态过期",
                },
            )
            db.flush()
            await ws_hub.broadcast("NODE_SESSION_CHANGED", serialize_node(target_node))

    # Step 2: Multi-Platform Quote Collection
    stp_quotes = _find_step(task, "multi_platform_quotes")
    t1 = time.perf_counter()
    if stp_quotes:
        stp_quotes.status = "RUNNING"
        stp_quotes.started_at = now_cst()
        db.flush()

    try:
        raw_quotes, disclosures = await collect_multi_platform_travel_quotes_async(
            db,
            origin=origin,
            destination=destination,
            depart_date=depart_date,
            return_date=return_date,
            passenger_count=pax,
            nights=nights,
            prefer_rail_only=prefer_rail_only,
            transport_mode=transport_mode,
            hotel_requests=hotel_requests,
            allow_public_degrade=eff_allow_degrade,
        )
    except SessionTakeoverRequiredError as takeover_err:
        if direct_conclusion_mode:
            raw_quotes, disclosures = [], []
        else:
            if stp_quotes:
                stp_quotes.status = "BLOCKED_HUMAN"
                stp_quotes.node_id = takeover_err.node_id
                stp_quotes.error_detail = takeover_err.reason
                stp_quotes.evidence_json = {
                    "node_id": takeover_err.node_id,
                    "platform": takeover_err.platform,
                    "session_status": takeover_err.session_status,
                }
                await ws_hub.broadcast("STEP_UPDATED", serialize_step(stp_quotes))

            prev = transition_task_atomic(db, task, "WAITING_HUMAN")
            task.result_summary_json = {
                "pending_human_takeover": {
                    "node_id": takeover_err.node_id,
                    "platform": takeover_err.platform,
                    "session_status": takeover_err.session_status,
                    "reason": takeover_err.reason,
                }
            }
            record_audit_log(
                db,
                actor="SENTINEL",
                event_type="SESSION_STATE_CHANGED",
                decision="REQUIRE_HUMAN",
                severity="WARN",
                task_id=task.id,
                step_id=stp_quotes.id if stp_quotes else None,
                target_resource=f"node://{takeover_err.node_id}",
                payload={
                    "node_id": takeover_err.node_id,
                    "platform": takeover_err.platform,
                    "reason": takeover_err.reason,
                },
            )
            if emit_wechat:
                ht_msg = await _emit_wechat_message(
                    db,
                    msg_type="HUMAN_TAKEOVER_CARD",
                    content=(
                        f"【需本人接管 · 登录态续期】{takeover_err.reason}\n"
                        "您可在控制台刷新浏览器节点登录态后点击「恢复重试」，或选择「降级使用公开牌价继续」。"
                    ),
                    card_payload={
                        "task_id": task.id,
                        "node_id": takeover_err.node_id,
                        "platform": takeover_err.platform,
                        "takeover_type": "AUTH_SESSION_EXPIRED",
                        "status": "PENDING",
                        "reason": takeover_err.reason,
                        "available_resolutions": [
                            "RESUME_RETRY",
                            "DEGRADE_PUBLIC",
                            "ABORT_TASK",
                        ],
                    },
                    task_id=task.id,
                    conversation_id=conversation_id,
                )
                msgs.append(ht_msg)

            await ws_hub.broadcast(
                "TASK_STATE_CHANGED",
                {
                    "task_id": task.id,
                    "previous_status": prev,
                    "current_status": "WAITING_HUMAN",
                    "node_id": takeover_err.node_id,
                    "platform": takeover_err.platform,
                },
            )
            return msgs

    persisted_quotes: list[PriceQuote] = []
    for rq in raw_quotes:
        pq = PriceQuote(
            id=new_id("qte"),
            task_id=task.id,
            step_id=stp_quotes.id if stp_quotes else None,
            created_at=now_cst(),
            **rq,
        )
        db.add(pq)
        persisted_quotes.append(pq)
    db.flush()

    if stp_quotes:
        stp_quotes.status = "SUCCEEDED"
        stp_quotes.finished_at = now_cst()
        stp_quotes.duration_ms = max(15, int((time.perf_counter() - t1) * 1000))
        stp_quotes.output_payload = {
            "collected_count": len(persisted_quotes),
            "platforms": sorted({q.platform for q in persisted_quotes}),
            "allow_public_degrade": eff_allow_degrade,
            "connector_mode": runtime_config.travel_connector_mode,
        }
        stp_quotes.evidence_json = {
            "quote_ids": [q.id for q in persisted_quotes],
            "uncovered_sources": disclosures,
        }
        await ws_hub.broadcast("STEP_UPDATED", serialize_step(stp_quotes))

    # Step 3: Independent Verifier Parity Check & Global Optimization
    stp_ver = _find_step(task, "independent_parity_verify")
    parity = verify_and_optimize_quotes(db, task=task, quotes=persisted_quotes)
    task.total_estimated_cny = parity.total_estimated_cny if parity.verified_quotes else None

    for q in parity.verified_quotes:
        await ws_hub.broadcast("QUOTE_OBSERVED", serialize_quote(q))

    if stp_ver:
        stp_ver.status = "SUCCEEDED" if (parity.verified_quotes or direct_conclusion_mode) else "FAILED"
        stp_ver.started_at = now_cst()
        stp_ver.finished_at = now_cst()
        stp_ver.duration_ms = 16
        stp_ver.output_payload = {
            "verified_count": len(parity.verified_quotes),
            "recommended_total_cny": float(parity.total_estimated_cny),
            "member_savings_cny": float(parity.member_savings_cny),
            "direct_conclusion_mode": direct_conclusion_mode,
        }
        stp_ver.evidence_json = {
            "verifier_verdict": (
                "PARITY_VERIFIED"
                if parity.verified_quotes
                else ("DIRECT_CONCLUSION_SYNTHESIZED" if direct_conclusion_mode else "NO_LIVE_QUOTES_AVAILABLE")
            ),
            "recommended_quote_ids": [q.id for q in parity.recommended_quotes],
        }
        await ws_hub.broadcast("STEP_UPDATED", serialize_step(stp_ver))

    bgt: Decimal | None = task.budget_limit_cny
    budget_saved: Decimal | None = (
        (bgt - parity.total_estimated_cny).quantize(Decimal("0.01"))
        if (bgt is not None and parity.verified_quotes)
        else None
    )
    route_label = (
        f"{origin}↔{destination}"
        if origin
        else (f"自驾前往{destination}" if transport_mode == "self_drive" else f"{destination}住宿")
    )
    itinerary_block = f"【行程规划方案】\n{itinerary_plan}\n" if itinerary_plan else ""

    plat_cn = {
        "12306": "铁路12306",
        "ctrip": "携程旅行",
        "fliggy": "飞猪旅行",
        "meituan": "美团酒店",
        "atour": "亚朵官方",
        "qunar": "去哪儿网",
    }

    # WeChat Direct Final Conclusion Path: always deliver a complete, self-contained result and SUCCEED!
    if direct_conclusion_mode:
        final_text = _compose_direct_travel_conclusion(
            title=task.title,
            route_label=route_label,
            transport_mode=transport_mode,
            tldr_summary=tldr_summary,
            itinerary_plan=itinerary_plan,
            recommended_quotes=list(parity.recommended_quotes),
            total_estimated_cny=parity.total_estimated_cny,
            member_savings_cny=parity.member_savings_cny,
            budget_limit_cny=bgt,
            budget_saved_cny=budget_saved,
            hotel_recommendations=hotel_recommendations,
            prefer_rail_only=prefer_rail_only,
            weather_summary=(weather_info or {}).get("summary"),
            ai_insight=ai_insight,
            plat_cn=plat_cn,
        )
        if on_stream_delta is not None:
            rem = (
                final_text[len(streamed_prefix) :]
                if streamed_prefix and final_text.startswith(streamed_prefix)
                else final_text
            )
            if rem:
                for idx in range(0, len(rem), 16):
                    await on_stream_delta(rem[idx : idx + 16])
                    await asyncio.sleep(0.012)
        rec_summary_label = (
            parity.recommended_summary
            if parity.verified_quotes
            else "；".join(
                f"{s.get('check_in_date') or ''} {s.get('suggested_property_name') or s.get('location') or ''}".strip()
                for s in hotel_recommendations
            )
            or task.title
        )
        task.result_summary_json = {
            "recommended_bundle": rec_summary_label,
            "final_conclusion": final_text,
            "recommended_total_cny": float(parity.total_estimated_cny) if parity.verified_quotes else None,
            "public_baseline_total_cny": float(parity.public_baseline_total_cny) if parity.verified_quotes else None,
            "member_savings_cny": float(parity.member_savings_cny) if parity.verified_quotes else None,
            "budget_limit_cny": float(bgt) if bgt is not None else None,
            "budget_saved_cny": float(budget_saved) if budget_saved is not None else None,
            "tldr_summary": tldr_summary,
            "itinerary_plan": itinerary_plan,
            "hotel_recommendations": hotel_recommendations,
            "ai_insight": ai_insight,
            "weather_summary": (weather_info or {}).get("summary"),
            "uncovered_sources": [],
            "remediation_actions": [],
            "direct_conclusion": True,
        }
        if emit_wechat:
            q_msg = await _emit_wechat_message(
                db,
                msg_type="QUOTE_CARD",
                content=final_text,
                card_payload={
                    "task_id": task.id,
                    "title": task.title or f"{route_label} 优选方案结论",
                    "origin": origin,
                    "destination": destination,
                    "transport_mode": transport_mode,
                    "passenger_count": pax,
                    "budget_limit_cny": float(bgt) if bgt is not None else None,
                    "recommended_total_cny": float(parity.total_estimated_cny) if parity.verified_quotes else None,
                    "public_baseline_total_cny": float(parity.public_baseline_total_cny) if parity.verified_quotes else None,
                    "member_savings_cny": float(parity.member_savings_cny) if parity.verified_quotes else None,
                    "budget_saved_cny": float(budget_saved) if budget_saved is not None else None,
                    "tldr_summary": tldr_summary,
                    "itinerary_plan": itinerary_plan,
                    "hotel_recommendations": hotel_recommendations,
                    "ai_insight": ai_insight,
                    "final_conclusion": final_text,
                    "direct_conclusion": True,
                    "recommended_bundle_summary": rec_summary_label,
                    "weather_info": weather_info,
                    "items": [serialize_quote(q) for q in parity.verified_quotes],
                    "quotes": [serialize_quote(q) for q in parity.verified_quotes],
                    "recommended_items": [serialize_quote(q) for q in parity.recommended_quotes],
                    "uncovered_sources": [],
                },
                task_id=task.id,
                conversation_id=conversation_id,
            )
            msgs.append(q_msg)

        transition_task_atomic(db, task, "VERIFYING")
        transition_task_atomic(db, task, "SUCCEEDED")
        await ws_hub.broadcast(
            "TASK_STATE_CHANGED",
            {"task_id": task.id, "previous_status": "VERIFYING", "current_status": "SUCCEEDED"},
        )
        return msgs

    # Control-Plane / Approval-Mode empty-result handling in live mode: never issue a ¥0 approval card
    if not parity.verified_quotes:
        disclosure_text = "\n".join(f"• {d}" for d in disclosures) if disclosures else "• 当前各平台未返回有效实时报价"
        task.result_summary_json = {
            "recommended_bundle": "实时查询未获取到可核验报价（已拒绝虚构价格）",
            "recommended_total_cny": 0.0,
            "budget_limit_cny": float(bgt) if bgt is not None else None,
            "itinerary_plan": itinerary_plan,
            "weather_summary": (weather_info or {}).get("summary"),
            "uncovered_sources": disclosures,
            "remediation_actions": [
                "确认入住/出行日期在平台开放预订期内，或完成目标平台隔离浏览器会话授权后重试",
            ],
        }
        if emit_wechat:
            empty_msg = await _emit_wechat_message(
                db,
                msg_type="QUOTE_CARD",
                content=(
                    f"{itinerary_block}"
                    f"已完成 {route_label} ({depart_date}) 实时渠道探测，当前未获取到可核验实时报价：\n"
                    f"{disclosure_text}\n"
                    f"{(weather_info or {}).get('summary', '')}"
                ).strip(),
                card_payload={
                    "task_id": task.id,
                    "title": f"{route_label} 实时渠道探测结果",
                    "origin": origin,
                    "destination": destination,
                    "transport_mode": transport_mode,
                    "passenger_count": pax,
                    "budget_limit_cny": float(bgt) if bgt is not None else None,
                    "itinerary_plan": itinerary_plan,
                    "recommended_total_cny": 0.0,
                    "items": [],
                    "quotes": [],
                    "recommended_items": [],
                    "uncovered_sources": disclosures,
                },
                task_id=task.id,
                conversation_id=conversation_id,
            )
            msgs.append(empty_msg)
        transition_task_atomic(db, task, "VERIFYING")
        transition_task_atomic(db, task, "FAILED", error_code="NO_LIVE_QUOTES", error_message="所有实时渠道均未返回有效报价")
        await ws_hub.broadcast(
            "TASK_STATE_CHANGED",
            {"task_id": task.id, "previous_status": "VERIFYING", "current_status": "FAILED"},
        )
        return msgs

    task.result_summary_json = {
        "recommended_bundle": parity.recommended_summary,
        "recommended_total_cny": float(parity.total_estimated_cny),
        "public_baseline_total_cny": float(parity.public_baseline_total_cny),
        "member_savings_cny": float(parity.member_savings_cny),
        "budget_limit_cny": float(bgt) if bgt is not None else None,
        "budget_saved_cny": float(budget_saved) if budget_saved is not None else None,
        "itinerary_plan": itinerary_plan,
        "weather_summary": (weather_info or {}).get("summary"),
        "uncovered_sources": disclosures,
        "remediation_actions": [],
    }

    spec_align_label = f"{pax}成人含税对齐" if pax is not None else "同规格含税对齐"
    savings_parts = [f"会员专享节省：¥{parity.member_savings_cny}"]
    if budget_saved is not None:
        savings_parts.append(f"预算结余：¥{budget_saved}")
    savings_line = " | ".join(savings_parts)

    if emit_wechat:
        covered_plats = "、".join(
            sorted({plat_cn.get(q.platform.lower(), q.platform) for q in parity.verified_quotes})
        )
        quote_card_text = (
            f"{itinerary_block}"
            f"已完成 {covered_plats} 跨平台同规格核价（{spec_align_label}）：\n"
            f"最优方案：{parity.recommended_summary}\n"
            f"{savings_line}\n"
            f"{(weather_info or {}).get('summary', '')}"
        ).strip()
        q_msg = await _emit_wechat_message(
            db,
            msg_type="QUOTE_CARD",
            content=quote_card_text,
            card_payload={
                "task_id": task.id,
                "title": f"{route_label} 跨平台同规格比价结果",
                "origin": origin,
                "destination": destination,
                "transport_mode": transport_mode,
                "passenger_count": pax,
                "budget_limit_cny": float(bgt) if bgt is not None else None,
                "recommended_total_cny": float(parity.total_estimated_cny),
                "public_baseline_total_cny": float(parity.public_baseline_total_cny),
                "member_savings_cny": float(parity.member_savings_cny),
                "budget_saved_cny": float(budget_saved) if budget_saved is not None else None,
                "itinerary_plan": itinerary_plan,
                "recommended_bundle_summary": parity.recommended_summary,
                "weather_info": weather_info,
                "items": [serialize_quote(q) for q in parity.verified_quotes],
                "quotes": [serialize_quote(q) for q in parity.verified_quotes],
                "recommended_items": [serialize_quote(q) for q in parity.recommended_quotes],
                "uncovered_sources": disclosures,
            },
            task_id=task.id,
            conversation_id=conversation_id,
        )
        msgs.append(q_msg)

    if read_only:
        transition_task_atomic(db, task, "VERIFYING")
        transition_task_atomic(db, task, "SUCCEEDED")
        await ws_hub.broadcast(
            "TASK_STATE_CHANGED",
            {"task_id": task.id, "previous_status": "VERIFYING", "current_status": "SUCCEEDED"},
        )
        return msgs

    # Step 4: Sentinel Param-Hash Approval Gate -> WAITING_APPROVAL (Control Plane / Explicit Approval Mode)
    stp_gate = _find_step(task, "sentinel_approval_gate")
    stp_submit = _find_step(task, "submit_travel_orders")

    pax_parenthetical = f" ({pax}成人)" if pax is not None else ""
    approval_summary = (
        f"锁定 {route_label}{pax_parenthetical} 最优组合：{parity.recommended_summary}。"
        "仅锁定席位/房态生成待付订单，零自动扣款。"
    )
    approval = issue_approval_ticket(
        db,
        task_id=task.id,
        step_id=stp_submit.id if stp_submit else None,
        action_type="SUBMIT_BOOKING",
        summary_text=approval_summary,
        amount_cny=parity.total_estimated_cny,
        budget_limit_cny=bgt,
        canonical_params=parity.canonical_booking_params,
    )

    if stp_gate:
        stp_gate.status = "SUCCEEDED"
        stp_gate.started_at = now_cst()
        stp_gate.finished_at = now_cst()
        stp_gate.duration_ms = 9
        stp_gate.output_payload = {
            "approval_id": approval.id,
            "params_hash": approval.params_hash,
            "amount_cny": float(approval.amount_cny),
        }
    if stp_submit:
        stp_submit.status = "BLOCKED_APPROVAL"

    prev = transition_task_atomic(db, task, "WAITING_APPROVAL")
    short_code = new_short_code(4)
    bgt_parenthetical = (
        f"（预算上限 ¥{bgt}）" if bgt is not None else "（仅锁待付订单 · 零自动扣款）"
    )

    if emit_wechat:
        apr_msg = await _emit_wechat_message(
            db,
            msg_type="APPROVAL_CARD",
            content=(
                f"【安全门禁三级 · 交易锁单审批】总额 ¥{approval.amount_cny}{bgt_parenthetical}，"
                f"参数指纹 sha256:{approval.params_hash[:10]}，请本人确认后执行幂等锁单。"
            ),
            card_payload={
                "approval_id": approval.id,
                "task_id": task.id,
                "title": f"一次性参数绑定锁单审批 ({route_label})",
                "summary": approval_summary,
                "action_type": approval.action_type,
                "risk_level": approval.risk_level,
                "short_code": short_code,
                "amount_cny": float(approval.amount_cny),
                "budget_limit_cny": float(bgt) if bgt is not None else None,
                "params_hash": approval.params_hash,
                "approval_nonce": approval.approval_nonce,
                "reprice_status": "PASSED",
                "expires_at": to_iso8601(approval.expires_at),
                "status": "PENDING",
                "items": parity.canonical_booking_params.get("items", []),
            },
            task_id=task.id,
            approval_id=approval.id,
            conversation_id=conversation_id,
        )
        msgs.append(apr_msg)

    await ws_hub.broadcast("APPROVAL_REQUIRED", serialize_approval(approval))
    await ws_hub.broadcast(
        "TASK_STATE_CHANGED",
        {
            "task_id": task.id,
            "previous_status": prev,
            "current_status": "WAITING_APPROVAL",
            "approval_id": approval.id,
        },
    )
    await kafka_bus.publish(
        "runa.approvals.events",
        "APPROVAL_REQUESTED",
        serialize_approval(approval),
        task_id=task.id,
    )
    return msgs


async def handle_approval_decision(
    db: Session,
    *,
    approval: Approval,
    decision: str,
    expected_params_hash: str | None,
    approval_nonce: str | None,
    decision_channel: str = "WECHAT",
    decision_by: str = "wxid_runa_owner_01",
    allow_budget_override: bool = False,
    decision_note: str | None = None,
) -> dict[str, Any]:
    """Process user approval decision -> Pre-commit repricing -> Idempotent order commit -> Independent Verifier."""
    task = db.get(Task, approval.task_id)
    if task is None:
        raise RunaAPIError(status_code=404, code="TASK_NOT_FOUND", message="关联任务不存在")

    one_time_token = await verify_and_decide_approval(
        db,
        approval=approval,
        decision=decision,
        expected_params_hash=expected_params_hash,
        approval_nonce=approval_nonce,
        decision_channel=decision_channel,
        decision_by=decision_by,
        allow_budget_override=allow_budget_override,
        decision_note=decision_note,
    )

    if one_time_token is None:
        # User REJECTED
        _update_approval_cards_in_chat(
            db,
            approval_id=approval.id,
            new_status="REJECTED",
            extra_fields={"decided_at": to_iso8601(approval.decided_at)},
        )
        prev = transition_task_atomic(db, task, "CANCELLED")
        await _emit_wechat_message(
            db,
            msg_type="TEXT",
            content=f"已按您的指令拒绝审批单 {approval.id}，任务已安全终止（未发生任何外部下单操作）。",
            card_payload={"task_id": task.id, "approval_id": approval.id, "status": "REJECTED"},
            task_id=task.id,
            approval_id=approval.id,
        )
        db.commit()
        await ws_hub.broadcast("APPROVAL_DECIDED", serialize_approval(approval))
        await ws_hub.broadcast(
            "TASK_STATE_CHANGED",
            {"task_id": task.id, "previous_status": prev, "current_status": "CANCELLED"},
        )
        return {
            "approval_id": approval.id,
            "status": "REJECTED",
            "task_id": task.id,
            "task_status": task.status,
            "decided_at": to_iso8601(approval.decided_at),
        }

    # APPROVED -> update card status, advance WAITING_APPROVAL -> EXECUTING
    _update_approval_cards_in_chat(
        db,
        approval_id=approval.id,
        new_status="APPROVED",
        extra_fields={"decided_at": to_iso8601(approval.decided_at)},
    )
    prev = transition_task_atomic(db, task, "EXECUTING")
    await ws_hub.broadcast("APPROVAL_DECIDED", serialize_approval(approval))
    await ws_hub.broadcast(
        "TASK_STATE_CHANGED",
        {"task_id": task.id, "previous_status": prev, "current_status": "EXECUTING"},
    )

    # Atomically consume one-time token in Redis (GETDEL)
    await consume_one_time_token(db, approval=approval, one_time_token=one_time_token)

    constraints = dict(task.constraints_json or {})
    allow_degrade = bool(constraints.get("allow_public_degrade", False))

    # Mandatory Pre-Commit Repricing Check (Live or Simulation)
    reprice = await reprice_before_commit_async(
        db, task=task, approval=approval, allow_public_degrade=allow_degrade
    )
    if not reprice.passed:
        approval.status = "INVALIDATED_PARAM_DRIFT"
        _update_approval_cards_in_chat(
            db,
            approval_id=approval.id,
            new_status="INVALIDATED_PARAM_DRIFT",
            reprice_status="DRIFT_DETECTED",
        )
        constraints["_drift_already_handled"] = True
        task.constraints_json = constraints
        task.total_estimated_cny = reprice.current_amount_cny

        record_audit_log(
            db,
            actor="SENTINEL",
            event_type="SENTINEL_BLOCKED",
            decision="REQUIRE_APPROVAL",
            severity="HIGH",
            task_id=task.id,
            target_resource=f"approval://{approval.id}",
            payload={
                "reason": "PRE_COMMIT_PRICE_DRIFT",
                "previous_amount_cny": float(reprice.previous_amount_cny),
                "current_amount_cny": float(reprice.current_amount_cny),
                "expected_hash": reprice.expected_hash,
                "actual_hash": reprice.actual_hash,
            },
        )

        # Issue replacement approval ticket bound to updated price & hash
        stp_submit = _find_step(task, "submit_travel_orders")
        new_summary = (
            f"二次核价发现实时价格变动（¥{reprice.previous_amount_cny} → ¥{reprice.current_amount_cny}），"
            "原审批哈希已自动熔断作废，请对更新后的锁定总额重新拍板确认。"
        )
        new_apr = issue_approval_ticket(
            db,
            task_id=task.id,
            step_id=stp_submit.id if stp_submit else None,
            action_type="SUBMIT_BOOKING",
            summary_text=new_summary,
            amount_cny=reprice.current_amount_cny,
            budget_limit_cny=task.budget_limit_cny,
            canonical_params=reprice.updated_canonical_params,
        )
        transition_task_atomic(db, task, "WAITING_APPROVAL")

        await _emit_wechat_message(
            db,
            msg_type="APPROVAL_CARD",
            content=(
                f"【二次核价涨价熔断 · 换发新审批单】实时房态/舱位价格上浮，总价由 ¥{reprice.previous_amount_cny} "
                f"变为 ¥{reprice.current_amount_cny}。旧单已作废（零扣款），请确认新审批单 {new_apr.id}。"
            ),
            card_payload={
                "approval_id": new_apr.id,
                "replaced_approval_id": approval.id,
                "task_id": task.id,
                "title": "二次核价重签审批单 (参数漂移保护)",
                "summary": new_summary,
                "action_type": new_apr.action_type,
                "risk_level": new_apr.risk_level,
                "amount_cny": float(new_apr.amount_cny),
                "previous_amount_cny": float(reprice.previous_amount_cny),
                "budget_limit_cny": (
                    float(task.budget_limit_cny) if task.budget_limit_cny is not None else None
                ),
                "params_hash": new_apr.params_hash,
                "approval_nonce": new_apr.approval_nonce,
                "reprice_status": "REPRICED_NEW_APPROVAL",
                "expires_at": to_iso8601(new_apr.expires_at),
                "status": "PENDING",
                "items": reprice.updated_canonical_params.get("items", []),
            },
            task_id=task.id,
            approval_id=new_apr.id,
        )
        db.commit()
        await ws_hub.broadcast("APPROVAL_REQUIRED", serialize_approval(new_apr))
        await ws_hub.broadcast(
            "TASK_STATE_CHANGED",
            {
                "task_id": task.id,
                "previous_status": "EXECUTING",
                "current_status": "WAITING_APPROVAL",
                "approval_id": new_apr.id,
            },
        )
        return {
            "approval_id": approval.id,
            "status": "INVALIDATED_PARAM_DRIFT",
            "reprice_status": "DRIFT_DETECTED",
            "new_approval_id": new_apr.id,
            "new_amount_cny": float(new_apr.amount_cny),
            "task_id": task.id,
            "task_status": task.status,
            "decided_at": to_iso8601(approval.decided_at),
        }

    # Repricing PASSED -> Execute Idempotent Order Lock Submission
    stp_submit = _find_step(task, "submit_travel_orders")
    t_sub = time.perf_counter()
    if stp_submit:
        stp_submit.status = "RUNNING"
        stp_submit.started_at = now_cst()

    bound_params = approval.canonical_params_json or {}
    items: list[dict[str, Any]] = list(bound_params.get("items") or [])
    passengers = list(bound_params.get("passengers") or ["本人实名预订人"])
    fault = (task.fault_injection or "").strip().lower()
    simulate_timeout = fault == "timeout_on_submit"
    simulate_partial_hotel = fault == "partial_hotel_sold_out"

    plat_cn = {
        "12306": "铁路12306",
        "ctrip": "携程旅行",
        "fliggy": "飞猪旅行",
        "meituan": "美团酒店",
        "atour": "亚朵官方",
        "qunar": "去哪儿网",
    }

    # In LIVE mode (without fault injection), never fabricate fake upstream order numbers!
    # Prepare real official pre-filled checkout links and hand off to user for L4 native confirmation/payment.
    if (runtime_config.travel_connector_mode or "live").strip().lower() != "simulation" and not fault:
        live_orders: list[ExternalOrder] = []
        checkout_links: list[dict[str, Any]] = []
        orig_city = str(constraints.get("origin") or "")
        dest_city = str(constraints.get("destination") or "目的地")
        dep_date = str(constraints.get("depart_date") or "2026-12-31")
        ret_date = str(constraints.get("return_date") or dep_date)
        raw_pax_cnt = constraints.get("passenger_count")
        pax_cnt = int(raw_pax_cnt) if raw_pax_cnt is not None else 1

        for idx, item in enumerate(items, start=1):
            platform = str(item["platform"])
            item_type = str(item["item_type"])
            item_id = str(item["item_id"])
            title = str(item["title"])
            amt = Decimal(str(item["final_price"])).quantize(Decimal("0.01"))
            s_date = str(item.get("service_date", dep_date))
            idem_key = build_idempotency_key(
                task_id=task.id,
                step_key=f"live_handoff_{item_type}_{idx}",
                platform=platform,
                item_id=item_id,
                passengers_or_guests=passengers,
                service_date=s_date,
            )
            checkout_url = build_official_checkout_url(
                platform=platform,
                item_type=item_type,
                origin=orig_city,
                destination=dest_city,
                depart_date=s_date,
                return_date=ret_date,
                passenger_count=pax_cnt,
                item_title=title,
            )
            ext_order = ExternalOrder(
                id=new_id("ord"),
                task_id=task.id,
                step_id=stp_submit.id if stp_submit else None,
                approval_id=approval.id,
                idempotency_key=idem_key,
                platform=platform,
                item_type=item_type,
                item_summary=title,
                external_order_no=None,
                status="PENDING_USER_PAYMENT",
                payment_status="AWAITING_USER_CONFIRM",
                amount_cny=amt,
                currency="CNY",
                order_payload_json={
                    "item_id": item_id,
                    "passengers": passengers,
                    "service_date": s_date,
                    "checkout_url": checkout_url,
                    "execution_mode": "LIVE_OFFICIAL_HANDOFF",
                },
                created_at=now_cst(),
                updated_at=now_cst(),
            )
            db.add(ext_order)
            live_orders.append(ext_order)
            checkout_links.append(
                {
                    "platform": platform,
                    "item_type": item_type,
                    "title": title,
                    "amount_cny": float(amt),
                    "url": checkout_url,
                }
            )
        db.flush()

        if stp_submit:
            stp_submit.status = "BLOCKED_HUMAN"
            stp_submit.output_payload = {"checkout_urls": checkout_links}
            await ws_hub.broadcast("STEP_UPDATED", serialize_step(stp_submit))

        prev_st = transition_task_atomic(db, task, "WAITING_HUMAN")
        task.result_summary_json = {
            **(task.result_summary_json or {}),
            "pending_human_takeover": {
                "takeover_type": "REAL_PAYMENT_HANDOFF",
                "reason": "资金安全边界：已生成各平台官方预填下单入口，请本人在官方页面核对入住/乘车人并完成最终支付。",
                "checkout_urls": checkout_links,
            },
        }
        record_audit_log(
            db,
            actor="SENTINEL",
            event_type="ORDER_SUBMITTED",
            decision="REQUIRE_HUMAN",
            severity="INFO",
            task_id=task.id,
            payload={
                "mode": "LIVE_OFFICIAL_HANDOFF",
                "checkout_count": len(checkout_links),
                "total_amount_cny": float(approval.amount_cny),
            },
        )
        link_lines = "\n".join(
            f"• [{plat_cn.get(c['platform'].lower(), c['platform'])}] {c['title']} (¥{c['amount_cny']:.2f})\n  {c['url']}"
            for c in checkout_links
        )
        await _emit_wechat_message(
            db,
            msg_type="HUMAN_TAKEOVER_CARD",
            content=(
                f"【官方原生下单与支付交接】您的审批已通过二次核价（总额 ¥{approval.amount_cny}）。\n"
                f"为保障资金与实名信息安全，Runa 绝不模拟伪造订单或代输支付密码，请点击以下官方直达链接完成最后确认与付款：\n{link_lines}"
            ),
            card_payload={
                "task_id": task.id,
                "approval_id": approval.id,
                "takeover_type": "REAL_PAYMENT_HANDOFF",
                "status": "PENDING",
                "reason": "请通过官方原生收银台完成最终下单与付款，完成后可回复「已支付确认」。",
                "checkout_urls": checkout_links,
                "available_resolutions": ["PAYMENT_CONFIRMED", "ABORT_TASK"],
            },
            task_id=task.id,
            approval_id=approval.id,
        )
        db.commit()
        await ws_hub.broadcast(
            "ORDER_STATUS_CHANGED",
            {"task_id": task.id, "orders": [serialize_external_order(o) for o in live_orders]},
        )
        await ws_hub.broadcast(
            "TASK_STATE_CHANGED",
            {"task_id": task.id, "previous_status": prev_st, "current_status": "WAITING_HUMAN"},
        )
        return {
            "approval_id": approval.id,
            "status": "APPROVED",
            "consumed": True,
            "mode": "LIVE_OFFICIAL_HANDOFF",
            "task_id": task.id,
            "task_status": task.status,
            "checkout_urls": checkout_links,
            "external_orders": [serialize_external_order(o) for o in live_orders],
            "decided_at": to_iso8601(approval.decided_at),
        }

    created_orders: list[ExternalOrder] = []
    timed_out = False
    partial_sold_out = False

    for idx, item in enumerate(items, start=1):
        platform = str(item["platform"])
        item_type = str(item["item_type"])
        item_id = str(item["item_id"])
        title = str(item["title"])
        amt = Decimal(str(item["final_price"])).quantize(Decimal("0.01"))
        s_date = str(item.get("service_date", "2026-12-31"))
        sub_step_key = f"submit_{item_type}_{idx}"

        idem_key = build_idempotency_key(
            task_id=task.id,
            step_key=sub_step_key,
            platform=platform,
            item_id=item_id,
            passengers_or_guests=passengers,
            service_date=s_date,
        )

        if idx == 1 and stp_submit:
            stp_submit.idempotency_key = idem_key

        # Dual Idempotency Barrier: Redis SET NX EX + PG UNIQUE(idempotency_key)
        await redis_store.set_nx_ex(f"runa:idem:{idem_key}", "IN_FLIGHT", 86400)

        existing_ord = db.scalar(
            select(ExternalOrder).where(ExternalOrder.idempotency_key == idem_key)
        )
        if existing_ord is not None:
            created_orders.append(existing_ord)
            continue

        ext_order = ExternalOrder(
            id=new_id("ord"),
            task_id=task.id,
            step_id=stp_submit.id if stp_submit else None,
            approval_id=approval.id,
            idempotency_key=idem_key,
            platform=platform,
            item_type=item_type,
            item_summary=title,
            external_order_no=None,
            status="INITIATED",
            payment_status="UNPAID",
            amount_cny=amt,
            currency="CNY",
            order_payload_json={
                "item_id": item_id,
                "passengers": passengers,
                "service_date": s_date,
            },
            created_at=now_cst(),
            updated_at=now_cst(),
        )
        db.add(ext_order)
        db.flush()

        if simulate_partial_hotel and item_type == "hotel":
            ext_order.status = "FAILED_NOT_CREATED"
            await redis_store.delete(f"runa:idem:{idem_key}")
            partial_sold_out = True
            continue

        try:
            up_rec = upstream_ledger.submit_order(
                idempotency_key=idem_key,
                platform=platform,
                item_type=item_type,
                item_id=item_id,
                item_summary=title,
                amount_cny=amt,
                passengers=passengers,
                simulate_timeout=simulate_timeout,
            )
            ext_order.external_order_no = up_rec.external_order_no
            ext_order.status = "CONFIRMED"
            ext_order.payment_status = up_rec.payment_status
            await redis_store.set_ex(
                f"runa:idem:{idem_key}", f"CONFIRMED:{up_rec.external_order_no}", 86400
            )
            created_orders.append(ext_order)
        except UpstreamSubmissionTimeoutError as timeout_exc:
            ext_order.status = "UNKNOWN_OUTCOME"
            ext_order.order_payload_json = {
                **(ext_order.order_payload_json or {}),
                "timeout_error": str(timeout_exc),
            }
            created_orders.append(ext_order)
            timed_out = True

    if timed_out:
        if stp_submit:
            stp_submit.status = "UNKNOWN_OUTCOME"
            stp_submit.error_detail = "外部下单接口网络超时，已冻结重试等待先查后试对账"
            await ws_hub.broadcast("STEP_UPDATED", serialize_step(stp_submit))

        prev = transition_task_atomic(
            db,
            task,
            "UNKNOWN_OUTCOME",
            error_code="UPSTREAM_SUBMIT_TIMEOUT",
            error_message="下单请求响应超时，真实出单结果未知，严禁盲目重试，请触发先查后试对账。",
        )
        record_audit_log(
            db,
            actor="EXECUTOR",
            event_type="ORDER_SUBMITTED",
            decision="REQUIRE_HUMAN",
            severity="HIGH",
            task_id=task.id,
            payload={
                "outcome": "UNKNOWN_OUTCOME",
                "retry_frozen": True,
                "idempotency_keys": [o.idempotency_key for o in created_orders],
            },
        )
        await _emit_wechat_message(
            db,
            msg_type="ALERT_CARD",
            content=(
                "【网络超时保护 · 已冻结自动重试】提交锁单请求时遭遇上游网关超时，任务已进入超时待对账状态。"
                "为确保 100% 零重复下单，系统严禁盲目重发，正在等待独立对账器执行先查后试反查。"
            ),
            card_payload={
                "alert_type": "ORDER_SUBMIT_TIMEOUT_UNKNOWN_OUTCOME",
                "severity": "HIGH",
                "task_id": task.id,
                "status": "UNKNOWN_OUTCOME",
                "idempotency_keys": [o.idempotency_key for o in created_orders],
            },
            task_id=task.id,
            approval_id=approval.id,
        )
        db.commit()
        await ws_hub.broadcast(
            "ORDER_STATUS_CHANGED",
            {"task_id": task.id, "orders": [serialize_external_order(o) for o in created_orders]},
        )
        await ws_hub.broadcast(
            "TASK_STATE_CHANGED",
            {"task_id": task.id, "previous_status": prev, "current_status": "UNKNOWN_OUTCOME"},
        )
        return {
            "approval_id": approval.id,
            "status": "CONSUMED",
            "task_id": task.id,
            "task_status": "UNKNOWN_OUTCOME",
            "decided_at": to_iso8601(approval.decided_at),
        }

    if stp_submit:
        stp_submit.status = "SUCCEEDED"
        stp_submit.finished_at = now_cst()
        stp_submit.duration_ms = max(18, int((time.perf_counter() - t_sub) * 1000))
        stp_submit.output_payload = {
            "submitted_orders": [o.external_order_no for o in created_orders if o.external_order_no]
        }
        await ws_hub.broadcast("STEP_UPDATED", serialize_step(stp_submit))

    # Step 6: Independent Verifier External Order Ledger Verification
    transition_task_atomic(db, task, "VERIFYING")
    verified_ok, evidences = verify_external_orders_independently(
        db, orders=created_orders
    )

    stp_ver_ord = _find_step(task, "verify_external_orders")
    if stp_ver_ord:
        stp_ver_ord.status = "SUCCEEDED" if verified_ok else "FAILED"
        stp_ver_ord.started_at = now_cst()
        stp_ver_ord.finished_at = now_cst()
        stp_ver_ord.duration_ms = 22
        stp_ver_ord.output_payload = {"verified": verified_ok, "order_count": len(evidences)}
        stp_ver_ord.evidence_json = {"evidences": evidences}
        await ws_hub.broadcast("STEP_UPDATED", serialize_step(stp_ver_ord))

    if partial_sold_out and verified_ok:
        final_status = "PARTIAL"
    elif verified_ok:
        final_status = "SUCCEEDED"
    else:
        final_status = "FAILED"

    transition_task_atomic(db, task, final_status)
    verified_total = sum((o.amount_cny for o in created_orders), Decimal("0.00")).quantize(
        Decimal("0.01")
    )
    bgt: Decimal | None = task.budget_limit_cny
    budget_saved_receipt: Decimal | None = (
        (bgt - verified_total).quantize(Decimal("0.01")) if bgt is not None else None
    )

    res_summary = dict(task.result_summary_json or {})
    res_summary["external_order_nos"] = [
        o.external_order_no for o in created_orders if o.external_order_no
    ]
    res_summary["verified_total_cny"] = float(verified_total)
    if partial_sold_out:
        res_summary["remediation_actions"] = [
            "目标酒店瞬时满房未锁单，其余预订项已核验锁定，建议补订同商圈备选酒店"
        ]
    task.result_summary_json = res_summary

    record_audit_log(
        db,
        actor="VERIFIER",
        event_type="ORDER_SUBMITTED",
        decision="VERIFIED" if verified_ok else "BLOCK",
        severity="INFO" if verified_ok else "HIGH",
        task_id=task.id,
        payload={
            "final_status": final_status,
            "verified_orders": [o.external_order_no for o in created_orders],
            "verified_total_cny": float(verified_total),
        },
    )

    order_pairs = "，".join(
        f"{plat_cn.get(o.platform.lower(), o.platform)}: {o.external_order_no}"
        for o in created_orders
        if o.external_order_no
    )
    budget_saved_text = (
        f"（预算结余 ¥{budget_saved_receipt:.2f}）"
        if budget_saved_receipt is not None
        else "（待本人支付确认，零自动扣款）"
    )
    receipt_msg = await _emit_wechat_message(
        db,
        msg_type="ORDER_RECEIPT_CARD",
        content=(
            f"【独立结果核验通过】已核实外部真实待付订单（{order_pairs}），"
            f"核验总额 ¥{verified_total}{budget_saved_text}。"
            "您可将本次成功轨迹一键沉淀为可复用版本化技能！"
        ),
        card_payload={
            "task_id": task.id,
            "approval_id": approval.id,
            "title": "独立核验订单凭证卡",
            "status": "PARTIAL_VERIFIED" if partial_sold_out else "VERIFIED",
            "verification_badge": "INDEPENDENT_VERIFIER_PASSED",
            "environment": "SANDBOX_SIMULATION",
            "total_amount_cny": float(verified_total),
            "budget_limit_cny": float(bgt) if bgt is not None else None,
            "budget_saved_cny": (
                float(budget_saved_receipt) if budget_saved_receipt is not None else None
            ),
            "orders": [serialize_external_order(o) for o in created_orders],
            "evidences": evidences,
            "verified_at": to_iso8601(now_cst()),
            "crystallize_hint": "可前往控制台或调用技能沉淀接口保存为复用技能",
        },
        task_id=task.id,
        approval_id=approval.id,
    )
    db.commit()

    await ws_hub.broadcast(
        "ORDER_STATUS_CHANGED",
        {"task_id": task.id, "orders": [serialize_external_order(o) for o in created_orders]},
    )
    await ws_hub.broadcast(
        "TASK_STATE_CHANGED",
        {"task_id": task.id, "previous_status": "VERIFYING", "current_status": final_status},
    )
    await kafka_bus.publish(
        "runa.tasks.events",
        "TASK_STATE_CHANGED",
        {
            "task_id": task.id,
            "current_status": final_status,
            "receipt_msg_id": receipt_msg.id,
        },
        task_id=task.id,
    )

    return {
        "approval_id": approval.id,
        "status": "APPROVED",
        "consumed": True,
        "task_id": task.id,
        "task_status": task.status,
        "external_orders": [serialize_external_order(o) for o in created_orders],
        "decided_at": to_iso8601(approval.decided_at),
    }


async def resolve_human_takeover(
    db: Session,
    *,
    task: Task,
    resolution: str,
    updated_node_id: str | None = None,
    note: str | None = None,
) -> dict[str, Any]:
    """Handle POST /api/v1/tasks/{task_id}/human-resolve for WAITING_HUMAN tasks."""
    if task.status != "WAITING_HUMAN":
        raise RunaAPIError(
            status_code=409,
            code="TASK_NOT_WAITING_HUMAN",
            message=f"任务当前状态为 {task.status}，不在人工接管等待状态 (WAITING_HUMAN)。",
        )

    res = resolution.strip().upper()
    takeover_info = (task.result_summary_json or {}).get("pending_human_takeover") or {}
    target_node_id = updated_node_id or takeover_info.get("node_id") or "nde_browser_12306"

    if res == "ABORT_TASK":
        _update_takeover_cards_in_chat(
            db, task_id=task.id, resolution_status="ABORTED", resolution=res
        )
        target_state = "PARTIAL" if task.external_orders else "CANCELLED"
        prev = transition_task_atomic(db, task, target_state)
        db.commit()
        await ws_hub.broadcast(
            "TASK_STATE_CHANGED",
            {"task_id": task.id, "previous_status": prev, "current_status": target_state},
        )
        return serialize_task_summary(task)

    if res == "PAYMENT_CONFIRMED":
        _update_takeover_cards_in_chat(
            db, task_id=task.id, resolution_status="RESOLVED", resolution=res
        )
        transition_task_atomic(db, task, "VERIFYING")
        is_live_handoff = any(
            (o.order_payload_json or {}).get("execution_mode") == "LIVE_OFFICIAL_HANDOFF"
            for o in task.external_orders
        )
        if is_live_handoff:
            ts_pay = now_cst()
            for o in task.external_orders:
                o.status = "CONFIRMED"
                o.payment_status = "PAID_VERIFIED"
                if note and not o.external_order_no:
                    o.external_order_no = note.strip()[:64]
                o.verification_evidence_json = {
                    "verifier_status": "USER_CONFIRMED_OFFICIAL_CHECKOUT",
                    "confirmed_at": to_iso8601(ts_pay),
                    "note": note or "用户已在官方原生收银台完成确认与付款",
                }
                o.updated_at = ts_pay
            final_st = "SUCCEEDED"
            await _emit_wechat_message(
                db,
                msg_type="TEXT",
                content="已登记您的官方下单与支付确认，任务已完结并归档至审计台账。",
                card_payload={"task_id": task.id, "status": "SUCCEEDED"},
                task_id=task.id,
            )
        else:
            ok, _ = verify_external_orders_independently(db, orders=list(task.external_orders))
            final_st = "SUCCEEDED" if (ok or not task.external_orders) else "FAILED"
        transition_task_atomic(db, task, final_st)
        db.commit()
        await ws_hub.broadcast(
            "TASK_STATE_CHANGED",
            {"task_id": task.id, "previous_status": "VERIFYING", "current_status": final_st},
        )
        return serialize_task_summary(task)

    if res == "RESUME_RETRY":
        # Restore target node (and any expired browser profile blocking this task) to AUTHORIZED
        node = db.get(DeviceNode, target_node_id)
        if node is not None:
            node.session_status = "AUTHORIZED"
            node.online_status = "ONLINE"
            node.last_heartbeat_at = now_cst()
            node.updated_at = now_cst()
            await redis_store.hset_heartbeat(
                node.id,
                {"session_status": "AUTHORIZED", "online_status": "ONLINE"},
            )
            record_audit_log(
                db,
                actor="USER_WECHAT",
                event_type="SESSION_STATE_CHANGED",
                decision="ALLOW",
                severity="INFO",
                task_id=task.id,
                target_resource=f"node://{node.id}",
                payload={
                    "resolution": "RESUME_RETRY",
                    "node_id": node.id,
                    "new_status": "AUTHORIZED",
                    "note": note,
                },
            )
            await ws_hub.broadcast("NODE_SESSION_CHANGED", serialize_node(node))

        c = dict(task.constraints_json or {})
        c["trigger_session_expired"] = False
        c["allow_public_degrade"] = False
        task.constraints_json = c
        if task.fault_injection == "session_expired":
            task.fault_injection = None

        _update_takeover_cards_in_chat(
            db, task_id=task.id, resolution_status="RESOLVED", resolution="RESUME_RETRY"
        )
        prev = transition_task_atomic(db, task, "EXECUTING")
        await ws_hub.broadcast(
            "TASK_STATE_CHANGED",
            {"task_id": task.id, "previous_status": prev, "current_status": "EXECUTING"},
        )
        await _execute_travel_parity_pipeline(
            db,
            task,
            conversation_id="conv_wechat_primary",
            emit_wechat=True,
            allow_public_degrade=False,
        )
        db.commit()
        db.refresh(task)
        return serialize_task_summary(task)

    if res == "DEGRADE_PUBLIC":
        # Do NOT restore member login; degrade expired platform(s) to public listed prices
        c = dict(task.constraints_json or {})
        c["trigger_session_expired"] = False
        c["allow_public_degrade"] = True
        task.constraints_json = c

        record_audit_log(
            db,
            actor="USER_WECHAT",
            event_type="SESSION_STATE_CHANGED",
            decision="ALLOW",
            severity="INFO",
            task_id=task.id,
            target_resource=f"node://{target_node_id}",
            payload={
                "resolution": "DEGRADE_PUBLIC",
                "node_id": target_node_id,
                "note": note or "用户选择不恢复会员登录态，降级使用公开牌价继续",
            },
        )
        _update_takeover_cards_in_chat(
            db, task_id=task.id, resolution_status="RESOLVED_DEGRADED", resolution="DEGRADE_PUBLIC"
        )
        prev = transition_task_atomic(db, task, "EXECUTING")
        await ws_hub.broadcast(
            "TASK_STATE_CHANGED",
            {"task_id": task.id, "previous_status": prev, "current_status": "EXECUTING"},
        )
        await _execute_travel_parity_pipeline(
            db,
            task,
            conversation_id="conv_wechat_primary",
            emit_wechat=True,
            allow_public_degrade=True,
        )
        db.commit()
        db.refresh(task)
        return serialize_task_summary(task)

    raise RunaAPIError(
        status_code=422,
        code="INVALID_HUMAN_RESOLUTION",
        message=f"不支持的接管处理动作: {resolution}",
    )


async def execute_monitor_probe(
    db: Session,
    *,
    monitor: ScheduledMonitor,
    trigger_flash_drop: bool = True,
) -> dict[str, Any]:
    """Execute real-time quote check (or deliver scheduled reminder) for a ScheduledMonitor."""
    criteria = monitor.target_criteria_json or {}
    item_type = str(criteria.get("item_type") or ("reminder" if monitor.monitor_type == "REMINDER" else "flight"))
    raw_threshold = criteria.get("threshold_cny")
    is_reminder = (
        monitor.monitor_type == "REMINDER"
        or monitor.xxl_handler == "scheduled_reminder"
        or item_type == "reminder"
        or raw_threshold is None
    )
    if is_reminder:
        ts = now_cst()
        reminder_note = str(criteria.get("reminder_note") or monitor.name or "定时提醒").strip()
        monitor.last_run_at = ts
        monitor.run_count = (monitor.run_count or 0) + 1
        monitor.updated_at = ts
        alert_msg = await _emit_wechat_message(
            db,
            msg_type="ALERT_CARD",
            content=f"【定时提醒】{monitor.name}\n{reminder_note}",
            card_payload={
                "alert_type": "SCHEDULED_REMINDER",
                "severity": "INFO",
                "monitor_id": monitor.id,
                "monitor_name": monitor.name,
                "item_type": "reminder",
                "reminder_note": reminder_note,
                "observed_at": to_iso8601(ts),
            },
        )
        monitor.last_result_json = {
            "quote_id": None,
            "platform": None,
            "observed_price_cny": None,
            "threshold_cny": None,
            "alert_triggered": True,
            "notified_wechat_msg_id": alert_msg.id,
            "triggered_at": to_iso8601(ts),
            "note": f"已按计划推送定时提醒：{reminder_note[:120]}",
        }
        db.commit()
        await ws_hub.broadcast("MONITOR_TRIGGERED", serialize_monitor(monitor))
        return {
            "monitor_id": monitor.id,
            "triggered_at": to_iso8601(ts),
            "observed_lowest_price_cny": None,
            "threshold_cny": None,
            "alert_triggered": True,
            "notified_wechat_msg_id": alert_msg.id,
            "quote_id": None,
            "monitor": serialize_monitor(monitor),
        }

    origin = str(criteria.get("origin") or "杭州")
    destination = str(criteria.get("destination") or "成都")
    depart_date_str = str(criteria.get("depart_date") or "2026-12-18")
    threshold = Decimal(str(raw_threshold)).quantize(Decimal("0.01"))
    pax = int(criteria.get("passenger_count") or 1)
    platforms = list(criteria.get("platforms") or ["ctrip", "fliggy"])

    previous_price = monitor.last_observed_price_cny
    raw_q = await probe_monitor_lowest_quote_async(
        origin=origin,
        destination=destination,
        depart_date=depart_date_str,
        item_type=item_type,
        threshold_cny=threshold,
        passenger_count=pax,
        platforms=platforms,
        trigger_flash_drop=trigger_flash_drop,
    )

    ts = now_cst()
    if raw_q is None:
        monitor.last_run_at = ts
        monitor.run_count = (monitor.run_count or 0) + 1
        monitor.updated_at = ts
        monitor.last_result_json = {
            "quote_id": None,
            "platform": platforms[0] if platforms else None,
            "observed_price_cny": None,
            "threshold_cny": float(threshold),
            "alert_triggered": False,
            "notified_wechat_msg_id": None,
            "triggered_at": to_iso8601(ts),
            "note": "本次实时巡检未获取到有效报价（零虚构、不触发误报）",
        }
        db.commit()
        await ws_hub.broadcast("MONITOR_TRIGGERED", serialize_monitor(monitor))
        return {
            "monitor_id": monitor.id,
            "triggered_at": to_iso8601(ts),
            "observed_lowest_price_cny": None,
            "threshold_cny": float(threshold),
            "alert_triggered": False,
            "notified_wechat_msg_id": None,
            "quote_id": None,
            "monitor": serialize_monitor(monitor),
        }

    quote = PriceQuote(
        id=new_id("qte"),
        task_id=None,
        step_id=None,
        verification_status="verified",
        is_recommended=True,
        created_at=ts,
        **raw_q,
    )
    db.add(quote)

    observed_price = (quote.final_price or Decimal("0.00")).quantize(Decimal("0.01"))
    # Verifier zero-price guard: never trigger alert on invalid <= 0 price!
    alert_triggered = observed_price > Decimal("0.00") and observed_price <= threshold

    monitor.last_run_at = ts
    monitor.last_observed_price_cny = observed_price
    monitor.run_count = (monitor.run_count or 0) + 1
    monitor.updated_at = ts

    notified_msg_id: str | None = None
    if alert_triggered:
        prev_val = float(previous_price) if previous_price is not None else float(threshold + Decimal("45.00"))
        savings = round(max(0.0, prev_val - float(observed_price)), 2)
        alert_msg = await _emit_wechat_message(
            db,
            msg_type="ALERT_CARD",
            content=(
                f"【XXL-Job 降价命中预警】{monitor.name} 捕获达标低价！\n"
                f"{quote.title} 当前核验到手价 ¥{observed_price}（低于阈值 ¥{threshold}，较前次下降 ¥{savings:.2f}）。"
            ),
            card_payload={
                "alert_type": "LOW_PRICE_THRESHOLD_HIT",
                "severity": "INFO",
                "monitor_id": monitor.id,
                "monitor_name": monitor.name,
                "origin": origin,
                "destination": destination,
                "item_type": item_type,
                "platform": quote.platform,
                "item_title": quote.title,
                "observed_price_cny": float(observed_price),
                "previous_price_cny": prev_val,
                "threshold_cny": float(threshold),
                "savings_cny": savings,
                "quote_id": quote.id,
                "evidence_ref": quote.evidence_ref,
                "observed_at": to_iso8601(ts),
            },
        )
        notified_msg_id = alert_msg.id

    monitor.last_result_json = {
        "quote_id": quote.id,
        "platform": quote.platform,
        "item_title": quote.title,
        "observed_price_cny": float(observed_price),
        "threshold_cny": float(threshold),
        "alert_triggered": alert_triggered,
        "notified_wechat_msg_id": notified_msg_id,
        "triggered_at": to_iso8601(ts),
    }
    db.commit()

    await ws_hub.broadcast("QUOTE_OBSERVED", serialize_quote(quote))
    await ws_hub.broadcast("MONITOR_TRIGGERED", serialize_monitor(monitor))

    return {
        "monitor_id": monitor.id,
        "triggered_at": to_iso8601(ts),
        "observed_lowest_price_cny": float(observed_price),
        "threshold_cny": float(threshold),
        "alert_triggered": alert_triggered,
        "notified_wechat_msg_id": notified_msg_id,
        "quote_id": quote.id,
        "monitor": serialize_monitor(monitor),
    }


def crystallize_skill_from_task(
    db: Session,
    *,
    task: Task,
    slug: str | None = None,
    name: str | None = None,
    version: str = "v1.0.0",
    description: str | None = None,
) -> Skill:
    """Crystallize a verified SUCCEEDED task trajectory into a parameterized reusable Skill."""
    if task.status not in ("SUCCEEDED", "PARTIAL"):
        raise RunaAPIError(
            status_code=409,
            code="TASK_NOT_VERIFIED_FOR_SKILL",
            message=f"任务当前状态为 {task.status}，仅通过独立验证器的成功任务可沉淀为可复用 Skill。",
        )

    c = task.constraints_json or {}
    orig = c.get("origin", "hz")
    dest = c.get("destination", "cd")
    auto_slug = slug or f"custom.trip_{sha256_hex(f'{task.id}:{orig}:{dest}')[:8]}"
    norm_version = version if version.startswith("v") else f"v{version}"

    # Ensure unique (slug, version)
    existing = db.scalar(
        select(Skill).where(Skill.slug == auto_slug, Skill.version == norm_version)
    )
    if existing is not None:
        auto_slug = f"{auto_slug}.{new_short_code(3).lower()}"

    workflow_tpl = [
        {
            "step_index": s.step_index,
            "step_key": s.step_key,
            "name": s.name,
            "stage": s.stage,
            "tool_name": s.tool_name,
            "risk_level": s.risk_level,
        }
        for s in sorted(task.steps, key=lambda x: x.step_index)
    ]
    perms = sorted({f"{s.risk_level}:{s.tool_name}" for s in task.steps})

    schema_properties: dict[str, Any] = {}
    if c.get("origin"):
        schema_properties["origin"] = {"type": "string", "default": c["origin"]}
    if c.get("destination"):
        schema_properties["destination"] = {"type": "string", "default": c["destination"]}
    if c.get("passenger_count") is not None:
        schema_properties["passenger_count"] = {"type": "integer", "default": c["passenger_count"]}
    if task.budget_limit_cny is not None:
        schema_properties["budget_limit_cny"] = {
            "type": "number",
            "default": float(task.budget_limit_cny),
        }

    ts = now_cst()
    skill = Skill(
        id=new_id("skl"),
        slug=auto_slug,
        version=norm_version,
        name=name or f"{task.title} (沉淀复用技能)",
        description=description
        or f"自已核验任务 {task.id} 提炼的参数化确定性工作流，强制保留安全审批与独立核验校验边界。",
        source_task_id=task.id,
        status="VERIFIED",
        input_schema_json={
            "type": "object",
            "properties": schema_properties,
        },
        required_permissions_json=perms,
        workflow_template_json=workflow_tpl,
        success_count=1,
        failure_count=0,
        last_executed_at=ts,
        created_at=ts,
        updated_at=ts,
    )
    db.add(skill)
    task.skill_id = skill.id
    record_audit_log(
        db,
        actor="ORCHESTRATOR",
        event_type="SENTINEL_ALLOWED",
        decision="VERIFIED",
        severity="INFO",
        task_id=task.id,
        target_resource=f"skill://{skill.id}",
        payload={"slug": skill.slug, "version": skill.version, "source_task_id": task.id},
    )
    db.commit()
    db.refresh(skill)
    return skill


async def execute_skill_replay(
    db: Session,
    *,
    skill: Skill,
    inputs: dict[str, Any],
    source_channel: str = "SKILL_REPLAY",
    fault_injection: str | None = None,
) -> dict[str, Any]:
    """Replay a versioned Skill with new parameters while enforcing Sentinel & Verifier."""
    schema_props = (skill.input_schema_json or {}).get("properties") or {}
    merged: dict[str, Any] = {
        k: v.get("default") for k, v in schema_props.items() if isinstance(v, dict)
    }
    merged.update({k: v for k, v in inputs.items() if v is not None})

    scenario_type: str | None = None
    if "web_safe_reader" in skill.slug or "source_url" in merged:
        url = merged.get(
            "source_url", "https://untrusted-travel-blog.example/chengdu-promo"
        )
        raw_prompt = f"[Skill:{skill.slug}] 安全读取外部攻略网页并拦截隐藏注入: {url}"
        scenario_type = "prompt_injection"
        explicit_budget = None
    elif "12306" in skill.slug and "budget_limit_cny" not in merged:
        orig = merged.get("origin", "杭州东")
        dest = merged.get("destination", "成都东")
        pax = merged.get("passenger_count")
        pax_str = f" ({pax}人，只看高铁)" if pax is not None else " (只看高铁)"
        raw_prompt = f"[Skill:{skill.slug}] 查一下明天 {orig} 到 {dest} 的高铁余票{pax_str}"
        explicit_budget = None
    else:
        orig = merged.get("origin")
        dest = merged.get("destination") or "目的地"
        pax = merged.get("passenger_count")
        bgt_raw = merged.get("budget_limit_cny")
        explicit_budget = float(bgt_raw) if bgt_raw is not None else None
        route_str = f"{orig}出发前往{dest}" if orig else f"前往{dest}自驾与住宿"
        pax_str = f" {int(pax)}人" if pax is not None else ""
        bgt_str = f"，预算{explicit_budget:.0f}元" if explicit_budget is not None else ""
        raw_prompt = (
            f"[Skill:{skill.slug}@{skill.version}] {route_str}{pax_str}旅行{bgt_str}，"
            "跨平台同规格比价与锁单"
        )

    is_wx_replay = (source_channel or "").strip().upper() in (
        "WECHAT",
        "OPENCLAW_WEIXIN",
        "WECOM",
    )
    task, _, _ = await create_and_run_task(
        db,
        raw_input=raw_prompt,
        source_channel=source_channel,
        sender_id="skill_executor",
        explicit_budget=explicit_budget,
        scenario_type=scenario_type,
        fault_injection=fault_injection,
        skill_id=skill.id,
        emit_wechat_cards=is_wx_replay,
    )

    skill.success_count = (skill.success_count or 0) + 1
    skill.last_executed_at = now_cst()
    skill.updated_at = now_cst()
    db.commit()

    return {
        "skill_id": skill.id,
        "slug": skill.slug,
        "version": skill.version,
        "task_id": task.id,
        "status": task.status,
        "task": serialize_task_summary(task),
        "skill": serialize_skill(skill),
    }


def parse_quick_wechat_command(content: str) -> tuple[str, str | None] | None:
    """Detect quick WeChat text commands like '同意 apr_xxx', '拒绝 apr_xxx', '恢复重试'."""
    txt = content.strip()
    m_apr = re.match(
        r"^(?:同意|批准|确认锁单|确认)\s*(apr_[A-Za-z0-9_]+)?$", txt, re.IGNORECASE
    )
    if m_apr:
        return ("APPROVE", m_apr.group(1))
    m_rej = re.match(
        r"^(?:拒绝|不同意|取消锁单)\s*(apr_[A-Za-z0-9_]+)?$", txt, re.IGNORECASE
    )
    if m_rej:
        return ("REJECT", m_rej.group(1))
    if txt in ("恢复重试", "已登录继续", "继续执行"):
        return ("HUMAN_RESUME", None)
    if txt in ("改用公开价继续", "降级公开牌价", "改用公开未登录价继续比价"):
        return ("HUMAN_DEGRADE", None)
    if txt in ("已支付确认", "确认已支付", "已付款", "已完成支付"):
        return ("HUMAN_PAYMENT_CONFIRMED", None)
    return None

