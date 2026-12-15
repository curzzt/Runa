"""Multi-Account Authentication, Token Signing, Channel Binding & Account Isolation Core."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
import secrets
import time
from typing import Any

from fastapi import Depends, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.models.entities import Account, WeChatChannelBinding
from app.schemas.contracts import RunaAPIError
from app.utils import new_id, now_cst, to_iso8601

DEFAULT_OWNER_ACCOUNT_ID = "acc_owner_default"
DEFAULT_OWNER_USERNAME = "owner"
DEFAULT_OWNER_CONVERSATION_ID = "conv_wechat_primary"
TOKEN_TTL_SECONDS = 86400 * 30  # 30 days

_SAFE_SLUG_RE = re.compile(r"[^a-zA-Z0-9_]+")


def hash_password(password: str) -> str:
    """Hash password with per-user salt using PBKDF2-HMAC-SHA256."""
    salt = secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt.encode("ascii"), 120_000
    )
    return f"pbkdf2_sha256$120000${salt}${dk.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        scheme, iter_s, salt, expected_hex = stored_hash.split("$", 3)
        if scheme != "pbkdf2_sha256":
            return False
        dk = hashlib.pbkdf2_hmac(
            "sha256",
            password.encode("utf-8"),
            salt.encode("ascii"),
            int(iter_s),
        )
        return hmac.compare_digest(dk.hex(), expected_hex)
    except Exception:
        return False


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(data: str) -> bytes:
    pad = "=" * ((4 - len(data) % 4) % 4)
    return base64.urlsafe_b64decode((data + pad).encode("ascii"))


def issue_session_token(account: Account, ttl_seconds: int = TOKEN_TTL_SECONDS) -> str:
    """Issue a compact HMAC-SHA256 signed session token (zero external JWT dependency)."""
    payload = {
        "sub": account.id,
        "usr": account.username,
        "role": account.role,
        "exp": int(time.time()) + ttl_seconds,
    }
    raw = _b64url_encode(
        json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    )
    sig = hmac.new(
        settings.auth_secret_key.encode("utf-8"),
        raw.encode("ascii"),
        hashlib.sha256,
    ).digest()
    return f"{raw}.{_b64url_encode(sig)}"


def verify_session_token(token: str) -> dict[str, Any] | None:
    try:
        raw, sig_b64 = token.strip().split(".", 1)
        expected_sig = hmac.new(
            settings.auth_secret_key.encode("utf-8"),
            raw.encode("ascii"),
            hashlib.sha256,
        ).digest()
        if not hmac.compare_digest(_b64url_encode(expected_sig), sig_b64):
            return None
        payload = json.loads(_b64url_decode(raw).decode("utf-8"))
        if not isinstance(payload, dict):
            return None
        if int(payload.get("exp", 0)) < int(time.time()):
            return None
        return payload
    except Exception:
        return None


def _clean_slug(raw: str, max_len: int = 24) -> str:
    s = _SAFE_SLUG_RE.sub("_", (raw or "").strip().lower()).strip("_")
    return (s or "user")[:max_len]


def ensure_default_owner_account(db: Session) -> Account:
    """Idempotently guarantee the primary owner account & default WeChat slot exist."""
    owner = db.get(Account, DEFAULT_OWNER_ACCOUNT_ID)
    if owner is None:
        ts = now_cst()
        owner = Account(
            id=DEFAULT_OWNER_ACCOUNT_ID,
            username=DEFAULT_OWNER_USERNAME,
            display_name="主控账号",
            password_hash=hash_password(settings.default_owner_password),
            role="OWNER",
            is_active=True,
            default_conversation_id=DEFAULT_OWNER_CONVERSATION_ID,
            created_at=ts,
            updated_at=ts,
        )
        db.add(owner)
        db.flush()

    default_slot = db.scalar(
        select(WeChatChannelBinding).where(
            WeChatChannelBinding.channel_type == "OPENCLAW_WEIXIN",
            WeChatChannelBinding.external_user_id == "wxid_runa_owner_01",
        )
    )
    if default_slot is None:
        ts = now_cst()
        db.add(
            WeChatChannelBinding(
                id="wcb_owner_primary",
                account_id=owner.id,
                channel_type="OPENCLAW_WEIXIN",
                external_user_id="wxid_runa_owner_01",
                slot_label="主控个人微信号",
                bridge_url=None,
                pairing_status="CONNECTED",
                bound_account="wxid_runa_owner_01 (Runa个人主控号)",
                conversation_id=DEFAULT_OWNER_CONVERSATION_ID,
                last_heartbeat_at=ts,
                created_at=ts,
                updated_at=ts,
            )
        )
        db.flush()
    return owner


def serialize_binding(b: WeChatChannelBinding, *, account_name: str | None = None) -> dict[str, Any]:
    return {
        "id": b.id,
        "account_id": b.account_id,
        "account_name": account_name,
        "channel_type": b.channel_type,
        "external_user_id": b.external_user_id,
        "slot_label": b.slot_label,
        "bridge_url": b.bridge_url,
        "pairing_status": b.pairing_status,
        "bound_account": b.bound_account,
        "qr_session_id": b.qr_session_id,
        "qr_code_url": b.qr_code_url,
        "qr_image_data_url": b.qr_image_data_url,
        "conversation_id": b.conversation_id,
        "last_heartbeat_at": to_iso8601(b.last_heartbeat_at) if b.last_heartbeat_at else None,
        "created_at": to_iso8601(b.created_at),
        "updated_at": to_iso8601(b.updated_at),
    }


DEFAULT_SOUL_CONFIG: dict[str, Any] = {
    "agentName": "Runa",
    "persona": "marlo",
    "tone": "warm",
    "proactivity": "balanced",
    "bio": "你的个人通用 AI 搭档：帮你真实跨平台比价、联网深度调研、编写沙箱脚本、生成交互成果，并在关键操作前向你确认。",
}


def resolve_account_soul(acc: Account | None) -> dict[str, Any]:
    raw = dict(getattr(acc, "soul_json", None) or {}) if acc is not None else {}
    merged = {**DEFAULT_SOUL_CONFIG, **{k: v for k, v in raw.items() if v is not None}}
    return merged


def serialize_account(
    acc: Account,
    *,
    bindings: list[WeChatChannelBinding] | None = None,
) -> dict[str, Any]:
    return {
        "id": acc.id,
        "username": acc.username,
        "display_name": acc.display_name,
        "role": acc.role,
        "is_active": acc.is_active,
        "default_conversation_id": acc.default_conversation_id,
        "soul": resolve_account_soul(acc),
        "bindings_count": len(bindings) if bindings is not None else 0,
        "bindings": [
            serialize_binding(b, account_name=acc.display_name)
            for b in (bindings or [])
        ],
        "created_at": to_iso8601(acc.created_at),
        "updated_at": to_iso8601(acc.updated_at),
    }


def resolve_account_from_request(request: Request, db: Session) -> Account:
    """Resolve active Account from Bearer token or X-Runa-Account-Id; fallback to primary owner."""
    auth_header = (request.headers.get("authorization") or "").strip()
    if auth_header.lower().startswith("bearer "):
        token = auth_header[7:].strip()
        claims = verify_session_token(token)
        if claims is None:
            raise RunaAPIError(
                status_code=401,
                code="INVALID_AUTH_TOKEN",
                message="登录会话已过期或无效，请重新登录。",
            )
        acc = db.get(Account, str(claims.get("sub") or ""))
        if acc is None or not acc.is_active:
            raise RunaAPIError(
                status_code=401,
                code="ACCOUNT_NOT_FOUND",
                message="账号不存在或已停用。",
            )
        return acc

    explicit_acc_id = (request.headers.get("x-runa-account-id") or "").strip()
    if explicit_acc_id:
        acc = db.get(Account, explicit_acc_id)
        if acc is not None and acc.is_active:
            return acc

    owner = ensure_default_owner_account(db)
    db.commit()
    return owner


def get_current_account(
    request: Request,
    db: Session = Depends(get_db),
) -> Account:
    """FastAPI dependency returning the current active Account."""
    return resolve_account_from_request(request, db)


def resolve_or_provision_channel_account(
    db: Session,
    *,
    channel_type: str,
    external_user_id: str,
    slot_id: str | None = None,
) -> tuple[Account, WeChatChannelBinding]:
    """Map an incoming WeCom UserID or OpenClaw wxid/slot to its isolated Account & conversation_id.

    - If `slot_id` matches an existing binding, use that binding & its owning Account.
    - If `(channel_type, external_user_id)` is already bound, use that binding & its owning Account.
    - Legacy default owner wxid (`wxid_runa_owner_01`) always maps to `acc_owner_default` (`conv_wechat_primary`).
    - Any new allowed WeCom member or second personal WeChat auto-provisions its own isolated Account,
      dedicated conversation_id, and isolated memory/task scope so users NEVER leak context across accounts!
    """
    ensure_default_owner_account(db)
    ctype = channel_type.strip().upper()
    ext_id = (external_user_id or "").strip() or "wxid_runa_owner_01"

    # 1. Explicit slot_id lookup (multi-OpenClaw slot routing)
    if slot_id:
        by_slot = db.get(WeChatChannelBinding, slot_id)
        if by_slot is not None:
            acc = db.get(Account, by_slot.account_id)
            if acc is not None:
                by_slot.last_heartbeat_at = now_cst()
                if ext_id and not by_slot.bound_account:
                    by_slot.bound_account = ext_id
                db.commit()
                return acc, by_slot

    # 2. Exact (channel_type, external_user_id) binding lookup
    binding = db.scalar(
        select(WeChatChannelBinding).where(
            WeChatChannelBinding.channel_type == ctype,
            WeChatChannelBinding.external_user_id == ext_id,
        )
    )
    if binding is not None:
        acc = db.get(Account, binding.account_id)
        if acc is not None:
            binding.last_heartbeat_at = now_cst()
            db.commit()
            return acc, binding

    # 3. Auto-provision a clean isolated member account + binding for any new WeCom/WeChat user
    ts = now_cst()
    prefix = "wecom" if ctype == "WECOM" else "wx"
    slug = _clean_slug(ext_id, max_len=20)
    candidate_username = f"{prefix}_{slug}"
    existing_user = db.scalar(select(Account).where(Account.username == candidate_username))
    if existing_user is not None:
        candidate_username = f"{prefix}_{slug}_{secrets.token_hex(2)}"

    acc_id = new_id("acc")
    conv_id = f"conv_{prefix}_{slug}_{acc_id[-6:]}"
    display_label = f"{'企微' if ctype == 'WECOM' else '微信'}用户 · {ext_id[:24]}"
    account = Account(
        id=acc_id,
        username=candidate_username,
        display_name=display_label,
        password_hash=hash_password(secrets.token_urlsafe(18)),
        role="MEMBER",
        is_active=True,
        default_conversation_id=conv_id,
        created_at=ts,
        updated_at=ts,
    )
    db.add(account)
    db.flush()

    binding = WeChatChannelBinding(
        id=new_id("wcb"),
        account_id=account.id,
        channel_type=ctype,
        external_user_id=ext_id,
        slot_label=display_label,
        pairing_status="CONNECTED",
        bound_account=ext_id,
        conversation_id=conv_id,
        last_heartbeat_at=ts,
        created_at=ts,
        updated_at=ts,
    )
    db.add(binding)
    db.commit()
    return account, binding
