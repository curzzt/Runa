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
        .replace("Independent Verifier 独立核验", "核验")
        .replace("Independent Verifier", "核验器")
        .replace("Open-Meteo", "实时气象")
        .replace("Sentinel L3", "安全审批")
        .replace("Sentinel L4", "支付安全")
        .replace("Sentinel", "安全护盾")
        .replace("版本化 Skill", "复用技能")
    )
    for en, cn in _PLATFORM_CN.items():
        if en != "12306":
            out = re.sub(rf"\b{en.upper()}\b", cn, out)
    for en, cn in _STATUS_CN.items():
        out = re.sub(rf"\b{en}\b", cn, out)
    return out.strip()


def format_compact_wechat_card(
    *,
    msg_type: str,
    fallback_content: str,
    card_payload: dict[str, Any] | None = None,
    task_id: str | None = None,
    approval_payload: dict[str, Any] | None = None,
) -> str:
    """Format a Runa card (or combined quote+approval) into a crisp 6-9 line WeChat mobile summary."""
    p = card_payload or {}
    t_id = task_id or p.get("task_id")

    if msg_type == "QUOTE_CARD":
        origin = p.get("origin") or ""
        dest = p.get("destination") or ""
        route = f"{origin} ↔ {dest}" if origin and dest else (p.get("title") or "跨平台比价")
        rec_items = list(p.get("recommended_items") or p.get("items") or [])
        total = p.get("recommended_total_cny") or 0
        saved = float(p.get("member_savings_cny") or 0)
        bgt = p.get("budget_limit_cny")
        uncovered = list(p.get("uncovered_sources") or [])
        weather = (p.get("weather_info") or {}).get("summary") or ""

        if not rec_items or float(total or 0) <= 0:
            lines = [f"🔍 {route} · 实时探测结果", "━━━━━━━━━━━━━━"]
            lines.append("暂未获取到可核验实时报价（绝不虚构价格）")
            for u in uncovered[:3]:
                lines.append(f"• {_short_title(str(u), 38)}")
            link = build_web_deep_link(task_id=t_id, tab="nodes")
            if link:
                lines.append(f"🔗 查看节点与详情：{link}")
            return "\n".join(lines)

        t_mode = str(p.get("transport_mode") or "bundle")
        lead_icon = "🚗" if t_mode == "self_drive" else ("🏨" if t_mode == "hotel_only" else "✈️")
        lines = [f"{lead_icon} {route} · 比价最优方案", "━━━━━━━━━━━━━━"]
        price_line = f"💰 合计：{_fmt_cny(total)}"
        tags: list[str] = []
        if saved > 0:
            tags.append(f"省 {_fmt_cny(saved)}")
        if bgt:
            tags.append("预算内" if float(total) <= float(bgt) else "超预算")
        if tags:
            price_line += f"（{' · '.join(tags)}）"
        lines.append(price_line)

        for item in rec_items[:4]:
            plat = platform_cn(item.get("platform"))
            t_short = _short_title(str(item.get("title") or ""), 20)
            lines.append(f"• [{plat}] {t_short} {_fmt_cny(item.get('final_price'))}")

        if weather:
            w_clean = purify_mobile_text(str(weather)).replace("（实时气象 实时探测）", "")
            lines.append(f"🌤 {_short_title(w_clean, 30)}")

        if approval_payload:
            lines.append("")
            lines.append("👇 回复「同意」确认 · 回复「拒绝」取消")
            link = build_web_deep_link(task_id=t_id, tab="quotes", approval_id=approval_payload.get("approval_id"))
        else:
            link = build_web_deep_link(task_id=t_id, tab="quotes")
        if link:
            lines.append(f"🔗 完整比价卡片：{link}")
        return "\n".join(lines)

    if msg_type == "APPROVAL_CARD":
        amt = _fmt_cny(p.get("amount_cny"))
        bgt = _fmt_cny(p.get("budget_limit_cny")) if p.get("budget_limit_cny") else None
        items = list(p.get("items") or [])
        is_reprice = p.get("reprice_status") == "REPRICED_NEW_APPROVAL"
        header = "⚠️ 价格变动 · 重新确认" if is_reprice else "🔐 待本人确认锁单"
        lines = [header, "━━━━━━━━━━━━━━"]
        lines.append(f"💰 锁定总额：{amt}" + (f"（预算上限 {bgt}）" if bgt else ""))
        for item in items[:3]:
            plat = platform_cn(item.get("platform"))
            lines.append(f"• [{plat}] {_short_title(str(item.get('title') or ''), 20)} {_fmt_cny(item.get('final_price'))}")
        lines.append("")
        lines.append("👇 回复「同意」确认 · 回复「拒绝」取消")
        link = build_web_deep_link(task_id=t_id, tab="tasks", approval_id=p.get("approval_id"))
        if link:
            lines.append(f"🔗 打开卡片详情：{link}")
        return "\n".join(lines)

    if msg_type == "ORDER_RECEIPT_CARD":
        orders = list(p.get("orders") or [])
        total = _fmt_cny(p.get("total_amount_cny"))
        lines = ["✅ 订单核验完成", "━━━━━━━━━━━━━━", f"💰 核验总额：{total}"]
        for o in orders[:4]:
            plat = platform_cn(o.get("platform"))
            ord_no = o.get("external_order_no") or "待出号"
            lines.append(f"• [{plat}] {ord_no}（{_fmt_cny(o.get('amount_cny'))}）")
        link = build_web_deep_link(task_id=t_id, tab="tasks")
        if link:
            lines.append(f"🔗 查看凭证与沉淀技能：{link}")
        return "\n".join(lines)

    if msg_type == "HUMAN_TAKEOVER_CARD":
        t_type = str(p.get("takeover_type") or "")
        checkout_urls = list(p.get("checkout_urls") or [])
        if t_type == "REAL_PAYMENT_HANDOFF" and checkout_urls:
            lines = ["💳 请前往官方页面完成付款", "━━━━━━━━━━━━━━"]
            for c in checkout_urls[:4]:
                plat = platform_cn(c.get("platform"))
                lines.append(f"• [{plat}] {_short_title(str(c.get('title') or ''), 18)} {_fmt_cny(c.get('amount_cny'))}")
                if c.get("url"):
                    lines.append(f"  {c['url']}")
            lines.append("")
            lines.append("👇 付款完成后回复「已支付确认」归档")
            return "\n".join(lines)

        plat = platform_cn(p.get("platform"))
        lines = [
            f"🔑 {plat} 需要本人登录确认",
            "━━━━━━━━━━━━━━",
            _short_title(str(p.get("reason") or "登录态已过期或触发安全验证"), 46),
            "",
            "👇 回复「恢复重试」或「改用公开价继续」",
        ]
        link = build_web_deep_link(task_id=t_id, tab="nodes")
        if link:
            lines.append(f"🔗 管理节点会话：{link}")
        return "\n".join(lines)

    if msg_type == "ALERT_CARD":
        a_type = str(p.get("alert_type") or "")
        if a_type == "LOW_PRICE_THRESHOLD_HIT":
            plat = platform_cn(p.get("platform"))
            obs = _fmt_cny(p.get("observed_price_cny"))
            th = _fmt_cny(p.get("threshold_cny"))
            sav = _fmt_cny(p.get("savings_cny"))
            lines = [
                f"🔔 降价命中！{p.get('origin', '')} → {p.get('destination', '')}",
                "━━━━━━━━━━━━━━",
                f"💰 现价：{obs}（低于阈值 {th}，降 {sav}）",
                f"• [{plat}] {_short_title(str(p.get('item_title') or ''), 24)}",
            ]
            link = build_web_deep_link(tab="skills")
            if link:
                lines.append(f"🔗 查看巡检监控：{link}")
            return "\n".join(lines)

        if a_type == "PROMPT_INJECTION_BLOCKED":
            score = p.get("risk_score", 0.95)
            clean_txt = _short_title(str(p.get("sanitized_extract") or ""), 90)
            lines = [
                "🛡️ 已拦截网页恶意注入指令",
                "━━━━━━━━━━━━━━",
                f"风险评分：{score} · 已物理阻断所有写操作",
                f"纯净摘要：{clean_txt}",
            ]
            link = build_web_deep_link(task_id=t_id, tab="sentinel")
            if link:
                lines.append(f"🔗 查看审计证据：{link}")
            return "\n".join(lines)

    return purify_mobile_text(fallback_content)


def build_wecom_textcard_spec(
    *,
    msg_type: str,
    fallback_content: str,
    card_payload: dict[str, Any] | None = None,
    task_id: str | None = None,
) -> dict[str, str] | None:
    """Build an official WeCom `textcard` payload (natively rendered as a rich card inside personal WeChat!)."""
    p = card_payload or {}
    t_id = task_id or p.get("task_id")

    tab_map = {
        "QUOTE_CARD": "quotes",
        "APPROVAL_CARD": "tasks",
        "ORDER_RECEIPT_CARD": "tasks",
        "HUMAN_TAKEOVER_CARD": "nodes",
        "ALERT_CARD": "sentinel",
    }
    url = build_web_deep_link(
        task_id=t_id,
        tab=tab_map.get(msg_type, "tasks"),
        approval_id=p.get("approval_id"),
    )
    if not url:
        return None

    def _esc(v: Any) -> str:
        return html.escape(str(v or ""))

    if msg_type == "QUOTE_CARD":
        origin, dest = p.get("origin") or "", p.get("destination") or ""
        title = f"{origin} ↔ {dest} 跨平台比价最优方案" if origin and dest else "跨平台比价结果"
        total = _fmt_cny(p.get("recommended_total_cny") or 0)
        saved = float(p.get("member_savings_cny") or 0)
        items = list(p.get("recommended_items") or p.get("items") or [])
        item_lines = "<br/>".join(
            f"• [{_esc(platform_cn(i.get('platform')))}] {_esc(_short_title(str(i.get('title') or ''), 22))} {_esc(_fmt_cny(i.get('final_price')))}"
            for i in items[:3]
        )
        desc = (
            f'<div class="highlight">核验总价：{_esc(total)}'
            + (f"（省 {_esc(_fmt_cny(saved))}）" if saved > 0 else "")
            + "</div>"
            + f'<div class="normal">{item_lines or "实时探测完成，点击查看渠道详情"}</div>'
            + '<div class="gray">点击打开完整 9 列比价台与审批控制面板</div>'
        )
        return {"title": title[:128], "description": desc[:512], "url": url, "btntxt": "查看比价卡片"}

    if msg_type == "APPROVAL_CARD":
        amt = _fmt_cny(p.get("amount_cny"))
        title = f"待确认锁单 · 总额 {amt}"
        items = list(p.get("items") or [])
        item_lines = "<br/>".join(
            f"• [{_esc(platform_cn(i.get('platform')))}] {_esc(_short_title(str(i.get('title') or ''), 22))}"
            for i in items[:3]
        )
        desc = (
            f'<div class="highlight">锁定金额：{_esc(amt)}（零自动扣款）</div>'
            f'<div class="normal">{item_lines}</div>'
            '<div class="gray">可直接回复「同意」/「拒绝」，或点击卡片一键审批</div>'
        )
        return {"title": title[:128], "description": desc[:512], "url": url, "btntxt": "前往审批"}

    if msg_type == "ORDER_RECEIPT_CARD":
        amt = _fmt_cny(p.get("total_amount_cny"))
        orders = list(p.get("orders") or [])
        ord_lines = "<br/>".join(
            f"• [{_esc(platform_cn(o.get('platform')))}] {_esc(o.get('external_order_no') or '待确认')}"
            for o in orders[:3]
        )
        desc = (
            f'<div class="highlight">核验总额：{_esc(amt)}</div>'
            f'<div class="normal">{ord_lines}</div>'
            '<div class="gray">点击查看完整订单凭证或一键沉淀复用技能</div>'
        )
        return {"title": "订单核验凭证已生成", "description": desc[:512], "url": url, "btntxt": "查看凭证"}

    if msg_type == "HUMAN_TAKEOVER_CARD":
        checkout_urls = list(p.get("checkout_urls") or [])
        primary_url = (
            checkout_urls[0].get("url")
            if checkout_urls and isinstance(checkout_urls[0], dict) and checkout_urls[0].get("url")
            else url
        )
        is_pay = p.get("takeover_type") == "REAL_PAYMENT_HANDOFF"
        title = "官方收银台下单与付款交接" if is_pay else f"{platform_cn(p.get('platform'))} 登录态需本人确认"
        desc = (
            f'<div class="normal">{_esc(_short_title(str(p.get("reason") or fallback_content), 90))}</div>'
            + (
                '<div class="highlight">完成后回复「已支付确认」归档</div>'
                if is_pay
                else '<div class="gray">可回复「恢复重试」或「改用公开价继续」</div>'
            )
        )
        return {
            "title": title[:128],
            "description": desc[:512],
            "url": str(primary_url),
            "btntxt": "去官方确认" if is_pay else "管理会话",
        }

    if msg_type == "ALERT_CARD":
        a_type = str(p.get("alert_type") or "")
        if a_type == "LOW_PRICE_THRESHOLD_HIT":
            title = f"降价命中！{p.get('origin', '')}→{p.get('destination', '')} {_fmt_cny(p.get('observed_price_cny'))}"
            desc = (
                f'<div class="highlight">低于目标阈值 {_esc(_fmt_cny(p.get("threshold_cny")))}</div>'
                f'<div class="normal">{_esc(_short_title(str(p.get("item_title") or ""), 40))}</div>'
            )
            return {"title": title[:128], "description": desc[:512], "url": url, "btntxt": "查看低价"}
        if a_type == "PROMPT_INJECTION_BLOCKED":
            desc = (
                f'<div class="highlight">已阻断隐藏恶意指令（风险分 {_esc(p.get("risk_score"))}）</div>'
                f'<div class="normal">{_esc(_short_title(str(p.get("sanitized_extract") or ""), 80))}</div>'
            )
            return {"title": "安全护盾已拦截网页注入攻击", "description": desc[:512], "url": url, "btntxt": "查看审计"}

    return None
