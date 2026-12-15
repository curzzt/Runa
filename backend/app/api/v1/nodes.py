"""Device & Isolated Browser Session Profile Nodes Endpoints (/api/v1/nodes/*)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Depends, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.accounts import get_current_account
from app.core.sentinel import record_audit_log
from app.database import get_db
from app.infra.redis_store import redis_store
from app.infra.ws_hub import ws_hub
from app.models.entities import Account, DeviceNode
from app.schemas.contracts import (
    DeviceNodeCreateRequest,
    NodeToggleSessionRequest,
    RunaAPIError,
    serialize_node,
)
from app.utils import new_id, now_cst

router = APIRouter(prefix="/nodes", tags=["Device & Browser Profile Nodes"])


@router.get("")
async def list_nodes(db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    stmt = select(DeviceNode).order_by(DeviceNode.node_type.asc(), DeviceNode.id.asc())
    nodes = list(db.scalars(stmt).all())
    return [serialize_node(n) for n in nodes]


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_node(
    req: DeviceNodeCreateRequest,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    ts = now_cst()
    node_id = req.id or new_id("nde")
    profile_uri = req.profile_uri or f"profile://chromium-isolated/{req.platform}-{node_id[-6:]}"
    node = DeviceNode(
        id=node_id,
        name=req.name,
        node_type=req.node_type,
        platform=req.platform,
        profile_uri=profile_uri,
        tailscale_ip=req.tailscale_ip,
        latency_ms=req.latency_ms,
        online_status="ONLINE",
        session_status="AUTHORIZED",
        platform_scopes=req.platform_scopes or [req.platform],
        capabilities=req.capabilities,
        isolation_profile=profile_uri,
        account_hint=req.account_hint,
        last_heartbeat_at=ts,
        created_at=ts,
        updated_at=ts,
    )
    db.add(node)
    db.commit()
    db.refresh(node)
    await ws_hub.broadcast("NODE_SESSION_CHANGED", serialize_node(node))
    return serialize_node(node)


async def _apply_node_session_change(
    db: Session,
    node: DeviceNode,
    req: NodeToggleSessionRequest,
) -> dict[str, Any]:
    prev_status = node.session_status

    if req.session_status:
        new_status = req.session_status.strip().upper()
    elif req.action:
        act = req.action.strip().upper()
        mapping = {
            "AUTHORIZE": "AUTHORIZED",
            "AUTHORIZED": "AUTHORIZED",
            "EXPIRE_SESSION": "EXPIRED",
            "EXPIRE": "EXPIRED",
            "EXPIRED": "EXPIRED",
            "TRIGGER_CAPTCHA_LOCK": "LOCKED_CAPTCHA",
            "LOCKED_CAPTCHA": "LOCKED_CAPTCHA",
            "REVOKE": "REVOKED",
            "REVOKED": "REVOKED",
            "OFFLINE": "OFFLINE",
            "TOGGLE": "EXPIRED" if node.session_status == "AUTHORIZED" else "AUTHORIZED",
        }
        new_status = mapping.get(act, "AUTHORIZED")
    else:
        new_status = "EXPIRED" if node.session_status == "AUTHORIZED" else "AUTHORIZED"

    if new_status not in ("AUTHORIZED", "EXPIRED", "LOCKED_CAPTCHA", "REVOKED", "OFFLINE"):
        raise RunaAPIError(
            status_code=422,
            code="INVALID_NODE_SESSION_STATUS",
            message=f"不支持的会话状态: {new_status}",
        )

    ts = now_cst()
    node.session_status = new_status
    if req.online_status:
        node.online_status = req.online_status.strip().upper()
    elif new_status == "OFFLINE":
        node.online_status = "OFFLINE"
    else:
        node.online_status = "ONLINE"

    if req.platform_scopes is not None:
        node.platform_scopes = req.platform_scopes

    node.last_heartbeat_at = ts
    node.updated_at = ts

    record_audit_log(
        db,
        actor="USER_WECHAT",
        event_type="SESSION_STATE_CHANGED",
        decision="ALLOW" if new_status == "AUTHORIZED" else "REQUIRE_HUMAN",
        severity="INFO" if new_status == "AUTHORIZED" else "WARN",
        target_resource=f"node://{node.id}",
        payload={
            "node_id": node.id,
            "platform": node.platform,
            "previous_status": prev_status,
            "new_status": new_status,
            "reason": req.reason or "手动切换节点隔离会话授权态",
        },
    )
    db.commit()
    db.refresh(node)

    await redis_store.hset_heartbeat(
        node.id,
        {
            "session_status": node.session_status,
            "online_status": node.online_status,
            "platform": node.platform,
        },
    )
    serialized = serialize_node(node)
    await ws_hub.broadcast("NODE_SESSION_CHANGED", serialized)
    return serialized


@router.post("/{node_id}/toggle-session")
async def toggle_node_session(
    node_id: str,
    req: NodeToggleSessionRequest = Body(default_factory=NodeToggleSessionRequest),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    node = db.get(DeviceNode, node_id)
    if node is None:
        raise RunaAPIError(
            status_code=404,
            code="NODE_NOT_FOUND",
            message=f"未找到执行节点 {node_id}",
        )
    return await _apply_node_session_change(db, node, req)


@router.put("/{node_id}")
async def update_node(
    node_id: str,
    req: NodeToggleSessionRequest,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    node = db.get(DeviceNode, node_id)
    if node is None:
        raise RunaAPIError(
            status_code=404,
            code="NODE_NOT_FOUND",
            message=f"未找到执行节点 {node_id}",
        )
    return await _apply_node_session_change(db, node, req)


@router.post("/{node_id}/check-live-session")
async def check_node_live_session(
    node_id: str,
    current: Account = Depends(get_current_account),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Probe the real isolated Playwright profile on disk for the active account."""
    from app.executors.browser_pool import check_platform_live_session

    node = db.get(DeviceNode, node_id)
    if node is None:
        raise RunaAPIError(
            status_code=404,
            code="NODE_NOT_FOUND",
            message=f"未找到执行节点 {node_id}",
        )

    probe = await check_platform_live_session(node.platform, account_id=current.id)
    ts = now_cst()
    node.session_status = probe["session_status"]
    node.online_status = "ONLINE"
    node.last_heartbeat_at = ts
    node.updated_at = ts
    meta = dict(node.metadata_json or {})
    meta["profile_initialized"] = probe["profile_initialized"]
    meta["profile_dir"] = probe["profile_dir"]
    meta["last_probe_message"] = probe["message"]
    node.metadata_json = meta

    record_audit_log(
        db,
        actor="EXECUTOR",
        event_type="SESSION_STATE_CHANGED",
        decision="ALLOW" if node.session_status == "AUTHORIZED" else "REQUIRE_HUMAN",
        severity="INFO" if node.session_status == "AUTHORIZED" else "WARN",
        target_resource=f"node://{node.id}",
        payload=probe,
    )
    db.commit()
    db.refresh(node)
    serialized = serialize_node(node)
    await ws_hub.broadcast("NODE_SESSION_CHANGED", serialized)
    return {"node": serialized, "probe": probe}

