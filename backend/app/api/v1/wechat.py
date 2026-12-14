"""WeChat Message Timeline & OpenClaw-Weixin Bridge Endpoints (/api/v1/wechat/*)."""

from __future__ import annotations

from typing import Any

import httpx
from fastapi import APIRouter, Depends, Header, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.core.orchestrator import (
    create_and_run_task,
    handle_approval_decision,
    parse_quick_wechat_command,
    resolve_human_takeover,
)
from app.database import get_db
from app.infra.kafka_bus import kafka_bus
from app.infra.redis_store import redis_store
from app.infra.ws_hub import ws_hub
from app.models.entities import Approval, ChatMessage, Task
from app.schemas.contracts import (
    OpenClawWebhookRequest,
    PairingActionRequest,
    RunaAPIError,
    WeChatSendMessageRequest,
    serialize_chat_message,
    serialize_task_summary,
)
from app.utils import new_id, now_cst, to_iso8601

router = APIRouter(prefix="/wechat", tags=["WeChat & OpenClaw Gateway"])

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


@router.get("/messages")
async def list_wechat_messages(
    conversation_id: str = Query(default="conv_wechat_primary"),
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    stmt = (
        select(ChatMessage)
        .where(ChatMessage.conversation_id == conversation_id)
        .order_by(ChatMessage.created_at.desc())
        .limit(limit)
    )
    rows = list(db.scalars(stmt).all())
    rows.reverse()
    return [serialize_chat_message(m) for m in rows]


@router.post("/messages", status_code=status.HTTP_201_CREATED)
async def post_wechat_message(
    req: WeChatSendMessageRequest,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    ts = now_cst()
    inbound = ChatMessage(
        id=new_id("msg"),
        conversation_id=req.conversation_id,
        channel=req.channel,
        direction="INBOUND",
        sender_id=req.sender_id,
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
            "channel": req.channel,
            "sender_id": req.sender_id,
            "msg_type": req.msg_type,
            "content": req.content,
            "received_at": to_iso8601(ts),
        },
        partition_key=req.sender_id,
    )

    # Support quick text approval/human-resolve commands directly inside WeChat chat
    quick = parse_quick_wechat_command(req.content)
    if quick is not None and not req.scenario_type and not req.fault_injection:
        cmd_kind, explicit_apr_id = quick
        if cmd_kind in ("APPROVE", "REJECT"):
            apr: Approval | None = None
            if explicit_apr_id:
                apr = db.get(Approval, explicit_apr_id)
            else:
                apr = db.scalar(
                    select(Approval)
                    .where(Approval.status == "PENDING")
                    .order_by(Approval.created_at.desc())
                )
            if apr is not None:
                inbound.related_task_id = apr.task_id
                inbound.related_approval_id = apr.id
                db.commit()
                res = await handle_approval_decision(
                    db,
                    approval=apr,
                    decision=cmd_kind,
                    expected_params_hash=apr.params_hash,
                    approval_nonce=apr.approval_nonce,
                    decision_channel="WECHAT",
                    decision_by=req.sender_id,
                )
                task = db.get(Task, apr.task_id)
                return {
                    "inbound_message": serialize_chat_message(inbound),
                    "ack_message": None,
                    "task_id": apr.task_id,
                    "task_status": res["task_status"],
                    "approval_result": res,
                    "task": serialize_task_summary(task) if task else None,
                }

        if cmd_kind in ("HUMAN_RESUME", "HUMAN_DEGRADE"):
            waiting_task = db.scalar(
                select(Task)
                .where(Task.status == "WAITING_HUMAN")
                .order_by(Task.updated_at.desc())
            )
            if waiting_task is not None:
                inbound.related_task_id = waiting_task.id
                db.commit()
                resolution = (
                    "RESUME_RETRY" if cmd_kind == "HUMAN_RESUME" else "DEGRADE_PUBLIC"
                )
                t_summary = await resolve_human_takeover(
                    db, task=waiting_task, resolution=resolution
                )
                return {
                    "inbound_message": serialize_chat_message(inbound),
                    "ack_message": None,
                    "task_id": waiting_task.id,
                    "task_status": t_summary["status"],
                    "task": t_summary,
                }

    # Standard natural-language goal execution
    task, ack_msg, outbound_msgs = await create_and_run_task(
        db,
        raw_input=req.content,
        source_channel=req.channel,
        sender_id=req.sender_id,
        conversation_id=req.conversation_id,
        scenario_type=req.scenario_type,
        fault_injection=req.fault_injection,
        emit_wechat_cards=True,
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


@router.post("/openclaw/webhook")
async def openclaw_weixin_webhook(
    req: OpenClawWebhookRequest,
    x_openclaw_token: str | None = Header(default=None, alias="X-OpenClaw-Token"),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    if (
        x_openclaw_token is not None
        and settings.openclaw_webhook_token
        and x_openclaw_token != settings.openclaw_webhook_token
    ):
        raise RunaAPIError(
            status_code=401,
            code="INVALID_OPENCLAW_SIGNATURE",
            message="OpenClaw-Weixin Webhook 鉴权签名不匹配。",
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

    inbound = ChatMessage(
        id=new_id("msg"),
        conversation_id="conv_wechat_primary",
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

    # Support quick WeChat text commands (同意/批准/拒绝/恢复重试/改用公开价继续) from real OpenClaw WeChat
    quick = parse_quick_wechat_command(req.text)
    if quick is not None and not req.fault_injection:
        cmd_kind, explicit_apr_id = quick
        if cmd_kind in ("APPROVE", "REJECT"):
            apr = (
                db.get(Approval, explicit_apr_id)
                if explicit_apr_id
                else db.scalar(
                    select(Approval)
                    .where(Approval.status == "PENDING")
                    .order_by(Approval.created_at.desc())
                )
            )
            if apr is not None:
                inbound.related_task_id = apr.task_id
                inbound.related_approval_id = apr.id
                db.commit()
                res = await handle_approval_decision(
                    db,
                    approval=apr,
                    decision=cmd_kind,
                    expected_params_hash=apr.params_hash,
                    approval_nonce=apr.approval_nonce,
                    decision_channel="WECHAT",
                    decision_by=req.from_wxid,
                )
                recent_out = list(
                    db.scalars(
                        select(ChatMessage)
                        .where(
                            ChatMessage.related_task_id == apr.task_id,
                            ChatMessage.direction == "OUTBOUND",
                        )
                        .order_by(ChatMessage.created_at.desc())
                        .limit(1)
                    ).all()
                )
                reply_text = _purify_wechat_reply_text(
                    recent_out[0].content
                    if recent_out
                    else f"已完成审批处理，当前任务状态：{res['task_status']}"
                )
                return {
                    "accepted": True,
                    "deduplicated": False,
                    "task_id": apr.task_id,
                    "task_status": res["task_status"],
                    "reply_text": reply_text,
                }

        if cmd_kind in ("HUMAN_RESUME", "HUMAN_DEGRADE"):
            waiting_task = db.scalar(
                select(Task)
                .where(Task.status == "WAITING_HUMAN")
                .order_by(Task.updated_at.desc())
            )
            if waiting_task is not None:
                inbound.related_task_id = waiting_task.id
                db.commit()
                resolution = (
                    "RESUME_RETRY" if cmd_kind == "HUMAN_RESUME" else "DEGRADE_PUBLIC"
                )
                t_summary = await resolve_human_takeover(
                    db, task=waiting_task, resolution=resolution
                )
                recent_out = list(
                    db.scalars(
                        select(ChatMessage)
                        .where(
                            ChatMessage.related_task_id == waiting_task.id,
                            ChatMessage.direction == "OUTBOUND",
                        )
                        .order_by(ChatMessage.created_at.desc())
                        .limit(1)
                    ).all()
                )
                return {
                    "accepted": True,
                    "deduplicated": False,
                    "task_id": waiting_task.id,
                    "task_status": t_summary["status"],
                    "reply_text": _purify_wechat_reply_text(
                        recent_out[0].content
                        if recent_out
                        else "已完成人工协同恢复处理。"
                    ),
                }

    task, ack_msg, outbound_msgs = await create_and_run_task(
        db,
        raw_input=req.text,
        source_channel="OPENCLAW_WEIXIN",
        sender_id=req.from_wxid,
        fault_injection=req.fault_injection,
        emit_wechat_cards=True,
    )
    inbound.related_task_id = task.id
    db.commit()

    non_ack_msgs = [
        m for m in outbound_msgs if ack_msg is None or m.id != ack_msg.id
    ]
    chosen_msgs = non_ack_msgs if non_ack_msgs else outbound_msgs
    reply_segments = [m.content.strip() for m in chosen_msgs if m.content and m.content.strip()]
    if task.status == "WAITING_APPROVAL":
        reply_segments.append(
            "👉 请在微信直接回复「同意」批准锁单，或回复「拒绝」取消本次预订（您也可在 Runa 控制平面查看比价矩阵与审计详情）。"
        )
    elif task.status == "WAITING_HUMAN":
        reply_segments.append(
            "👉 您可以回复「恢复重试」继续执行，或回复「改用公开价继续」降级查询公开报价。"
        )
    reply_text = _purify_wechat_reply_text(
        "\n\n".join(reply_segments) if reply_segments else f"任务已受理：{task.title}"
    )

    return {
        "accepted": True,
        "deduplicated": False,
        "task_id": task.id,
        "task_status": task.status,
        "reply_text": reply_text,
    }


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
