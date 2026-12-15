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
            # Check if the last date is a final hotel check-in night ("1月1日 庙子湖岛 民宿", "住一晚，隔天白天再回来")
            last_dt = cn_dates[-1]
            extra_tail = 1 if ("住一晚" in text or "民宿" in text or "酒店" in text or "隔天" in text) else 0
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


def _extract_deterministic_hotel_requests(
    text: str,
    destination: str,
    depart_date: str,
    nights: int,
) -> list[dict[str, Any]]:
    """Extract multi-stop hotel/homestay segments when user specifies dated lodging stops."""
    today = now_cst().date()
    matches = list(_CN_MONTH_DAY_RE.finditer(text))
    if not matches:
        return []

    segments: list[dict[str, Any]] = []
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

        is_homestay = any(k in clause for k in ("民宿", "客栈", "海景房", "渔家"))
        brand_pref = ""
        for b in ("亚朵", "全季", "希尔顿", "万豪", "洲际", "桔子水晶", "汉庭", "如家", "开元"):
            if b in clause:
                brand_pref = b
                break

        # Extract location phrase from clause
        loc = destination
        for known in KNOWN_CITIES:
            if known in clause:
                loc = known
                break
        m_loc_near = re.search(r"([\u4e00-\u9fa5]{2,10}?(?:码头|景区|古镇|岛|机场|商圈|附近))", clause)
        if m_loc_near:
            loc = m_loc_near.group(1)

        if brand_pref:
            clean_loc = loc.replace("附近", "")
            prop_name = f"{destination if destination not in clean_loc else ''}{clean_loc}{brand_pref}酒店"
            room_type = "高级大床房"
        elif is_homestay:
            clean_loc = loc.replace("附近", "")
            prop_name = f"{destination if destination not in clean_loc else ''}{clean_loc}观海精品民宿"
            room_type = "海景特色大床房"
        else:
            clean_loc = loc.replace("附近", "")
            prop_name = f"{destination if destination not in clean_loc else ''}{clean_loc}精选高分酒店"
            room_type = "舒适大床房"

        pref_tags: list[str] = []
        if "性价比" in clause:
            pref_tags.append("高性价比")
        if brand_pref:
            pref_tags.append(f"优先{brand_pref}")
        if is_homestay:
            pref_tags.append("精品民宿")

        segments.append(
            {
                "check_in_date": dt.isoformat(),
                "nights": 1,
                "location": loc,
                "hotel_type": "homestay" if is_homestay else "hotel",
                "preference": "·".join(pref_tags) if pref_tags else "精选住宿",
                "suggested_property_name": prop_name,
                "room_type": room_type,
            }
        )

    return segments


def _deterministic_extract_and_plan(
    raw_input: str,
    *,
    explicit_budget: float | None = None,
    scenario_type: str | None = None,
    fault_injection: str | None = None,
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

    # 2. Scenario 3: Scheduled Low-Price / Ticket Monitor
    is_monitor_kw = any(
        kw in text for kw in ("监控", "巡检", "盯一下", "定时查", "降价提醒")
    )
    if scen in ("price_monitor", "scheduled_monitor", "ticket_monitor", "scenario_3") or is_monitor_kw:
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
    city_alt = "|".join(re.escape(c) for c in KNOWN_CITIES)
    has_directional_route = bool(
        re.search(
            rf"(?:从|去|飞|前往|到)\s*({city_alt})|({city_alt})\s*(?:出发|飞|去|到|前往|->|↔|至)\s*({city_alt})",
            text,
        )
    )
    if (
        not scen
        and not fault
        and explicit_budget is None
        and not is_travel_kw
        and not has_directional_route
    ):
        short_title = re.sub(r"\s+", " ", text)[:36]
        return {
            "intent_type": "GENERAL_ASSISTANT",
            "title": f"智能对话与任务解答：{short_title}",
            "planner_provider": "deterministic_smart_fallback",
            "constraints": {
                "query": text,
                "read_only_query": True,
            },
            "steps": [
                {
                    "step_key": "deepseek_reasoning_reply",
                    "name": "调用大模型引擎进行深度意图推理与解答生成",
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
        k in text for k in ("规划行程", "行程规划", "规划一个", "游玩体验", "怎么玩", "路线")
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

    read_only_query = prefer_rail_only and not any(
        w in text for w in ("订", "买", "锁单", "预订", "下单")
    )

    trigger_session_expired = (
        scen in ("session_expired", "human_takeover", "scenario_4")
        or fault == "session_expired"
        or any(
            kw in text
            for kw in ("登录态失效", "会话过期", "cookie过期", "模拟过期", "人工接管测试")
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

    is_lodging_only = transport_mode in ("self_drive", "hotel_only")
    quote_step_name = (
        "并行采集 携程旅行 / 美团酒店 / 飞猪旅行 跨平台同规格住宿报价"
        if is_lodging_only
        else "并行采集 12306 / 携程会员 / 飞猪 / 美团 跨平台实时报价"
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
            "name": "独立结果核验器同规格含税对齐与最优方案核验",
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
    action_title = (
        "行程与住宿比价预订"
        if transport_mode == "self_drive"
        else ("住宿比价预订" if transport_mode == "hotel_only" else f"旅行规划、跨平台比价{'与预订' if not read_only_query else ''}")
    )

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
                loc = str(seg.get("location") or dest_display)
                prop = str(seg.get("suggested_property_name") or loc)
                if idx_seg == 1:
                    first_spot = mentioned_spots[0] if mentioned_spots else dest_display
                    day_lines.append(
                        f"Day {idx_seg}（{c_date}）：{mode_prefix} → 游玩{first_spot} → 晚间前往{loc}办理入住（推荐：{prop}）"
                    )
                else:
                    spot_lbl = (
                        mentioned_spots[min(idx_seg - 1, len(mentioned_spots) - 1)]
                        if mentioned_spots
                        else loc
                    )
                    ferry_hint = "从码头乘船登岛 → " if "岛" in loc or "岛" in spot_lbl else "前往 → "
                    day_lines.append(
                        f"Day {idx_seg}（{c_date}）：{ferry_hint}深度游玩{spot_lbl} → 晚间入住{loc}（推荐：{prop}）"
                    )
            if return_date and return_date > str(hotel_requests[-1].get("check_in_date") or ""):
                last_loc = str(hotel_requests[-1].get("location") or dest_display)
                ret_hint = "乘船返航至码头后自驾返程" if ("岛" in last_loc and transport_mode == "self_drive") else "休闲游览后返程"
                day_lines.append(f"Day {len(hotel_requests) + 1}（{return_date}）：{last_loc}晨景休整 → {ret_hint}")
        else:
            spots_str = "、".join(mentioned_spots[:3]) if mentioned_spots else dest_display
            day_lines.append(f"Day 1（{depart_date}）：{mode_prefix}抵达{dest_display} → 游览{spots_str}并入住核心商圈")
            if return_date and return_date != depart_date:
                day_lines.append(f"Day 2（{return_date}）：{dest_display}深度体验与美食品鉴 → 适时返程")
        itinerary_plan = "\n".join(day_lines)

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
        "itinerary_plan": itinerary_plan,
        "hotel_requests": hotel_requests,
        "prefer_rail_only": prefer_rail_only,
        "read_only_query": read_only_query,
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


async def generate_execution_plan(
    raw_input: str,
    *,
    explicit_budget: float | None = None,
    scenario_type: str | None = None,
    fault_injection: str | None = None,
) -> dict[str, Any]:
    """Generate structured DAG plan via OpenAI-compatible LLM (DeepSeek-V4.1-Flash-1214 / OpenAI) with strict zero-hallucination guardrails."""
    base_plan = _deterministic_extract_and_plan(
        raw_input,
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

    # Enrichment via OpenAI-compatible / DeepSeek-V4.1-Flash-1214 (non-thinking fast JSON mode)
    try:
        prompt = (
            f"当前基准日期：{today_str}。\n"
            "请严格忠于用户原话提取结构化槽位，仅输出一个 JSON 对象（不要输出任何额外说明）。\n"
            "【最高红线：严禁无中生有 / 严禁脑补默认参数】\n"
            "1. 若用户原话没有明确说出出发城市，origin 必须填 null（绝不允许默认填杭州或其他城市）！\n"
            "2. 若用户原话没有明确说出几个人出行，passenger_count 必须填 null（绝不允许默认填 2）！\n"
            "3. 若用户原话没有明确说出预算金额数字，budget_limit_cny 必须填 null（“性价比高”不是预算金额，必须填 null）！\n"
            "4. transport_mode 枚举：用户提到自驾/开车填 \"self_drive\"；仅订酒店/民宿未提机票高铁填 \"hotel_only\"；仅查高铁填 \"rail_only\"；同时需大交通+住宿填 \"bundle\"。\n"
            "JSON 字段定义：\n"
            "{\n"
            '  "origin": string | null,\n'
            '  "destination": string | null,\n'
            '  "depart_date": "YYYY-MM-DD" | null,\n'
            '  "return_date": "YYYY-MM-DD" | null,\n'
            '  "passenger_count": integer | null,\n'
            '  "budget_limit_cny": number | null,\n'
            '  "transport_mode": "self_drive" | "hotel_only" | "rail_only" | "bundle",\n'
            '  "title": "简明中文任务标题（严禁包含用户未提及的预算/人数/出发地，严禁包含英文枚举）",\n'
            '  "hotel_requests": [\n'
            '    {"check_in_date": "YYYY-MM-DD", "nights": 1, "location": "具体区域/码头/海岛", "hotel_type": "hotel" | "homestay", "preference": "用户偏好如优先亚朵/高性价比/民宿", "suggested_property_name": "贴合该地点的真实感酒店或民宿名", "room_type": "房型名"}\n'
            "  ],\n"
            '  "itinerary_plan": "若用户要求规划行程，给出按天分段、贴合实际交通接驳（如自驾停码头乘船上岛等）的干练中文行程规划（3~6行）；否则填 null",\n'
            '  "ai_insight": "一句贴合用户实际场景的中文实用提示（不超过50字）"\n'
            "}\n"
            f"用户原话：{raw_input}"
        )
        req_payload = _build_chat_completion_payload(
            model=runtime_config.llm_model,
            base_url=runtime_config.llm_base_url,
            messages=[
                {
                    "role": "system",
                    "content": (
                        "你是 Runa 零幻觉结构化规划器。严格遵循『未提及必为 null』原则，绝不捏造预算、出发地、人数或机票高铁需求。只输出合法 JSON。"
                    ),
                },
                {"role": "user", "content": prompt},
            ],
            max_tokens=4096,
            temperature=0.1,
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
                    # 1. Origin: accept ONLY if explicitly present in raw_input
                    llm_orig = llm_slots.get("origin")
                    if isinstance(llm_orig, str) and llm_orig.strip() and _text_mentions_city_token(raw_input, llm_orig):
                        c["origin"] = llm_orig.strip()
                    elif llm_orig is None and c.get("origin") and not _text_mentions_city_token(raw_input, str(c["origin"])):
                        c["origin"] = None

                    # 2. Destination
                    llm_dest = llm_slots.get("destination")
                    if isinstance(llm_dest, str) and llm_dest.strip():
                        c["destination"] = llm_dest.strip()

                    # 3. Passenger count: accept ONLY if deterministic found one OR raw_input explicitly mentions people count
                    llm_pax = llm_slots.get("passenger_count")
                    if det_pax is not None:
                        c["passenger_count"] = det_pax
                    elif isinstance(llm_pax, int) and 1 <= llm_pax <= 20 and re.search(r"[人位]|情侣|夫妻|一家|独自", raw_input):
                        c["passenger_count"] = llm_pax
                    else:
                        c["passenger_count"] = None
                        c.pop("passengers_redacted", None)

                    # 4. Budget: accept ONLY if explicit_budget was passed OR raw_input actually contains budget expression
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
                    else:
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
                        if c.get("transport_mode") == "self_drive":
                            t_mode = "self_drive"
                        c["transport_mode"] = t_mode

                    llm_hotels = llm_slots.get("hotel_requests")
                    if isinstance(llm_hotels, list) and len(llm_hotels) > 0:
                        valid_hotels = [
                            h for h in llm_hotels
                            if isinstance(h, dict) and (h.get("location") or h.get("suggested_property_name"))
                        ]
                        if valid_hotels:
                            c["hotel_requests"] = valid_hotels
                            c["nights"] = max(
                                1,
                                sum(int(h.get("nights") or 1) for h in valid_hotels),
                            )

                    # Refresh step labels if lodging-only or destination updated
                    is_lodging_only = c.get("transport_mode") in ("self_drive", "hotel_only") or not c.get("origin")
                    dest_lbl = c.get("destination") or "目的地"
                    for st in base_plan["steps"]:
                        if st["step_key"] == "extract_and_weather":
                            st["name"] = f"提取实际约束与探测 {dest_lbl} 实时天气"
                        elif st["step_key"] == "multi_platform_quotes":
                            st["name"] = (
                                "并行采集 携程旅行 / 美团酒店 / 飞猪旅行 / 亚朵官方 跨平台同规格住宿报价"
                                if is_lodging_only
                                else "并行采集 12306 / 携程 / 飞猪 / 美团 / 亚朵官方 跨平台实时报价"
                            )
                        elif st["step_key"] == "submit_travel_orders":
                            st["name"] = (
                                "二次核价与携带幂等键提交住宿房态锁单"
                                if is_lodging_only
                                else "二次核价与携带幂等键提交交通+酒店锁单"
                            )

                if llm_slots.get("title"):
                    base_plan["title"] = str(llm_slots["title"]).strip()[:200]
                if llm_slots.get("itinerary_plan"):
                    base_plan["constraints"]["itinerary_plan"] = str(
                        llm_slots["itinerary_plan"]
                    ).strip()[:1200]
                if llm_slots.get("ai_insight"):
                    base_plan["constraints"]["ai_insight"] = str(
                        llm_slots["ai_insight"]
                    ).strip()[:200]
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


async def generate_assistant_reply(raw_input: str) -> dict[str, Any]:
    """Generate a natural Chinese response via DeepSeek-V4.1-Flash-1214 / OpenAI-compatible LLM for general WeChat inquiries."""
    if runtime_config.effective_planner == "openai_compatible":
        try:
            active_model_label = runtime_config.llm_model_display_name
            system_prompt = (
                f"你是 Runa（个人通用执行 AI 智能体系统），运行在用户专属云服务器上，当前接入 {active_model_label} 大模型引擎，并通过微信/企业微信与 Web 控制平面提供服务。\n"
                "你的核心能力包括：\n"
                "1. 通用智能问答、方案撰写、代码与日程规划；\n"
                "2. 跨平台同规格旅行与酒店民宿比价（铁路 12306、携程旅行、飞猪旅行、美团酒店、亚朵官方直订）与先审批后锁单；\n"
                "3. 外部网页安全抓取与四层防提示词注入隔离保护；\n"
                "4. 定时低价机票/余票自动巡检与微信降价提醒。\n"
                "回答要求：\n"
                "- 严格忠于用户原话，严禁无中生有或脑补用户未提及的预算、人数、出发地等假设条件；\n"
                "- 使用自然、干练、友好的中文直接作答；严禁在给用户的回复中出现任何英文大写下划线状态枚举词。"
            )
            req_payload = _build_chat_completion_payload(
                model=runtime_config.llm_model,
                base_url=runtime_config.llm_base_url,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": raw_input},
                ],
                max_tokens=4096,
                temperature=0.4,
                structured_json=False,
                thinking_enabled=runtime_config.llm_thinking_enabled,
                reasoning_effort=runtime_config.llm_reasoning_effort,
            )
            async with httpx.AsyncClient(timeout=60.0) as client:
                resp = await client.post(
                    f"{runtime_config.llm_base_url}/chat/completions",
                    headers={
                        "Authorization": f"Bearer {runtime_config.llm_api_key}",
                        "Content-Type": "application/json",
                    },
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
                    }
        except Exception as exc:
            logger.warning("LLM assistant call failed (%s); using built-in reply", exc)

    return {
        "reply": (
            f"您好！我是 Runa 个人执行智能体助手。已收到您的消息：「{raw_input[:120]}」。\n"
            "您可以直接向我发送行程与酒店比价预订、外部攻略网页安全读取、或低价机票定时巡检指令，我将严格按您的实际条件核验执行。"
        ),
        "provider": "deterministic_smart_fallback",
        "model": "builtin-deterministic",
    }
