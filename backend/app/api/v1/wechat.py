"""WeChat Message Timeline, Enterprise WeChat (WeCom) & OpenClaw-Weixin Gateway Endpoints (/api/v1/wechat/*)."""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import AsyncIterator
from typing import Any

import httpx
from fastapi import APIRouter, BackgroundTasks, Depends, Header, Query, Request, status
from fastapi.responses import PlainTextResponse, StreamingResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import runtime_config, settings
from app.core.accounts import (
    DEFAULT_OWNER_ACCOUNT_ID,
    ensure_default_owner_account,
    get_current_account,
    resolve_or_provision_channel_account,
    serialize_binding,
)
from app.core.memory import (
    execute_memory_command,
    get_memory_snapshot,
    parse_memory_command,
    reset_conversation_memory,
    upsert_user_memory,
)
from app.core.orchestrator import create_and_run_task
from app.core.sentinel import record_audit_log
from app.database import db_manager, get_db
from app.infra.kafka_bus import kafka_bus
from app.infra.redis_store import redis_store
from app.infra.wecom_client import WeComCryptoError, WeComInboundMessage, wecom_client
from app.infra.ws_hub import ws_hub
from app.models.entities import Account, ChatMessage, WeChatChannelBinding
from app.schemas.contracts import (
    MemorySaveRequest,
    OpenClawWebhookRequest,
    PairingActionRequest,
    RunaAPIError,
    WeChatSendMessageRequest,
    WeChatSlotCreateRequest,
    WeComConfigUpdateRequest,
    WeComTestPushRequest,
    serialize_chat_message,
    serialize_task_summary,
)
from app.utils import new_id, now_cst, to_iso8601

logger = logging.getLogger("runa.wechat")

router = APIRouter(prefix="/wechat", tags=["WeChat, WeCom & OpenClaw Gateway"])

_WECHAT_ENUM_LABELS: dict[str, str] = {
    "CTRIP": "携程旅行",
    "FLIGGY": "飞猪旅行",
    "MEITUAN": "美团酒店",
    "QUNAR": "去哪儿网",
    "WAITING_APPROVAL": "待本人审批",
    "WAITING_HUMAN": "待人工接管",
    "UNKNOWN_OUTCOME": "超时待对账",
    "SUCCEEDED": "已完成",
    "PARTIAL": "部分完成",
    "FAILED": "执行失败",
    "CANCELLED": "已取消",
    "APPROVED": "已批准",
    "REJECTED": "已驳回",
    "VERIFIED": "已独立核验",
    "CONFIRMED": "已确认锁单",
}


def _purify_wechat_reply_text(text: str) -> str:
    import re

    out = (
        text.replace("Independent Verifier 独立核验", "独立结果核验")
        .replace("Independent Verifier", "独立结果核验器")
        .replace("Open-Meteo", "官方气象源")
        .replace("Sentinel L3", "安全门禁三级")
        .replace("Sentinel", "安全护盾")
        .replace("版本化 Skill", "版本化技能")
    )
    for k, v in _WECHAT_ENUM_LABELS.items():
        out = re.sub(rf"\b{re.escape(k)}\b", v, out)
    return out


_PAIRING_STATE: dict[str, Any] = {
    "gateway_provider": "openclaw-weixin-bridge",
    "plugin_version": "2.4.10",
    "pairing_status": "CONNECTED",
    "bound_account": "wxid_runa_owner_01 (Runa个人主控号)",
    "qr_session_id": None,
    "qr_code_url": None,
    "long_connection_alive": True,
}


def _resolve_account_conversation(
    db: Session,
    current: Account,
    requested_conv_id: str | None,
) -> str:
    """Resolve an authorized conversation_id for the current account (prevents cross-account reads)."""
    req_c = (requested_conv_id or "").strip()
    if not req_c:
        return current.default_conversation_id
    if current.role == "OWNER":
        return req_c
    if req_c == current.default_conversation_id:
        return req_c
    # Allow accessing any conversation belonging to one of this account's own bound WeChat slots
    own_slot = db.scalar(
        select(WeChatChannelBinding).where(
            WeChatChannelBinding.account_id == current.id,
            WeChatChannelBinding.conversation_id == req_c,
        )
    )
    if own_slot is not None:
        return req_c
    return current.default_conversation_id


def _resolve_account_sender(current: Account, requested_sender: str | None) -> str:
    req_s = (requested_sender or "").strip()
    if current.id == DEFAULT_OWNER_ACCOUNT_ID:
        return req_s or "wxid_runa_owner_01"
    return current.id


def _has_bound_channel_slot(
    db: Session,
    *,
    channel_type: str,
    external_user_id: str,
    slot_id: str | None = None,
) -> bool:
    if slot_id:
        slot = db.get(WeChatChannelBinding, slot_id)
        if slot is not None and slot.channel_type == channel_type:
            return True
    ext = (external_user_id or "").strip()
    if not ext:
        return False
    bound = db.scalar(
        select(WeChatChannelBinding).where(
            WeChatChannelBinding.channel_type == channel_type,
            WeChatChannelBinding.external_user_id == ext,
        )
    )
    return bound is not None


@router.get("/messages")
async def list_wechat_messages(
    conversation_id: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    include_process_cards: bool = Query(default=False),
    current: Account = Depends(get_current_account),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    conv_id = _resolve_account_conversation(db, current, conversation_id)
    stmt = select(ChatMessage).where(ChatMessage.conversation_id == conv_id)
    if not include_process_cards:
        stmt = stmt.where(
            ChatMessage.msg_type.notin_(
                ["PROGRESS_CARD", "APPROVAL_CARD", "HUMAN_TAKEOVER_CARD"]
            )
        )
    stmt = stmt.order_by(ChatMessage.created_at.desc()).limit(limit)
    rows = list(db.scalars(stmt).all())
    rows.reverse()
    return [serialize_chat_message(m) for m in rows]


async def _handle_memory_command_if_matched(
    db: Session,
    *,
    text: str,
    conversation_id: str,
    sender_id: str,
    channel: str,
    account_id: str = DEFAULT_OWNER_ACCOUNT_ID,
    push_wecom: bool = False,
) -> tuple[str, ChatMessage] | None:
    cmd = parse_memory_command(text)
    if cmd is None:
        return None
    mem_user_key = account_id if (account_id and account_id != DEFAULT_OWNER_ACCOUNT_ID) else sender_id
    reply_text = execute_memory_command(
        db,
        cmd,
        conversation_id=conversation_id,
        sender_id=mem_user_key,
    )
    out = ChatMessage(
        id=new_id("msg"),
        account_id=account_id or DEFAULT_OWNER_ACCOUNT_ID,
        conversation_id=conversation_id,
        channel=channel,
        direction="OUTBOUND",
        sender_id="runa_agent",
        msg_type="MEMORY_NOTICE",
        content=reply_text,
        structured_card_json={"memory_action": cmd[0]},
        created_at=now_cst(),
    )
    db.add(out)
    db.commit()
    await ws_hub.broadcast("WECHAT_MESSAGE_NEW", serialize_chat_message(out))
    if push_wecom and runtime_config.wecom_enabled and wecom_client.is_push_configured:
        try:
            await wecom_client.send_text(reply_text, to_user=sender_id)
        except Exception as exc:
            logger.warning("WeCom memory reply push failed: %s", exc)
    return reply_text, out


@router.post("/messages", status_code=status.HTTP_201_CREATED)
async def post_wechat_message(
    req: WeChatSendMessageRequest,
    current: Account = Depends(get_current_account),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    conv_id = _resolve_account_conversation(db, current, req.conversation_id)
    eff_sender = _resolve_account_sender(current, req.sender_id)
    ts = now_cst()
    inbound = ChatMessage(
        id=new_id("msg"),
        account_id=current.id,
        conversation_id=conv_id,
        channel=req.channel,
        direction="INBOUND",
        sender_id=eff_sender,
        msg_type=req.msg_type,
        content=req.content,
        structured_card_json={},
        created_at=ts,
    )
    db.add(inbound)
    db.commit()

    await ws_hub.broadcast("WECHAT_MESSAGE_NEW", serialize_chat_message(inbound))
    await kafka_bus.publish(
        "runa.inbound.messages",
        "WECHAT_MESSAGE_RECEIVED",
        {
            "message_id": inbound.id,
            "account_id": current.id,
            "channel": req.channel,
            "sender_id": eff_sender,
            "msg_type": req.msg_type,
            "content": req.content,
            "received_at": to_iso8601(ts),
        },
        partition_key=eff_sender,
    )

    # Support explicit memory commands (新对话/清空记忆/查看记忆/记住.../忘记...)
    if not req.scenario_type and not req.fault_injection:
        mem_res = await _handle_memory_command_if_matched(
            db,
            text=req.content,
            conversation_id=conv_id,
            sender_id=eff_sender,
            channel=req.channel,
            account_id=current.id,
            push_wecom=False,
        )
        if mem_res is not None:
            reply_text, out_msg = mem_res
            return {
                "inbound_message": serialize_chat_message(inbound),
                "ack_message": None,
                "outbound_messages": [serialize_chat_message(out_msg)],
                "task_id": None,
                "task_status": "MEMORY_UPDATED",
                "reply_text": reply_text,
                "task": None,
            }

    # Direct end-to-end execution delivering final conclusion in WeChat
    task, ack_msg, outbound_msgs = await create_and_run_task(
        db,
        raw_input=req.content,
        source_channel=req.channel,
        sender_id=eff_sender,
        conversation_id=conv_id,
        account_id=current.id,
        inbound_message_id=inbound.id,
        scenario_type=req.scenario_type,
        fault_injection=req.fault_injection,
        emit_wechat_cards=True,
        direct_conclusion_mode=(False if req.fault_injection else True),
    )
    inbound.related_task_id = task.id
    db.commit()

    return {
        "inbound_message": serialize_chat_message(inbound),
        "ack_message": serialize_chat_message(ack_msg) if ack_msg else None,
        "outbound_messages": [serialize_chat_message(m) for m in outbound_msgs],
        "task_id": task.id,
        "task_status": task.status,
        "task": serialize_task_summary(task),
    }


def _sse_frame(event: str, payload: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"


_SSE_HEADERS: dict[str, str] = {
    "Cache-Control": "no-cache, no-transform",
    "Connection": "keep-alive",
    "X-Accel-Buffering": "no",
}


@router.post("/messages/stream")
async def stream_wechat_message(
    req: WeChatSendMessageRequest,
    current: Account = Depends(get_current_account),
    db: Session = Depends(get_db),
) -> StreamingResponse:
    """Native Server-Sent Events (SSE) streaming endpoint for WeChat dialog replies."""
    conv_id = _resolve_account_conversation(db, current, req.conversation_id)
    eff_sender = _resolve_account_sender(current, req.sender_id)
    acc_id = current.id

    async def _event_gen() -> AsyncIterator[str]:
        with db_manager.SessionLocal() as stream_db:
            ts = now_cst()
            inbound = ChatMessage(
                id=new_id("msg"),
                account_id=acc_id,
                conversation_id=conv_id,
                channel=req.channel,
                direction="INBOUND",
                sender_id=eff_sender,
                msg_type=req.msg_type,
                content=req.content,
                structured_card_json={},
                created_at=ts,
            )
            stream_db.add(inbound)
            stream_db.commit()

            inbound_serialized = serialize_chat_message(inbound)
            await ws_hub.broadcast("WECHAT_MESSAGE_NEW", inbound_serialized)
            yield _sse_frame("inbound", {"inbound_message": inbound_serialized})

            # Support explicit memory commands directly in SSE stream
            if not req.scenario_type and not req.fault_injection:
                mem_res = await _handle_memory_command_if_matched(
                    stream_db,
                    text=req.content,
                    conversation_id=conv_id,
                    sender_id=eff_sender,
                    channel=req.channel,
                    account_id=acc_id,
                    push_wecom=False,
                )
                if mem_res is not None:
                    reply_text, out_msg = mem_res
                    yield _sse_frame("delta", {"delta": reply_text, "accumulated": reply_text})
                    yield _sse_frame(
                        "done",
                        {
                            "inbound_message": serialize_chat_message(inbound),
                            "ack_message": None,
                            "outbound_messages": [serialize_chat_message(out_msg)],
                            "reply_text": reply_text,
                            "task_id": None,
                            "task_status": "MEMORY_UPDATED",
                            "task": None,
                        },
                    )
                    return

            delta_queue: asyncio.Queue[str] = asyncio.Queue()

            async def _on_delta(piece: str) -> None:
                if piece:
                    await delta_queue.put(piece)

            runner = asyncio.create_task(
                create_and_run_task(
                    stream_db,
                    raw_input=req.content,
                    source_channel=req.channel,
                    sender_id=eff_sender,
                    conversation_id=conv_id,
                    account_id=acc_id,
                    inbound_message_id=inbound.id,
                    scenario_type=req.scenario_type,
                    fault_injection=req.fault_injection,
                    emit_wechat_cards=True,
                    direct_conclusion_mode=(False if req.fault_injection else True),
                    on_stream_delta=_on_delta,
                )
            )

            accumulated = ""
            while not runner.done() or not delta_queue.empty():
                try:
                    piece = await asyncio.wait_for(delta_queue.get(), timeout=2.0)
                    accumulated += piece
                    yield _sse_frame("delta", {"delta": piece, "accumulated": accumulated})
                except asyncio.TimeoutError:
                    yield _sse_frame("ping", {"ts": to_iso8601(now_cst())})

            task, ack_msg, outbound_msgs = await runner
            inbound.related_task_id = task.id
            stream_db.commit()

            primary_msg = outbound_msgs[-1] if outbound_msgs else None
            final_reply = (
                primary_msg.content
                if primary_msg is not None
                else str((task.result_summary_json or {}).get("final_conclusion") or accumulated)
            )
            if not accumulated and final_reply:
                yield _sse_frame("delta", {"delta": final_reply, "accumulated": final_reply})

            yield _sse_frame(
                "done",
                {
                    "inbound_message": serialize_chat_message(inbound),
                    "ack_message": serialize_chat_message(ack_msg) if ack_msg else None,
                    "outbound_messages": [serialize_chat_message(m) for m in outbound_msgs],
                    "reply_text": final_reply,
                    "task_id": task.id,
                    "task_status": task.status,
                    "task": serialize_task_summary(task),
                },
            )

    return StreamingResponse(_event_gen(), media_type="text/event-stream", headers=_SSE_HEADERS)


@router.post("/openclaw/stream")
async def openclaw_weixin_stream(
    req: OpenClawWebhookRequest,
    x_openclaw_token: str | None = Header(default=None, alias="X-OpenClaw-Token"),
    db: Session = Depends(get_db),
) -> StreamingResponse:
    """Authenticated SSE stream for OpenClaw-Weixin bridge (drives typing keepalive & low-latency delivery)."""
    if settings.openclaw_webhook_token and (
        not x_openclaw_token or x_openclaw_token != settings.openclaw_webhook_token
    ):
        raise RunaAPIError(
            status_code=401,
            code="INVALID_OPENCLAW_SIGNATURE",
            message="OpenClaw-Weixin Webhook 鉴权签名缺失或不匹配。",
        )

    allowed_users = runtime_config.wechat_allowed_users_list
    if (
        allowed_users
        and req.from_wxid not in allowed_users
        and not _has_bound_channel_slot(
            db,
            channel_type="OPENCLAW_WEIXIN",
            external_user_id=req.from_wxid,
            slot_id=req.slot_id,
        )
    ):
        record_audit_log(
            db,
            actor="SENTINEL",
            event_type="SENTINEL_BLOCKED",
            decision="BLOCK",
            severity="WARN",
            target_resource="wechat://openclaw/stream",
            payload={"reason": "SENDER_NOT_IN_ALLOWLIST", "from_wxid": req.from_wxid},
        )
        db.commit()
        raise RunaAPIError(
            status_code=403,
            code="WECHAT_SENDER_NOT_ALLOWED",
            message="该微信发送者不在 Runa 主控白名单内，已拒绝执行。",
        )

    dedup_key = f"runa:wechat:dedup:{req.external_msg_id}"
    is_new = await redis_store.set_nx_ex(dedup_key, "1", 3600)
    existing_msg = db.scalar(
        select(ChatMessage).where(ChatMessage.external_msg_id == req.external_msg_id)
    )
    if not is_new or existing_msg is not None:
        existing_task_id = existing_msg.related_task_id if existing_msg else None

        async def _dedup_gen() -> AsyncIterator[str]:
            yield _sse_frame(
                "done",
                {"accepted": True, "deduplicated": True, "task_id": existing_task_id, "reply_text": ""},
            )

        return StreamingResponse(_dedup_gen(), media_type="text/event-stream", headers=_SSE_HEADERS)

    async def _oc_gen() -> AsyncIterator[str]:
        from app.infra.wechat_formatter import format_compact_wechat_card

        with db_manager.SessionLocal() as stream_db:
            acc, binding = resolve_or_provision_channel_account(
                stream_db,
                channel_type="OPENCLAW_WEIXIN",
                external_user_id=req.from_wxid,
                slot_id=req.slot_id,
            )
            conv_id = binding.conversation_id
            inbound = ChatMessage(
                id=new_id("msg"),
                account_id=acc.id,
                conversation_id=conv_id,
                channel="OPENCLAW_WEIXIN",
                direction="INBOUND",
                sender_id=req.from_wxid,
                msg_type="TEXT",
                content=req.text,
                external_msg_id=req.external_msg_id,
                created_at=now_cst(),
            )
            stream_db.add(inbound)
            stream_db.commit()
            await ws_hub.broadcast("WECHAT_MESSAGE_NEW", serialize_chat_message(inbound))

            if not req.fault_injection:
                mem_res = await _handle_memory_command_if_matched(
                    stream_db,
                    text=req.text,
                    conversation_id=conv_id,
                    sender_id=req.from_wxid,
                    channel="OPENCLAW_WEIXIN",
                    account_id=acc.id,
                    push_wecom=False,
                )
                if mem_res is not None:
                    reply_text, _ = mem_res
                    yield _sse_frame("delta", {"delta": reply_text, "accumulated": reply_text})
                    yield _sse_frame(
                        "done",
                        {
                            "accepted": True,
                            "deduplicated": False,
                            "account_id": acc.id,
                            "conversation_id": conv_id,
                            "task_id": None,
                            "task_status": "MEMORY_UPDATED",
                            "reply_text": reply_text,
                        },
                    )
                    return

            delta_queue: asyncio.Queue[str] = asyncio.Queue()

            async def _on_delta(piece: str) -> None:
                if piece:
                    await delta_queue.put(piece)

            runner = asyncio.create_task(
                create_and_run_task(
                    stream_db,
                    raw_input=req.text,
                    source_channel="OPENCLAW_WEIXIN",
                    sender_id=req.from_wxid,
                    conversation_id=conv_id,
                    account_id=acc.id,
                    inbound_message_id=inbound.id,
                    fault_injection=req.fault_injection,
                    emit_wechat_cards=True,
                    direct_conclusion_mode=(False if req.fault_injection else True),
                    on_stream_delta=_on_delta,
                )
            )

            accumulated = ""
            while not runner.done() or not delta_queue.empty():
                try:
                    piece = await asyncio.wait_for(delta_queue.get(), timeout=2.0)
                    accumulated += piece
                    yield _sse_frame("delta", {"delta": piece, "accumulated": accumulated})
                except asyncio.TimeoutError:
                    yield _sse_frame("ping", {"ts": to_iso8601(now_cst())})

            task, ack_msg, outbound_msgs = await runner
            inbound.related_task_id = task.id
            stream_db.commit()

            non_ack_msgs = [m for m in outbound_msgs if ack_msg is None or m.id != ack_msg.id]
            chosen_msgs = non_ack_msgs if non_ack_msgs else outbound_msgs
            quote_msg = next((m for m in chosen_msgs if m.msg_type == "QUOTE_CARD"), None)
            primary_msg = quote_msg or (chosen_msgs[-1] if chosen_msgs else None)

            if primary_msg is not None:
                reply_text = format_compact_wechat_card(
                    msg_type=primary_msg.msg_type,
                    fallback_content=primary_msg.content,
                    card_payload=primary_msg.structured_card_json,
                    task_id=task.id,
                    approval_payload=None,
                )
            else:
                reply_text = _purify_wechat_reply_text(
                    str((task.result_summary_json or {}).get("final_conclusion") or accumulated or f"已完成：{task.title}")
                )

            yield _sse_frame(
                "done",
                {
                    "accepted": True,
                    "deduplicated": False,
                    "account_id": acc.id,
                    "conversation_id": conv_id,
                    "task_id": task.id,
                    "task_status": task.status,
                    "reply_text": reply_text,
                    "deep_link_url": None,
                },
            )

    return StreamingResponse(_oc_gen(), media_type="text/event-stream", headers=_SSE_HEADERS)


@router.post("/openclaw/webhook")
async def openclaw_weixin_webhook(
    req: OpenClawWebhookRequest,
    x_openclaw_token: str | None = Header(default=None, alias="X-OpenClaw-Token"),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    # Strict token verification: never allow bypassing auth by omitting header
    if settings.openclaw_webhook_token and (
        not x_openclaw_token or x_openclaw_token != settings.openclaw_webhook_token
    ):
        raise RunaAPIError(
            status_code=401,
            code="INVALID_OPENCLAW_SIGNATURE",
            message="OpenClaw-Weixin Webhook 鉴权签名缺失或不匹配。",
        )

    allowed_users = runtime_config.wechat_allowed_users_list
    if (
        allowed_users
        and req.from_wxid not in allowed_users
        and not _has_bound_channel_slot(
            db,
            channel_type="OPENCLAW_WEIXIN",
            external_user_id=req.from_wxid,
            slot_id=req.slot_id,
        )
    ):
        record_audit_log(
            db,
            actor="SENTINEL",
            event_type="SENTINEL_BLOCKED",
            decision="BLOCK",
            severity="WARN",
            target_resource="wechat://openclaw/webhook",
            payload={"reason": "SENDER_NOT_IN_ALLOWLIST", "from_wxid": req.from_wxid},
        )
        db.commit()
        raise RunaAPIError(
            status_code=403,
            code="WECHAT_SENDER_NOT_ALLOWED",
            message="该微信发送者不在 Runa 主控白名单内，已拒绝执行。",
        )

    dedup_key = f"runa:wechat:dedup:{req.external_msg_id}"
    is_new = await redis_store.set_nx_ex(dedup_key, "1", 3600)
    existing_msg = db.scalar(
        select(ChatMessage).where(ChatMessage.external_msg_id == req.external_msg_id)
    )
    if not is_new or existing_msg is not None:
        return {
            "accepted": True,
            "deduplicated": True,
            "task_id": existing_msg.related_task_id if existing_msg else None,
        }

    acc, binding = resolve_or_provision_channel_account(
        db,
        channel_type="OPENCLAW_WEIXIN",
        external_user_id=req.from_wxid,
        slot_id=req.slot_id,
    )
    conv_id = binding.conversation_id

    inbound = ChatMessage(
        id=new_id("msg"),
        account_id=acc.id,
        conversation_id=conv_id,
        channel="OPENCLAW_WEIXIN",
        direction="INBOUND",
        sender_id=req.from_wxid,
        msg_type="TEXT",
        content=req.text,
        external_msg_id=req.external_msg_id,
        created_at=now_cst(),
    )
    db.add(inbound)
    db.commit()

    await ws_hub.broadcast("WECHAT_MESSAGE_NEW", serialize_chat_message(inbound))

    # Support explicit memory commands (新对话/清空记忆/查看记忆/记住.../忘记...)
    if not req.fault_injection:
        mem_res = await _handle_memory_command_if_matched(
            db,
            text=req.text,
            conversation_id=conv_id,
            sender_id=req.from_wxid,
            channel="OPENCLAW_WEIXIN",
            account_id=acc.id,
            push_wecom=False,
        )
        if mem_res is not None:
            reply_text, _ = mem_res
            return {
                "accepted": True,
                "deduplicated": False,
                "account_id": acc.id,
                "conversation_id": conv_id,
                "task_id": None,
                "task_status": "MEMORY_UPDATED",
                "reply_text": reply_text,
            }

    task, ack_msg, outbound_msgs = await create_and_run_task(
        db,
        raw_input=req.text,
        source_channel="OPENCLAW_WEIXIN",
        sender_id=req.from_wxid,
        conversation_id=conv_id,
        account_id=acc.id,
        inbound_message_id=inbound.id,
        fault_injection=req.fault_injection,
        emit_wechat_cards=True,
        direct_conclusion_mode=(False if req.fault_injection else True),
    )
    inbound.related_task_id = task.id
    db.commit()

    non_ack_msgs = [
        m for m in outbound_msgs if ack_msg is None or m.id != ack_msg.id
    ]
    chosen_msgs = non_ack_msgs if non_ack_msgs else outbound_msgs

    from app.infra.card_renderer import render_card_png
    from app.infra.wechat_formatter import (
        build_card_image_url,
        format_compact_wechat_card,
    )

    quote_msg = next((m for m in chosen_msgs if m.msg_type == "QUOTE_CARD"), None)
    primary_msg = quote_msg or (chosen_msgs[-1] if chosen_msgs else None)

    card_image_id: str | None = None
    card_image_url: str | None = None
    if primary_msg is not None:
        reply_text = format_compact_wechat_card(
            msg_type=primary_msg.msg_type,
            fallback_content=primary_msg.content,
            card_payload=primary_msg.structured_card_json,
            task_id=task.id,
            approval_payload=None,
        )
        rendered = await render_card_png(
            msg_type=primary_msg.msg_type,
            card_payload=primary_msg.structured_card_json,
            approval_payload=None,
        )
        if rendered is not None:
            card_image_id, _ = rendered
            card_image_url = build_card_image_url(card_image_id)
    else:
        reply_text = _purify_wechat_reply_text(
            str((task.result_summary_json or {}).get("final_conclusion") or f"已完成：{task.title}")
        )

    return {
        "accepted": True,
        "deduplicated": False,
        "task_id": task.id,
        "task_status": task.status,
        "reply_text": reply_text,
        "card_image_id": card_image_id,
        "card_image_url": card_image_url,
        "deep_link_url": None,
    }


@router.get("/cards/{card_id}.png")
async def get_rendered_wechat_card_png(card_id: str) -> Any:
    """Serve rendered 2x Retina mobile visual card PNG for WeChat / WeCom display."""
    import re
    from fastapi.responses import FileResponse
    from app.infra.card_renderer import CARD_STORAGE_DIR

    if not re.match(r"^crd_[A-Za-z0-9_]+$", card_id):
        raise RunaAPIError(status_code=400, code="INVALID_CARD_ID", message="非法的卡片标识")
    png_path = CARD_STORAGE_DIR / f"{card_id}.png"
    if not png_path.is_file():
        raise RunaAPIError(status_code=404, code="CARD_NOT_FOUND", message="卡片图片已过期或不存在")
    return FileResponse(str(png_path), media_type="image/png")


@router.get("/pairing")
async def get_wechat_pairing() -> dict[str, Any]:
    bridge_url = (settings.openclaw_bridge_url or "").strip().rstrip("/")
    if bridge_url:
        try:
            async with httpx.AsyncClient(timeout=8.0) as client:
                r = await client.get(f"{bridge_url}/status")
                if r.status_code == 200:
                    data = r.json()
                    if isinstance(data, dict):
                        return {
                            **_PAIRING_STATE,
                            **data,
                            "last_heartbeat_at": data.get("last_heartbeat_at")
                            or to_iso8601(now_cst()),
                        }
        except Exception:
            pass
    return {
        **_PAIRING_STATE,
        "last_heartbeat_at": to_iso8601(now_cst()),
    }


@router.post("/pairing")
async def manage_wechat_pairing(req: PairingActionRequest) -> dict[str, Any]:
    act = req.action.strip().upper()
    if act not in ("GENERATE_QR", "CONFIRM_PAIRING", "DISCONNECT"):
        raise RunaAPIError(
            status_code=422,
            code="INVALID_PAIRING_ACTION",
            message=f"不支持的配对操作: {req.action}",
        )

    bridge_url = (settings.openclaw_bridge_url or "").strip().rstrip("/")
    if bridge_url:
        try:
            async with httpx.AsyncClient(timeout=25.0) as client:
                r = await client.post(
                    f"{bridge_url}/action",
                    json={"action": act, "account_alias": req.account_alias},
                )
                if r.status_code == 200:
                    data = r.json()
                    if isinstance(data, dict):
                        return {
                            **_PAIRING_STATE,
                            **data,
                            "last_heartbeat_at": data.get("last_heartbeat_at")
                            or to_iso8601(now_cst()),
                        }
        except Exception:
            pass

    if act == "GENERATE_QR":
        qr_id = new_id("qrs")
        _PAIRING_STATE["pairing_status"] = "AWAITING_SCAN"
        _PAIRING_STATE["qr_session_id"] = qr_id
        _PAIRING_STATE["qr_code_url"] = f"openclaw://weixin-qr/{qr_id}"
        await redis_store.hset_heartbeat(
            f"pairing_{qr_id}",
            {"status": "AWAITING_SCAN", "alias": req.account_alias},
            ttl_seconds=300,
        )
    elif act == "CONFIRM_PAIRING":
        _PAIRING_STATE["pairing_status"] = "CONNECTED"
        _PAIRING_STATE["bound_account"] = f"{req.account_alias} (Runa个人主控号)"
        _PAIRING_STATE["qr_session_id"] = None
        _PAIRING_STATE["qr_code_url"] = None
        _PAIRING_STATE["long_connection_alive"] = True
    elif act == "DISCONNECT":
        _PAIRING_STATE["pairing_status"] = "DISCONNECTED"
        _PAIRING_STATE["bound_account"] = None
        _PAIRING_STATE["qr_session_id"] = None
        _PAIRING_STATE["qr_code_url"] = None
        _PAIRING_STATE["long_connection_alive"] = False

    return {
        **_PAIRING_STATE,
        "last_heartbeat_at": to_iso8601(now_cst()),
    }


# ---------------------------------------------------------------------------
# Route A: Official Enterprise WeChat (WeCom / 企业微信自建应用) Endpoints
# ---------------------------------------------------------------------------


async def _process_wecom_inbound_message(
    inbound_msg_id: str,
    wecom_msg: WeComInboundMessage,
    account_id: str,
    conversation_id: str,
) -> None:
    """Async background processor for decrypted WeCom messages (isolated per WeCom member account)."""
    try:
        with db_manager.session_scope() as db:
            inbound = db.get(ChatMessage, inbound_msg_id)
            text = (wecom_msg.content or "").strip()
            from_user = wecom_msg.from_user_name

            if not text:
                await wecom_client.send_text(
                    "请输入文本指令（例如“帮我查明天杭州去上海的高铁和亚朵酒店推荐”或“帮我规划跨年自驾行程与分段住宿”），我将直接为您返回完整执行结果。",
                    to_user=from_user,
                )
                return

            # 0. Explicit memory commands (新对话/清空记忆/查看记忆/记住.../忘记...)
            mem_res = await _handle_memory_command_if_matched(
                db,
                text=text,
                conversation_id=conversation_id,
                sender_id=from_user,
                channel="WECOM",
                account_id=account_id,
                push_wecom=True,
            )
            if mem_res is not None:
                return

            task, _, _ = await create_and_run_task(
                db,
                raw_input=text,
                source_channel="WECOM",
                sender_id=from_user,
                conversation_id=conversation_id,
                account_id=account_id,
                inbound_message_id=inbound_msg_id,
                emit_wechat_cards=True,
                direct_conclusion_mode=True,
            )
            if inbound is not None:
                inbound.related_task_id = task.id
                db.commit()
    except Exception as exc:
        logger.exception("Error processing WeCom inbound message %s: %s", wecom_msg.msg_id, exc)
        try:
            await wecom_client.send_text(
                f"执行请求时遇到异常，未能返回最终结论：{str(exc)[:200]}",
                to_user=wecom_msg.from_user_name,
            )
        except Exception:
            pass


@router.get("/wecom/callback", response_class=PlainTextResponse)
async def wecom_callback_verify(
    msg_signature: str = Query(...),
    timestamp: str = Query(...),
    nonce: str = Query(...),
    echostr: str = Query(...),
) -> PlainTextResponse:
    """Official WeCom GET callback verification endpoint (decrypts and echoes echostr)."""
    try:
        crypto = wecom_client.get_crypto()
        plaintext = crypto.decrypt(
            msg_signature=msg_signature,
            timestamp=timestamp,
            nonce=nonce,
            msg_encrypt=echostr,
        )
        return PlainTextResponse(content=plaintext, status_code=200)
    except WeComCryptoError as exc:
        raise RunaAPIError(
            status_code=403,
            code="WECOM_SIGNATURE_INVALID",
            message=str(exc),
        ) from exc


@router.post("/wecom/callback", response_class=PlainTextResponse)
async def wecom_callback_receive(
    request: Request,
    background_tasks: BackgroundTasks,
    msg_signature: str = Query(...),
    timestamp: str = Query(...),
    nonce: str = Query(...),
    db: Session = Depends(get_db),
) -> PlainTextResponse:
    """Official WeCom POST encrypted XML message callback (returns 'success' immediately)."""
    raw_body = (await request.body()).decode("utf-8", errors="ignore")
    try:
        crypto = wecom_client.get_crypto()
        wecom_msg = crypto.decrypt_xml_envelope(
            msg_signature=msg_signature,
            timestamp=timestamp,
            nonce=nonce,
            raw_xml=raw_body,
        )
    except WeComCryptoError as exc:
        raise RunaAPIError(
            status_code=403,
            code="WECOM_DECRYPT_FAILED",
            message=str(exc),
        ) from exc

    # Ignore non-message system events (e.g. enter_agent) gracefully
    if wecom_msg.msg_type == "event" and not wecom_msg.content:
        return PlainTextResponse(content="success", status_code=200)

    # Sender allowlist enforcement (also auto-allows explicitly bound multi-account WeCom members)
    if not wecom_client.is_user_allowed(wecom_msg.from_user_name) and not _has_bound_channel_slot(
        db,
        channel_type="WECOM",
        external_user_id=wecom_msg.from_user_name,
    ):
        record_audit_log(
            db,
            actor="SENTINEL",
            event_type="SENTINEL_BLOCKED",
            decision="BLOCK",
            severity="WARN",
            target_resource="wechat://wecom/callback",
            payload={
                "reason": "WECOM_SENDER_NOT_IN_ALLOWLIST",
                "from_user": wecom_msg.from_user_name,
            },
        )
        db.commit()
        return PlainTextResponse(content="success", status_code=200)

    # Redis + DB deduplication against WeCom 5s retry redeliveries
    dedup_key = f"runa:wecom:dedup:{wecom_msg.msg_id}"
    is_new = await redis_store.set_nx_ex(dedup_key, "1", 3600)
    existing_msg = db.scalar(
        select(ChatMessage).where(ChatMessage.external_msg_id == wecom_msg.msg_id)
    )
    if not is_new or existing_msg is not None:
        return PlainTextResponse(content="success", status_code=200)

    # Auto-record default target user if not explicitly configured yet
    if not runtime_config.wecom_default_to_user and wecom_msg.from_user_name:
        runtime_config.wecom_default_to_user = wecom_msg.from_user_name

    # Resolve or auto-provision isolated Account & conversation_id for this WeCom member
    acc, binding = resolve_or_provision_channel_account(
        db,
        channel_type="WECOM",
        external_user_id=wecom_msg.from_user_name,
    )
    conv_id = binding.conversation_id

    inbound = ChatMessage(
        id=new_id("msg"),
        account_id=acc.id,
        conversation_id=conv_id,
        channel="WECOM",
        direction="INBOUND",
        sender_id=wecom_msg.from_user_name,
        msg_type="TEXT",
        content=wecom_msg.content or f"[{wecom_msg.msg_type}]",
        external_msg_id=wecom_msg.msg_id,
        created_at=now_cst(),
    )
    db.add(inbound)
    db.commit()

    await ws_hub.broadcast("WECHAT_MESSAGE_NEW", serialize_chat_message(inbound))
    await kafka_bus.publish(
        "runa.inbound.messages",
        "WECOM_MESSAGE_RECEIVED",
        {
            "message_id": inbound.id,
            "account_id": acc.id,
            "conversation_id": conv_id,
            "external_msg_id": wecom_msg.msg_id,
            "sender_id": wecom_msg.from_user_name,
            "content": wecom_msg.content,
            "received_at": to_iso8601(now_cst()),
        },
        partition_key=wecom_msg.from_user_name,
    )

    background_tasks.add_task(
        _process_wecom_inbound_message, inbound.id, wecom_msg, acc.id, conv_id
    )
    return PlainTextResponse(content="success", status_code=200)


@router.get("/wecom/status")
async def get_wecom_status() -> dict[str, Any]:
    """Return masked Enterprise WeChat (WeCom) configuration and readiness status."""
    return {
        **runtime_config.to_wecom_public_dict(),
        "callback_path": "/api/v1/wechat/wecom/callback",
        "wechat_plugin_compatible": True,
        "checked_at": to_iso8601(now_cst()),
    }


@router.put("/wecom/config")
async def update_wecom_config(
    req: WeComConfigUpdateRequest,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Hot-update Enterprise WeChat (WeCom) parameters (secrets are strictly masked)."""
    updates = req.model_dump(exclude_none=True)
    runtime_config.update(updates)
    wecom_client.clear_token_cache()
    record_audit_log(
        db,
        actor="USER_WECHAT",
        event_type="SENTINEL_ALLOWED",
        decision="ALLOW",
        severity="INFO",
        target_resource="wechat://wecom/config",
        payload={
            "wecom_enabled": runtime_config.wecom_enabled,
            "wecom_corp_id": runtime_config.wecom_corp_id,
            "wecom_agent_id": runtime_config.wecom_agent_id,
            "wecom_callback_ready": wecom_client.is_callback_configured,
            "wecom_push_ready": wecom_client.is_push_configured,
        },
    )
    db.commit()
    return {
        **runtime_config.to_wecom_public_dict(),
        "callback_path": "/api/v1/wechat/wecom/callback",
    }


@router.post("/wecom/test-push")
async def test_wecom_push(req: WeComTestPushRequest) -> dict[str, Any]:
    """Send a live test message through WeCom API to verify personal WeChat receipt."""
    if not wecom_client.is_push_configured:
        raise RunaAPIError(
            status_code=400,
            code="WECOM_NOT_CONFIGURED",
            message="企业微信推送未启用或缺少 CorpID / AgentID / CorpSecret，请先保存配置。",
        )
    result = await wecom_client.send_text(req.message, to_user=req.to_user)
    if not result.get("sent"):
        raise RunaAPIError(
            status_code=502,
            code="WECOM_PUSH_FAILED",
            message=f"企业微信推送失败：{result.get('wecom_response') or result.get('reason')}",
            details=result,
        )
    return result


# ---------------------------------------------------------------------------
# Multi-Account WeChat / WeCom Channel Slot Management (/api/v1/wechat/slots)
# ---------------------------------------------------------------------------


@router.get("/slots")
async def list_wechat_slots(
    include_all: bool = Query(default=False, alias="all"),
    all_accounts: bool = Query(default=False),
    current: Account = Depends(get_current_account),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    """List OpenClaw personal WeChat slots and WeCom member bindings for the current account (or all for owner)."""
    ensure_default_owner_account(db)
    stmt = select(WeChatChannelBinding)
    if not (current.role == "OWNER" and (include_all or all_accounts)):
        stmt = stmt.where(WeChatChannelBinding.account_id == current.id)
    stmt = stmt.order_by(WeChatChannelBinding.created_at.asc())
    rows = list(db.scalars(stmt).all())

    acc_names = {
        a.id: a.display_name
        for a in db.scalars(select(Account)).all()
    }
    return [serialize_binding(b, account_name=acc_names.get(b.account_id)) for b in rows]


@router.post("/slots", status_code=status.HTTP_201_CREATED)
async def create_wechat_slot(
    req: WeChatSlotCreateRequest,
    current: Account = Depends(get_current_account),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Add a new personal WeChat (OpenClaw) QR slot or bind a WeCom member UserID to an account."""
    ensure_default_owner_account(db)
    ctype = req.channel_type.strip().upper()
    if ctype not in ("OPENCLAW_WEIXIN", "WECOM"):
        raise RunaAPIError(
            status_code=422,
            code="INVALID_CHANNEL_TYPE",
            message="channel_type 仅支持 OPENCLAW_WEIXIN 或 WECOM。",
        )

    target_account = current
    if req.account_id and req.account_id != current.id:
        if current.role != "OWNER":
            raise RunaAPIError(
                status_code=403,
                code="SLOT_BIND_FORBIDDEN",
                message="仅主控账号可为其他成员添加微信通道绑定。",
            )
        found = db.get(Account, req.account_id)
        if found is None:
            raise RunaAPIError(
                status_code=404,
                code="ACCOUNT_NOT_FOUND",
                message=f"未找到目标账号 {req.account_id}",
            )
        target_account = found

    slot_id = new_id("wcb")
    ext_uid = (req.external_user_id or "").strip() or (
        f"wx_slot_{slot_id[-8:]}" if ctype == "OPENCLAW_WEIXIN" else ""
    )
    if not ext_uid:
        raise RunaAPIError(
            status_code=422,
            code="MISSING_EXTERNAL_USER_ID",
            message="绑定企业微信成员时必须填写企业微信 UserID（如 ZhangSan）。",
        )

    dup = db.scalar(
        select(WeChatChannelBinding).where(
            WeChatChannelBinding.channel_type == ctype,
            WeChatChannelBinding.external_user_id == ext_uid,
        )
    )
    if dup is not None:
        raise RunaAPIError(
            status_code=409,
            code="CHANNEL_BINDING_EXISTS",
            message=f"该通道标识 ({ctype}:{ext_uid}) 已被绑定。",
        )

    ts = now_cst()
    conv_id = (
        f"conv_slot_{slot_id[-8:]}"
        if req.isolated_conversation
        else target_account.default_conversation_id
    )
    binding = WeChatChannelBinding(
        id=slot_id,
        account_id=target_account.id,
        channel_type=ctype,
        external_user_id=ext_uid,
        slot_label=req.slot_label.strip()[:120],
        bridge_url=(req.bridge_url or "").strip() or None,
        pairing_status="CONNECTED" if ctype == "WECOM" else "DISCONNECTED",
        bound_account=ext_uid if ctype == "WECOM" else None,
        conversation_id=conv_id,
        last_heartbeat_at=ts,
        created_at=ts,
        updated_at=ts,
    )
    db.add(binding)
    db.commit()
    return serialize_binding(binding, account_name=target_account.display_name)


@router.post("/slots/{slot_id}/pairing")
async def pair_wechat_slot(
    slot_id: str,
    req: PairingActionRequest,
    current: Account = Depends(get_current_account),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Generate QR, confirm pairing, or disconnect for a specific multi-account OpenClaw WeChat slot."""
    slot = db.get(WeChatChannelBinding, slot_id)
    if slot is None:
        raise RunaAPIError(
            status_code=404,
            code="WECHAT_SLOT_NOT_FOUND",
            message=f"未找到微信通道槽位 {slot_id}",
        )
    if current.role != "OWNER" and slot.account_id != current.id:
        raise RunaAPIError(
            status_code=403,
            code="WECHAT_SLOT_FORBIDDEN",
            message="无权操作其他账号的微信通道槽位。",
        )

    act = req.action.strip().upper()
    if act not in ("GENERATE_QR", "CONFIRM_PAIRING", "DISCONNECT"):
        raise RunaAPIError(
            status_code=422,
            code="INVALID_PAIRING_ACTION",
            message=f"不支持的配对操作: {req.action}",
        )

    bridge_url = (slot.bridge_url or settings.openclaw_bridge_url or "").strip().rstrip("/")
    ts = now_cst()
    if bridge_url:
        try:
            async with httpx.AsyncClient(timeout=20.0) as client:
                r = await client.post(
                    f"{bridge_url}/action",
                    json={
                        "action": act,
                        "account_alias": req.account_alias or slot.slot_label,
                        "slot_id": slot.id,
                        "account_id": slot.account_id,
                    },
                )
                if r.status_code == 200:
                    data = r.json()
                    if isinstance(data, dict):
                        slot.pairing_status = str(data.get("pairing_status") or slot.pairing_status)
                        if data.get("bound_account") is not None:
                            slot.bound_account = data.get("bound_account")
                        if data.get("qr_session_id") is not None:
                            slot.qr_session_id = data.get("qr_session_id")
                        if data.get("qr_code_url") is not None:
                            slot.qr_code_url = data.get("qr_code_url")
                        if data.get("qr_image_data_url") is not None:
                            slot.qr_image_data_url = data.get("qr_image_data_url")
                        slot.last_heartbeat_at = ts
                        slot.updated_at = ts
                        db.commit()
                        acc = db.get(Account, slot.account_id)
                        return serialize_binding(slot, account_name=acc.display_name if acc else None)
        except Exception as exc:
            logger.debug("Slot %s bridge call skipped (%s); using local QR state", slot_id, exc)

    if act == "GENERATE_QR":
        qr_id = new_id("qrs")
        slot.pairing_status = "AWAITING_SCAN"
        slot.qr_session_id = qr_id
        slot.qr_code_url = f"openclaw://weixin-qr/{slot.id}/{qr_id}"
        slot.qr_image_data_url = None
        await redis_store.hset_heartbeat(
            f"pairing_{slot.id}_{qr_id}",
            {"status": "AWAITING_SCAN", "slot_id": slot.id, "account_id": slot.account_id},
            ttl_seconds=300,
        )
    elif act == "CONFIRM_PAIRING":
        alias = (req.account_alias or slot.slot_label).strip()
        slot.pairing_status = "CONNECTED"
        slot.bound_account = f"{alias} ({slot.slot_label})"
        slot.qr_session_id = None
        slot.qr_code_url = None
        slot.qr_image_data_url = None
    elif act == "DISCONNECT":
        slot.pairing_status = "DISCONNECTED"
        slot.bound_account = None
        slot.qr_session_id = None
        slot.qr_code_url = None
        slot.qr_image_data_url = None

    slot.last_heartbeat_at = ts
    slot.updated_at = ts
    db.commit()
    acc = db.get(Account, slot.account_id)
    return serialize_binding(slot, account_name=acc.display_name if acc else None)


@router.delete("/slots/{slot_id}")
async def delete_wechat_slot(
    slot_id: str,
    current: Account = Depends(get_current_account),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Delete a WeChat / WeCom channel binding slot."""
    if slot_id == "wcb_owner_primary":
        raise RunaAPIError(
            status_code=400,
            code="CANNOT_DELETE_PRIMARY_SLOT",
            message="默认主控微信槽位不可删除（可点击断开连接）。",
        )
    slot = db.get(WeChatChannelBinding, slot_id)
    if slot is None:
        raise RunaAPIError(
            status_code=404,
            code="WECHAT_SLOT_NOT_FOUND",
            message=f"未找到微信通道槽位 {slot_id}",
        )
    if current.role != "OWNER" and slot.account_id != current.id:
        raise RunaAPIError(
            status_code=403,
            code="WECHAT_SLOT_FORBIDDEN",
            message="无权删除其他账号的微信通道槽位。",
        )
    db.delete(slot)
    db.commit()
    return {"deleted": True, "slot_id": slot_id}


# ---------------------------------------------------------------------------
# Context Memory Management Endpoints (/api/v1/wechat/memory)
# ---------------------------------------------------------------------------


@router.get("/memory")
async def get_wechat_memory(
    conversation_id: str | None = Query(default=None),
    sender_id: str | None = Query(default=None),
    current: Account = Depends(get_current_account),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Return active short-term context turn count and saved long-term preferences for the active account."""
    conv_id = _resolve_account_conversation(db, current, conversation_id)
    eff_user = _resolve_account_sender(current, sender_id)
    return get_memory_snapshot(
        db,
        conversation_id=conv_id,
        sender_id=eff_user,
    )


@router.post("/memory", status_code=status.HTTP_201_CREATED)
async def save_wechat_memory(
    req: MemorySaveRequest,
    current: Account = Depends(get_current_account),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Persist a long-term user preference or fact memory for the active account."""
    conv_id = _resolve_account_conversation(db, current, req.conversation_id)
    eff_user = _resolve_account_sender(current, req.sender_id)
    row = upsert_user_memory(
        db,
        sender_id=eff_user,
        conversation_id=conv_id,
        content=req.content,
        memory_key=req.memory_key,
        category=req.category if req.category in ("PREFERENCE", "FACT") else "PREFERENCE",
        source_text=req.content,
    )
    return {
        "id": row.id,
        "key": row.memory_key,
        "category": row.category,
        "content": row.content,
        "updated_at": to_iso8601(row.updated_at),
    }


@router.delete("/memory")
async def clear_wechat_memory(
    conversation_id: str | None = Query(default=None),
    sender_id: str | None = Query(default=None),
    include_preferences: bool = Query(default=False),
    current: Account = Depends(get_current_account),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Reset short-term conversation context (non-destructive) and optionally clear preferences."""
    conv_id = _resolve_account_conversation(db, current, conversation_id)
    eff_user = _resolve_account_sender(current, sender_id)
    return reset_conversation_memory(
        db,
        conversation_id=conv_id,
        sender_id=eff_user,
        include_preferences=include_preferences,
    )


