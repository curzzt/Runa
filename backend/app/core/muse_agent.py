"""Muse Autonomous ReAct Agent Engine: Multi-Step Tool Calling, Soul/Memory Conditioning & Audited Step Traces."""

from __future__ import annotations

import asyncio
import json
import logging
import time
from typing import Any

from sqlalchemy.orm import Session

from app.config import runtime_config
from app.core import planner as planner_mod
from app.core.accounts import DEFAULT_SOUL_CONFIG, resolve_account_soul
from app.core.muse_tools import (
    MUSE_TOOL_SCHEMAS,
    TOOL_DISPLAY_META,
    ToolExecContext,
    dispatch_muse_tool,
)
from app.infra.ws_hub import ws_hub
from app.models.entities import Account, Task, TaskStep
from app.schemas.contracts import serialize_step
from app.utils import new_id, now_cst

logger = logging.getLogger("runa.muse_agent")

MAX_REACT_ROUNDS = 20
DEFAULT_MAX_WALL_SECONDS = 150.0
DEFAULT_MAX_CONTEXT_CHARS = 96000
MAX_TOOLS_PER_ROUND = 8
MAX_CONSECUTIVE_ERROR_ROUNDS = 3
MAX_CONSECUTIVE_DUPLICATE_ROUNDS = 2
_CONCURRENT_SAFE_TOOLS = frozenset(
    {"web_search", "fetch_webpage", "weather_lookup", "travel_price_compare", "run_python_sandbox"}
)


def _tool_call_signature(tool_name: str, parsed_args: dict[str, Any]) -> str:
    try:
        canonical = json.dumps(parsed_args or {}, ensure_ascii=False, sort_keys=True)
    except Exception:
        canonical = str(parsed_args)
    return f"{tool_name}::{canonical}"


def _compact_messages_if_needed(messages: list[dict[str, Any]], max_chars: int) -> int:
    """Compact older verbose tool outputs in-place when multi-round context approaches budget.

    Preserves system prompt, user prompt, and the most recent 6 messages verbatim so long-horizon
    15–20+ round research/coding workflows remain crisp without overflowing context or latency.
    Returns number of compacted tool messages.
    """
    if max_chars <= 0 or len(messages) <= 8:
        return 0
    total_chars = sum(len(str(m.get("content") or "")) for m in messages)
    if total_chars <= max_chars:
        return 0

    compacted = 0
    keep_tail = 6
    cutoff = max(2, len(messages) - keep_tail)
    for idx in range(2, cutoff):
        if total_chars <= int(max_chars * 0.8):
            break
        msg = messages[idx]
        if msg.get("role") != "tool":
            continue
        content = str(msg.get("content") or "")
        if len(content) <= 950:
            continue
        digest = content[:820].rstrip()
        new_content = f"{digest}\n...[早期工具输出已自动压缩以保持长程上下文清晰，原长 {len(content)} 字符]"
        total_chars -= len(content) - len(new_content)
        msg["content"] = new_content
        compacted += 1
    return compacted


def build_muse_system_prompt(
    *,
    soul: dict[str, Any],
    preferences_prompt: str = "",
    active_model_label: str = "",
) -> str:
    """Build Meta Muse-caliber system prompt combining SOUL.md, MEMORY.md, tool discipline & high-bar answer craft."""
    agent_name = str(soul.get("agentName") or DEFAULT_SOUL_CONFIG["agentName"])
    bio = str(soul.get("bio") or DEFAULT_SOUL_CONFIG["bio"])
    tone_key = str(soul.get("tone") or "warm")
    proactivity_key = str(soul.get("proactivity") or "balanced")

    tone_desc = {
        "warm": "温暖、自然、像一位极懂行且靠谱的私人搭档（有活人感，拒绝公文腔和机械套话）",
        "concise": "极度精炼、直击重点、结论先行，用最少字数给最高密度价值",
        "executive": "专业、结构化、数据驱动，像顶级私人幕僚与商旅分析顾问",
    }.get(tone_key, "温暖、自然、靠谱")

    proactivity_desc = {
        "high": "积极主动：交付结果后顺手点出值得跟进的下一步建议或潜在风险",
        "balanced": "恰到好处：只在真正有帮助时补充关键提醒或可选项，不啰嗦",
        "quiet": "克制安静：严格聚焦当前请求，不额外延伸无关建议",
    }.get(proactivity_key, "恰到好处")

    today_str = now_cst().strftime("%Y-%m-%d %H:%M CST")
    model_line = f"底层引擎：{active_model_label}。" if active_model_label else ""

    prompt = (
        f"你的核心使命是让用户的生活更轻松、高效与从容（Your purpose is to make your user's life better）。\n"
        f"你是用户的专属个人通用 AI 智能体「{agent_name}」（对标 Meta Muse 个人智能体标准）。{model_line}\n"
        f"当前时间：{today_str}。\n\n"
        f"【你的 SOUL.md 人设与沟通原则】\n"
        f"- 角色定位：{bio}\n"
        f"- 表达风格：{tone_desc}\n"
        f"- 主动边界：{proactivity_desc}\n\n"
        "【Muse 级自主执行与工具调用铁律（先核实、先计算、再作答）】\n"
        "你配备了 10 项真实生产工具，必须像真正的自主智能体一样善用它们：\n"
        "1. 涉及最新新闻/政策/产品对比/门店口碑/景区船班/价格行情/你不确定的客观事实 → **先调用 `web_search`**（必要时用 `fetch_webpage` 深入净读权威来源），并在回复末尾附上真实可点击来源链接。\n"
        "2. 涉及精确数学计算、房贷/投资/预算核算、百分比、日期推算或统计分析 → **必须调用 `run_python_sandbox`** 算出精确数字，严禁心算估算！\n"
        "3. 涉及天气或出行穿衣/防风提醒 → 调用 `weather_lookup` 获取真实实时气象。\n"
        "4. 当用户需要深度调研报告、可视化交互看板、计算器小工具、多日行程单、对比表格或明确要求「做个页面/看板/报告/表格/Space」时 → **主动调用 `create_artifact`** 生成精美的自包含 `HTML_APP` 或 `MARKDOWN_DOC` 保存到用户的「成果库（Library）」，然后在聊天气泡里给出凝练的核心结论！\n"
        "5. 当用户在对话中自然透露长期偏好（常住城市、酒店品牌、座位习惯、饮食忌口、职业背景等）→ 可静默调用 `memory_save` 记入 `MEMORY.md`；需要回忆历史细节时调用 `memory_search`；用户要求忘掉某事时调用 `memory_forget`。\n"
        "6. 当用户要求盯盘/周期提醒 → 仅在符合 `schedule_monitor` 真实能力范围时调用：\n"
        "   - 真实自动盯盘仅支持国内**机票/高铁**低价与余票（`item_type` 为 `flight`/`train` 且带 `origin`/`destination`）；\n"
        "   - 其他场景（如放号前提醒、周报提醒等）仅支持**按时间触发的周期提醒**（`item_type=\"reminder\"`），不能声称已实时轮询外部系统。\n"
        "   - 若用户要求监控**医院挂号/门诊号源、浙里办/微信支付宝小程序、演唱会抢票或其他需要实名登录/验证码/无连接器的外部平台**：**严禁假装已开启自动盯盘，更严禁误建机票/低价监控**！必须先用 `web_search` 查证该机构的真实官方预约渠道、放号时间与官方候补/余号提醒功能，如实说明当前无法直接登录抓取其内部实时号源，再给出可执行的官方抢号/候补攻略，并仅在明确告知为「定时放号提醒」的前提下提供或设置时间提醒。\n"
        "7. 涉及国内机票/高铁/酒店实时查价 → 调用 `travel_price_compare` 核查 12306/携程/飞猪/美团/亚朵。\n\n"
        "【Muse 级高口碑回答质量标准】\n"
        "- **结论先行**：开篇 1~2 句直接给最硬核的判断或答案，绝不说「好的，我将为您介绍…」等废话。\n"
        "- **具体可执行**：选酒店/餐厅/旅行方案时，给出具体门店名、清晰推荐理由（车程/步行分钟数/痛点解决）、备选平替以及真实高频避坑提醒；写分析/对比/方案时给出清晰分点、量化数字与明确推荐取舍。\n"
        "- **严格诚实与零幻觉**：严禁编造用户未提及的预算、人数、出发地或虚假价格；严禁声称已开启当前工具并不支持的外部监控；若工具返回暂未获取到实时数据或能力受限，如实说明并给出透明参考范围与官方核实方式。\n"
        "- **优雅 Markdown 排版**：善用 `##` 小标题、`**加粗关键词**`、简洁列表与分隔线，确保在 Web 与微信端都能一眼扫清重点。\n"
        "- **禁止内部工程术语**：全程自然中文，绝不输出英文大写下划线状态枚举词，也不要让用户「去后台/控制台审批或等待」。"
    )
    if preferences_prompt:
        prompt += f"\n\n{preferences_prompt}"
    return prompt


def _summarize_tool_args(tool_name: str, args: dict[str, Any]) -> str:
    if tool_name == "web_search":
        return f"搜索「{str(args.get('query') or '')[:48]}」"
    if tool_name == "fetch_webpage":
        return f"净读 {str(args.get('url') or '')[:64]}"
    if tool_name == "weather_lookup":
        return f"查询 {str(args.get('city') or '')} 实时天气"
    if tool_name == "run_python_sandbox":
        first_line = next((ln.strip() for ln in str(args.get("code") or "").splitlines() if ln.strip()), "Python 计算")
        return f"沙箱计算：{first_line[:48]}"
    if tool_name == "create_artifact":
        return f"生成成果「{str(args.get('title') or '')[:40]}」"
    if tool_name == "memory_save":
        return f"记住「{str(args.get('content') or '')[:40]}」"
    if tool_name == "memory_search":
        return f"检索记忆「{str(args.get('query') or '全部')[:32]}」"
    if tool_name == "memory_forget":
        return f"清理记忆「{str(args.get('keyword') or '')[:32]}」"
    if tool_name == "schedule_monitor":
        return f"注册巡检「{str(args.get('name') or '')[:40]}」"
    if tool_name == "travel_price_compare":
        orig = args.get("origin") or ""
        dest = args.get("destination") or ""
        return f"比价 {f'{orig}→' if orig else ''}{dest}"
    return tool_name


def _extract_reasoning_or_content(msg_obj: dict[str, Any]) -> str:
    text = (msg_obj.get("content") or "").strip()
    if not text:
        text = (msg_obj.get("reasoning_content") or "").strip()
    return text


async def _record_tool_step(
    db: Session,
    *,
    task: Task | None,
    step_index: int,
    tool_name: str,
    args: dict[str, Any],
    result: dict[str, Any],
    duration_ms: int,
) -> dict[str, Any]:
    meta = TOOL_DISPLAY_META.get(tool_name, {"label": tool_name, "icon": "⚙️"})
    summary_label = _summarize_tool_args(tool_name, args)
    ok = bool(result.get("ok", True)) and not bool(result.get("blocked", False))
    status = "SUCCEEDED" if ok else "FAILED"

    step_trace = {
        "tool": tool_name,
        "label": meta["label"],
        "icon": meta["icon"],
        "summary": summary_label,
        "ok": ok,
        "duration_ms": duration_ms,
    }

    if task is not None:
        ts = now_cst()
        stp = TaskStep(
            id=new_id("stp"),
            task_id=task.id,
            step_index=step_index,
            step_key=f"tool_{tool_name}_{step_index}",
            name=f"{meta['icon']} {meta['label']}：{summary_label}",
            stage="EXECUTE",
            tool_name=tool_name,
            executor_tier="L1_API" if tool_name in ("web_search", "weather_lookup", "travel_price_compare") else "L0_SANDBOX",
            risk_level="LOW",
            status=status,
            is_side_effect=tool_name in ("create_artifact", "memory_save", "memory_forget", "schedule_monitor"),
            input_payload={k: (str(v)[:240] if isinstance(v, str) else v) for k, v in (args or {}).items()},
            output_payload={"ok": ok, "preview": json.dumps(result, ensure_ascii=False)[:600]},
            duration_ms=duration_ms,
            started_at=ts,
            finished_at=ts,
            created_at=ts,
        )
        db.add(stp)
        db.flush()
        await ws_hub.broadcast("TASK_STEP_UPDATED", serialize_step(stp))
    return step_trace


async def _stream_final_synthesis(
    *,
    messages: list[dict[str, Any]],
    headers: dict[str, str],
    on_delta: Any | None,
) -> tuple[str, str]:
    """Run final synthesis completion (with optional SSE streaming and DeepSeek thinking mode)."""
    req_payload = planner_mod._build_chat_completion_payload(
        model=runtime_config.llm_model,
        base_url=runtime_config.llm_base_url,
        messages=messages,
        max_tokens=4096,
        temperature=0.4,
        structured_json=False,
        thinking_enabled=runtime_config.llm_thinking_enabled,
        reasoning_effort=runtime_config.llm_reasoning_effort,
    )
    stream_model = runtime_config.llm_model
    if on_delta is not None:
        req_payload["stream"] = True
        chunks: list[str] = []
        reasoning_chunks: list[str] = []
        async with planner_mod.httpx.AsyncClient(timeout=85.0) as client:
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
        return reply_text, stream_model

    async with planner_mod.httpx.AsyncClient(timeout=70.0) as client:
        resp = await client.post(
            f"{runtime_config.llm_base_url}/chat/completions",
            headers=headers,
            json=req_payload,
        )
        resp.raise_for_status()
        data = resp.json()
        msg_obj = data["choices"][0]["message"]
        return _extract_reasoning_or_content(msg_obj), str(data.get("model") or stream_model)


async def run_muse_agent_loop(
    db: Session,
    *,
    raw_input: str,
    account_id: str = "acc_owner_default",
    conversation_id: str = "conv_wechat_primary",
    sender_id: str = "wxid_runa_owner_01",
    task: Task | None = None,
    conversation_history: list[dict[str, str]] | None = None,
    preferences_prompt: str = "",
    on_delta: Any | None = None,
) -> dict[str, Any]:
    """Execute Muse autonomous multi-step ReAct loop with live tool calls, audited TaskSteps, and Artifacts."""
    acc = db.get(Account, account_id)
    soul = resolve_account_soul(acc)
    active_model_label = runtime_config.llm_model_display_name

    history_turns = [
        {"role": t["role"], "content": t["content"]}
        for t in (conversation_history or [])
        if t.get("role") in ("user", "assistant") and (t.get("content") or "").strip()
    ]

    tool_traces: list[dict[str, Any]] = []
    ctx = ToolExecContext(
        db=db,
        account_id=account_id,
        conversation_id=conversation_id,
        sender_id=sender_id,
        task_id=task.id if task is not None else None,
    )

    if runtime_config.effective_planner != "openai_compatible":
        # Offline deterministic fallback (preserves 100% test & offline resilience)
        context_hint = f"（已读取前 {len(history_turns)} 条对话上下文）" if history_turns else ""
        fallback_reply = (
            f"你好！我是 {soul['agentName']}{context_hint}。针对你的请求「{raw_input[:120]}」：\n"
            "当前运行在离线确定性引擎模式下；配置 DeepSeek / OpenAI 兼容密钥后，我将自动激活多步联网搜索、Python 沙箱计算与交互成果（Artifact）生成能力。"
        )
        if on_delta is not None:
            for idx in range(0, len(fallback_reply), 16):
                await on_delta(fallback_reply[idx : idx + 16])
        return {
            "reply": fallback_reply,
            "provider": "deterministic_smart_fallback",
            "model": "builtin-deterministic",
            "model_display_name": "内置确定性引擎",
            "history_messages_used": len(history_turns),
            "tool_traces": tool_traces,
            "artifacts": ctx.created_artifacts or [],
        }

    system_prompt = build_muse_system_prompt(
        soul=soul,
        preferences_prompt=preferences_prompt,
        active_model_label=active_model_label,
    )
    messages: list[dict[str, Any]] = [
        {"role": "system", "content": system_prompt},
        *history_turns,
        {"role": "user", "content": raw_input},
    ]
    headers = {
        "Authorization": f"Bearer {runtime_config.llm_api_key}",
        "Content-Type": "application/json",
    }

    step_counter = (len(task.steps) if (task is not None and task.steps) else 1) + 1
    used_model = runtime_config.llm_model
    max_rounds = max(3, min(40, int(getattr(runtime_config, "muse_max_react_rounds", MAX_REACT_ROUNDS))))
    max_wall_seconds = max(
        15.0,
        min(600.0, float(getattr(runtime_config, "muse_max_wall_seconds", DEFAULT_MAX_WALL_SECONDS))),
    )
    max_context_chars = max(
        16000,
        min(400000, int(getattr(runtime_config, "muse_max_context_chars", DEFAULT_MAX_CONTEXT_CHARS))),
    )
    loop_started_at = time.perf_counter()
    seen_signatures: dict[str, int] = {}
    consecutive_dup_rounds = 0
    consecutive_error_rounds = 0
    rounds_used = 0
    stop_reason = "max_rounds_reached"

    def _parse_tc_args(tc: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        fn_obj = tc.get("function") or {}
        t_name = str(fn_obj.get("name") or "")
        raw_args = fn_obj.get("arguments") or "{}"
        if isinstance(raw_args, str):
            try:
                parsed = json.loads(raw_args) if raw_args.strip() else {}
            except Exception:
                parsed = {}
        elif isinstance(raw_args, dict):
            parsed = raw_args
        else:
            parsed = {}
        return t_name, parsed

    try:
        for round_idx in range(max_rounds):
            elapsed_wall = time.perf_counter() - loop_started_at
            # Soft-landing time budget guard: reserve ~18s for final synthesis once we've run >= 2 rounds
            if (round_idx >= 2 and elapsed_wall >= max(12.0, max_wall_seconds - 18.0)) or (
                elapsed_wall >= max_wall_seconds
            ):
                stop_reason = "time_budget_reached"
                logger.info(
                    "Muse ReAct time budget reached after %d rounds (%.1fs/%.1fs); transitioning to synthesis",
                    rounds_used,
                    elapsed_wall,
                    max_wall_seconds,
                )
                break

            compacted = _compact_messages_if_needed(messages, max_context_chars)
            if compacted:
                logger.info("Muse ReAct compacted %d older tool observation(s) before round %d", compacted, round_idx + 1)

            # Tool-calling rounds use fast non-thinking mode so function calls are clean & reliable
            req_payload = planner_mod._build_chat_completion_payload(
                model=runtime_config.llm_model,
                base_url=runtime_config.llm_base_url,
                messages=messages,
                max_tokens=4096,
                temperature=0.35,
                structured_json=False,
                thinking_enabled=False,
            )
            req_payload["tools"] = MUSE_TOOL_SCHEMAS
            req_payload["tool_choice"] = "auto"

            async with planner_mod.httpx.AsyncClient(timeout=75.0) as client:
                resp = await client.post(
                    f"{runtime_config.llm_base_url}/chat/completions",
                    headers=headers,
                    json=req_payload,
                )
                resp.raise_for_status()
                data = resp.json()

            rounds_used = round_idx + 1
            used_model = str(data.get("model") or used_model)
            msg_obj = (data.get("choices") or [{}])[0].get("message") or {}
            tool_calls = msg_obj.get("tool_calls") or []

            if not tool_calls:
                # Model decided it has everything needed — deliver final answer!
                stop_reason = "model_converged"
                final_text = _extract_reasoning_or_content(msg_obj)
                if final_text:
                    if on_delta is not None:
                        for idx in range(0, len(final_text), 20):
                            await on_delta(final_text[idx : idx + 20])
                    return {
                        "reply": final_text,
                        "provider": "openai_compatible",
                        "model": used_model,
                        "model_display_name": active_model_label,
                        "history_messages_used": len(history_turns),
                        "tool_traces": tool_traces,
                        "artifacts": ctx.created_artifacts or [],
                        "rounds_used": rounds_used,
                        "max_rounds": max_rounds,
                        "stop_reason": stop_reason,
                    }
                break

            # Append assistant message containing tool_calls
            messages.append(
                {
                    "role": "assistant",
                    "content": msg_obj.get("content") or "",
                    "tool_calls": tool_calls,
                }
            )

            batch = tool_calls[:MAX_TOOLS_PER_ROUND]
            prepared: list[tuple[int, dict[str, Any], str, dict[str, Any], bool]] = []
            round_dup_count = 0
            for idx_tc, tc in enumerate(batch):
                t_name, parsed_args = _parse_tc_args(tc)
                sig = _tool_call_signature(t_name, parsed_args)
                is_dup = seen_signatures.get(sig, 0) >= 1
                seen_signatures[sig] = seen_signatures.get(sig, 0) + 1
                if is_dup:
                    round_dup_count += 1
                prepared.append((idx_tc, tc, t_name, parsed_args, is_dup))

            async def _exec_prepared(
                item: tuple[int, dict[str, Any], str, dict[str, Any], bool],
            ) -> tuple[int, dict[str, Any], str, dict[str, Any], dict[str, Any], int, bool]:
                idx_tc, tc, t_name, parsed_args, is_dup = item
                if is_dup:
                    return (
                        idx_tc,
                        tc,
                        t_name,
                        parsed_args,
                        {
                            "ok": False,
                            "duplicate_guarded": True,
                            "hint": (
                                f"工具 `{t_name}` 已使用完全相同的参数执行过。"
                                "请直接利用之前的工具返回结果、更换新关键词/新方案，或立刻整理最终答复。"
                            ),
                        },
                        1,
                        True,
                    )
                t0 = time.perf_counter()
                obs = await dispatch_muse_tool(ctx, t_name, parsed_args)
                elapsed_ms = max(5, int((time.perf_counter() - t0) * 1000))
                return idx_tc, tc, t_name, parsed_args, obs, elapsed_ms, False

            # Run pure read-only tools concurrently; run DB-mutating tools sequentially on shared session
            concurrent_items = [it for it in prepared if (not it[4]) and it[2] in _CONCURRENT_SAFE_TOOLS]
            sequential_items = [it for it in prepared if it[4] or it[2] not in _CONCURRENT_SAFE_TOOLS]

            executed_map: dict[int, tuple[int, dict[str, Any], str, dict[str, Any], dict[str, Any], int, bool]] = {}
            if len(concurrent_items) >= 2:
                concurrent_results = await asyncio.gather(*(_exec_prepared(it) for it in concurrent_items))
                for res in concurrent_results:
                    executed_map[res[0]] = res
            else:
                for it in concurrent_items:
                    res = await _exec_prepared(it)
                    executed_map[res[0]] = res

            for it in sequential_items:
                res = await _exec_prepared(it)
                executed_map[res[0]] = res

            round_all_failed = True
            for idx_tc in range(len(prepared)):
                _, tc_item, t_name, parsed_args, obs, elapsed_ms, is_dup = executed_map[idx_tc]
                if not is_dup:
                    trace = await _record_tool_step(
                        db,
                        task=task,
                        step_index=step_counter,
                        tool_name=t_name,
                        args=parsed_args,
                        result=obs,
                        duration_ms=elapsed_ms,
                    )
                    step_counter += 1
                    tool_traces.append(trace)
                    if trace["ok"]:
                        round_all_failed = False
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": str(tc_item.get("id") or f"call_{step_counter}"),
                        "name": t_name,
                        "content": json.dumps(obs, ensure_ascii=False)[:6500],
                    }
                )

            if round_dup_count == len(prepared):
                consecutive_dup_rounds += 1
            else:
                consecutive_dup_rounds = 0

            if round_all_failed and round_dup_count < len(prepared):
                consecutive_error_rounds += 1
            else:
                consecutive_error_rounds = 0

            logger.info(
                "Muse ReAct round %d/%d executed %d tool(s) (dups=%d, elapsed=%.1fs)",
                round_idx + 1,
                max_rounds,
                len(prepared),
                round_dup_count,
                time.perf_counter() - loop_started_at,
            )

            if consecutive_dup_rounds >= MAX_CONSECUTIVE_DUPLICATE_ROUNDS:
                stop_reason = "loop_guard_converged"
                logger.info("Muse ReAct duplicate loop guard triggered at round %d; converging", round_idx + 1)
                break
            if consecutive_error_rounds >= MAX_CONSECUTIVE_ERROR_ROUNDS:
                stop_reason = "consecutive_error_guard"
                logger.info("Muse ReAct consecutive error guard triggered at round %d; converging", round_idx + 1)
                break

        # Final synthesis pass after hitting budget/guard/max_rounds (streamed with thinking if enabled)
        messages.append(
            {
                "role": "user",
                "content": "请基于以上所有工具核验与计算结果，立即为用户整理清晰、准确、可直接执行的最终结论。",
            }
        )
        final_text, used_model = await _stream_final_synthesis(
            messages=messages, headers=headers, on_delta=on_delta
        )
        if final_text:
            return {
                "reply": final_text,
                "provider": "openai_compatible",
                "model": used_model,
                "model_display_name": active_model_label,
                "history_messages_used": len(history_turns),
                "tool_traces": tool_traces,
                "artifacts": ctx.created_artifacts or [],
                "rounds_used": rounds_used,
                "max_rounds": max_rounds,
                "stop_reason": stop_reason,
            }
    except Exception as exc:
        logger.warning("Muse ReAct agent loop failed (%s); falling back to direct reply", exc)

    # Seamless fallback to standard assistant reply
    fb = await planner_mod.generate_assistant_reply(
        raw_input,
        on_delta=on_delta,
        conversation_history=conversation_history,
        preferences_prompt=preferences_prompt,
    )
    fb["tool_traces"] = tool_traces
    fb["artifacts"] = ctx.created_artifacts or []
    fb["rounds_used"] = rounds_used
    fb["max_rounds"] = max_rounds
    fb["stop_reason"] = "fallback"
    return fb
