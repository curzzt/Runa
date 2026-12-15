"""Two-Tier Context Memory Engine for Runa:
1. Short-term multi-turn conversation memory (loaded from ChatMessage after any reset cutoff)
2. Long-term user preference memory (persisted in UserMemory)
3. Recent travel task context (for natural follow-up refinements without hallucinating new trips)
"""

from __future__ import annotations

import logging
import re
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.config import settings
from app.models.entities import ChatMessage, Task, UserMemory
from app.utils import new_id, now_cst, sha256_hex, to_iso8601

logger = logging.getLogger("runa.memory")

_RESET_SHORT_RE = re.compile(
    r"^(?:/clear|/reset|/new|清空记忆|清除记忆|清空上下文|清除上下文|忘记刚才|忘记上下文|新对话|重新开始对话|重置对话)[。！!？?]*$",
    re.IGNORECASE,
)
_RESET_ALL_RE = re.compile(
    r"^(?:/clear_all|清空全部记忆|清除全部记忆|清空所有记忆|清除所有记忆|忘记所有记忆|重置全部记忆)[。！!？?]*$",
    re.IGNORECASE,
)
_LIST_MEMORY_RE = re.compile(
    r"^(?:/memory|/memories|查看记忆|我的记忆|你记得什么|你记住了什么|记住的偏好|长期记忆)[。！!？?？]*$",
    re.IGNORECASE,
)
_SAVE_MEMORY_RE = re.compile(
    r"^(?:/remember|/记住|记住|帮我记住|请记住|记一下|帮我记一下)[：:\s，,]*(.+)$",
    re.IGNORECASE,
)
_FORGET_MEMORY_RE = re.compile(
    r"^(?:/forget|/忘记|忘记记忆|删除记忆|忘掉|忘记关于)[：:\s，,]*(.+)$",
    re.IGNORECASE,
)

# High-confidence explicit personal preference patterns (never guess or fabricate!)
_PASSIVE_HOME_CITY_RE = re.compile(
    r"(?:我常住|我住在|我在|我平时在)(北京|上海|广州|深圳|杭州|成都|重庆|南京|武汉|长沙|苏州|西安|厦门|青岛|天津|郑州|昆明|哈尔滨|沈阳|大连|宁波|无锡|合肥|福州|济南|珠海|三亚)"
    r"(?:市|这边|工作|生活|上班|定居)"
)
_PASSIVE_HOTEL_PREF_RE = re.compile(
    r"(?:以后|平时|通常|一般|出差|住酒店)[^\n，。]{0,10}(?:优先|只住|喜欢住|偏好)(亚朵|全季|汉庭|桔子|希尔顿|万豪|洲际|华住|如家|民宿)"
)
_PASSIVE_SEAT_PREF_RE = re.compile(
    r"(?:以后|平时|通常|一般|坐高铁)[^\n，。]{0,10}(?:优先|只坐|喜欢坐|偏好)(一等座|二等座|商务座|靠窗|靠过道)"
)


def _normalize_user_key(sender_id: str | None, conversation_id: str) -> str:
    sid = (sender_id or "").strip()
    return sid if sid else (conversation_id or "conv_wechat_primary")


def parse_memory_command(text: str) -> tuple[str, str] | None:
    """Detect explicit chat commands to inspect, save, forget, or reset memory."""
    cleaned = (text or "").strip()
    if not cleaned or len(cleaned) > 300:
        return None
    if _RESET_ALL_RE.match(cleaned):
        return ("RESET_ALL", "")
    if _RESET_SHORT_RE.match(cleaned):
        return ("RESET_SHORT", "")
    if _LIST_MEMORY_RE.match(cleaned):
        return ("LIST", "")
    m_save = _SAVE_MEMORY_RE.match(cleaned)
    if m_save:
        note = m_save.group(1).strip().rstrip("。！")
        if len(note) >= 2:
            return ("SAVE", note)
    m_forget = _FORGET_MEMORY_RE.match(cleaned)
    if m_forget:
        kw = m_forget.group(1).strip().rstrip("。！")
        if len(kw) >= 1:
            return ("FORGET", kw)
    return None


def get_reset_cutoff(
    db: Session,
    *,
    conversation_id: str,
) -> datetime | None:
    """Return the latest short-term context reset timestamp for a conversation, if any."""
    row = db.scalar(
        select(UserMemory).where(
            UserMemory.user_key == conversation_id,
            UserMemory.category == "CONTEXT_RESET",
            UserMemory.memory_key == "reset_cutoff",
        )
    )
    if row is None or row.updated_at is None:
        return None
    dt = row.updated_at
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=now_cst().tzinfo)
    return dt


def reset_conversation_memory(
    db: Session,
    *,
    conversation_id: str,
    sender_id: str | None = None,
    include_preferences: bool = False,
) -> dict[str, Any]:
    """Reset short-term conversation context via a non-destructive cutoff checkpoint.
    Optionally also clears saved long-term preferences for the user.
    """
    ts = now_cst()
    existing = db.scalar(
        select(UserMemory).where(
            UserMemory.user_key == conversation_id,
            UserMemory.category == "CONTEXT_RESET",
            UserMemory.memory_key == "reset_cutoff",
        )
    )
    if existing is None:
        db.add(
            UserMemory(
                id=new_id("mem"),
                user_key=conversation_id,
                category="CONTEXT_RESET",
                memory_key="reset_cutoff",
                content=to_iso8601(ts),
                source_text="context_reset",
                created_at=ts,
                updated_at=ts,
            )
        )
    else:
        existing.content = to_iso8601(ts)
        existing.updated_at = ts

    cleared_prefs = 0
    if include_preferences:
        ukey = _normalize_user_key(sender_id, conversation_id)
        stmt = delete(UserMemory).where(
            UserMemory.user_key == ukey,
            UserMemory.category.in_(("PREFERENCE", "FACT")),
        )
        res = db.execute(stmt)
        cleared_prefs = int(res.rowcount or 0)

    db.commit()
    return {
        "conversation_id": conversation_id,
        "reset_at": to_iso8601(ts),
        "preferences_cleared": cleared_prefs,
    }


def upsert_user_memory(
    db: Session,
    *,
    sender_id: str | None,
    conversation_id: str = "conv_wechat_primary",
    content: str,
    memory_key: str | None = None,
    category: str = "PREFERENCE",
    source_text: str | None = None,
) -> UserMemory:
    """Create or update a persistent long-term preference/fact for a user."""
    ukey = _normalize_user_key(sender_id, conversation_id)
    cleaned = content.strip()[:400]
    mkey = (memory_key or f"note_{sha256_hex(cleaned)[:12]}").strip()[:120]
    ts = now_cst()

    existing = db.scalar(
        select(UserMemory).where(
            UserMemory.user_key == ukey,
            UserMemory.category == category,
            UserMemory.memory_key == mkey,
        )
    )
    if existing is None:
        row = UserMemory(
            id=new_id("mem"),
            user_key=ukey,
            category=category,
            memory_key=mkey,
            content=cleaned,
            source_text=(source_text or cleaned)[:500],
            created_at=ts,
            updated_at=ts,
        )
        db.add(row)
        db.commit()
        return row

    existing.content = cleaned
    if source_text:
        existing.source_text = source_text[:500]
    existing.updated_at = ts
    db.commit()
    return existing


def load_user_preferences(
    db: Session,
    *,
    sender_id: str | None,
    conversation_id: str = "conv_wechat_primary",
    limit: int = 20,
) -> list[UserMemory]:
    """Return saved long-term preferences/facts for the user."""
    ukey = _normalize_user_key(sender_id, conversation_id)
    stmt = (
        select(UserMemory)
        .where(
            UserMemory.user_key == ukey,
            UserMemory.category.in_(("PREFERENCE", "FACT")),
        )
        .order_by(UserMemory.updated_at.desc())
        .limit(limit)
    )
    return list(db.scalars(stmt).all())


def delete_matching_preferences(
    db: Session,
    *,
    sender_id: str | None,
    conversation_id: str,
    keyword: str,
) -> int:
    """Delete saved long-term preferences matching a keyword."""
    ukey = _normalize_user_key(sender_id, conversation_id)
    kw = keyword.strip().lower()
    if not kw:
        return 0
    rows = load_user_preferences(db, sender_id=ukey, conversation_id=conversation_id, limit=50)
    removed = 0
    for row in rows:
        if kw in row.content.lower() or kw in row.memory_key.lower():
            db.delete(row)
            removed += 1
    if removed:
        db.commit()
    return removed


def extract_and_save_explicit_preferences(
    db: Session,
    *,
    sender_id: str | None,
    conversation_id: str,
    text: str,
) -> list[str]:
    """Conservatively capture unambiguous durable user preferences declared in natural chat."""
    saved: list[str] = []
    cleaned = (text or "").strip()
    if not cleaned:
        return saved

    m_city = _PASSIVE_HOME_CITY_RE.search(cleaned)
    if m_city:
        city = m_city.group(1)
        upsert_user_memory(
            db,
            sender_id=sender_id,
            conversation_id=conversation_id,
            memory_key="home_city",
            content=f"常驻城市：{city}",
            source_text=cleaned,
        )
        saved.append(f"常驻城市：{city}")

    m_hotel = _PASSIVE_HOTEL_PREF_RE.search(cleaned)
    if m_hotel:
        brand = m_hotel.group(1)
        upsert_user_memory(
            db,
            sender_id=sender_id,
            conversation_id=conversation_id,
            memory_key="hotel_preference",
            content=f"住宿偏好：优先 {brand}",
            source_text=cleaned,
        )
        saved.append(f"住宿偏好：优先 {brand}")

    m_seat = _PASSIVE_SEAT_PREF_RE.search(cleaned)
    if m_seat:
        seat = m_seat.group(1)
        upsert_user_memory(
            db,
            sender_id=sender_id,
            conversation_id=conversation_id,
            memory_key="rail_seat_preference",
            content=f"高铁坐席偏好：{seat}",
            source_text=cleaned,
        )
        saved.append(f"高铁坐席偏好：{seat}")

    return saved


def _summarize_message_for_context(msg: ChatMessage) -> str:
    """Keep historical turns concise and informative without bloating prompt tokens."""
    content = (msg.content or "").strip()
    if msg.direction == "OUTBOUND" and msg.msg_type in ("QUOTE_CARD", "APPROVAL_CARD", "RECEIPT_CARD"):
        card = msg.structured_card_json or {}
        if msg.msg_type == "QUOTE_CARD" and card.get("recommended_items"):
            items = card.get("recommended_items") or []
            item_lines = [
                f"- {it.get('title', '')}（¥{it.get('final_price', '')}）"
                for it in items[:4]
                if isinstance(it, dict)
            ]
            total = card.get("recommended_total_cny")
            header = f"【比价结果】总价 ¥{total}" if total is not None else "【比价结果】"
            summary = "\n".join([header, *item_lines])
            return summary[:900]
    if len(content) > 1200:
        return content[:1180].rstrip() + "…"
    return content


def load_conversation_history(
    db: Session,
    *,
    conversation_id: str,
    sender_id: str | None = None,
    exclude_message_id: str | None = None,
    exclude_latest_text: str | None = None,
    max_messages: int | None = None,
    max_total_chars: int = 12000,
) -> list[dict[str, str]]:
    """Load recent alternating user/assistant turns for multi-turn LLM memory."""
    limit_n = max(2, int(max_messages or settings.memory_max_history_messages or 16))
    cutoff = get_reset_cutoff(db, conversation_id=conversation_id)

    stmt = select(ChatMessage).where(ChatMessage.conversation_id == conversation_id)
    if cutoff is not None:
        stmt = stmt.where(ChatMessage.created_at > cutoff)

    # Fetch extra rows to account for filtered PROGRESS_CARD acks & merged turns
    stmt = stmt.order_by(ChatMessage.created_at.desc()).limit(limit_n * 3)
    rows = list(db.scalars(stmt).all())
    rows.reverse()

    # Drop transient progress acknowledgements, memory control commands, and current inbound msg
    filtered: list[ChatMessage] = []
    for row in rows:
        if exclude_message_id and row.id == exclude_message_id:
            continue
        if row.msg_type in ("PROGRESS_CARD", "MEMORY_NOTICE"):
            continue
        if row.direction == "INBOUND":
            # Keep messages from this sender (or default conversation when sender_id matches/empty)
            if sender_id and row.sender_id and row.sender_id != sender_id:
                continue
            if parse_memory_command(row.content) is not None:
                continue
        text = _summarize_message_for_context(row)
        if not text:
            continue
        filtered.append(row)

    # If caller didn't pass exclude_message_id, strip the trailing duplicate of current user prompt
    if exclude_latest_text and filtered:
        tail = filtered[-1]
        if (
            tail.direction == "INBOUND"
            and tail.content.strip() == exclude_latest_text.strip()
        ):
            filtered.pop()

    # Build normalized alternating user/assistant messages
    turns: list[dict[str, str]] = []
    for row in filtered:
        role = "user" if row.direction == "INBOUND" else "assistant"
        text = _summarize_message_for_context(row)
        if not text:
            continue
        if turns and turns[-1]["role"] == role:
            turns[-1]["content"] = f"{turns[-1]['content']}\n{text}"[-1400:]
        else:
            turns.append({"role": role, "content": text})

    # Ensure history starts with a user turn (cleanest for Chat Completions)
    while turns and turns[0]["role"] != "user":
        turns.pop(0)

    # Trim to window size and total character budget (from the newest end)
    if len(turns) > limit_n:
        turns = turns[-limit_n:]
        while turns and turns[0]["role"] != "user":
            turns.pop(0)

    total_chars = sum(len(t["content"]) for t in turns)
    while total_chars > max_total_chars and len(turns) >= 2:
        removed = turns.pop(0)
        total_chars -= len(removed["content"])
        while turns and turns[0]["role"] != "user":
            r2 = turns.pop(0)
            total_chars -= len(r2["content"])

    return turns


def format_preferences_prompt(prefs: list[UserMemory]) -> str:
    """Format saved long-term preferences as a safe, non-overriding system prompt section."""
    if not prefs:
        return ""
    lines = [f"- {p.content}" for p in prefs[:15]]
    return (
        "\n【用户已保存的长期偏好记忆】\n"
        + "\n".join(lines)
        + "\n（注意：长期偏好仅在当前对话未明确指定且语义适用时作为参考建议；"
        "若用户本次有不同要求，以本次原话为准；绝不要借长期记忆擅自捏造预算或人数。）"
    )


def load_recent_travel_context(
    db: Session,
    *,
    conversation_id: str,
    sender_id: str | None = None,
    max_age_hours: int = 6,
) -> dict[str, Any] | None:
    """Load the most recent travel/pricing task constraints in the active session for follow-ups."""
    cutoff = get_reset_cutoff(db, conversation_id=conversation_id)
    earliest = now_cst() - timedelta(hours=max_age_hours)
    effective_after = max(cutoff, earliest) if cutoff is not None else earliest

    stmt = (
        select(Task)
        .where(
            Task.intent_type.in_(("TRAVEL_PLAN_BOOKING", "PRICE_COMPARISON")),
            Task.created_at > effective_after,
        )
        .order_by(Task.created_at.desc())
        .limit(5)
    )
    for task in db.scalars(stmt).all():
        if sender_id and task.sender_id and task.sender_id != sender_id:
            continue
        constraints = dict(task.constraints_json or {})
        if constraints:
            return {
                "task_id": task.id,
                "title": task.title,
                "raw_input": task.raw_input,
                "constraints": constraints,
            }
    return None


def get_memory_snapshot(
    db: Session,
    *,
    conversation_id: str,
    sender_id: str | None = None,
) -> dict[str, Any]:
    """Return a public summary of active short-term context and saved long-term preferences."""
    history = load_conversation_history(
        db,
        conversation_id=conversation_id,
        sender_id=sender_id,
    )
    prefs = load_user_preferences(
        db,
        sender_id=sender_id,
        conversation_id=conversation_id,
    )
    cutoff = get_reset_cutoff(db, conversation_id=conversation_id)
    return {
        "conversation_id": conversation_id,
        "user_key": _normalize_user_key(sender_id, conversation_id),
        "short_term_message_count": len(history),
        "short_term_turn_count": sum(1 for m in history if m["role"] == "user"),
        "max_history_messages": settings.memory_max_history_messages,
        "reset_cutoff": to_iso8601(cutoff) if cutoff else None,
        "preferences": [
            {
                "id": p.id,
                "key": p.memory_key,
                "category": p.category,
                "content": p.content,
                "updated_at": to_iso8601(p.updated_at),
            }
            for p in prefs
        ],
    }


def execute_memory_command(
    db: Session,
    cmd: tuple[str, str],
    *,
    conversation_id: str,
    sender_id: str | None,
) -> str:
    """Execute a chat memory command and return a concise Chinese confirmation."""
    action, arg = cmd
    if action == "RESET_SHORT":
        reset_conversation_memory(
            db,
            conversation_id=conversation_id,
            sender_id=sender_id,
            include_preferences=False,
        )
        prefs = load_user_preferences(db, sender_id=sender_id, conversation_id=conversation_id)
        tail = (
            f"（已保留 {len(prefs)} 条长期偏好记忆；如需一并清空请发「清空全部记忆」）"
            if prefs
            else ""
        )
        return f"已开启全新对话，刚才的上下文记忆已清空。{tail}"

    if action == "RESET_ALL":
        res = reset_conversation_memory(
            db,
            conversation_id=conversation_id,
            sender_id=sender_id,
            include_preferences=True,
        )
        return (
            f"已清空全部上下文记忆及 {res['preferences_cleared']} 条长期偏好记忆，"
            "我们从零开始新对话。"
        )

    if action == "SAVE":
        upsert_user_memory(
            db,
            sender_id=sender_id,
            conversation_id=conversation_id,
            content=arg,
            source_text=arg,
        )
        return f"已记住您的长期偏好：「{arg}」。\n之后跨轮、跨天对话都会自动参考（发「查看记忆」可管理）。"

    if action == "FORGET":
        removed = delete_matching_preferences(
            db,
            sender_id=sender_id,
            conversation_id=conversation_id,
            keyword=arg,
        )
        if removed:
            return f"已删除 {removed} 条与「{arg}」相关的长期记忆。"
        return f"未找到包含「{arg}」的长期记忆（发「查看记忆」可查看全部已存条目）。"

    # action == "LIST"
    snap = get_memory_snapshot(
        db,
        conversation_id=conversation_id,
        sender_id=sender_id,
    )
    lines = [
        f"🧠 当前上下文记忆：{snap['short_term_turn_count']} 轮（最多保留 {snap['max_history_messages'] // 2} 轮近况）",
    ]
    prefs = snap["preferences"]
    if prefs:
        lines.append(f"📌 已保存长期偏好（{len(prefs)} 条）：")
        for idx, p in enumerate(prefs[:10], start=1):
            lines.append(f"{idx}. {p['content']}")
    else:
        lines.append("📌 长期偏好：暂无（发「记住 我常住杭州、酒店优先亚朵」即可保存）")
    lines.append("💡 发送「新对话 / 清空记忆」可重置当前上下文。")
    return "\n".join(lines)
