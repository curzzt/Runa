"""Pluggable Planner: OpenAI-Compatible LLM Planner + Deterministic Smart Fallback Engine."""

from __future__ import annotations

import json
import logging
import re
from datetime import timedelta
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
    "青岛",
    "哈尔滨",
    "天津",
    "贵阳",
    "郑州",
    "拉萨",
]

_URL_RE = re.compile(r"https?://[^\s\"'<>，。；！）)]+")
_BUDGET_RE = re.compile(
    r"(?:预算|控制在|不超过|上限|总价|以内)[^\d]{0,6}(\d{3,6}(?:\.\d{1,2})?)|(\d{3,6}(?:\.\d{1,2})?)\s*元\s*(?:预算|以内|内)"
)
_THRESHOLD_RE = re.compile(
    r"(?:低于|小于|降到|降至|<|<=|不超过)\s*[¥￥]?\s*(\d{2,5}(?:\.\d{1,2})?)"
)
_PAX_MAP = {"单人": 1, "一个人": 1, "1人": 1, "双人": 2, "两人": 2, "两个人": 2, "2人": 2, "三人": 3, "3人": 3, "四人": 4, "4人": 4}
_INTERVAL_MIN_RE = re.compile(r"每\s*(\d{1,3})\s*分钟")


def _extract_cities(text: str) -> tuple[str, str]:
    # Explicit directional pattern: 从A出发...去/到/飞B or A到/飞/去/->/↔B
    city_alt = "|".join(re.escape(c) for c in KNOWN_CITIES)
    m_from_to = re.search(
        rf"({city_alt})[^\n，。]{{0,14}}?(?:出发|飞|去|到|前往|->|↔|至)[^\n，。]{{0,12}}?({city_alt})",
        text,
    )
    if m_from_to and m_from_to.group(1) != m_from_to.group(2):
        return m_from_to.group(1), m_from_to.group(2)

    found: list[str] = []
    for pos_match in re.finditer(city_alt, text):
        c = pos_match.group(0)
        base = c.replace("东", "").replace("虹桥", "")
        if not any( base == f.replace("东", "").replace("虹桥", "") for f in found ):
            found.append(c)
    if len(found) >= 2:
        return found[0], found[1]
    if len(found) == 1:
        return ("杭州", found[0]) if found[0] != "杭州" else ("杭州", "成都")
    return "杭州", "成都"


def _upcoming_weekend_dates() -> tuple[str, str]:
    today = now_cst().date()
    days_until_friday = (4 - today.weekday()) % 7
    if days_until_friday == 0:
        days_until_friday = 7
    fri = today + timedelta(days=days_until_friday)
    sun = fri + timedelta(days=2)
    return fri.isoformat(), sun.isoformat()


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
        origin, destination = _extract_cities(text)
        th_match = _THRESHOLD_RE.search(text)
        threshold = float(th_match.group(1)) if th_match else 650.0
        item_type = "train" if ("高铁" in text or "动卧" in text or "12306" in text) and "机票" not in text and "飞" not in text else "flight"

        min_match = _INTERVAL_MIN_RE.search(text)
        interval_min = int(min_match.group(1)) if min_match else 5
        compliance_adjusted = False
        if interval_min < 5:
            interval_min = 5
            compliance_adjusted = True
        cron_expr = f"0 */{interval_min} * * * ?"
        depart_date, _ = _upcoming_weekend_dates()

        return {
            "intent_type": "TICKET_MONITOR",
            "title": f"{origin}->{destination} {'高铁余票' if item_type == 'train' else '特价机票'} (< ¥{threshold:.0f}) XXL-Job 定时巡检",
            "planner_provider": "deterministic_smart_fallback",
            "constraints": {
                "origin": origin,
                "destination": destination,
                "depart_date": depart_date,
                "item_type": item_type,
                "threshold_cny": threshold,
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
                    "name": "Independent Verifier 核验基准报价有效性（过滤 ¥0 脏数据）",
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
            "高铁",
            "动车",
            "动卧",
            "12306",
            "机票",
            "航班",
            "酒店",
            "住宿",
            "民宿",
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
            "预算",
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

    # 3. Scenario 1 & Scenario 4 & General Travel Planning / Multi-Platform Parity & Booking
    origin, destination = _extract_cities(text)
    pax = 2
    for kw, count in _PAX_MAP.items():
        if kw in text:
            pax = count
            break
    m_pax_num = re.search(r"(\d)\s*(?:位|人|个成人|名成人)", text)
    if m_pax_num:
        pax = max(1, int(m_pax_num.group(1)))

    budget_val: float = (
        float(explicit_budget)
        if explicit_budget is not None
        else float(runtime_config.default_budget_limit_cny)
    )
    if explicit_budget is None:
        m_b = _BUDGET_RE.search(text)
        if m_b:
            raw_b = m_b.group(1) or m_b.group(2)
            if raw_b:
                budget_val = float(raw_b)

    depart_date, return_date = _upcoming_weekend_dates()
    explicit_dates = re.findall(r"202\d-\d{2}-\d{2}", text)
    if len(explicit_dates) >= 2:
        depart_date, return_date = explicit_dates[0], explicit_dates[1]
    elif len(explicit_dates) == 1:
        depart_date = explicit_dates[0]

    nights = 2
    m_nights = re.search(r"(\d)\s*晚", text)
    if m_nights:
        nights = max(1, int(m_nights.group(1)))
    elif "一晚" in text:
        nights = 1
    elif "三晚" in text:
        nights = 3

    prefer_rail_only = (
        ("只看高铁" in text or "查一下明天" in text and "高铁" in text)
        and "酒店" not in text
        and "机票" not in text
    )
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
    expired_target_platform = "ctrip" if "携程" in text and "12306" not in text else "12306"

    steps: list[dict[str, Any]] = [
        {
            "step_key": "extract_and_weather",
            "name": f"提取出行约束与探测 {destination} Open-Meteo 实时天气",
            "stage": "PLAN",
            "tool_name": "probe.weather_and_plan",
            "executor_tier": "TIER1_API",
            "risk_level": "L0_READ_PUBLIC",
            "is_side_effect": False,
            "depends_on": [],
        },
        {
            "step_key": "multi_platform_quotes",
            "name": "并行采集 12306 / 携程 / 飞猪 / 美团 / 亚朵官方 跨平台实时报价",
            "stage": "EXECUTE",
            "tool_name": "connector.multi_travel_parity",
            "executor_tier": "TIER3_DEVICE_NODE",
            "risk_level": "L1_READ_AUTH",
            "is_side_effect": False,
            "depends_on": ["extract_and_weather"],
        },
        {
            "step_key": "independent_parity_verify",
            "name": "Independent Verifier 同规格含税对齐与预算寻优核验",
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
                    "name": "Sentinel 参数哈希绑定与签发一次性锁单审批单",
                    "stage": "APPROVAL_GATE",
                    "tool_name": "sentinel.param_hash_gate",
                    "executor_tier": "INTERNAL",
                    "risk_level": "L2_DRAFT_MUTATION",
                    "is_side_effect": False,
                    "depends_on": ["independent_parity_verify"],
                },
                {
                    "step_key": "submit_travel_orders",
                    "name": "二次核价与携带幂等键提交交通+酒店锁单",
                    "stage": "EXECUTE",
                    "tool_name": "executor.submit_travel_orders",
                    "executor_tier": "TIER3_DEVICE_NODE",
                    "risk_level": "L3_TRANSACTION_COMMIT",
                    "is_side_effect": True,
                    "depends_on": ["sentinel_approval_gate"],
                },
                {
                    "step_key": "verify_external_orders",
                    "name": "Independent Verifier 独立核查外部平台真实订单账本",
                    "stage": "VERIFY",
                    "tool_name": "verifier.order_ledger",
                    "executor_tier": "INTERNAL",
                    "risk_level": "L1_READ_AUTH",
                    "is_side_effect": False,
                    "depends_on": ["submit_travel_orders"],
                },
            ]
        )

    return {
        "intent_type": "PRICE_COMPARISON" if read_only_query else "TRAVEL_PLAN_BOOKING",
        "title": f"{origin}↔{destination} {pax}人旅行规划、跨平台比价{'与预订' if not read_only_query else ''}",
        "planner_provider": "deterministic_smart_fallback",
        "constraints": {
            "origin": origin,
            "destination": destination,
            "depart_date": depart_date,
            "return_date": return_date,
            "depart_window": f"{depart_date}T18:00/23:59",
            "return_window": f"{return_date}T17:00/23:59",
            "passenger_count": pax,
            "nights": nights,
            "budget_limit_cny": float(Decimal(str(budget_val)).quantize(Decimal("0.01"))),
            "prefer_rail_only": prefer_rail_only,
            "read_only_query": read_only_query,
            "trigger_session_expired": trigger_session_expired,
            "expired_target_platform": expired_target_platform,
            "passengers_redacted": ["张* (成人)", "李* (成人)"][:pax]
            if pax <= 2
            else [f"出行人{i}* (成人)" for i in range(1, pax + 1)],
        },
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


async def generate_execution_plan(
    raw_input: str,
    *,
    explicit_budget: float | None = None,
    scenario_type: str | None = None,
    fault_injection: str | None = None,
) -> dict[str, Any]:
    """Generate structured DAG plan via OpenAI-compatible LLM (DeepSeek / OpenAI) or deterministic fallback."""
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

    # Enrichment via OpenAI-compatible / DeepSeek endpoint with reasoning-friendly timeout & fallback
    try:
        prompt = (
            "请从用户指令中提取结构化槽位，仅输出一个 JSON 对象（不要输出额外解释），可选字段包括："
            "origin(出发城市中文名), destination(目的城市中文名), passenger_count(出行人数整数), "
            "budget_limit_cny(预算上限数字), title(简短中文任务标题，严禁包含英文大写枚举词), "
            "ai_insight(一句简明专业的中文行程或执行建议，不超过45字)。\n"
            f"用户指令：{raw_input}"
        )
        async with httpx.AsyncClient(timeout=35.0) as client:
            resp = await client.post(
                f"{runtime_config.llm_base_url}/chat/completions",
                headers={
                    "Authorization": f"Bearer {runtime_config.llm_api_key}",
                    "Content-Type": "application/json",
                },
                json={
                    "model": runtime_config.llm_model,
                    "messages": [
                        {
                            "role": "system",
                            "content": "你是 Runa 个人执行智能体结构化规划器。只输出合法 JSON 对象，所有文案使用自然中文。",
                        },
                        {"role": "user", "content": prompt},
                    ],
                    "max_tokens": 4096,
                    "temperature": 0.1,
                },
            )
            resp.raise_for_status()
            msg_obj = resp.json()["choices"][0]["message"]
            content = (msg_obj.get("content") or "").strip()
            llm_slots = _extract_json_dict(content) or _extract_json_dict(
                msg_obj.get("reasoning_content") or ""
            )
            if isinstance(llm_slots, dict):
                if base_plan["intent_type"] in (
                    "TRAVEL_PLAN_BOOKING",
                    "PRICE_COMPARISON",
                ):
                    for key in ("origin", "destination", "passenger_count"):
                        val = llm_slots.get(key)
                        if val is not None and str(val).strip():
                            base_plan["constraints"][key] = val
                    if (
                        llm_slots.get("budget_limit_cny") is not None
                        and explicit_budget is None
                    ):
                        try:
                            b_num = float(llm_slots["budget_limit_cny"])
                            if b_num > 0:
                                base_plan["constraints"]["budget_limit_cny"] = b_num
                        except (TypeError, ValueError):
                            pass
                if llm_slots.get("title"):
                    base_plan["title"] = str(llm_slots["title"])[:200]
                if llm_slots.get("ai_insight"):
                    base_plan["constraints"]["ai_insight"] = str(
                        llm_slots["ai_insight"]
                    ).strip()[:160]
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
    """Generate a natural Chinese response via DeepSeek / OpenAI-compatible LLM for general WeChat inquiries."""
    if runtime_config.effective_planner == "openai_compatible":
        try:
            system_prompt = (
                "你是 Runa（个人通用执行 AI 智能体系统），运行在用户专属云服务器上，当前接入最新 DeepSeek（V4.1 Flash / V4 Pro）大模型引擎，并通过企业微信与 Web 控制平面提供服务。\n"
                "你的核心能力包括：\n"
                "1. 通用智能问答、方案撰写、代码与日程规划；\n"
                "2. 跨平台同规格旅行比价（铁路 12306、携程旅行、飞猪旅行、美团酒店、亚朵官方直订）与先审批后官方下单交接；\n"
                "3. 外部网页安全抓取与四层防提示词注入隔离保护；\n"
                "4. 定时低价机票/余票自动巡检与微信降价提醒。\n"
                "回答要求：使用自然、干练、友好的中文直接作答；严禁在给用户的回复中出现任何英文大写下划线状态枚举词。"
            )
            async with httpx.AsyncClient(timeout=45.0) as client:
                resp = await client.post(
                    f"{runtime_config.llm_base_url}/chat/completions",
                    headers={
                        "Authorization": f"Bearer {runtime_config.llm_api_key}",
                        "Content-Type": "application/json",
                    },
                    json={
                        "model": runtime_config.llm_model,
                        "messages": [
                            {"role": "system", "content": system_prompt},
                            {"role": "user", "content": raw_input},
                        ],
                        "max_tokens": 4096,
                        "temperature": 0.5,
                    },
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
                    }
        except Exception as exc:
            logger.warning("LLM assistant call failed (%s); using built-in reply", exc)

    return {
        "reply": (
            f"您好！我是 Runa 个人执行智能体助手。已收到您的消息：「{raw_input[:120]}」。\n"
            "您可以直接向我发送出行规划比价（如“周五杭州去成都双人周末游，预算4000元”）、"
            "外部攻略网页安全读取、或低价机票定时巡检指令，我将为您全程核验执行。"
        ),
        "provider": "deterministic_smart_fallback",
        "model": "builtin-deterministic",
    }
