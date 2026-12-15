"""Multi-Account Registration, Login, Profile, Switching & Channel Binding Endpoints (/api/v1/accounts/*)."""

from __future__ import annotations

import re
from typing import Any

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.accounts import (
    DEFAULT_OWNER_ACCOUNT_ID,
    ensure_default_owner_account,
    get_current_account,
    hash_password,
    issue_session_token,
    resolve_account_soul,
    serialize_account,
    serialize_binding,
    verify_password,
)
from app.core.memory import get_memory_snapshot
from app.core.sentinel import record_audit_log
from app.database import get_db
from app.executors.browser_pool import playwright_availability
from app.models.entities import Account, WeChatChannelBinding
from app.schemas.contracts import (
    AccountLoginRequest,
    AccountRegisterRequest,
    RunaAPIError,
)
from app.utils import new_id, now_cst

router = APIRouter(prefix="/accounts", tags=["Multi-Account & Identity"])

_USERNAME_RE = re.compile(r"^[a-zA-Z0-9_\-\u4e00-\u9fff]{2,40}$")


class AccountSoulUpdateRequest(BaseModel):
    agentName: str | None = Field(default=None, min_length=1, max_length=40)
    persona: str | None = Field(default=None, max_length=24)
    tone: str | None = Field(default=None, max_length=24)
    proactivity: str | None = Field(default=None, max_length=24)
    bio: str | None = Field(default=None, max_length=600)


def _account_bindings(db: Session, account_id: str) -> list[WeChatChannelBinding]:
    return list(
        db.scalars(
            select(WeChatChannelBinding)
            .where(WeChatChannelBinding.account_id == account_id)
            .order_by(WeChatChannelBinding.created_at.asc())
        ).all()
    )


@router.get("/me")
async def get_my_account(
    current: Account = Depends(get_current_account),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Return the active signed-in account, bound WeChat/WeCom slots, memory summary, and browser profiles."""
    bindings = _account_bindings(db, current.id)
    mem_sender_id = (
        "wxid_runa_owner_01"
        if current.id == DEFAULT_OWNER_ACCOUNT_ID
        else current.id
    )
    mem = get_memory_snapshot(
        db,
        conversation_id=current.default_conversation_id,
        sender_id=mem_sender_id,
    )
    return {
        "account": serialize_account(current, bindings=bindings),
        "memory": mem,
        "browser_profiles": playwright_availability(account_id=current.id),
    }


@router.get("/soul")
async def get_account_soul(
    current: Account = Depends(get_current_account),
) -> dict[str, Any]:
    """Return the persisted Muse SOUL.md persona & communication settings for the active account."""
    return resolve_account_soul(current)


@router.put("/soul")
async def update_account_soul(
    req: AccountSoulUpdateRequest,
    current: Account = Depends(get_current_account),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Persist updated Muse SOUL.md settings for the active account."""
    merged = resolve_account_soul(current)
    if req.agentName is not None and req.agentName.strip():
        merged["agentName"] = req.agentName.strip()[:40]
    if req.persona in ("marlo", "nova", "cloud", "aura"):
        merged["persona"] = req.persona
    if req.tone in ("warm", "concise", "executive"):
        merged["tone"] = req.tone
    if req.proactivity in ("high", "balanced", "quiet"):
        merged["proactivity"] = req.proactivity
    if req.bio is not None and req.bio.strip():
        merged["bio"] = req.bio.strip()[:600]
    current.soul_json = merged
    current.updated_at = now_cst()
    db.commit()
    return merged


@router.get("")
async def list_accounts(
    current: Account = Depends(get_current_account),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    """List managed accounts (owner sees all accounts; member sees self)."""
    ensure_default_owner_account(db)
    if current.role == "OWNER":
        accounts = list(
            db.scalars(select(Account).order_by(Account.created_at.asc())).all()
        )
    else:
        accounts = [current]

    result: list[dict[str, Any]] = []
    for acc in accounts:
        result.append(serialize_account(acc, bindings=_account_bindings(db, acc.id)))
    return result


@router.post("/register", status_code=status.HTTP_201_CREATED)
async def register_account(
    req: AccountRegisterRequest,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Register a new isolated Runa account with optional WeCom/WeChat channel bindings."""
    ensure_default_owner_account(db)
    username = req.username.strip()
    if not _USERNAME_RE.match(username):
        raise RunaAPIError(
            status_code=422,
            code="INVALID_USERNAME",
            message="用户名需为 2~40 位字母、数字、下划线或中文字符。",
        )
    existing = db.scalar(select(Account).where(Account.username == username))
    if existing is not None:
        raise RunaAPIError(
            status_code=409,
            code="USERNAME_ALREADY_EXISTS",
            message=f"用户名「{username}」已存在，请直接登录或更换用户名。",
        )

    ts = now_cst()
    acc_id = new_id("acc")
    conv_id = f"conv_{acc_id}"
    account = Account(
        id=acc_id,
        username=username,
        display_name=(req.display_name or username).strip()[:120],
        password_hash=hash_password(req.password),
        role="MEMBER",
        is_active=True,
        default_conversation_id=conv_id,
        created_at=ts,
        updated_at=ts,
    )
    db.add(account)
    db.flush()

    created_bindings: list[WeChatChannelBinding] = []
    if req.wecom_user_id and req.wecom_user_id.strip():
        wecom_uid = req.wecom_user_id.strip()
        dup = db.scalar(
            select(WeChatChannelBinding).where(
                WeChatChannelBinding.channel_type == "WECOM",
                WeChatChannelBinding.external_user_id == wecom_uid,
            )
        )
        if dup is not None:
            raise RunaAPIError(
                status_code=409,
                code="WECOM_USER_ALREADY_BOUND",
                message=f"企业微信成员 {wecom_uid} 已绑定至其他账号。",
            )
        b_wecom = WeChatChannelBinding(
            id=new_id("wcb"),
            account_id=account.id,
            channel_type="WECOM",
            external_user_id=wecom_uid,
            slot_label=f"企微 · {account.display_name}",
            pairing_status="CONNECTED",
            bound_account=wecom_uid,
            conversation_id=conv_id,
            last_heartbeat_at=ts,
            created_at=ts,
            updated_at=ts,
        )
        db.add(b_wecom)
        created_bindings.append(b_wecom)

    if req.wechat_wxid and req.wechat_wxid.strip():
        wxid = req.wechat_wxid.strip()
        dup = db.scalar(
            select(WeChatChannelBinding).where(
                WeChatChannelBinding.channel_type == "OPENCLAW_WEIXIN",
                WeChatChannelBinding.external_user_id == wxid,
            )
        )
        if dup is not None:
            raise RunaAPIError(
                status_code=409,
                code="WECHAT_WXID_ALREADY_BOUND",
                message=f"微信号 {wxid} 已绑定至其他账号。",
            )
        b_wx = WeChatChannelBinding(
            id=new_id("wcb"),
            account_id=account.id,
            channel_type="OPENCLAW_WEIXIN",
            external_user_id=wxid,
            slot_label=f"个人微信 · {account.display_name}",
            pairing_status="DISCONNECTED",
            bound_account=wxid,
            conversation_id=conv_id,
            last_heartbeat_at=ts,
            created_at=ts,
            updated_at=ts,
        )
        db.add(b_wx)
        created_bindings.append(b_wx)

    record_audit_log(
        db,
        actor="ACCOUNT_AUTH",
        event_type="ACCOUNT_REGISTERED",
        decision="ALLOW",
        severity="INFO",
        target_resource=f"account://{account.id}",
        payload={"username": account.username, "bindings": len(created_bindings)},
    )
    db.commit()

    token = issue_session_token(account)
    return {
        "access_token": token,
        "token_type": "bearer",
        "account": serialize_account(account, bindings=created_bindings),
    }


@router.post("/login")
async def login_account(
    req: AccountLoginRequest,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Authenticate an account by username + password and issue a signed Bearer session token."""
    ensure_default_owner_account(db)
    username = req.username.strip()
    account = db.scalar(select(Account).where(Account.username == username))
    if account is None or not account.is_active or not verify_password(req.password, account.password_hash):
        raise RunaAPIError(
            status_code=401,
            code="INVALID_CREDENTIALS",
            message="用户名或密码不正确。",
        )
    token = issue_session_token(account)
    return {
        "access_token": token,
        "token_type": "bearer",
        "account": serialize_account(account, bindings=_account_bindings(db, account.id)),
    }


@router.post("/{account_id}/switch-token")
async def switch_account_token(
    account_id: str,
    current: Account = Depends(get_current_account),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Allow OWNER to switch directly into any managed account (or an account to refresh its own token)."""
    target = db.get(Account, account_id)
    if target is None or not target.is_active:
        raise RunaAPIError(
            status_code=404,
            code="ACCOUNT_NOT_FOUND",
            message=f"未找到账号 {account_id}",
        )
    if current.role != "OWNER" and current.id != target.id:
        raise RunaAPIError(
            status_code=403,
            code="ACCOUNT_SWITCH_FORBIDDEN",
            message="仅主控账号可直接切换至其他成员账号，请使用目标账号密码登录。",
        )
    token = issue_session_token(target)
    return {
        "access_token": token,
        "token_type": "bearer",
        "account": serialize_account(target, bindings=_account_bindings(db, target.id)),
    }


@router.delete("/{account_id}")
async def delete_account(
    account_id: str,
    current: Account = Depends(get_current_account),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Delete a non-owner account (owner only; primary owner account cannot be deleted)."""
    if current.role != "OWNER":
        raise RunaAPIError(
            status_code=403,
            code="ACCOUNT_DELETE_FORBIDDEN",
            message="仅主控账号可删除成员账号。",
        )
    if account_id == DEFAULT_OWNER_ACCOUNT_ID:
        raise RunaAPIError(
            status_code=400,
            code="CANNOT_DELETE_OWNER",
            message="默认主控账号不可删除。",
        )
    target = db.get(Account, account_id)
    if target is None:
        raise RunaAPIError(
            status_code=404,
            code="ACCOUNT_NOT_FOUND",
            message=f"未找到账号 {account_id}",
        )
    db.delete(target)
    db.commit()
    return {"deleted": True, "account_id": account_id}
