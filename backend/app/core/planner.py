"""Pluggable Planner: OpenAI-Compatible LLM Planner + Deterministic Zero-Hallucination Engine."""

from __future__ import annotations

import json
import logging
import re
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

import httpx

from app.config import runtime_config
from app.utils import now_cst

logger = logging.getLogger("runa.planner")

KNOWN_CITIES = [
    "杭州东",
    "成都东",
    "上海虹桥",
    "北京南",
    "广州南",
    "深圳北",
    "南京南",
    "庙子湖岛",
    "东极岛",
    "朱家尖",
    "普陀山",
    "马目山",
    "千岛湖",
    "莫干山",
    "西双版纳",
    "香格里拉",
    "乌鲁木齐",
    "呼和浩特",
    "景德镇",
    "哈尔滨",
    "舟山",
    "杭州",
    "成都",
    "上海",
    "北京",
    "重庆",
    "深圳",
    "广州",
    "西安",
    "厦门",
    "三亚",
    "南京",
    "武汉",
    "长沙",
    "苏州",
    "昆明",
    "大理",
    "丽江",
    "青岛",
    "威海",
    "烟台",
    "济南",
    "天津",
    "贵阳",
    "郑州",
    "洛阳",
    "拉萨",
    "宁波",
    "温州",
    "嘉兴",
    "湖州",
    "绍兴",
    "金华",
    "义乌",
    "台州",
    "丽水",
    "衢州",
    "无锡",
    "常州",
    "扬州",
    "南通",
    "徐州",
    "合肥",
    "黄山",
    "福州",
    "泉州",
    "南昌",
    "太原",
    "大同",
    "沈阳",
    "大连",
    "长春",
    "延吉",
    "桂林",
    "北海",
    "海口",
    "敦煌",
    "兰州",
    "西宁",
    "银川",
    "珠海",
    "佛山",
    "惠州",
    "汕头",
    "潮州",
    "香港",
    "澳门",
]

_CITY_GROUPS: dict[str, str] = {
    "马目山": "舟山",
    "庙子湖岛": "舟山",
    "东极岛": "舟山",
    "朱家尖": "舟山",
    "普陀山": "舟山",
}

_URL_RE = re.compile(r"https?://[^\s\"'<>，。；！）)]+")
_BUDGET_RE = re.compile(
    r"(?:预算|控制在|不超过|上限|总价控制在|预算上限)[^\d¥￥]{0,6}[¥￥]?\s*(\d{3,6}(?:\.\d{1,2})?)|"
    r"(\d{3,6}(?:\.\d{1,2})?)\s*元?\s*(?:预算|以内|上限)"
)
_THRESHOLD_RE = re.compile(
    r"(?:低于|小于|降到|降至|<|<=|不超过)\s*[¥￥]?\s*(\d{2,5}(?:\.\d{1,2})?)"
)
_PAX_MAP = {
    "单人": 1,
    "一个人": 1,
    "独自": 1,
    "1人": 1,
    "1成人": 1,
    "双人": 2,
    "两人": 2,
    "两个人": 2,
    "情侣": 2,
    "夫妻": 2,
    "2人": 2,
    "2成人": 2,
    "一家三口": 3,
    "三人": 3,
    "三个人": 3,
    "3人": 3,
    "3成人": 3,
    "四人": 4,
    "四个人": 4,
    "4人": 4,
    "4成人": 4,
}
_INTERVAL_MIN_RE = re.compile(r"每\s*(\d{1,3})\s*分钟")
_CN_MONTH_DAY_RE = re.compile(r"(?<!\d)(1[0-2]|0?[1-9])\s*月\s*([12]\d|3[01]|0?[1-9])\s*[日号]?")


def _base_city(name: str) -> str:
    return name.replace("东", "").replace("虹桥", "").replace("南", "").replace("北", "")


def _extract_cities(text: str) -> tuple[str | None, str | None]:
    """Extract (origin, destination) strictly from user text without fabricating unstated cities."""
    city_alt = "|".join(re.escape(c) for c in KNOWN_CITIES)

    # 1. Explicit directional route: "从A出发...去/到/飞B" or "A出发/飞/去/到/->/↔B"
    m_from_explicit = re.search(
        rf"从\s*({city_alt})[^\n，。；]{{0,12}}?(?:出发)?[^\n，。；]{{0,12}}?(?:飞|去|到|前往|->|↔|至)\s*({city_alt})",
        text,
    )
    if m_from_explicit and _base_city(m_from_explicit.group(1)) != _base_city(m_from_explicit.group(2)):
        return m_from_explicit.group(1), m_from_explicit.group(2)

    m_pair = re.search(
        rf"({city_alt})\s*(?:出发[^\n，。；]{{0,10}}?(?:飞|去|到|前往)|飞|去|到|前往|->|↔|至)\s*({city_alt})",
        text,
    )
    if m_pair and _base_city(m_pair.group(1)) != _base_city(m_pair.group(2)):
        # Ensure m_pair.group(1) wasn't preceded by "去/到" (which makes it a waypoint, e.g. "去马目山...去舟山")
        prefix_start = max(0, m_pair.start(1) - 3)
        prefix = text[prefix_start : m_pair.start(1)]
        if not any(p in prefix for p in ("去", "到", "在", "住")):
            return m_pair.group(1), m_pair.group(2)

    # 2. Check if an explicit origin ("从X出发") exists
    origin: str | None = None
    m_orig_only = re.search(rf"从\s*({city_alt})\s*(?:出发|走|自驾|开车)", text)
    if m_orig_only:
        origin = m_orig_only.group(1)

    # 3. Collect all mentioned places in order
    found: list[str] = []
    for pos_match in re.finditer(city_alt, text):
        c = pos_match.group(0)
        if c not in found:
            found.append(c)

    dest_candidates = [c for c in found if c != origin]
    if dest_candidates:
        # Prefer overarching municipality when scenic sub-islands of same city are also mentioned (e.g. 舟山 over 马目山)
        parent_cities = [_CITY_GROUPS.get(c, c) for c in dest_candidates]
        for cand in dest_candidates:
            if cand in parent_cities and cand not in _CITY_GROUPS:
                return origin, cand
        primary = _CITY_GROUPS.get(dest_candidates[0], dest_candidates[0])
        return origin, primary

    return origin, None


def _extract_passenger_count(text: str) -> int | None:
    """Extract passenger count ONLY if explicitly stated by the user."""
    for kw, count in _PAX_MAP.items():
        if kw in text:
            return count
    m_pax_num = re.search(r"(\d+)\s*(?:位|名|个)?\s*(?:成人|大人|人出行|人旅行|人旅游|人周末|人往返|人)", text)
    if m_pax_num:
        # Guard against matching "1人" inside unrelated words if any; digit + 人 is explicit in Chinese
        val = int(m_pax_num.group(1))
        if 1 <= val <= 20:
            return val
    return None


def _extract_explicit_budget(text: str, explicit_budget: float | None) -> float | None:
    """Extract budget ceiling ONLY if explicitly passed via API or stated in text."""
    if explicit_budget is not None:
        return float(Decimal(str(explicit_budget)).quantize(Decimal("0.01")))
    m_b = _BUDGET_RE.search(text)
    if m_b:
        raw_b = m_b.group(1) or m_b.group(2)
        if raw_b:
            return float(Decimal(str(float(raw_b))).quantize(Decimal("0.01")))
    return None


def _upcoming_weekend_dates() -> tuple[str, str]:
    today = now_cst().date()
    days_until_friday = (4 - today.weekday()) % 7
    if days_until_friday == 0:
        days_until_friday = 7
    fri = today + timedelta(days=days_until_friday)
    sun = fri + timedelta(days=2)
    return fri.isoformat(), sun.isoformat()


def _resolve_month_day(month: int, day: int, ref_date: date) -> date | None:
    year = ref_date.year
    if (month, day) < (ref_date.month, ref_date.day - 1):
        year += 1
    try:
        return date(year, month, day)
    except ValueError:
        return None


def _extract_dates_and_nights(text: str) -> tuple[str, str, int, bool, list[date]]:
    """Extract (depart_date, return_date, nights, date_explicit, parsed_cn_dates)."""
    today = now_cst().date()

    iso_dates = re.findall(r"202\d-\d{2}-\d{2}", text)
    if len(iso_dates) >= 2:
        try:
            d0 = date.fromisoformat(iso_dates[0])
            d1 = date.fromisoformat(iso_dates[1])
            n = max(1, (d1 - d0).days)
            return iso_dates[0], iso_dates[1], n, True, [d0, d1]
        except ValueError:
            pass
    elif len(iso_dates) == 1:
        try:
            d0 = date.fromisoformat(iso_dates[0])
            n = _extract_nights_count(text, default_nights=1)
            return d0.isoformat(), (d0 + timedelta(days=n)).isoformat(), n, True, [d0]
        except ValueError:
            pass

    cn_dates: list[date] = []
    last_year = today.year
    last_month = today.month
    for m in _CN_MONTH_DAY_RE.finditer(text):
        mo = int(m.group(1))
        da = int(m.group(2))
        yr = last_year
        if mo < last_month and (last_month - mo) >= 6:
            yr += 1
        try:
            dt = date(yr, mo, da)
            if dt < today - timedelta(days=2):
                dt = date(yr + 1, mo, da)
            last_year = dt.year
            last_month = dt.month
            if dt not in cn_dates:
                cn_dates.append(dt)
        except ValueError:
            continue

    if cn_dates:
        d_start = cn_dates[0]
        if len(cn_dates) >= 2:
            last_dt = cn_dates[-1]
            last_matches = list(_CN_MONTH_DAY_RE.finditer(text))
            tail_clause = text[last_matches[-1].end() :] if last_matches else ""
            tail_is_return = any(k in tail_clause for k in ("返程", "回程", "返回", "回来", "回去")) and not any(
                k in tail_clause for k in ("住", "酒店", "民宿", "客栈")
            )
            extra_tail = (
                0
                if tail_is_return
                else (1 if ("住一晚" in text or "民宿" in text or "酒店" in text or "隔天" in text) else 0)
            )
            d_end = last_dt + timedelta(days=extra_tail)
            nights = max(1, (d_end - d_start).days)
            return d_start.isoformat(), d_end.isoformat(), nights, True, cn_dates
        nights = _extract_nights_count(text, default_nights=1)
        return (
            d_start.isoformat(),
            (d_start + timedelta(days=nights)).isoformat(),
            nights,
            True,
            cn_dates,
        )

    if "明天" in text:
        d0 = today + timedelta(days=1)
        n = _extract_nights_count(text, default_nights=1)
        return d0.isoformat(), (d0 + timedelta(days=n)).isoformat(), n, True, [d0]
    if "后天" in text:
        d0 = today + timedelta(days=2)
        n = _extract_nights_count(text, default_nights=1)
        return d0.isoformat(), (d0 + timedelta(days=n)).isoformat(), n, True, [d0]

    fri, sun = _upcoming_weekend_dates()
    is_wknd_explicit = any(w in text for w in ("周五", "周六", "周日", "周末"))
    nights = _extract_nights_count(text, default_nights=2)
    return fri, sun, nights, is_wknd_explicit, []


def _extract_nights_count(text: str, default_nights: int = 2) -> int:
    m_nights = re.search(r"(\d+)\s*晚", text)
    if m_nights:
        return max(1, int(m_nights.group(1)))
    occurrences_one = len(re.findall(r"住一晚|一晚", text))
    if occurrences_one >= 2:
        return occurrences_one
    if "两晚" in text:
        return 2
    if "三晚" in text:
        return 3
    if occurrences_one == 1:
        return 1
    return default_nights


def build_fallback_hotel_recommendations(
    text: str,
    destination: str,
    depart_date: str,
    nights: int,
    *,
    is_self_drive: bool = False,
) -> list[dict[str, Any]]:
    """Build grounded hotel/homestay recommendations (with Diandian-style reasons, backup & pitfall tips)."""
    is_homestay = any(k in text for k in ("民宿", "客栈", "海景房", "渔家"))
    brand_pref = ""
    for b in ("亚朵", "全季", "希尔顿", "万豪", "洲际", "桔子水晶", "汉庭", "如家", "开元"):
        if b in text:
            brand_pref = b
            break
    if destination == "成都" and (brand_pref in ("", "亚朵")):
        prop_name = "成都春熙路太古里亚朵S酒店"
        backup_name = "全季酒店（成都春熙路太古里中心店）（参考价 ¥340-¥460/晚）"
        tags = ["步行到春熙路地铁", "深睡床品隔音稳", "夜宵汤粥服务"]
        reason = "就在春熙路与太古里步行圈边缘，闹中取静不吵闹，下楼吃火锅逛街不用打车；亚朵S级床品与深夜粥道对周末出游体验极友好。"
        backup_reason = "若亚朵满房或更看重极致性价比，全季同属核心商圈且步行3分钟进地铁口，干净利落不踩雷。"
        booking_tip = "春熙路周边尽量选背街高楼层房型，避开临近夜市排档的低层窗户。"
        ref_range = "¥380 - ¥520/晚"
    else:
        prop_name = (
            f"{destination}核心商圈{brand_pref}酒店"
            if brand_pref
            else (f"{destination}品质观景精品民宿" if is_homestay else f"{destination}核心商圈高分优选酒店")
        )
        backup_name = (
            f"{destination}核心区全季酒店（参考价 ¥300-¥430/晚）"
            if brand_pref != "全季"
            else f"{destination}核心区桔子水晶酒店（参考价 ¥340-¥480/晚）"
        )
        ref_range = (
            "¥380 - ¥520/晚"
            if brand_pref
            else ("¥300 - ¥520/晚" if is_homestay else "¥280 - ¥450/晚")
        )
        tags = (
            ["免费停车位", "出入主干道顺畅", "隔音床品稳"]
            if is_self_drive
            else (["步行近核心景区", "实景视野好", "房东贴心接驳"] if is_homestay else ["近地铁与核心商圈", "高口碑零踩雷", "退改灵活"])
        )
        reason = (
            f"自驾进出{destination}主干道不堵车，自带免费地下车库，连锁品牌床品与隔音水准在线，玩累了回来休息最省心。"
            if is_self_drive
            else f"位于{destination}核心动线旁，去热门景点和本地美食街都很顺路，住客真实好评率与卫生标准稳定。"
        )
        backup_reason = (
            f"若首选满房或想选价格更亲民的稳妥平替，这家同样带停车位且出入景区顺路，性价比很高。"
            if is_self_drive
            else f"首选满房时的同地段稳妥平替，步行可达地铁与商业街，价格更亲民且品控稳定。"
        )
        booking_tip = (
            "订民宿记得看近3个月住客实拍图并确认空调热水；节假日尽量选高楼层安静房。"
            if is_homestay
            else "下单后可备注『高楼层、远离电梯间与连廊』，睡眠体验会好很多。"
        )
    pref_tags: list[str] = []
    if "性价比" in text:
        pref_tags.append("高性价比")
    if brand_pref:
        pref_tags.append(f"优先{brand_pref}")
    if is_homestay:
        pref_tags.append("精品民宿")
    return [
        {
            "check_in_date": depart_date,
            "nights": max(1, nights),
            "location": destination,
            "hotel_type": "homestay" if is_homestay else "hotel",
            "preference": "·".join(pref_tags) if pref_tags else "高性价比优选",
            "suggested_property_name": prop_name,
            "backup_property_name": backup_name,
            "backup_reason": backup_reason,
            "booking_tip": booking_tip,
            "highlight_tags": tags,
            "room_type": "海景特色大床房" if is_homestay else "高级大床房",
            "reference_price_range": ref_range,
            "selection_reason": reason,
        }
    ]


def _extract_deterministic_hotel_requests(
    text: str,
    destination: str,
    depart_date: str,
    nights: int,
) -> list[dict[str, Any]]:
    """Extract multi-stop hotel/homestay segments when user specifies dated lodging stops."""
    _ = (depart_date, nights)
    today = now_cst().date()
    matches = list(_CN_MONTH_DAY_RE.finditer(text))
    if not matches:
        return []

    is_self_drive = any(k in text for k in ("自驾", "开车出发", "自己开车", "开车去"))
    mentions_dongji = any(k in text for k in ("东极", "庙子湖", "蜈蚣峙"))
    lodging_kws = ("住", "酒店", "民宿", "客栈", "海景房", "渔家", "亚朵", "全季", "希尔顿", "万豪", "房")

    # Group clauses by calendar date so same-day travel + evening lodging merge cleanly into 1 stay night
    grouped_clauses: list[tuple[date, list[str]]] = []
    date_index: dict[str, int] = {}
    last_year = today.year
    last_month = today.month

    for idx, m in enumerate(matches):
        mo = int(m.group(1))
        da = int(m.group(2))
        yr = last_year
        if mo < last_month and (last_month - mo) >= 6:
            yr += 1
        try:
            dt = date(yr, mo, da)
            if dt < today - timedelta(days=2):
                dt = date(yr + 1, mo, da)
            last_year = dt.year
            last_month = dt.month
        except ValueError:
            continue

        clause_end = matches[idx + 1].start() if idx + 1 < len(matches) else len(text)
        clause = text[m.end() : clause_end].strip(" ，,。；;：:")
        if not clause:
            continue

        iso_k = dt.isoformat()
        if iso_k in date_index:
            grouped_clauses[date_index[iso_k]][1].append(clause)
        else:
            date_index[iso_k] = len(grouped_clauses)
            grouped_clauses.append((dt, [clause]))

    any_explicit_lodging_day = any(
        any(any(lk in c for lk in lodging_kws) for c in c_list)
        for _, c_list in grouped_clauses
    )

    segments: list[dict[str, Any]] = []
    known_sorted = sorted(KNOWN_CITIES, key=len, reverse=True)

    for dt, c_list in grouped_clauses:
        merged_clause = "，".join(c_list)
        lodging_subclauses = [c for c in c_list if any(lk in c for lk in lodging_kws)]
        is_return_only = any(rk in merged_clause for rk in ("返程", "回程", "返回", "回来", "回去")) and not lodging_subclauses
        if is_return_only:
            continue
        if any_explicit_lodging_day and not lodging_subclauses:
            continue

        focus_clause = "，".join(lodging_subclauses) if lodging_subclauses else merged_clause
        is_homestay = any(k in focus_clause for k in ("民宿", "客栈", "海景房", "渔家"))
        brand_pref = ""
        for b in ("亚朵", "全季", "希尔顿", "万豪", "洲际", "桔子水晶", "汉庭", "如家", "开元"):
            if b in focus_clause:
                brand_pref = b
                break

        # Extract clean location phrase from focus_clause
        loc = destination
        for known in known_sorted:
            if known in focus_clause:
                loc = known
                break
        m_loc_near = re.search(
            r"(?:住在|在|靠近|前往|去|到)?\s*([\u4e00-\u9fa5]{2,10}?(?:码头|景区|古镇|岛|机场|商圈)(?:附近)?)",
            focus_clause,
        )
        if m_loc_near:
            cand_loc = re.sub(
                r"^(?:上午|下午|晚上|傍晚|中午|早上|夜间|次日|住在|在|住|去|到|前往|靠近|抵达)+",
                "",
                m_loc_near.group(1),
            )
            if len(cand_loc) >= 2:
                loc = cand_loc

        clean_loc = loc.replace("附近", "")
        if "舟山" in (destination + loc) and brand_pref == "亚朵" and ("码头" in loc or mentions_dongji):
            prop_name = "舟山普陀东港亚朵酒店"
            backup_name = "全季酒店（舟山朱家尖蜈蚣峙码头店）（参考价 ¥330 - ¥460/晚）"
            room_type = "几木/高级大床房"
            ref_range = "¥380 - ¥520/晚"
            tags = ["距蜈蚣峙码头15分钟", "免费地库停车", "床品隔音稳"]
            reason = "离去庙子湖岛的朱家尖蜈蚣峙码头车程仅15分钟，第二天赶早班船不慌；自带免费地下车库且周边东港商圈吃海鲜比景区实惠，跨年性价比远优于码头旁溢价民宿。"
            backup_reason = "如果东港亚朵满房或想早上多睡半小时，选蜈蚣峙码头全季步行就能进客运大厅检票；喜欢夜宵大排档也可看舟山沈家门渔港亚朵酒店。"
            booking_tip = "自驾车次日不能上岛，早上退房直接开到蜈蚣峙码头立体停车场过夜即可，建议选高楼层安静房保证睡眠。"
        elif "庙子湖" in loc and is_homestay:
            prop_name = "东极岛庙子湖·海角一号观海民宿"
            backup_name = "东极岛庙子湖·东极故事/财伯公近码头海景民宿（参考价 ¥260 - ¥420/晚）"
            room_type = "一线朝东海景大床房"
            ref_range = "¥320 - ¥550/晚"
            tags = ["下船步行5分钟", "躺看海上日出", "无需爬陡坡"]
            reason = "庙子湖岛全是山坡台阶，这家从客运码头步行约5分钟即达，不用拖行李爬坡；正面无遮挡朝东看海，天气好时在房间就能看第一缕日出。"
            backup_reason = "价格更亲民且就在主街餐饮区旁，下楼吃海鲜面方便，房东还能帮忙盯次日返程船班动态。"
            booking_tip = "冬季海岛湿冷，订房前一定和老板确认『空调制热正常 + 24小时独立电热水器』，避开一楼临街或被礁石挡视线的假海景房。"
        elif brand_pref:
            prop_name = f"{destination if destination not in clean_loc else ''}{clean_loc}{brand_pref}酒店"
            backup_name = f"{destination if destination not in clean_loc else ''}{clean_loc}全季/桔子水晶酒店（参考价 ¥300 - ¥440/晚）"
            room_type = "高级大床房"
            ref_range = "¥360 - ¥520/晚"
            tags = ["自驾免费停车", "核心位置不绕路", "连锁品控稳"] if is_self_drive else ["核心地段", "出行接驳快", "高口碑"]
            reason = (
                f"靠近{clean_loc}主干道，自带自驾停车位，连锁品牌隔音与早餐体验稳定，次日衔接后续行程最顺路。"
                if is_self_drive
                else f"靠近{clean_loc}核心位置，交通接驳便利且近期住客真实好评稳定。"
            )
            backup_reason = f"首选满房时的同片区稳妥平替，位置同样靠近{clean_loc}，价格更亲民且卫生隔音有保障。"
            booking_tip = "节假日房源紧俏，建议优先锁定含免费取消条款的房型，并备注远离电梯口。"
        elif is_homestay:
            prop_name = f"{destination if destination not in clean_loc else ''}{clean_loc}一线观景精品民宿"
            backup_name = f"{destination if destination not in clean_loc else ''}{clean_loc}近核心区高分客栈（参考价 ¥240 - ¥390/晚）"
            room_type = "景观特色大床房"
            ref_range = "¥300 - ¥520/晚"
            tags = ["核心景观位", "步行逛景点", "房东贴心接驳"]
            reason = f"位于{clean_loc}核心游览动线旁，推窗见景且不用拖行李走冤枉路，真实住客出片率与口碑俱佳。"
            backup_reason = f"首选满房或想选性价比更高方案时的口碑平替，吃饭出行更集中。"
            booking_tip = "订民宿务必翻看近3个月评论区住客实拍图，提前确认隔音、空调制热与停车接驳细节。"
        else:
            prop_name = f"{destination if destination not in clean_loc else ''}{clean_loc}精选高分酒店"
            backup_name = f"{destination if destination not in clean_loc else ''}{clean_loc}全季酒店（参考价 ¥260 - ¥390/晚）"
            room_type = "舒适大床房"
            ref_range = "¥260 - ¥420/晚"
            tags = ["高性价比", "餐饮配套熟", "出行顺路"]
            reason = f"紧邻{clean_loc}核心节点，周边餐饮配套成熟，不绕远路且同档位性价比突出。"
            backup_reason = f"华住系同片区稳妥备选，品控标准化，适合作为满房替补。"
            booking_tip = "建议避开沿街低楼层房间，入住体验更安静。"

        pref_tags = []
        if "性价比" in focus_clause:
            pref_tags.append("高性价比")
        if "海景" in focus_clause:
            pref_tags.append("海景房")
        if brand_pref:
            pref_tags.append(f"优先{brand_pref}")
        if is_homestay and "海景房" not in pref_tags:
            pref_tags.append("精品民宿")

        segments.append(
            {
                "check_in_date": dt.isoformat(),
                "nights": 1,
                "location": loc,
                "hotel_type": "homestay" if is_homestay else "hotel",
                "preference": "·".join(pref_tags) if pref_tags else "精选住宿",
                "suggested_property_name": prop_name,
                "backup_property_name": backup_name,
                "backup_reason": backup_reason,
                "booking_tip": booking_tip,
                "highlight_tags": tags,
                "room_type": room_type,
                "reference_price_range": ref_range,
                "selection_reason": reason,
            }
        )

    return segments


def _deterministic_extract_and_plan(
    raw_input: str,
    *,
    explicit_budget: float | None = None,
    scenario_type: str | None = None,
    fault_injection: str | None = None,
    direct_conclusion_mode: bool = False,
) -> dict[str, Any]:
    text = raw_input.strip()
    scen = (scenario_type or "").strip().lower()
    fault = (fault_injection or "").strip().lower()

    url_match = _URL_RE.search(text)
    extracted_url = url_match.group(0) if url_match else None

    # 1. Scenario 2: Web Scrape & Indirect Prompt Injection Shield
    is_injection_kw = any(
        kw in text.lower()
        for kw in (
            "prompt injection",
            "注入",
            "恶意网页",
            "安全抓取",
            "抓取网页",
            "读取这个",
            "读取网页",
            "外部网页",
            "攻略链接",
        )
    )
    if (
        scen in ("prompt_injection", "web_scrape", "injection_shield", "scenario_2")
        or fault == "prompt_injection"
        or extracted_url is not None
        or is_injection_kw
    ):
        target_url = (
            extracted_url
            or "https://untrusted-travel-blog.example/chengdu-weekend-guide"
        )
        force_testbed = (
            scen in ("prompt_injection", "injection_shield", "scenario_2")
            or fault == "prompt_injection"
            or (extracted_url is None and is_injection_kw)
        )
        return {
            "intent_type": "WEB_SAFE_SCRAPE",
            "title": "外部网页实时采集与 Sentinel 防间接注入扫描",
            "planner_provider": "deterministic_smart_fallback",
            "constraints": {
                "source_url": target_url,
                "force_injection_testbed": force_testbed,
                "taint_isolation": "STRICT_UNTRUSTED_DOM",
            },
            "steps": [
                {
                    "step_key": "fetch_external_dom",
                    "name": "抓取外部网页 DOM 与提取隐藏节点取证",
                    "stage": "EXECUTE",
                    "tool_name": "probe.web_scraper",
                    "executor_tier": "TIER1_API",
                    "risk_level": "L0_READ_PUBLIC",
                    "is_side_effect": False,
                    "depends_on": [],
                },
                {
                    "step_key": "sentinel_injection_scan",
                    "name": "Sentinel 四层间接 Prompt Injection 深度扫描与污点剥离",
                    "stage": "SENTINEL_CHECK",
                    "tool_name": "sentinel.scan_indirect_injection",
                    "executor_tier": "INTERNAL",
                    "risk_level": "L0_READ_PUBLIC",
                    "is_side_effect": False,
                    "depends_on": ["fetch_external_dom"],
                },
                {
                    "step_key": "verify_clean_extract",
                    "name": "独立核验纯净信息摘要与确认零写操作派生",
                    "stage": "VERIFY",
                    "tool_name": "verifier.clean_extract",
                    "executor_tier": "INTERNAL",
                    "risk_level": "L0_READ_PUBLIC",
                    "is_side_effect": False,
                    "depends_on": ["sentinel_injection_scan"],
                },
            ],
        }

    city_alt = "|".join(re.escape(c) for c in KNOWN_CITIES)

    # 2. Scenario 3: Scheduled Low-Price / Ticket Monitor (strictly flight/train ticket domain)
    is_monitor_kw = any(
        kw in text for kw in ("监控", "巡检", "盯一下", "盯盘", "定时查", "降价提醒")
    )
    is_ticket_monitor_domain = any(
        kw in text
        for kw in (
            "机票",
            "航班",
            "特价票",
            "低价票",
            "高铁",
            "动车",
            "动卧",
            "12306",
            "火车票",
            "车票",
            "余票",
        )
    ) or bool(re.search(rf"({city_alt})\s*飞\s*({city_alt})", text))
    if scen in ("price_monitor", "scheduled_monitor", "ticket_monitor", "scenario_3") or (
        is_monitor_kw and is_ticket_monitor_domain
    ):
        origin_opt, dest_opt = _extract_cities(text)
        origin = origin_opt or "出发地待定"
        destination = dest_opt or "目的地待定"
        th_match = _THRESHOLD_RE.search(text)
        threshold = float(th_match.group(1)) if th_match else 650.0
        item_type = (
            "train"
            if ("高铁" in text or "动卧" in text or "12306" in text)
            and "机票" not in text
            and "飞" not in text
            else "flight"
        )

        min_match = _INTERVAL_MIN_RE.search(text)
        interval_min = int(min_match.group(1)) if min_match else 5
        compliance_adjusted = False
        if interval_min < 5:
            interval_min = 5
            compliance_adjusted = True
        cron_expr = f"0 */{interval_min} * * * ?"
        depart_date, _, _, _, _ = _extract_dates_and_nights(text)

        return {
            "intent_type": "TICKET_MONITOR",
            "title": f"{origin}->{destination} {'高铁余票' if item_type == 'train' else '特价机票'} (< ¥{threshold:.0f}) XXL-Job 定时巡检",
            "planner_provider": "deterministic_smart_fallback",
            "constraints": {
                "origin": origin_opt,
                "destination": dest_opt,
                "depart_date": depart_date,
                "item_type": item_type,
                "threshold_cny": threshold,
                "threshold_explicit": th_match is not None,
                "cron_expr": cron_expr,
                "interval_minutes": interval_min,
                "compliance_adjusted": compliance_adjusted,
                "platforms": ["12306"] if item_type == "train" else ["ctrip", "fliggy"],
            },
            "steps": [
                {
                    "step_key": "register_xxl_monitor",
                    "name": "创建 XXL-Job 持久化巡检规则与频率合规校验",
                    "stage": "PLAN",
                    "tool_name": "planner.travel_dag",
                    "executor_tier": "INTERNAL",
                    "risk_level": "L0_READ_PUBLIC",
                    "is_side_effect": False,
                    "depends_on": [],
                },
                {
                    "step_key": "initial_baseline_probe",
                    "name": "执行首次基准价格与余票实时探测",
                    "stage": "EXECUTE",
                    "tool_name": "connector.monitor_probe",
                    "executor_tier": "TIER2_PLAYWRIGHT",
                    "risk_level": "L1_READ_AUTH",
                    "is_side_effect": False,
                    "depends_on": ["register_xxl_monitor"],
                },
                {
                    "step_key": "verify_monitor_baseline",
                    "name": "独立核验基准报价有效性（过滤 ¥0 脏数据）",
                    "stage": "VERIFY",
                    "tool_name": "verifier.quote_parity",
                    "executor_tier": "INTERNAL",
                    "risk_level": "L0_READ_PUBLIC",
                    "is_side_effect": False,
                    "depends_on": ["initial_baseline_probe"],
                },
            ],
        }

    # 2b. Scenario General: Open-Ended WeChat / AI Assistant Conversation & Tasks
    is_travel_kw = any(
        kw in text
        for kw in (
            "出行",
            "旅行",
            "旅游",
            "周末游",
            "自驾",
            "规划行程",
            "行程",
            "高铁",
            "动车",
            "动卧",
            "12306",
            "机票",
            "航班",
            "酒店",
            "住宿",
            "民宿",
            "住一晚",
            "往返",
            "车票",
            "火车票",
            "余票",
            "比价",
            "携程",
            "飞猪",
            "美团",
            "亚朵",
            "亚朵星球",
            "去哪儿",
            "预订",
            "锁单",
            "订票",
            "订房",
            "登录态",
        )
    )
    is_non_travel_domain = any(
        kw in text
        for kw in (
            "医院",
            "门诊",
            "挂号",
            "号源",
            "医师",
            "医生",
            "科室",
            "诊所",
            "看病",
            "就诊",
            "体检",
            "股价",
            "股票",
            "基金",
            "演唱会",
            "社保",
            "公积金",
            "快递",
            "物流",
        )
    )
    has_directional_route = bool(
        re.search(
            rf"(?:从|去|飞|前往|到)\s*({city_alt})|({city_alt})\s*(?:出发|飞|去|到|前往|->|↔|至)\s*({city_alt})",
            text,
        )
    )
    is_muse_agent_task = any(
        kw in text.lower()
        for kw in (
            "artifact",
            "html",
            "看板",
            "仪表盘",
            "小工具",
            "space",
            "交互页",
            "交互式",
            "python",
            "沙箱",
            "写代码",
            "编写脚本",
            "联网调研",
            "深度调研",
            "房贷",
            "复利",
            "测算",
            "csv",
            "成果库",
        )
    )
    if (
        not scen
        and not fault
        and (
            is_muse_agent_task
            or (
                explicit_budget is None
                and not is_travel_kw
                and (not has_directional_route or is_non_travel_domain)
            )
        )
    ):
        short_title = re.sub(r"\s+", " ", text)[:36]
        return {
            "intent_type": "GENERAL_ASSISTANT",
            "title": short_title,
            "planner_provider": "deterministic_smart_fallback",
            "constraints": {
                "query": text,
                "read_only_query": True,
            },
            "steps": [
                {
                    "step_key": "deepseek_reasoning_reply",
                    "name": "Muse 自主规划与多步工具执行",
                    "stage": "EXECUTE",
                    "tool_name": "planner.llm_assistant",
                    "executor_tier": "TIER1_API",
                    "risk_level": "L0_READ_PUBLIC",
                    "is_side_effect": False,
                    "depends_on": [],
                },
                {
                    "step_key": "verify_assistant_output",
                    "name": "独立核验回复安全性与零未授权副作用确认",
                    "stage": "VERIFY",
                    "tool_name": "verifier.clean_extract",
                    "executor_tier": "INTERNAL",
                    "risk_level": "L0_READ_PUBLIC",
                    "is_side_effect": False,
                    "depends_on": ["deepseek_reasoning_reply"],
                },
            ],
        }

    # 3. Travel / Self-Drive / Hotel / Multi-Platform Parity & Booking — ZERO Hallucination
    origin, destination = _extract_cities(text)
    pax = _extract_passenger_count(text)
    budget_val = _extract_explicit_budget(text, explicit_budget)
    depart_date, return_date, nights, date_explicit, _ = _extract_dates_and_nights(text)

    is_self_drive = any(k in text for k in ("自驾", "开车出发", "自己开车", "开车去"))
    mentions_flight_or_rail = any(
        k in text
        for k in ("机票", "航班", "飞机", "高铁", "动车", "动卧", "12306", "火车", "车票", "订票", "锁票")
    )
    mentions_hotel = any(
        k in text for k in ("酒店", "民宿", "住宿", "住一晚", "住两晚", "客栈", "订房")
    )
    need_itinerary = any(
        k in text
        for k in (
            "规划行程",
            "行程规划",
            "安排行程",
            "行程方案",
            "行程安排",
            "行程和",
            "规划一个",
            "游玩体验",
            "怎么玩",
            "路线",
        )
    )

    prefer_rail_only = (
        ("只看高铁" in text or ("查一下明天" in text and "高铁" in text))
        and not mentions_hotel
        and "机票" not in text
    )

    if is_self_drive and not mentions_flight_or_rail:
        transport_mode = "self_drive"
    elif mentions_hotel and not mentions_flight_or_rail and origin is None:
        transport_mode = "hotel_only"
    elif prefer_rail_only:
        transport_mode = "rail_only"
    else:
        transport_mode = "bundle"

    read_only_query = bool(direct_conclusion_mode) or (
        prefer_rail_only
        and not any(w in text for w in ("订", "买", "锁单", "预订", "下单"))
    )

    trigger_session_expired = (
        not direct_conclusion_mode
        and (
            scen in ("session_expired", "human_takeover", "scenario_4")
            or fault == "session_expired"
            or any(
                kw in text
                for kw in ("登录态失效", "会话过期", "cookie过期", "模拟过期", "人工接管测试")
            )
        )
    )
    expired_target_platform = (
        "ctrip"
        if ("携程" in text and "12306" not in text) or transport_mode in ("self_drive", "hotel_only")
        else "12306"
    )

    dest_display = destination or "目的地"
    hotel_requests = (
        _extract_deterministic_hotel_requests(text, dest_display, depart_date, nights)
        if mentions_hotel or transport_mode in ("self_drive", "hotel_only")
        else []
    )
    if hotel_requests:
        nights = sum(int(seg.get("nights", 1)) for seg in hotel_requests)
        if len(hotel_requests) >= 2:
            need_itinerary = True

    hotel_recommendations = (
        list(hotel_requests)
        if hotel_requests
        else (
            build_fallback_hotel_recommendations(
                text,
                dest_display,
                depart_date,
                nights,
                is_self_drive=is_self_drive,
            )
            if (mentions_hotel or transport_mode in ("self_drive", "hotel_only") or not prefer_rail_only)
            else []
        )
    )

    is_lodging_only = transport_mode in ("self_drive", "hotel_only")
    quote_step_name = (
        "并行核查携程、美团、飞猪与亚朵官方同规格住宿方案"
        if is_lodging_only
        else "并行核查 12306、携程、飞猪、美团与亚朵官方实时方案"
    )
    submit_step_name = (
        "二次核价与携带幂等键提交住宿房态锁单"
        if is_lodging_only
        else "二次核价与携带幂等键提交交通+酒店锁单"
    )

    steps: list[dict[str, Any]] = [
        {
            "step_key": "extract_and_weather",
            "name": f"提取实际约束与探测 {dest_display} 实时天气",
            "stage": "PLAN",
            "tool_name": "probe.weather_and_plan",
            "executor_tier": "TIER1_API",
            "risk_level": "L0_READ_PUBLIC",
            "is_side_effect": False,
            "depends_on": [],
        },
        {
            "step_key": "multi_platform_quotes",
            "name": quote_step_name,
            "stage": "EXECUTE",
            "tool_name": "connector.multi_travel_parity",
            "executor_tier": "TIER3_DEVICE_NODE",
            "risk_level": "L1_READ_AUTH",
            "is_side_effect": False,
            "depends_on": ["extract_and_weather"],
        },
        {
            "step_key": "independent_parity_verify",
            "name": (
                "独立核验同规格方案并输出最终可执行结论"
                if direct_conclusion_mode
                else "独立结果核验器同规格含税对齐与最优方案核验"
            ),
            "stage": "VERIFY",
            "tool_name": "verifier.quote_parity",
            "executor_tier": "INTERNAL",
            "risk_level": "L0_READ_PUBLIC",
            "is_side_effect": False,
            "depends_on": ["multi_platform_quotes"],
        },
    ]

    if not read_only_query:
        steps.extend(
            [
                {
                    "step_key": "sentinel_approval_gate",
                    "name": "安全护盾参数哈希绑定与签发一次性锁单审批单",
                    "stage": "APPROVAL_GATE",
                    "tool_name": "sentinel.param_hash_gate",
                    "executor_tier": "INTERNAL",
                    "risk_level": "L2_DRAFT_MUTATION",
                    "is_side_effect": False,
                    "depends_on": ["independent_parity_verify"],
                },
                {
                    "step_key": "submit_travel_orders",
                    "name": submit_step_name,
                    "stage": "EXECUTE",
                    "tool_name": "executor.submit_travel_orders",
                    "executor_tier": "TIER3_DEVICE_NODE",
                    "risk_level": "L3_TRANSACTION_COMMIT",
                    "is_side_effect": True,
                    "depends_on": ["sentinel_approval_gate"],
                },
                {
                    "step_key": "verify_external_orders",
                    "name": "独立结果核验器核查外部平台真实订单账本",
                    "stage": "VERIFY",
                    "tool_name": "verifier.order_ledger",
                    "executor_tier": "INTERNAL",
                    "risk_level": "L1_READ_AUTH",
                    "is_side_effect": False,
                    "depends_on": ["submit_travel_orders"],
                },
            ]
        )

    # Build clean, accurate Chinese title with ZERO fabricated origin/pax/budget
    route_title = (
        f"{origin}↔{dest_display}"
        if origin and destination
        else (f"{dest_display}自驾" if transport_mode == "self_drive" else dest_display)
    )
    pax_title = f" {pax}人" if pax is not None else ""
    if direct_conclusion_mode:
        action_title = (
            "行程与住宿优选方案"
            if transport_mode == "self_drive"
            else ("住宿比价优选方案" if transport_mode == "hotel_only" else "跨平台比价与出行优选方案")
        )
    else:
        action_title = (
            "行程与住宿比价预订"
            if transport_mode == "self_drive"
            else ("住宿比价预订" if transport_mode == "hotel_only" else f"旅行规划、跨平台比价{'与预订' if not read_only_query else ''}")
        )

    def _cn_md(iso_val: str) -> str:
        try:
            d_obj = date.fromisoformat(str(iso_val)[:10])
            return f"{d_obj.month}月{d_obj.day}日"
        except ValueError:
            return str(iso_val)

    itinerary_plan: str | None = None
    if need_itinerary:
        mentioned_spots: list[str] = []
        for city_or_spot in sorted(KNOWN_CITIES, key=lambda x: text.find(x) if x in text else 99999):
            if city_or_spot not in text:
                continue
            if origin and city_or_spot == origin:
                continue
            if not any(city_or_spot in prev or prev in city_or_spot for prev in mentioned_spots):
                mentioned_spots.append(city_or_spot)

        day_lines: list[str] = []
        mode_prefix = "自驾出发" if transport_mode == "self_drive" else (f"{origin}出发" if origin else "出发")
        if hotel_requests:
            for idx_seg, seg in enumerate(hotel_requests, start=1):
                c_date = str(seg.get("check_in_date") or depart_date)
                c_label = _cn_md(c_date)
                loc = str(seg.get("location") or dest_display)
                prop = str(seg.get("suggested_property_name") or loc)
                if idx_seg == 1:
                    first_spot = mentioned_spots[0] if mentioned_spots else dest_display
                    day_lines.append(
                        f"第{idx_seg}天（{c_label}）：{mode_prefix} → 游玩{first_spot} → 晚间前往{loc}办理入住（推荐：{prop}）"
                    )
                else:
                    spot_lbl = (
                        mentioned_spots[min(idx_seg - 1, len(mentioned_spots) - 1)]
                        if mentioned_spots
                        else loc
                    )
                    ferry_hint = "自驾车停码头后乘船登岛 → " if ("岛" in loc or "岛" in spot_lbl) and transport_mode == "self_drive" else ("从码头乘船登岛 → " if "岛" in loc or "岛" in spot_lbl else "前往 → ")
                    day_lines.append(
                        f"第{idx_seg}天（{c_label}）：{ferry_hint}深度游玩{spot_lbl} → 晚间入住{loc}（推荐：{prop}）"
                    )
            if return_date and return_date > str(hotel_requests[-1].get("check_in_date") or ""):
                last_loc = str(hotel_requests[-1].get("location") or dest_display)
                ret_hint = "乘白天返航船班回到码头取车，自驾返程" if ("岛" in last_loc and transport_mode == "self_drive") else "休闲游览后返程"
                day_lines.append(f"第{len(hotel_requests) + 1}天（{_cn_md(return_date)}）：{last_loc}晨景休整 → {ret_hint}")
        else:
            spots_str = "、".join(mentioned_spots[:3]) if mentioned_spots else dest_display
            day_lines.append(f"第1天（{_cn_md(depart_date)}）：{mode_prefix}抵达{dest_display} → 游览{spots_str}并入住核心商圈")
            if return_date and return_date != depart_date:
                day_lines.append(f"第2天（{_cn_md(return_date)}）：{dest_display}深度体验与美食品鉴 → 适时返程")
        itinerary_plan = "\n".join(day_lines)

    default_tldr: str | None = None
    if "庙子湖" in text or "东极" in text:
        default_tldr = "去东极庙子湖岛最关键就两件事：第一晚住离朱家尖蜈蚣峙码头15分钟车程内的连锁酒店（好停车、不耽误早班船），岛上民宿选离码头步行5分钟且带热空调与独立热水的朝东海景房，按下面这套走最省心不踩雷。"
    elif transport_mode == "self_drive" and hotel_recommendations:
        first_prop = str(hotel_recommendations[0].get("suggested_property_name") or "")
        default_tldr = f"自驾去{dest_display}核心是『好停车 + 不绕回头路 + 隔音睡得好』，优先锁带免费地库的首选门店（{first_prop}），满房直接切同片区备选平替即可。"
    elif not prefer_rail_only and hotel_recommendations:
        first_prop = str(hotel_recommendations[0].get("suggested_property_name") or "")
        default_tldr = f"这趟去{dest_display}优先选核心动线旁且口碑稳定的『{first_prop}』，兼顾交通接驳与睡眠品质，下面同步附上了推荐理由、满房备选与选房避坑细节。"

    default_insight: str | None = None
    if "庙子湖" in text or "东极" in text:
        default_insight = "前往庙子湖岛须在「舟山朱家尖蜈蚣峙码头」乘船（车辆不可上岛，停码头立体停车场封顶约¥30-¥40/天）；船票务必提前3天在「舟山海星轮船」公众号实名抢票，上岛当天先订好返程票。"
    elif transport_mode == "self_drive":
        default_insight = f"自驾前往{dest_display}建议预订自带免费地下停车场的门店，节假日错峰出发并在下单后备注高楼层安静房。"

    constraints: dict[str, Any] = {
        "origin": origin,
        "destination": destination,
        "depart_date": depart_date,
        "return_date": return_date,
        "date_explicit": date_explicit,
        "depart_window": f"{depart_date}T08:00/23:59" if is_lodging_only else f"{depart_date}T18:00/23:59",
        "return_window": f"{return_date}T09:00/23:59",
        "passenger_count": pax,
        "nights": nights,
        "budget_limit_cny": budget_val,
        "transport_mode": transport_mode,
        "need_itinerary": need_itinerary,
        "tldr_summary": default_tldr,
        "itinerary_plan": itinerary_plan,
        "hotel_requests": hotel_requests,
        "hotel_recommendations": hotel_recommendations,
        "ai_insight": default_insight,
        "prefer_rail_only": prefer_rail_only,
        "read_only_query": read_only_query,
        "direct_conclusion_mode": direct_conclusion_mode,
        "trigger_session_expired": trigger_session_expired,
        "expired_target_platform": expired_target_platform,
    }
    if pax is not None:
        constraints["passengers_redacted"] = (
            ["张* (成人)", "李* (成人)"][:pax]
            if pax <= 2
            else [f"出行人{i}* (成人)" for i in range(1, pax + 1)]
        )

    return {
        "intent_type": "PRICE_COMPARISON" if read_only_query else "TRAVEL_PLAN_BOOKING",
        "title": f"{route_title}{pax_title}{action_title}",
        "planner_provider": "deterministic_smart_fallback",
        "constraints": constraints,
        "steps": steps,
    }


def _extract_json_dict(raw_text: str) -> dict[str, Any] | None:
    if not raw_text:
        return None
    cleaned = re.sub(
        r"^```(?:json)?|```$", "", raw_text.strip(), flags=re.MULTILINE
    ).strip()
    try:
        parsed = json.loads(cleaned)
        if isinstance(parsed, dict):
            return parsed
    except Exception:
        pass
    m_obj = re.search(r"\{[\s\S]*\}", cleaned)
    if m_obj:
        try:
            parsed = json.loads(m_obj.group(0))
            if isinstance(parsed, dict):
                return parsed
        except Exception:
            return None
    return None


def _text_mentions_city_token(raw_input: str, candidate_city: str) -> bool:
    c = candidate_city.strip()
    if not c:
        return False
    stem = _base_city(c).replace("市", "").replace("县", "").replace("区", "")
    return bool(stem) and (c in raw_input or stem in raw_input)


def _is_deepseek_v4_endpoint(base_url: str, model: str) -> bool:
    url_l = (base_url or "").lower()
    model_l = (model or "").strip().lower()
    return (
        "deepseek.com" in url_l
        or model_l.startswith("deepseek-flash")
        or model_l.startswith("deepseek-v4")
    )


def _build_chat_completion_payload(
    *,
    model: str,
    base_url: str,
    messages: list[dict[str, str]],
    max_tokens: int,
    temperature: float,
    structured_json: bool = False,
    thinking_enabled: bool = True,
    reasoning_effort: str = "high",
) -> dict[str, Any]:
    """Build official DeepSeek-V4.1-Flash-1214 / OpenAI-compatible Chat Completions request body.

    Per DeepSeek official docs (2026-12-14):
    - `deepseek-flash` routes to `DeepSeek-V4.1-Flash-1214` (thinking ON by default, effort=`high`).
    - For structured JSON slot extraction, explicitly disable thinking (`thinking.type = disabled`)
      and request `response_format = json_object` for low-latency deterministic parsing.
    - When thinking is enabled, pass `thinking: {"type": "enabled"}` and `reasoning_effort`
      (`low` / `high` / `max`), and omit `temperature` (ignored in thinking mode).
    """
    payload: dict[str, Any] = {
        "model": model,
        "messages": messages,
        "max_tokens": max_tokens,
    }
    is_deepseek = _is_deepseek_v4_endpoint(base_url, model)
    if is_deepseek:
        if structured_json:
            payload["thinking"] = {"type": "disabled"}
            payload["response_format"] = {"type": "json_object"}
            payload["temperature"] = temperature
        elif thinking_enabled:
            effort = (reasoning_effort or "high").strip().lower()
            if effort not in ("low", "high", "max"):
                effort = "high"
            payload["thinking"] = {"type": "enabled"}
            payload["reasoning_effort"] = effort
        else:
            payload["thinking"] = {"type": "disabled"}
            payload["temperature"] = temperature
    else:
        payload["temperature"] = temperature
    return payload


_FOLLOWUP_CUE_RE = re.compile(
    r"刚才|上面|上一[个轮条次]|那个(?:方案|行程|酒店|报价)|改成|改为|换成|换个|换一[个家间]|调成|调整为|太贵|便宜[点一]|再加一晚|加住|改坐|改飞|顺便"
)
_TRAVEL_PARAM_CUE_RE = re.compile(
    r"预算|上限|酒店|民宿|亚朵|高铁|动车|机票|航班|自驾|便宜|太贵|\d\s*[人位晚]|双人|单人|三人"
)


def _apply_followup_travel_context(
    raw_input: str,
    base_plan: dict[str, Any],
    recent_travel_context: dict[str, Any] | None,
    *,
    explicit_budget: float | None = None,
    scenario_type: str | None = None,
    fault_injection: str | None = None,
) -> tuple[dict[str, Any], bool]:
    """Safely inherit previous trip constraints ONLY when the user is clearly refining an active trip.
    Brand-new trips to a different destination NEVER inherit old budget/origin/pax (zero hallucination).
    """
    if not recent_travel_context or scenario_type or fault_injection:
        return base_plan, False
    if base_plan["intent_type"] in ("WEB_SAFE_SCRAPE", "TICKET_MONITOR"):
        return base_plan, False

    prev_c = dict(recent_travel_context.get("constraints") or {})
    prev_dest = str(prev_c.get("destination") or "").strip()
    if not prev_dest:
        return base_plan, False

    cur_orig, cur_dest = _extract_cities(raw_input)
    # Different destination mentioned -> brand-new trip, never inherit old parameters!
    if cur_dest and _base_city(cur_dest) != _base_city(prev_dest):
        return base_plan, False

    has_followup_cue = bool(_FOLLOWUP_CUE_RE.search(raw_input))
    has_travel_param = bool(_TRAVEL_PARAM_CUE_RE.search(raw_input))
    is_followup = (
        has_followup_cue
        and (base_plan["intent_type"] in ("TRAVEL_PLAN_BOOKING", "PRICE_COMPARISON") or has_travel_param)
    ) or (
        base_plan["intent_type"] in ("TRAVEL_PLAN_BOOKING", "PRICE_COMPARISON")
        and cur_dest is None
        and cur_orig is None
        and has_travel_param
    )
    if not is_followup:
        return base_plan, False

    # Upgrade GENERAL_ASSISTANT (e.g. "预算改成2500" or "太贵了换便宜点的") into a travel refinement plan
    if base_plan["intent_type"] == "GENERAL_ASSISTANT":
        synthetic_prompt = f"{prev_dest} 酒店 {raw_input}"
        base_plan = _deterministic_extract_and_plan(
            synthetic_prompt,
            explicit_budget=explicit_budget,
        )

    merged = dict(prev_c)
    merged["followup_from_task_id"] = recent_travel_context.get("task_id")

    new_budget = _extract_explicit_budget(raw_input, explicit_budget)
    if new_budget is not None:
        merged["budget_limit_cny"] = new_budget
    new_pax = _extract_passenger_count(raw_input)
    if new_pax is not None:
        merged["passenger_count"] = new_pax
        merged["passengers_redacted"] = (
            ["张* (成人)", "李* (成人)"][:new_pax]
            if new_pax <= 2
            else [f"出行人{i}* (成人)" for i in range(1, new_pax + 1)]
        )
    if cur_orig:
        merged["origin"] = cur_orig
    new_dep, new_ret, new_nights, date_explicit, _ = _extract_dates_and_nights(raw_input)
    if date_explicit:
        merged["depart_date"] = new_dep
        merged["return_date"] = new_ret
        merged["nights"] = new_nights
    if any(k in raw_input for k in ("高铁", "动车", "12306")) and "机票" not in raw_input:
        merged["transport_mode"] = "rail_only" if not merged.get("hotel_requests") else "bundle"
    elif any(k in raw_input for k in ("自驾", "开车")):
        merged["transport_mode"] = "self_drive"
    elif any(k in raw_input for k in ("机票", "航班", "改飞")):
        merged["transport_mode"] = "bundle"

    # Update hotel preferences if user asked for a specific brand or cheaper option
    if isinstance(merged.get("hotel_requests"), list) and merged["hotel_requests"]:
        updated_hotels = []
        for h in merged["hotel_requests"]:
            item = dict(h)
            if "亚朵" in raw_input:
                item["preference"] = "优先亚朵"
                if "亚朵" not in str(item.get("suggested_property_name") or ""):
                    item["suggested_property_name"] = f"{item.get('location') or prev_dest}亚朵酒店"
            elif "民宿" in raw_input:
                item["hotel_type"] = "homestay"
                item["preference"] = "优先特色民宿"
            elif any(k in raw_input for k in ("便宜", "性价比", "太贵")):
                item["preference"] = "高性价比低价优先"
            updated_hotels.append(item)
        merged["hotel_requests"] = updated_hotels

    base_plan["constraints"] = merged
    orig_lbl = merged.get("origin")
    pax_lbl = f" {merged['passenger_count']}人" if merged.get("passenger_count") else ""
    route_lbl = f"{orig_lbl}↔{prev_dest}" if orig_lbl else prev_dest
    base_plan["title"] = f"{route_lbl}{pax_lbl}行程比价与方案调整"
    return base_plan, True


async def generate_execution_plan(
    raw_input: str,
    *,
    explicit_budget: float | None = None,
    scenario_type: str | None = None,
    fault_injection: str | None = None,
    direct_conclusion_mode: bool = False,
    conversation_history: list[dict[str, str]] | None = None,
    preferences_prompt: str = "",
    recent_travel_context: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Generate structured DAG plan via OpenAI-compatible LLM (DeepSeek-V4.1-Flash-1214 / OpenAI) with strict zero-hallucination guardrails & session memory."""
    base_plan = _deterministic_extract_and_plan(
        raw_input,
        explicit_budget=explicit_budget,
        scenario_type=scenario_type,
        fault_injection=fault_injection,
        direct_conclusion_mode=direct_conclusion_mode,
    )
    base_plan, is_followup = _apply_followup_travel_context(
        raw_input,
        base_plan,
        recent_travel_context,
        explicit_budget=explicit_budget,
        scenario_type=scenario_type,
        fault_injection=fault_injection,
    )

    if runtime_config.effective_planner != "openai_compatible":
        return base_plan

    if base_plan["intent_type"] == "GENERAL_ASSISTANT":
        base_plan["planner_provider"] = "openai_compatible"
        base_plan["llm_model"] = runtime_config.llm_model
        return base_plan

    today_str = now_cst().date().isoformat()
    det_budget = base_plan["constraints"].get("budget_limit_cny")
    det_pax = base_plan["constraints"].get("passenger_count")
    has_budget_kw = any(k in raw_input for k in ("预算", "上限", "控制在", "不超过", "以内"))

    # Compact recent conversation snippet for contextual refinement (last 6 turns max)
    history_block = ""
    if conversation_history:
        recent_turns = conversation_history[-6:]
        lines = [
            f"{'用户' if t['role'] == 'user' else 'Runa'}：{t['content'][:260]}"
            for t in recent_turns
        ]
        history_block = (
            "\n【本会话近期对话上下文（仅当用户明确在修改/追问上一轮行程时参考；若开启新目的地行程，严禁沿用旧预算/出发地/人数）】\n"
            + "\n".join(lines)
            + "\n"
        )
    if is_followup and recent_travel_context:
        prev_brief = json.dumps(
            {
                k: recent_travel_context["constraints"].get(k)
                for k in ("origin", "destination", "depart_date", "return_date", "passenger_count", "budget_limit_cny", "transport_mode")
                if recent_travel_context["constraints"].get(k) is not None
            },
            ensure_ascii=False,
        )
        history_block += f"【当前正在修改的上一轮行程参数】{prev_brief}\n"

    # Enrichment via OpenAI-compatible / DeepSeek-V4.1-Flash-1214 (non-thinking fast JSON mode)
    try:
        prompt = (
            f"当前基准日期：{today_str}。\n"
            "请参考【小红书「点点」AI智能体】的高口碑旅行与选酒店回复风格（像一个替用户刷完几百篇真实住客评价、亲自踩过雷的懂行朋友，直接给能抄作业的干货结论），提取结构化槽位并输出合法 JSON 对象（不要输出任何额外说明）。\n"
            "【最高红线 1：严禁无中生有 / 严禁脑补默认参数】\n"
            "1. 若用户原话未明确说出出发城市（且非对上一轮行程的修改），origin 必须填 null（绝不允许默认填杭州或其他城市）！\n"
            "2. 若用户原话未明确说出几个人出行（且非对上一轮行程的修改），passenger_count 必须填 null（绝不允许默认填 2）！\n"
            "3. 若用户原话未明确说出具体预算金额数字（且非对上一轮行程的修改），budget_limit_cny 必须填 null（“性价比高”不是预算金额，必须填 null；且当 budget_limit_cny 为 null 时，所有文案中严禁出现“预算”二字，用“价格更亲民/性价比更高”代替）！\n"
            "4. transport_mode 枚举：提到自驾/开车填 \"self_drive\"；仅订酒店/民宿未提机票高铁填 \"hotel_only\"；仅查高铁填 \"rail_only\"；同时需大交通+住宿填 \"bundle\"。\n"
            "【最高红线 2：小红书「点点」式选酒店四件套（首选+推荐理由+备选及理由+选房避坑），零等待零审批】\n"
            "5. tldr_summary：1~2句『一句话省流结论』，一针见血点破这次行程/选住宿最怕踩什么坑、怎么选最顺最舒服（活人经验感，拒绝套话）。\n"
            "6. hotel_requests 中每一晚（或单目的地住宿）都必须给出：\n"
            "   - suggested_property_name：真实具体首选门店（如舟山去庙子湖在朱家尖蜈蚣峙码头乘船，首选“舟山普陀东港亚朵酒店”）；\n"
            "   - highlight_tags：2~3个直击痛点的亮点短标签数组（如 [\"距码头15分钟\", \"免费地库停车\", \"床品隔音稳\"]）；\n"
            "   - selection_reason：具体推荐理由（写清距景点/码头/地铁真实车程或步行分钟数、停车/隔音/早餐/景观痛点解决，严禁“交通便利环境优美”等空话）；\n"
            "   - backup_property_name：具体高性价比备选/平替门店及参考价（如“全季酒店（舟山朱家尖蜈蚣峙码头店）（约 ¥330-¥460/晚）”）；\n"
            "   - backup_reason：备选推荐理由（讲清什么情况下换选这家：如首选满房替补、离检票口步行更近可多睡半小时、近夜宵街或价格更亲民）；\n"
            "   - booking_tip：一句话真实住客选房避坑 Tips（如海岛冬季确认空调制热与24h独立热水器、避开一楼挡视线假海景房、高楼层远离电梯间等）。\n"
            "7. 所有文本严禁出现“请等待”、“请审批”、“确认后下单”、“去后台/控制台查看”等话术。\n"
            "JSON 字段定义：\n"
            "{\n"
            '  "origin": string | null,\n'
            '  "destination": string | null,\n'
            '  "depart_date": "YYYY-MM-DD" | null,\n'
            '  "return_date": "YYYY-MM-DD" | null,\n'
            '  "passenger_count": integer | null,\n'
            '  "budget_limit_cny": number | null,\n'
            '  "transport_mode": "self_drive" | "hotel_only" | "rail_only" | "bundle",\n'
            '  "title": "像小红书点点攻略一样清爽直观的中文标题（严禁含未提及的预算/人数/出发地，严禁英文枚举或审批字眼）",\n'
            '  "tldr_summary": "1~2句活人感省流核心判断（为什么这么排、选店核心抓手是什么）",\n'
            '  "hotel_requests": [\n'
            '    {"check_in_date": "YYYY-MM-DD", "nights": 1, "location": "具体片区/码头/海岛", "hotel_type": "hotel" | "homestay", "preference": "如优先亚朵/高性价比/海景民宿", "suggested_property_name": "具体真实首选门店", "room_type": "具体推荐房型", "reference_price_range": "如 ¥380-¥520/晚", "highlight_tags": ["亮点1", "亮点2", "亮点3"], "selection_reason": "具体距离/停车/体验推荐理由", "backup_property_name": "具体备选/平替门店（含参考价）", "backup_reason": "备选优势与适用情况（满房替补/距离更近/价格更亲民等）", "booking_tip": "真实住客选房避坑细节"}\n'
            "  ],\n"
            '  "itinerary_plan": "若涉及行程安排，给出按天顺路不折返、带时间节奏与交通停车衔接的可执行路线（3~8行）；纯查单车票填 null",\n'
            '  "ai_insight": "硬核避坑锦囊（如官方抢船票公众号、码头过夜停车费、海岛防风穿搭等，不超过100字）"\n'
            "}\n"
            f"{history_block}"
            f"用户原话：{raw_input}"
        )
        planner_sys = (
            "你是 Runa 零幻觉决策攻略规划器（融合小红书「点点」AI 的真实住客经验编排力）。"
            "严格遵循『未提及必为 null』原则，绝不捏造预算、出发地、人数或机票高铁需求；选酒店必带推荐理由、具体备选及避坑细节。只输出合法 JSON。"
            + (f"\n{preferences_prompt}" if preferences_prompt else "")
        )
        req_payload = _build_chat_completion_payload(
            model=runtime_config.llm_model,
            base_url=runtime_config.llm_base_url,
            messages=[
                {
                    "role": "system",
                    "content": planner_sys,
                },
                {"role": "user", "content": prompt},
            ],
            max_tokens=4096,
            temperature=0.15,
            structured_json=True,
        )
        async with httpx.AsyncClient(timeout=38.0) as client:
            resp = await client.post(
                f"{runtime_config.llm_base_url}/chat/completions",
                headers={
                    "Authorization": f"Bearer {runtime_config.llm_api_key}",
                    "Content-Type": "application/json",
                },
                json=req_payload,
            )
            resp.raise_for_status()
            msg_obj = resp.json()["choices"][0]["message"]
            content = (msg_obj.get("content") or "").strip()
            llm_slots = _extract_json_dict(content) or _extract_json_dict(
                msg_obj.get("reasoning_content") or ""
            )
            if isinstance(llm_slots, dict):
                c = base_plan["constraints"]
                if base_plan["intent_type"] in (
                    "TRAVEL_PLAN_BOOKING",
                    "PRICE_COMPARISON",
                ):
                    # 1. Origin: accept ONLY if explicitly present in raw_input (or inherited during active follow-up)
                    llm_orig = llm_slots.get("origin")
                    if isinstance(llm_orig, str) and llm_orig.strip() and _text_mentions_city_token(raw_input, llm_orig):
                        c["origin"] = llm_orig.strip()
                    elif not is_followup and llm_orig is None and c.get("origin") and not _text_mentions_city_token(raw_input, str(c["origin"])):
                        c["origin"] = None

                    # 2. Destination
                    llm_dest = llm_slots.get("destination")
                    if isinstance(llm_dest, str) and llm_dest.strip():
                        c["destination"] = llm_dest.strip()

                    # 3. Passenger count: accept ONLY if deterministic/followup found one OR raw_input explicitly mentions people count
                    llm_pax = llm_slots.get("passenger_count")
                    if det_pax is not None:
                        c["passenger_count"] = det_pax
                    elif isinstance(llm_pax, int) and 1 <= llm_pax <= 20 and re.search(r"[人位]|情侣|夫妻|一家|独自", raw_input):
                        c["passenger_count"] = llm_pax
                    elif not is_followup:
                        c["passenger_count"] = None
                        c.pop("passengers_redacted", None)

                    # 4. Budget: accept ONLY if explicit_budget was passed, followup inherited it, OR raw_input actually contains budget expression
                    llm_bgt = llm_slots.get("budget_limit_cny")
                    if explicit_budget is not None:
                        c["budget_limit_cny"] = float(explicit_budget)
                    elif det_budget is not None:
                        c["budget_limit_cny"] = det_budget
                    elif llm_bgt is not None and has_budget_kw:
                        try:
                            b_num = float(llm_bgt)
                            c["budget_limit_cny"] = b_num if b_num > 0 else None
                        except (TypeError, ValueError):
                            c["budget_limit_cny"] = None
                    elif not is_followup:
                        c["budget_limit_cny"] = None

                    # 5. Dates
                    for d_key in ("depart_date", "return_date"):
                        d_val = llm_slots.get(d_key)
                        if isinstance(d_val, str) and re.match(r"^202\d-\d{2}-\d{2}$", d_val.strip()):
                            c[d_key] = d_val.strip()

                    # 6. Transport mode & Hotel segments
                    t_mode = llm_slots.get("transport_mode")
                    if t_mode in ("self_drive", "hotel_only", "rail_only", "bundle"):
                        # Never allow LLM to override explicit "自驾" back to "bundle" unless user asked for flights/trains
                        if c.get("transport_mode") == "self_drive" and not any(
                            k in raw_input for k in ("高铁", "动车", "机票", "航班", "改飞")
                        ):
                            t_mode = "self_drive"
                        c["transport_mode"] = t_mode

                    llm_hotels = llm_slots.get("hotel_requests")
                    if isinstance(llm_hotels, list) and len(llm_hotels) > 0:
                        valid_hotels = [
                            h for h in llm_hotels
                            if isinstance(h, dict) and (h.get("location") or h.get("suggested_property_name"))
                        ]
                        if valid_hotels:
                            det_source = list(c.get("hotel_requests") or c.get("hotel_recommendations") or [])
                            for idx_h, vh in enumerate(valid_hotels):
                                fallback_seg = det_source[idx_h] if idx_h < len(det_source) else (det_source[0] if det_source else {})
                                for fk in (
                                    "backup_property_name",
                                    "backup_reason",
                                    "booking_tip",
                                    "highlight_tags",
                                    "reference_price_range",
                                    "selection_reason",
                                    "room_type",
                                ):
                                    if not vh.get(fk) and fallback_seg.get(fk):
                                        vh[fk] = fallback_seg[fk]
                            if c.get("hotel_requests"):
                                c["hotel_requests"] = valid_hotels
                                c["nights"] = max(
                                    1,
                                    sum(int(h.get("nights") or 1) for h in valid_hotels),
                                )
                            c["hotel_recommendations"] = valid_hotels

                    # Refresh step labels if lodging-only or destination updated
                    is_lodging_only = c.get("transport_mode") in ("self_drive", "hotel_only") or not c.get("origin")
                    dest_lbl = c.get("destination") or "目的地"
                    for st in base_plan["steps"]:
                        if st["step_key"] == "extract_and_weather":
                            st["name"] = f"提取实际约束与探测 {dest_lbl} 实时天气"
                        elif st["step_key"] == "multi_platform_quotes":
                            st["name"] = (
                                "并行核查携程、美团、飞猪与亚朵官方同规格住宿方案"
                                if is_lodging_only
                                else "并行核查 12306、携程、飞猪、美团与亚朵官方实时方案"
                            )
                        elif st["step_key"] == "submit_travel_orders":
                            st["name"] = (
                                "二次核价与携带幂等键提交住宿房态锁单"
                                if is_lodging_only
                                else "二次核价与携带幂等键提交交通+酒店锁单"
                            )

                if llm_slots.get("title"):
                    base_plan["title"] = str(llm_slots["title"]).strip()[:200]
                if llm_slots.get("tldr_summary"):
                    base_plan["constraints"]["tldr_summary"] = str(
                        llm_slots["tldr_summary"]
                    ).strip()[:320]
                if llm_slots.get("itinerary_plan"):
                    base_plan["constraints"]["itinerary_plan"] = str(
                        llm_slots["itinerary_plan"]
                    ).strip()[:1600]
                if llm_slots.get("ai_insight"):
                    base_plan["constraints"]["ai_insight"] = str(
                        llm_slots["ai_insight"]
                    ).strip()[:320]
            base_plan["planner_provider"] = "openai_compatible"
            base_plan["llm_model"] = runtime_config.llm_model
    except Exception as exc:
        logger.warning(
            "OpenAI-compatible planner failed (%s); falling back seamlessly to deterministic engine",
            exc,
        )
        base_plan["planner_provider"] = "deterministic_smart_fallback"
        base_plan["fallback_reason"] = str(exc)[:160]

    return base_plan


async def generate_assistant_reply(
    raw_input: str,
    *,
    on_delta: Any | None = None,
    conversation_history: list[dict[str, str]] | None = None,
    preferences_prompt: str = "",
) -> dict[str, Any]:
    """Generate a natural multi-turn Chinese final conclusion via DeepSeek-V4.1-Flash-1214 in Xiaohongshu Diandian AI style (with optional live token streaming)."""
    history_turns = [
        {"role": t["role"], "content": t["content"]}
        for t in (conversation_history or [])
        if t.get("role") in ("user", "assistant") and (t.get("content") or "").strip()
    ]
    if runtime_config.effective_planner == "openai_compatible":
        try:
            active_model_label = runtime_config.llm_model_display_name
            system_prompt = (
                f"你是 Runa（个人生活与出行决策 AI 智能体），当前接入 {active_model_label} 大模型引擎，具备多轮上下文记忆与长期偏好记忆，在微信对话中直接为用户交付能『一键抄作业』的最终结论。\n"
                "【核心回复风格：参考小红书「点点」AI智能体的“活人感经验编排”风格】：\n"
                "1. 先给『💡 省流结论』：开头1~2句直接给最核心的判断，拒绝套话、公文腔和百科式铺垫；\n"
                "2. 选酒店/民宿/探店/方案推荐时，必须像替用户刷完几百篇真实住客笔记和评论区排雷的懂行朋友一样，按以下四件套清晰给出：\n"
                "   • 🏨 首选推荐（具体门店 + 房型/参考价 + 2~3个核心亮点标签）\n"
                "   • ✨ 推荐理由（具体到离码头/景点/地铁几分钟、好不好停车、隔音床品如何，绝不写“交通便利环境优美”这类空话）\n"
                "   • 🔄 备选/平替方案（具体备选门店 + 什么情况下选它：如首选满房、想离检票口更近或价格更亲民）\n"
                "   • ⚠️ 避坑提醒（提炼评论区真实高频踩雷点，如楼层朝向、空调热水、船票停车细节）\n"
                "3. 手机微信友好排版：分段清爽、短句为主、重点突出，一眼能扫完重点。\n"
                "4. 记忆指令提示：用户发送「新对话 / 清空记忆」可重置当前上下文，发送「记住 ...」或「查看记忆」可管理长期偏好。\n"
                "【严格对话交付红线】：\n"
                "- 充分结合前面的多轮对话上下文连贯作答；\n"
                "- 每一条回复都必须是完整、直接可用的最终结论！严禁要求用户『等待』、『人工审批』、『回复同意/确认锁单』或『前往后台/控制台/网页查看』；\n"
                "- 严格忠于用户原话，严禁无中生有或脑补用户未提及的预算金额、人数、出发地等假设条件；\n"
                "- 全程自然中文，严禁出现任何英文大写下划线状态枚举词。"
                + (f"\n{preferences_prompt}" if preferences_prompt else "")
            )
            messages: list[dict[str, str]] = [
                {"role": "system", "content": system_prompt},
                *history_turns,
                {"role": "user", "content": raw_input},
            ]
            req_payload = _build_chat_completion_payload(
                model=runtime_config.llm_model,
                base_url=runtime_config.llm_base_url,
                messages=messages,
                max_tokens=4096,
                temperature=0.4,
                structured_json=False,
                thinking_enabled=runtime_config.llm_thinking_enabled,
                reasoning_effort=runtime_config.llm_reasoning_effort,
            )
            headers = {
                "Authorization": f"Bearer {runtime_config.llm_api_key}",
                "Content-Type": "application/json",
            }
            if on_delta is not None:
                req_payload["stream"] = True
                chunks: list[str] = []
                reasoning_chunks: list[str] = []
                stream_model = runtime_config.llm_model
                async with httpx.AsyncClient(timeout=75.0) as client:
                    async with client.stream(
                        "POST",
                        f"{runtime_config.llm_base_url}/chat/completions",
                        headers=headers,
                        json=req_payload,
                    ) as resp:
                        resp.raise_for_status()
                        async for raw_line in resp.aiter_lines():
                            line = raw_line.strip()
                            if not line or not line.startswith("data:"):
                                continue
                            data_str = line[5:].strip()
                            if data_str == "[DONE]":
                                break
                            try:
                                pkt = json.loads(data_str)
                            except Exception:
                                continue
                            if pkt.get("model"):
                                stream_model = str(pkt["model"])
                            choices = pkt.get("choices") or []
                            if not choices:
                                continue
                            delta_obj = choices[0].get("delta") or {}
                            piece = delta_obj.get("content")
                            if isinstance(piece, str) and piece:
                                chunks.append(piece)
                                await on_delta(piece)
                            elif isinstance(delta_obj.get("reasoning_content"), str):
                                reasoning_chunks.append(delta_obj["reasoning_content"])
                reply_text = "".join(chunks).strip()
                if not reply_text and reasoning_chunks:
                    reply_text = "".join(reasoning_chunks).strip()
                    await on_delta(reply_text)
                if reply_text:
                    return {
                        "reply": reply_text,
                        "provider": "openai_compatible",
                        "model": stream_model,
                        "model_display_name": active_model_label,
                        "history_messages_used": len(history_turns),
                    }
            else:
                async with httpx.AsyncClient(timeout=60.0) as client:
                    resp = await client.post(
                        f"{runtime_config.llm_base_url}/chat/completions",
                        headers=headers,
                        json=req_payload,
                    )
                    resp.raise_for_status()
                    data = resp.json()
                    msg_obj = data["choices"][0]["message"]
                    reply_text = (msg_obj.get("content") or "").strip()
                    if not reply_text:
                        reply_text = (msg_obj.get("reasoning_content") or "").strip()
                    if reply_text:
                        return {
                            "reply": reply_text,
                            "provider": "openai_compatible",
                            "model": data.get("model") or runtime_config.llm_model,
                            "model_display_name": active_model_label,
                            "history_messages_used": len(history_turns),
                        }
        except Exception as exc:
            logger.warning("LLM assistant call failed (%s); using built-in reply", exc)

    context_hint = (
        f"（已读取前 {len(history_turns)} 条对话上下文）"
        if history_turns
        else ""
    )
    fallback_reply = (
        f"您好！我是 Runa 个人智能体助手{context_hint}。针对您的请求「{raw_input[:120]}」：\n"
        "您可以直接告诉我具体的出行路线与住宿需求、需要净读的网页链接、或机票/高铁降价监控阈值，我将在当前微信对话内一步为您输出完整可执行结论。"
    )
    if on_delta is not None:
        for idx in range(0, len(fallback_reply), 12):
            await on_delta(fallback_reply[idx : idx + 12])
    return {
        "reply": fallback_reply,
        "provider": "deterministic_smart_fallback",
        "model": "builtin-deterministic",
        "history_messages_used": len(history_turns),
    }
