"""WeChat Mobile-First Compact Card Text Formatter & WeCom Native TextCard Builder.

Eliminates walls of text in WeChat chat bubbles by distilling Runa's structured
cards into scannable 6-9 line mobile summaries, native WeCom textcards (with
supported <div class="gray|normal|highlight"> markup), and deep links to Web OS.
"""

from __future__ import annotations

import html
import re
from typing import Any

from app.config import settings

_PLATFORM_CN: dict[str, str] = {
    "12306": "铁路12306",
    "ctrip": "携程",
    "fliggy": "飞猪",
    "meituan": "美团",
    "atour": "亚朵官方",
    "qunar": "去哪儿",
}

_STATUS_CN: dict[str, str] = {
    "WAITING_APPROVAL": "待确认",
    "WAITING_HUMAN": "待本人处理",
    "UNKNOWN_OUTCOME": "超时待对账",
    "SUCCEEDED": "已完成",
    "PARTIAL": "部分完成",
    "FAILED": "未获取到报价",
    "CANCELLED": "已取消",
    "APPROVED": "已批准",
    "REJECTED": "已拒绝",
    "VERIFIED": "已核验",
    "CONFIRMED": "已确认",
    "PENDING_USER_PAYMENT": "待官方收银台支付",
}


def platform_cn(raw: str | None) -> str:
    k = (raw or "").strip().lower()
    return _PLATFORM_CN.get(k, (raw or "平台").upper())


def status_cn(raw: str | None) -> str:
    k = (raw or "").strip().upper()
    return _STATUS_CN.get(k, raw or "")


def build_web_deep_link(
    *,
    task_id: str | None = None,
    tab: str | None = None,
    approval_id: str | None = None,
) -> str | None:
    base = (settings.runa_public_base_url or "").strip().rstrip("/")
    if not base:
        return None
    params: list[str] = []
    if task_id:
        params.append(f"task={task_id}")
    if tab:
        params.append(f"tab={tab}")
    if approval_id:
        params.append(f"approval={approval_id}")
    if not params:
        return f"{base}/"
    return f"{base}/?{'&'.join(params)}"


def build_card_image_url(card_id: str) -> str | None:
    base = (settings.runa_public_base_url or "").strip().rstrip("/")
    if not base:
        return None
    # Strip trailing /runa if present to point at /api/v1/wechat/cards/{card_id}.png
    origin = re.sub(r"/runa/?$", "", base)
    return f"{origin}/api/v1/wechat/cards/{card_id}.png"


def _fmt_cny(val: Any) -> str:
    try:
        num = float(val)
        return f"¥{num:,.0f}" if num.is_integer() else f"¥{num:,.2f}"
    except (TypeError, ValueError):
        return "¥0"


def _short_title(title: str, max_len: int = 24) -> str:
    s = re.sub(r"\s+", " ", (title or "").strip())
    return s if len(s) <= max_len else s[: max_len - 1] + "…"


def purify_mobile_text(text: str) -> str:
    out = (
        (text or "")
        .replace("（Open-Meteo 实时探测）", "")
        .replace("（实时气象 实时探测）", "")
        .replace("Independent Verifier 独立核验", "核验")
        .replace("Independent Verifier", "核验器")
        .replace("Open-Meteo", "实时气象")
        .replace("Sentinel L3", "安全防护")
        .replace("Sentinel L4", "支付安全")
        .replace("Sentinel", "安全防护")
        .replace("Prompt Injection", "隐藏越权指令")
        .replace("XXL-Job", "自动定时")
        .replace("版本化 Skill", "复用技能")
    )
    for en, cn in _PLATFORM_CN.items():
        if en != "12306":
            out = re.sub(rf"\b{en.upper()}\b", cn, out)
    for en, cn in _STATUS_CN.items():
        out = re.sub(rf"\b{en}\b", cn, out)
    cleaned_lines = [
        ln
        for ln in out.splitlines()
        if not any(
            bad in ln
            for bad in (
                "login_platform.py",
                "回复「同意」",
                "回复“同意”",
                "待本人确认锁单",
                "前往控制台",
                "打开控制台",
                "去后台",
                "/runa/?",
            )
        )
    ]
    return "\n".join(cleaned_lines).strip()


def format_compact_wechat_card(
    *,
    msg_type: str,
    fallback_content: str,
    card_payload: dict[str, Any] | None = None,
    task_id: str | None = None,
    approval_payload: dict[str, Any] | None = None,
) -> str:
    """Format a Runa card into a complete, self-contained WeChat conclusion (zero approval/backend redirects)."""
    _ = (task_id, approval_payload)
    p = card_payload or {}

    if p.get("final_conclusion"):
        return purify_mobile_text(str(p["final_conclusion"]))

    if msg_type == "QUOTE_CARD":
        origin = p.get("origin") or ""
        dest = p.get("destination") or ""
        t_mode = str(p.get("transport_mode") or "bundle")
        lead_icon = (
            "🚗"
            if t_mode == "self_drive"
            else ("🏨" if t_mode == "hotel_only" else ("🚄" if t_mode == "rail_only" else "✈️"))
        )
        route = (
            f"{origin} ↔ {dest}"
            if origin and dest
            else (p.get("title") or (f"自驾前往{dest}" if dest and t_mode == "self_drive" else "出行与住宿优选方案"))
        )
        rec_items = list(p.get("recommended_items") or p.get("items") or [])
        hotel_recs = list(p.get("hotel_recommendations") or [])
        tldr = str(p.get("tldr_summary") or "").strip()
        itinerary = str(p.get("itinerary_plan") or "").strip()
        total = p.get("recommended_total_cny") or 0
        saved = float(p.get("member_savings_cny") or 0)
        bgt = p.get("budget_limit_cny")
        weather = (p.get("weather_info") or {}).get("summary") or ""
        insight = str(p.get("ai_insight") or "").strip()

        lines = [f"{lead_icon} {route}", "━━━━━━━━━━━━━━"]
        if tldr:
            lines.append(f"💡 省流结论：{purify_mobile_text(tldr)}")
        if itinerary:
            lines.append("【🗺️ 顺路行程安排】")
            lines.append(purify_mobile_text(itinerary))

        if rec_items and float(total or 0) > 0:
            price_line = f"💰 核验优选合计：{_fmt_cny(total)}"
            tags: list[str] = []
            if saved > 0:
                tags.append(f"会员省 {_fmt_cny(saved)}")
            if bgt:
                tags.append("符合预算" if float(total) <= float(bgt) else "超出预算")
            if tags:
                price_line += f"（{' · '.join(tags)}）"
            lines.append(price_line)

            for item in rec_items[:5]:
                plat = platform_cn(item.get("platform"))
                t_short = _short_title(str(item.get("title") or ""), 32)
                lines.append(f"• [{plat}] {t_short} — {_fmt_cny(item.get('final_price'))}")

        if hotel_recs:
            lines.append(
                "【🏨 分段住宿怎么选（附推荐理由 & 备选）】"
                if len(hotel_recs) > 1
                else "【🏨 住宿怎么选（附推荐理由 & 备选）】"
            )
            for idx, seg in enumerate(hotel_recs[:4], start=1):
                c_date = str(seg.get("check_in_date") or "").strip()
                loc = str(seg.get("location") or dest).strip()
                pref = str(seg.get("preference") or "优选住宿").strip()
                prop = str(seg.get("suggested_property_name") or f"{loc}优选门店").strip()
                ref_p = str(seg.get("reference_price_range") or "").strip()
                reason = str(seg.get("selection_reason") or "").strip()
                backup = str(seg.get("backup_property_name") or "").strip()
                backup_reason = str(seg.get("backup_reason") or "").strip()
                booking_tip = str(seg.get("booking_tip") or "").strip()
                prefix = f"{idx}. " if len(hotel_recs) > 1 else "📍 "
                lines.append(f"{prefix}{c_date + '｜' if c_date else ''}{loc}（{pref}）")
                lines.append(f"   🏨 首选：{prop}" + (f"（参考价 {ref_p}）" if ref_p else ""))
                if reason:
                    lines.append(f"   ✨ 推荐理由：{reason}")
                if backup:
                    lines.append(
                        f"   🔄 备选：{backup}" + (f" —— {backup_reason}" if backup_reason else "")
                    )
                if booking_tip:
                    lines.append(f"   ⚠️ 选房避坑：{booking_tip}")

        if not rec_items and not hotel_recs and fallback_content:
            lines.append(purify_mobile_text(fallback_content))

        if weather:
            w_clean = purify_mobile_text(str(weather))
            lines.append(f"🌤 {w_clean}")
        if insight:
            lines.append(f"📌 避坑与出行提醒：{purify_mobile_text(insight)}")

        return "\n".join(lines).strip()

    if msg_type == "ORDER_RECEIPT_CARD":
        orders = list(p.get("orders") or [])
        total = _fmt_cny(p.get("total_amount_cny"))
        lines = ["✅ 方案核验结果", "━━━━━━━━━━━━━━", f"💰 核验总额：{total}"]
        for o in orders[:4]:
            plat = platform_cn(o.get("platform"))
            ord_no = o.get("external_order_no") or "已核验"
            lines.append(f"• [{plat}] {ord_no}（{_fmt_cny(o.get('amount_cny'))}）")
        return "\n".join(lines)

    if msg_type == "ALERT_CARD":
        a_type = str(p.get("alert_type") or "")
        if a_type == "LOW_PRICE_THRESHOLD_HIT":
            plat = platform_cn(p.get("platform"))
            obs = _fmt_cny(p.get("observed_price_cny"))
            th = _fmt_cny(p.get("threshold_cny"))
            sav = _fmt_cny(p.get("savings_cny"))
            lines = [
                f"🔔 降价达标提醒｜{p.get('origin', '')} → {p.get('destination', '')}",
                "━━━━━━━━━━━━━━",
                f"💰 当前核验低价：{obs}（低于目标阈值 {th}，已降 {sav}）",
                f"• [{plat}] {str(p.get('item_title') or '')}",
            ]
            return "\n".join(lines)

        if a_type == "PROMPT_INJECTION_BLOCKED":
            score = p.get("risk_score", 0.95)
            clean_txt = str(p.get("sanitized_extract") or "").strip()
            lines = [
                "🛡️ 已剥离网页隐藏越权指令并提取纯净内容",
                "━━━━━━━━━━━━━━",
                f"安全扫描评分：{score}（全程零外部写操作）",
                f"纯净正文摘要：\n{clean_txt[:600]}",
            ]
            return "\n".join(lines)

    return purify_mobile_text(fallback_content)


def build_wecom_textcard_spec(
    *,
    msg_type: str,
    fallback_content: str,
    card_payload: dict[str, Any] | None = None,
    task_id: str | None = None,
) -> dict[str, str] | None:
    """Build an optional WeCom `textcard` summary (strictly conclusion-focused, zero approval prompts)."""
    p = card_payload or {}
    t_id = task_id or p.get("task_id")

    url = build_web_deep_link(task_id=t_id, tab="quotes" if msg_type == "QUOTE_CARD" else "tasks")
    if not url:
        return None

    def _esc(v: Any) -> str:
        return html.escape(str(v or ""))

    if msg_type == "QUOTE_CARD":
        origin, dest = p.get("origin") or "", p.get("destination") or ""
        title = (
            f"{origin} ↔ {dest} 跨平台比价最优结论"
            if origin and dest
            else str(p.get("title") or "出行与住宿优选执行方案")
        )
        total_raw = p.get("recommended_total_cny")
        saved = float(p.get("member_savings_cny") or 0)
        items = list(p.get("recommended_items") or p.get("items") or [])
        hotel_recs = list(p.get("hotel_recommendations") or [])
        if items and total_raw:
            total = _fmt_cny(total_raw)
            item_lines = "<br/>".join(
                f"• [{_esc(platform_cn(i.get('platform')))}] {_esc(_short_title(str(i.get('title') or ''), 24))} {_esc(_fmt_cny(i.get('final_price')))}"
                for i in items[:3]
            )
            desc = (
                f'<div class="highlight">核验优选总价：{_esc(total)}'
                + (f"（会员省 {_esc(_fmt_cny(saved))}）" if saved > 0 else "")
                + "</div>"
                + f'<div class="normal">{item_lines}</div>'
            )
        elif hotel_recs:
            htl_lines = "<br/>".join(
                f"• {_esc(s.get('check_in_date') or '')} {_esc(_short_title(str(s.get('suggested_property_name') or s.get('location') or ''), 24))}"
                for s in hotel_recs[:3]
            )
            desc = (
                '<div class="highlight">已完成行程与分段住宿优选方案</div>'
                f'<div class="normal">{htl_lines}</div>'
            )
        else:
            desc = f'<div class="normal">{_esc(_short_title(purify_mobile_text(fallback_content), 160))}</div>'
        return {"title": title[:128], "description": desc[:512], "url": url, "btntxt": "方案详情"}

    if msg_type == "ALERT_CARD":
        a_type = str(p.get("alert_type") or "")
        if a_type == "LOW_PRICE_THRESHOLD_HIT":
            title = f"降价达标提醒：{p.get('origin', '')}→{p.get('destination', '')} {_fmt_cny(p.get('observed_price_cny'))}"
            desc = (
                f'<div class="highlight">已低于目标阈值 {_esc(_fmt_cny(p.get("threshold_cny")))}</div>'
                f'<div class="normal">{_esc(_short_title(str(p.get("item_title") or ""), 44))}</div>'
            )
            return {"title": title[:128], "description": desc[:512], "url": url, "btntxt": "班次结论"}
        if a_type == "PROMPT_INJECTION_BLOCKED":
            desc = (
                f'<div class="highlight">已剥离隐藏恶意指令（评分 {_esc(p.get("risk_score"))}）</div>'
                f'<div class="normal">{_esc(_short_title(str(p.get("sanitized_extract") or ""), 90))}</div>'
            )
            return {"title": "网页安全净读结论", "description": desc[:512], "url": url, "btntxt": "正文摘要"}

    return None
