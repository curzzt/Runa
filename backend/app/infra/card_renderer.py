"""Server-Side High-DPI Mobile Visual Card Renderer (HTML -> 2x Retina PNG via Playwright).

Renders Runa's structured cards (`QUOTE_CARD`, `APPROVAL_CARD`, `ORDER_RECEIPT_CARD`,
`HUMAN_TAKEOVER_CARD`, `ALERT_CARD`) in Runa's Warm Editorial Paper & Precision Ink aesthetic
so users see crisp, magazine-grade visual cards directly inside WeChat chat bubbles.
"""

from __future__ import annotations

import asyncio
import html
import logging
from pathlib import Path
from typing import Any

from app.config import settings
from app.infra.wechat_formatter import platform_cn
from app.utils import new_id, now_cst

logger = logging.getLogger("runa.card_renderer")

CARD_STORAGE_DIR = Path("/tmp/runa_cards")
_RENDER_LOCK = asyncio.Lock()

_CARD_CSS = """
* { box-sizing: border-box; margin: 0; padding: 0; }
body {
  width: 420px;
  background: #F4EFE6;
  font-family: "WenQuanYi Zen Hei", "Noto Sans CJK SC", "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", -apple-system, BlinkMacSystemFont, sans-serif;
  color: #1A1F29;
  padding: 14px;
  -webkit-font-smoothing: antialiased;
}
.card {
  background: #FBF9F5;
  border: 1px solid #E3DACB;
  border-radius: 18px;
  overflow: hidden;
  box-shadow: 0 10px 28px rgba(26, 31, 41, 0.08);
}
.head {
  padding: 16px 18px 14px;
  border-bottom: 1px solid #ECE5D8;
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 10px;
}
.head.jade { background: linear-gradient(135deg, #F3FBF6 0%, #FBF9F5 70%); }
.head.amber { background: linear-gradient(135deg, #FFF8EE 0%, #FBF9F5 70%); }
.head.cinnabar { background: linear-gradient(135deg, #FFF3F1 0%, #FBF9F5 70%); }
.brand {
  font-size: 11px;
  font-weight: 700;
  letter-spacing: 0.08em;
  color: #6B7280;
  text-transform: uppercase;
  margin-bottom: 4px;
}
.title {
  font-size: 18px;
  font-weight: 700;
  line-height: 1.3;
  color: #1A1F29;
}
.pill {
  flex-shrink: 0;
  padding: 4px 10px;
  border-radius: 999px;
  font-size: 11px;
  font-weight: 700;
}
.pill.jade { background: #E3F7EC; color: #0A7B42; }
.pill.amber { background: #FEF0DC; color: #B45309; }
.pill.cinnabar { background: #FEE4E2; color: #B42318; }
.hero {
  padding: 14px 18px;
  display: flex;
  justify-content: space-between;
  align-items: baseline;
  background: #F6F2EA;
  border-bottom: 1px solid #ECE5D8;
}
.hero-label { font-size: 12px; color: #5B6472; font-weight: 600; }
.hero-price {
  font-size: 26px;
  font-weight: 800;
  color: #1A1F29;
  font-variant-numeric: tabular-nums;
}
.hero-sub {
  font-size: 12px;
  font-weight: 600;
  color: #0A7B42;
  margin-top: 2px;
  text-align: right;
}
.body { padding: 14px 18px; display: flex; flex-direction: column; gap: 10px; }
.row {
  background: #FFFFFF;
  border: 1px solid #EBE5DA;
  border-radius: 12px;
  padding: 11px 13px;
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 10px;
}
.row.best { border-color: #07C160; background: #F7FDF9; }
.row-left { min-width: 0; flex: 1; }
.plat-tag {
  display: inline-block;
  font-size: 11px;
  font-weight: 700;
  padding: 2px 7px;
  border-radius: 6px;
  background: #EEF2F7;
  color: #2C3A4E;
  margin-right: 6px;
}
.plat-tag.best { background: #07C160; color: #FFFFFF; }
.row-title {
  font-size: 13.5px;
  font-weight: 600;
  color: #1A1F29;
  margin-top: 4px;
  line-height: 1.35;
}
.row-meta { font-size: 11.5px; color: #6B7280; margin-top: 3px; }
.row-price {
  font-size: 16px;
  font-weight: 800;
  color: #1A1F29;
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}
.note {
  font-size: 12px;
  line-height: 1.55;
  white-space: pre-line;
  color: #4B5563;
  background: #F6F2EA;
  border-radius: 10px;
  padding: 9px 12px;
}
.foot {
  padding: 12px 18px;
  background: #1A1F29;
  color: #FBF9F5;
  display: flex;
  justify-content: space-between;
  align-items: center;
  font-size: 12px;
}
.foot-cta { font-weight: 700; color: #6CE9A6; }
.foot-time { color: #9CA3AF; font-size: 11px; font-variant-numeric: tabular-nums; }
"""


def _esc(val: Any) -> str:
    return html.escape(str(val or ""))


def _fmt_money(val: Any) -> str:
    try:
        n = float(val)
        return f"¥{n:,.0f}" if n.is_integer() else f"¥{n:,.2f}"
    except (TypeError, ValueError):
        return "¥0"


def build_card_html(
    *,
    msg_type: str,
    card_payload: dict[str, Any],
    approval_payload: dict[str, Any] | None = None,
) -> str:
    """Build self-contained HTML for a single mobile visual card (zero approval/backend redirect prompts)."""
    _ = approval_payload
    p = card_payload or {}
    ts_str = now_cst().strftime("%m-%d %H:%M")

    tone = "jade"
    badge = "最终执行方案"
    title = str(p.get("title") or "Runa 执行结论")
    hero_label = "核验优选总价"
    hero_value = ""
    hero_sub = ""
    rows_html: list[str] = []
    notes: list[str] = []
    cta = "已完成跨源查询与核验 · 结论可直接采用"

    if msg_type in ("QUOTE_CARD", "APPROVAL_CARD"):
        tone = "jade"
        badge = "优选执行结论"

        if msg_type == "QUOTE_CARD":
            orig, dest = p.get("origin") or "", p.get("destination") or ""
            if orig and dest:
                title = f"{orig} ↔ {dest} · 跨平台优选结论"
            total = p.get("recommended_total_cny") or 0
            saved = float(p.get("member_savings_cny") or 0)
            bgt = p.get("budget_limit_cny")
            if float(total or 0) > 0:
                hero_value = _fmt_money(total)
                sub_parts: list[str] = []
                if saved > 0:
                    sub_parts.append(f"会员已省 {_fmt_money(saved)}")
                if bgt:
                    sub_parts.append(f"预算 {_fmt_money(bgt)} 内" if float(total) <= float(bgt) else f"预算 {_fmt_money(bgt)}")
                hero_sub = " · ".join(sub_parts)

            tldr = str(p.get("tldr_summary") or "").strip()
            if tldr:
                notes.append(f"💡 省流结论：{tldr}")

            itinerary = str(p.get("itinerary_plan") or "").strip()
            if itinerary:
                notes.append(f"🗺️ 顺路行程安排：\n{itinerary}")

            rec_ids = {i.get("id") for i in (p.get("recommended_items") or []) if isinstance(i, dict)}
            items = list(p.get("recommended_items") or p.get("items") or [])
            for idx, item in enumerate(items[:5]):
                is_best = (item.get("id") in rec_ids) or idx == 0
                plat = platform_cn(item.get("platform"))
                disc = " · ".join(list(item.get("discount_conditions") or [])[:1])
                rows_html.append(
                    f'<div class="row {"best" if is_best else ""}">'
                    f'<div class="row-left">'
                    f'<span class="plat-tag {"best" if is_best else ""}">{_esc(plat)}</span>'
                    f'{"<span class=\"plat-tag\">优选结论</span>" if is_best else ""}'
                    f'<div class="row-title">{_esc(item.get("title"))}</div>'
                    f'{"<div class=\"row-meta\">" + _esc(disc) + "</div>" if disc else ""}'
                    f'</div>'
                    f'<div class="row-price">{_esc(_fmt_money(item.get("final_price")))}</div>'
                    f'</div>'
                )

            hotel_recs = list(p.get("hotel_recommendations") or [])
            if hotel_recs:
                for seg in hotel_recs[:4]:
                    c_date = str(seg.get("check_in_date") or "").strip()
                    loc = str(seg.get("location") or dest).strip()
                    pref = str(seg.get("preference") or "优选住宿").strip()
                    prop = str(seg.get("suggested_property_name") or f"{loc}优选门店").strip()
                    ref_p = str(seg.get("reference_price_range") or "精选推荐").strip()
                    reason = str(seg.get("selection_reason") or "").strip()
                    backup = str(seg.get("backup_property_name") or "").strip()
                    backup_reason = str(seg.get("backup_reason") or "").strip()
                    booking_tip = str(seg.get("booking_tip") or "").strip()
                    meta_blocks: list[str] = []
                    if reason:
                        meta_blocks.append(f"✨ 推荐理由：{_esc(reason)}")
                    if backup:
                        b_txt = f"🔄 备选：{_esc(backup)}" + (f"（{_esc(backup_reason)}）" if backup_reason else "")
                        meta_blocks.append(b_txt)
                    if booking_tip:
                        meta_blocks.append(f"⚠️ 避坑：{_esc(booking_tip)}")
                    meta_html = "".join(f'<div class="row-meta" style="margin-top:3px">{m}</div>' for m in meta_blocks)
                    rows_html.append(
                        f'<div class="row best">'
                        f'<div class="row-left">'
                        f'<span class="plat-tag best">{_esc(c_date or "住宿优选")}</span>'
                        f'<span class="plat-tag">{_esc(pref)}</span>'
                        f'<div class="row-title">首选：{_esc(prop)}</div>'
                        f'{meta_html}'
                        f'</div>'
                        f'<div class="row-price" style="font-size:13.5px">{_esc(ref_p)}</div>'
                        f'</div>'
                    )

            weather = (p.get("weather_info") or {}).get("summary")
            if weather:
                w_clean = str(weather).replace("（Open-Meteo 实时探测）", "").replace("Open-Meteo", "实时气象")
                notes.append(f"🌤 {w_clean}")
            insight = str(p.get("ai_insight") or "").strip()
            if insight:
                notes.append(f"📌 避坑与出行提醒：{insight}")
            cta = "方案结论已核验生成 · 附首选理由与备选平替"
        else:
            hero_label = "方案核验总额"
            hero_value = _fmt_money(p.get("amount_cny"))
            if p.get("budget_limit_cny"):
                hero_sub = f"预算 {_fmt_money(p.get('budget_limit_cny'))}"
            for item in list(p.get("items") or [])[:4]:
                plat = platform_cn(item.get("platform"))
                rows_html.append(
                    f'<div class="row best"><div class="row-left">'
                    f'<span class="plat-tag best">{_esc(plat)}</span>'
                    f'<div class="row-title">{_esc(item.get("title"))}</div>'
                    f'</div><div class="row-price">{_esc(_fmt_money(item.get("final_price")))}</div></div>'
                )
            cta = "方案结论已核验生成"

    elif msg_type == "ORDER_RECEIPT_CARD":
        tone = "jade"
        badge = "凭证已核验"
        title = "外部订单核验凭证"
        hero_label = "核验实付总额"
        hero_value = _fmt_money(p.get("total_amount_cny"))
        for o in list(p.get("orders") or [])[:4]:
            plat = platform_cn(o.get("platform"))
            rows_html.append(
                f'<div class="row best"><div class="row-left">'
                f'<span class="plat-tag best">{_esc(plat)}</span>'
                f'<div class="row-title">{_esc(o.get("item_summary"))}</div>'
                f'<div class="row-meta">订单号：{_esc(o.get("external_order_no") or "已登记")}</div>'
                f'</div><div class="row-price">{_esc(_fmt_money(o.get("amount_cny")))}</div></div>'
            )
        cta = "任务已完成 · 可一键沉淀为复用技能"

    elif msg_type == "HUMAN_TAKEOVER_CARD":
        tone = "amber"
        is_pay = p.get("takeover_type") == "REAL_PAYMENT_HANDOFF"
        badge = "官方收银台" if is_pay else "需本人接管"
        title = "请前往官方页面确认支付" if is_pay else f"{platform_cn(p.get('platform'))} 登录态续期"
        hero_label = "安全边界保护"
        hero_value = "本人确认" if is_pay else "会话挂起"
        if is_pay:
            for c in list(p.get("checkout_urls") or [])[:4]:
                plat = platform_cn(c.get("platform"))
                rows_html.append(
                    f'<div class="row"><div class="row-left">'
                    f'<span class="plat-tag">{_esc(plat)}</span>'
                    f'<div class="row-title">{_esc(c.get("title"))}</div>'
                    f'</div><div class="row-price">{_esc(_fmt_money(c.get("amount_cny")))}</div></div>'
                )
            cta = "付款后回复「已支付确认」归档"
        else:
            notes.append(str(p.get("reason") or "登录态已过期或触发安全人机验证，请本人在隔离浏览器完成授权。"))
            cta = "回复「恢复重试」或「改用公开价继续」"

    elif msg_type == "ALERT_CARD":
        a_type = str(p.get("alert_type") or "")
        if a_type == "LOW_PRICE_THRESHOLD_HIT":
            tone = "jade"
            badge = "降价命中"
            title = f"{p.get('origin', '')} → {p.get('destination', '')} 特惠提醒"
            hero_label = "当前核验低价"
            hero_value = _fmt_money(p.get("observed_price_cny"))
            hero_sub = f"低于阈值 {_fmt_money(p.get('threshold_cny'))} · 降 {_fmt_money(p.get('savings_cny'))}"
            rows_html.append(
                f'<div class="row best"><div class="row-left">'
                f'<span class="plat-tag best">{_esc(platform_cn(p.get("platform")))}</span>'
                f'<div class="row-title">{_esc(p.get("item_title"))}</div>'
                f'</div><div class="row-price">{_esc(hero_value)}</div></div>'
            )
            cta = "低价窗口转瞬即逝，建议及时锁定"
        else:
            tone = "cinnabar"
            badge = "已阻断注入"
            title = "安全护盾拦截报告"
            hero_label = "风险评分"
            hero_value = str(p.get("risk_score") or "0.95")
            hero_sub = "已物理隔离 · 零写操作派生"
            if p.get("sanitized_extract"):
                notes.append(f"纯净摘要：{str(p.get('sanitized_extract'))[:180]}")
            cta = "恶意隐藏指令已被剥离并写入审计日志"

    hero_html = ""
    if hero_value:
        hero_html = (
            f'<div class="hero">'
            f'<div class="hero-label">{_esc(hero_label)}</div>'
            f'<div><div class="hero-price">{_esc(hero_value)}</div>'
            f'{"<div class=\"hero-sub\">" + _esc(hero_sub) + "</div>" if hero_sub else ""}'
            f'</div></div>'
        )

    notes_html = "".join(f'<div class="note">{_esc(n)}</div>' for n in notes)
    body_html = "".join(rows_html) + notes_html

    return f"""<!doctype html>
<html lang="zh-CN">
<head><meta charset="UTF-8" /><style>{_CARD_CSS}</style></head>
<body>
  <div class="card" id="runa-card">
    <div class="head {tone}">
      <div>
        <div class="brand">Runa Personal AI OS</div>
        <div class="title">{_esc(title)}</div>
      </div>
      <div class="pill {tone}">{_esc(badge)}</div>
    </div>
    {hero_html}
    <div class="body">{body_html}</div>
    <div class="foot">
      <span class="foot-cta">{_esc(cta)}</span>
      <span class="foot-time">{_esc(ts_str)}</span>
    </div>
  </div>
</body>
</html>"""


async def render_card_png(
    *,
    msg_type: str,
    card_payload: dict[str, Any] | None,
    approval_payload: dict[str, Any] | None = None,
) -> tuple[str, Path] | None:
    """Render a structured card to a 2x Retina PNG under /tmp/runa_cards/<card_id>.png."""
    if not settings.wechat_card_images_enabled or not card_payload:
        return None
    if msg_type not in (
        "QUOTE_CARD",
        "APPROVAL_CARD",
        "ORDER_RECEIPT_CARD",
        "HUMAN_TAKEOVER_CARD",
        "ALERT_CARD",
    ):
        return None

    CARD_STORAGE_DIR.mkdir(parents=True, exist_ok=True)
    card_id = new_id("crd")
    out_path = CARD_STORAGE_DIR / f"{card_id}.png"
    html_doc = build_card_html(
        msg_type=msg_type,
        card_payload=card_payload,
        approval_payload=approval_payload,
    )

    try:
        from app.executors.browser_pool import (
            GLOBAL_CHROMIUM_SEMAPHORE,
            LOW_MEMORY_CHROMIUM_ARGS,
        )

        async with GLOBAL_CHROMIUM_SEMAPHORE, _RENDER_LOCK:
            from playwright.async_api import async_playwright

            async with async_playwright() as pw:
                browser = await pw.chromium.launch(
                    headless=True,
                    args=LOW_MEMORY_CHROMIUM_ARGS,
                )
                try:
                    page = await browser.new_page(
                        viewport={"width": 420, "height": 120},
                        device_scale_factor=2,
                    )
                    await page.set_content(html_doc, wait_until="load", timeout=5000)
                    await page.screenshot(path=str(out_path), full_page=True)
                finally:
                    await browser.close()

        # Prune oldest cached cards beyond 80 files to keep /tmp tidy
        try:
            pngs = sorted(CARD_STORAGE_DIR.glob("*.png"), key=lambda p: p.stat().st_mtime)
            for old in pngs[:-80]:
                old.unlink(missing_ok=True)
        except Exception:
            pass

        return card_id, out_path
    except Exception as exc:
        logger.warning("Card PNG rendering skipped (%s)", exc)
        return None
