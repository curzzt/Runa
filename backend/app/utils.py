"""Core utility functions: prefixed IDs, CST timestamps, canonical SHA-256, and PII redaction."""

from __future__ import annotations

import hashlib
import json
import re
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

TZ_CST = timezone(timedelta(hours=8))

_PHONE_RE = re.compile(r"(?<!\d)(1[3-9]\d)\d{4}(\d{4})(?!\d)")
_IDCARD_RE = re.compile(r"(?<!\d)(\d{4})\d{10}(\d{3}[\dXx])(?!\d)")
_SECRET_KEY_NAMES = {
    "cookie",
    "cookies",
    "set-cookie",
    "authorization",
    "password",
    "passwd",
    "secret",
    "api_key",
    "llm_api_key",
    "openai_api_key",
    "access_token",
    "one_time_token",
}


def now_cst() -> datetime:
    """Return current timezone-aware datetime in Asia/Shanghai (+08:00)."""
    return datetime.now(TZ_CST)


def to_iso8601(dt: datetime | None) -> str | None:
    """Format a datetime as ISO-8601 in +08:00 timezone."""
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc).astimezone(TZ_CST)
    else:
        dt = dt.astimezone(TZ_CST)
    return dt.isoformat(timespec="seconds")


def new_id(prefix: str) -> str:
    """Generate a prefixed deterministic-length unique identifier (<= 36 chars)."""
    raw = uuid.uuid4().hex[:20]
    return f"{prefix}_{raw}"


def new_short_code(length: int = 4) -> str:
    """Generate an uppercase alphanumeric confirmation short code (e.g., 8F3A)."""
    alphabet = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"
    return "".join(secrets.choice(alphabet) for _ in range(length))


def _json_default(obj: Any) -> Any:
    if isinstance(obj, Decimal):
        return f"{obj.quantize(Decimal('0.01')):.2f}"
    if isinstance(obj, datetime):
        return to_iso8601(obj)
    return str(obj)


def canonical_json(data: Any) -> str:
    """Deterministically serialize an arbitrary dict/list with sorted keys."""
    return json.dumps(
        data,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        default=_json_default,
    )


def sha256_hex(payload: Any) -> str:
    """Compute SHA-256 hex digest over canonical JSON or raw string."""
    text = payload if isinstance(payload, str) else canonical_json(payload)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def redact_text(value: str) -> str:
    """Mask mobile numbers, Chinese ID numbers, and bearer/cookie tokens in plain text."""
    masked = _PHONE_RE.sub(r"\1****\2", value)
    masked = _IDCARD_RE.sub(r"\1**********\2", masked)
    masked = re.sub(
        r"(?i)(Bearer\s+)[A-Za-z0-9._\-]+", r"\1[REDACTED]", masked
    )
    masked = re.sub(
        r"(?i)(Cookie:\s*)[^\r\n;]+", r"\1[REDACTED]", masked
    )
    return masked


def redact_sensitive_data(payload: Any) -> Any:
    """Recursively redact sensitive keys and PII patterns before audit logging."""
    if isinstance(payload, dict):
        cleaned: dict[str, Any] = {}
        for k, v in payload.items():
            if str(k).lower() in _SECRET_KEY_NAMES:
                cleaned[k] = "[REDACTED]"
            else:
                cleaned[k] = redact_sensitive_data(v)
        return cleaned
    if isinstance(payload, list):
        return [redact_sensitive_data(item) for item in payload]
    if isinstance(payload, str):
        return redact_text(payload)
    if isinstance(payload, Decimal):
        return float(payload.quantize(Decimal("0.01")))
    if isinstance(payload, datetime):
        return to_iso8601(payload)
    return payload
