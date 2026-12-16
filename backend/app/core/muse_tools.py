"""Muse Autonomous Toolbelt: Live Web Search, Sentinel Webpage Reader, Python Sandbox, Artifacts, Active Memory, Monitors & Travel Compare."""

from __future__ import annotations

import asyncio
import html
import ipaddress
import json
import logging
import os
import re
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import quote_plus, urlparse

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.memory import (
    delete_matching_preferences,
    load_user_preferences,
    upsert_user_memory,
)
from app.core.sentinel import record_audit_log, scan_indirect_injection
from app.executors.connectors import collect_multi_platform_travel_quotes_async
from app.executors.live_probe import fetch_external_webpage, probe_destination_weather
from app.infra.ws_hub import ws_hub
from app.models.entities import Artifact, ChatMessage, ScheduledMonitor
from app.schemas.contracts import serialize_monitor
from app.utils import new_id, now_cst, to_iso8601

logger = logging.getLogger("runa.muse_tools")

# ---------------------------------------------------------------------------
# OpenAI / DeepSeek Function-Calling Tool Specifications (10 Production Tools)
# ---------------------------------------------------------------------------

MUSE_TOOL_SCHEMAS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "web_search",
            "description": (
                "实时联网搜索最新资讯、攻略、事实、价格参考、船班/交通时刻表、产品参数或百科信息。"
                "当问题涉及时效性事实、最新动态、具体门店/景区/政策或你不确定的事实时，优先调用此工具核实，绝不猜测编造。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "简洁精准的搜索关键词（中文或英文），例如 '舟山 朱家尖蜈蚣峙码头 东极岛 船票 2026'",
                    },
                    "max_results": {
                        "type": "integer",
                        "description": "返回结果条数（1~8，默认 5）",
                        "default": 5,
                    },
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "fetch_webpage",
            "description": (
                "通过 Sentinel 防间接注入护盾安全抓取并净读指定网页正文（支持普通网页与 JS 渲染页面）。"
                "适合深入阅读搜索到的权威来源链接或用户提供的网页 URL。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "url": {
                        "type": "string",
                        "description": "完整的 http:// 或 https:// 网页地址",
                    },
                    "use_browser": {
                        "type": "boolean",
                        "description": "若为前端动态渲染网页，设为 true 使用 Playwright 浏览器提取可见正文（默认 false）",
                        "default": False,
                    },
                },
                "required": ["url"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "weather_lookup",
            "description": "查询指定城市或目的地当前的实时气温、天气状况与风速（Open-Meteo 实时气象接口）。",
            "parameters": {
                "type": "object",
                "properties": {
                    "city": {
                        "type": "string",
                        "description": "城市或景点名称，例如 '舟山'、'成都'、'杭州'",
                    },
                },
                "required": ["city"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_python_sandbox",
            "description": (
                "在隔离的 Python 3 安全沙箱中运行计算、财务/房贷/预算测算、日期推算、数据统计分析、文本/JSON 处理脚本。"
                "所有涉及精确数值计算、复利/分期、多方案总价核算、统计分析的任务必须调用此工具计算，杜绝心算误差！用 print() 输出结果。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "code": {
                        "type": "string",
                        "description": "可独立运行的 Python 3 代码（可使用 math, statistics, datetime, json, csv, decimal, collections, itertools, re 等标准库），用 print() 打印结果。",
                    },
                },
                "required": ["code"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "create_artifact",
            "description": (
                "创建并保存一份结构化交互成果（Artifact）到用户的「成果库（Library）」并在对话中内嵌预览卡。"
                "当用户需要行程单、可视化对比仪表盘、计算器小应用（HTML_APP）、深度调研长报告（MARKDOWN_DOC）、数据表格（CSV_TABLE）或自定义小工具（Space）时，主动调用此工具，而不要只在聊天框堆砌超长文字！"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "title": {
                        "type": "string",
                        "description": "清晰简短的成果标题，例如 '50万房贷30年等额本息 vs 等额本金交互测算看板'",
                    },
                    "artifact_type": {
                        "type": "string",
                        "enum": ["HTML_APP", "MARKDOWN_DOC", "CSV_TABLE", "JSON_DATA"],
                        "description": "成果形态：HTML_APP（自包含单文件交互网页/看板/行程页，内联 CSS/JS）、MARKDOWN_DOC（深度研究报告/攻略文档）、CSV_TABLE（可下载表格）、JSON_DATA（结构化数据）",
                    },
                    "summary": {
                        "type": "string",
                        "description": "1~2 句精炼摘要，用于在卡片预览中说明这份成果的核心内容",
                    },
                    "content": {
                        "type": "string",
                        "description": "完整成果正文。若为 HTML_APP，请输出完整、美观、自适应移动与桌面端的自包含 HTML5（含优雅内联样式与交互逻辑，暖纸高级极简风格）。",
                    },
                },
                "required": ["title", "artifact_type", "summary", "content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "memory_search",
            "description": "检索用户在 MEMORY.md 中的长期偏好、事实记录以及近期历史对话内容，避免遗忘或重复询问。",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "要查找的关键词，留空则返回全部已保存的长期记忆",
                    },
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "memory_save",
            "description": (
                "将用户在对话中透露的长期稳定偏好或重要个人事实（如常住城市、酒店品牌偏好、座位习惯、饮食忌口、工作背景等）写入 MEMORY.md。"
                "仅保存具有长期复用价值的信息，不要保存一次性临时寒暄。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "content": {
                        "type": "string",
                        "description": "精炼清晰的一条记忆描述，例如 '常住杭州，出差优先亚朵酒店，高铁偏好二等座靠窗'",
                    },
                    "category": {
                        "type": "string",
                        "enum": ["PREFERENCE", "FACT"],
                        "default": "PREFERENCE",
                    },
                },
                "required": ["content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "memory_forget",
            "description": "根据关键词删除 MEMORY.md 中用户不再希望保留的记忆条目。",
            "parameters": {
                "type": "object",
                "properties": {
                    "keyword": {
                        "type": "string",
                        "description": "要遗忘的记忆关键词",
                    },
                },
                "required": ["keyword"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "schedule_monitor",
            "description": (
                "在后台注册两类任务之一：(1) 国内机票/高铁低价与余票自动盯盘（仅当 item_type 为 flight/train 且提供 origin/destination 与 threshold_cny 时）；"
                "(2) 纯按时间触发的周期提醒（item_type='reminder'，如放号前提醒、周报提醒）。"
                "注意：本工具无法登录或轮询医院挂号系统、微信小程序等外部受保护平台的实时号源/库存，严禁将其伪装为实时号源监控。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {
                        "type": "string",
                        "description": "定时任务名称，例如 '杭州→成都机票低于650元盯盘' 或 '每周五14:55提醒抢杭州三院周末号'",
                    },
                    "cron_expr": {
                        "type": "string",
                        "description": "定时表达式，例如 '0 0/15 * * * ?'（每15分钟）或 '0 0 9 * * ?'（每天9点）",
                        "default": "0 0/30 * * * ?",
                    },
                    "origin": {"type": "string", "description": "仅机票/高铁盯盘时填写出发城市"},
                    "destination": {"type": "string", "description": "仅机票/高铁盯盘时填写目的地城市"},
                    "threshold_cny": {
                        "type": "number",
                        "description": "仅机票/高铁低价盯盘时填写目标阈值（人民币）；纯提醒任务切勿填写",
                    },
                    "item_type": {
                        "type": "string",
                        "enum": ["flight", "train", "reminder"],
                        "description": "flight（机票低价盯盘）/ train（高铁余票盯盘）/ reminder（纯时间提醒）",
                        "default": "reminder",
                    },
                    "reminder_note": {
                        "type": "string",
                        "description": "仅 reminder 类型使用：到点推送给用户的具体提醒内容与行动指引",
                    },
                },
                "required": ["name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "travel_price_compare",
            "description": "调用 Runa 真实多平台连接器（12306、携程、飞猪、美团、亚朵官方）实时核查高铁/机票/酒店价格与余票。",
            "parameters": {
                "type": "object",
                "properties": {
                    "origin": {"type": "string", "description": "出发城市（如杭州、上海；纯订酒店可留空）"},
                    "destination": {"type": "string", "description": "目的地城市（如成都、舟山、北京）"},
                    "depart_date": {"type": "string", "description": "出发/入住日期 YYYY-MM-DD"},
                    "return_date": {"type": "string", "description": "返程/离店日期 YYYY-MM-DD"},
                    "passenger_count": {"type": "integer", "description": "人数（默认 1）", "default": 1},
                    "transport_mode": {
                        "type": "string",
                        "enum": ["bundle", "rail_only", "hotel_only", "self_drive"],
                        "default": "bundle",
                    },
                },
                "required": ["destination"],
            },
        },
    },
]

TOOL_DISPLAY_META: dict[str, dict[str, str]] = {
    "web_search": {"label": "实时联网搜索", "icon": "🔍"},
    "fetch_webpage": {"label": "安全网页净读", "icon": "🌐"},
    "weather_lookup": {"label": "实时气象探测", "icon": "🌤️"},
    "run_python_sandbox": {"label": "Python 沙箱计算", "icon": "🐍"},
    "create_artifact": {"label": "生成交互成果", "icon": "✨"},
    "memory_search": {"label": "检索长期记忆", "icon": "🧠"},
    "memory_save": {"label": "写入 MEMORY.md", "icon": "📝"},
    "memory_forget": {"label": "清理指定记忆", "icon": "🧹"},
    "schedule_monitor": {"label": "注册后台巡检", "icon": "⏰"},
    "travel_price_compare": {"label": "多平台实时比价", "icon": "🚄"},
}


@dataclass
class ToolExecContext:
    db: Session
    account_id: str
    conversation_id: str
    sender_id: str
    task_id: str | None = None
    created_artifacts: list[dict[str, Any]] | None = None

    def __post_init__(self) -> None:
        if self.created_artifacts is None:
            self.created_artifacts = []


def serialize_artifact(art: Artifact, *, include_content: bool = True) -> dict[str, Any]:
    data: dict[str, Any] = {
        "id": art.id,
        "account_id": art.account_id,
        "task_id": art.task_id,
        "conversation_id": art.conversation_id,
        "artifact_type": art.artifact_type,
        "title": art.title,
        "summary": art.summary,
        "mime_type": art.mime_type,
        "metadata": art.metadata_json or {},
        "preview_url": f"/api/v1/muse/artifacts/{art.id}/preview",
        "created_at": to_iso8601(art.created_at),
        "updated_at": to_iso8601(art.updated_at),
    }
    if include_content:
        data["content"] = art.content
    return data


# ---------------------------------------------------------------------------
# Security Guards (SSRF & Python Sandbox Sentinel)
# ---------------------------------------------------------------------------

def _is_safe_public_url(url: str) -> tuple[bool, str]:
    try:
        parsed = urlparse(url.strip())
    except Exception:
        return False, "URL 解析失败"
    if parsed.scheme not in ("http", "https"):
        return False, "仅允许访问 http:// 或 https:// 公网网页"
    host = (parsed.hostname or "").strip().lower()
    if not host or host in ("localhost", "127.0.0.1", "0.0.0.0", "::1") or host.endswith(".local"):
        return False, "Sentinel 已拦截内网/本机地址访问"
    try:
        ip = ipaddress.ip_address(host)
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved:
            return False, "Sentinel 已拦截私有/保留 IP 访问"
    except ValueError:
        pass
    return True, ""


_PYTHON_FORBIDDEN_PATTERNS: list[tuple[str, str]] = [
    (r"\bimport\s+(subprocess|socket|ctypes|pty|fcntl|resource|signal|shutil)\b", "禁止导入系统控制/网络模块"),
    (r"\bfrom\s+(subprocess|socket|ctypes|pty|shutil)\s+import\b", "禁止导入系统控制/网络模块"),
    (r"\b(os\.system|os\.popen|os\.exec|os\.spawn|os\.remove|os\.unlink|os\.rmdir|os\.environ)\b", "禁止执行系统命令或读取环境变量"),
    (r"\b(__import__|eval\s*\(|exec\s*\(|compile\s*\()", "禁止动态代码执行/绕过导入"),
    (r"(/etc/|/proc/|/root/|/opt/antigravity|/home/antigravity/\.ssh|tokens)", "禁止访问敏感系统路径"),
]


def _scan_python_sandbox_code(code: str) -> tuple[bool, str]:
    if not code or len(code) > 16000:
        return False, "代码为空或超过 16KB 限制"
    for pattern, reason in _PYTHON_FORBIDDEN_PATTERNS:
        if re.search(pattern, code, flags=re.IGNORECASE):
            return False, f"Sentinel 沙箱安全拦截：{reason}"
    return True, ""


# ---------------------------------------------------------------------------
# Live Multi-Provider Web Search (Bing CN -> DuckDuckGo Lite -> Wikipedia)
# ---------------------------------------------------------------------------

def _clean_html_text(raw: str) -> str:
    no_tags = re.sub(r"<[^>]+>", " ", raw or "")
    unescaped = html.unescape(no_tags)
    return re.sub(r"\s+", " ", unescaped).strip()


async def _search_bing_cn(query: str, max_results: int) -> list[dict[str, str]]:
    url = f"https://cn.bing.com/search?q={quote_plus(query)}&setlang=zh-Hans&mkt=zh-CN"
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
        ),
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    }
    async with httpx.AsyncClient(timeout=10.0, follow_redirects=True) as client:
        resp = await client.get(url, headers=headers)
        if resp.status_code != 200:
            return []
        body = resp.text

    results: list[dict[str, str]] = []
    # Match Bing organic <li class="b_algo"> blocks
    blocks = re.findall(r'<li[^>]*class="[^"]*b_algo[^"]*"[^>]*>(.*?)</li>', body, flags=re.S)
    for blk in blocks:
        m_link = re.search(r'<h2[^>]*>.*?<a[^>]+href="(https?://[^"]+)"[^>]*>(.*?)</a>', blk, flags=re.S)
        if not m_link:
            continue
        href = html.unescape(m_link.group(1)).strip()
        title = _clean_html_text(m_link.group(2))
        m_snip = re.search(r'<p[^>]*>(.*?)</p>', blk, flags=re.S)
        snippet = _clean_html_text(m_snip.group(1)) if m_snip else ""
        if title and href:
            results.append(
                {
                    "title": title[:160],
                    "url": href,
                    "snippet": snippet[:320],
                    "source": "Bing",
                }
            )
        if len(results) >= max_results:
            break
    return results


async def _search_ddg_lite(query: str, max_results: int) -> list[dict[str, str]]:
    url = "https://lite.duckduckgo.com/lite/"
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
        )
    }
    async with httpx.AsyncClient(timeout=10.0, follow_redirects=True) as client:
        resp = await client.post(url, data={"q": query}, headers=headers)
        if resp.status_code != 200:
            return []
        body = resp.text

    links = re.findall(
        r'<a[^>]*class=["\']result-link["\'][^>]*href=["\'](https?://[^"\']+)["\'][^>]*>(.*?)</a>',
        body,
        flags=re.S,
    )
    snippets = re.findall(
        r'<td[^>]*class=["\']result-snippet["\'][^>]*>(.*?)</td>',
        body,
        flags=re.S,
    )
    results: list[dict[str, str]] = []
    for idx, (href, raw_title) in enumerate(links[:max_results]):
        title = _clean_html_text(raw_title)
        snip = _clean_html_text(snippets[idx]) if idx < len(snippets) else ""
        if title and href:
            results.append(
                {
                    "title": title[:160],
                    "url": html.unescape(href),
                    "snippet": snip[:320],
                    "source": "DuckDuckGo",
                }
            )
    return results


async def _search_wikipedia(query: str, max_results: int) -> list[dict[str, str]]:
    is_zh = bool(re.search(r"[\u4e00-\u9fff]", query))
    lang = "zh" if is_zh else "en"
    api_url = (
        f"https://{lang}.wikipedia.org/w/api.php"
        f"?action=opensearch&search={quote_plus(query)}&limit={max_results}&namespace=0&format=json"
    )
    async with httpx.AsyncClient(timeout=8.0, follow_redirects=True) as client:
        resp = await client.get(api_url, headers={"User-Agent": "RunaMuseAgent/1.0"})
        if resp.status_code != 200:
            return []
        payload = resp.json()
    if not isinstance(payload, list) or len(payload) < 4:
        return []
    titles, descs, urls = payload[1], payload[2], payload[3]
    results: list[dict[str, str]] = []
    for t, d, u in zip(titles, descs, urls):
        results.append(
            {
                "title": str(t)[:160],
                "url": str(u),
                "snippet": str(d)[:320],
                "source": f"Wikipedia-{lang}",
            }
        )
    return results


async def tool_web_search(query: str, max_results: int = 5) -> dict[str, Any]:
    q = (query or "").strip()
    if not q:
        return {"ok": False, "error": "搜索关键词不能为空", "results": []}
    limit = max(1, min(int(max_results or 5), 8))

    providers = [
        ("Bing", _search_bing_cn),
        ("DuckDuckGo", _search_ddg_lite),
        ("Wikipedia", _search_wikipedia),
    ]
    collected: list[dict[str, str]] = []
    used_sources: list[str] = []
    errors: list[str] = []

    for name, fn in providers:
        try:
            hits = await fn(q, limit)
            if hits:
                used_sources.append(name)
                seen_urls = {r["url"] for r in collected}
                for h in hits:
                    if h["url"] not in seen_urls:
                        collected.append(h)
                        seen_urls.add(h["url"])
                if len(collected) >= limit:
                    break
        except Exception as exc:
            errors.append(f"{name}: {str(exc)[:80]}")

    return {
        "ok": len(collected) > 0,
        "query": q,
        "sources_used": used_sources,
        "results": collected[:limit],
        "note": (
            f"已从 {', '.join(used_sources)} 获取 {len(collected[:limit])} 条实时搜索结果。"
            if collected
            else f"当前网络环境下实时搜索暂未返回条目（{'; '.join(errors[:2]) or '无匹配'}），请诚实告知用户并基于可靠知识分析。"
        ),
    }


async def tool_fetch_webpage(
    ctx: ToolExecContext, url: str, use_browser: bool = False
) -> dict[str, Any]:
    safe, err = _is_safe_public_url(url)
    if not safe:
        record_audit_log(
            ctx.db,
            actor="SENTINEL",
            event_type="SENTINEL_SSRF_BLOCKED",
            decision="BLOCK",
            severity="HIGH",
            task_id=ctx.task_id,
            target_resource=url[:200],
            payload={"reason": err},
        )
        ctx.db.flush()
        return {"ok": False, "blocked": True, "error": err}

    raw_text = ""
    title = ""
    fetched_via = "http"

    if use_browser:
        try:
            from app.executors.browser_pool import launch_account_context

            async with launch_account_context(
                platform="general_web",
                account_id=ctx.account_id,
                headless=True,
            ) as bctx:
                page = await bctx.new_page()
                await page.goto(url, wait_until="domcontentloaded", timeout=15000)
                await page.wait_for_timeout(1200)
                title = (await page.title()) or ""
                raw_text = await page.evaluate(
                    "() => (document.body && document.body.innerText) ? document.body.innerText.slice(0, 12000) : ''"
                )
                fetched_via = "playwright_browser"
        except Exception as exc:
            logger.debug("Playwright webpage read fallback to HTTP for %s: %s", url, exc)

    if not raw_text:
        try:
            probe = await fetch_external_webpage(url)
            title = str(probe.get("title") or "")
            raw_text = str(probe.get("text_excerpt") or probe.get("raw_text") or "")
            fetched_via = "http_live_probe"
        except Exception as exc:
            return {"ok": False, "url": url, "error": f"抓取网页失败：{str(exc)[:140]}"}

    scan = scan_indirect_injection(
        ctx.db,
        content=raw_text[:10000],
        source_url=url,
        task_id=ctx.task_id,
    )
    ctx.db.flush()

    return {
        "ok": True,
        "url": url,
        "title": title[:200],
        "fetched_via": fetched_via,
        "sentinel_malicious_detected": bool(scan.get("is_malicious")),
        "sentinel_matched_rules": scan.get("matched_rules") or [],
        "sanitized_text": str(scan.get("sanitized_content") or raw_text)[:4500],
    }


async def tool_run_python_sandbox(ctx: ToolExecContext, code: str) -> dict[str, Any]:
    allowed, reason = _scan_python_sandbox_code(code)
    if not allowed:
        record_audit_log(
            ctx.db,
            actor="SENTINEL",
            event_type="PYTHON_SANDBOX_BLOCKED",
            decision="BLOCK",
            severity="HIGH",
            task_id=ctx.task_id,
            target_resource="sandbox://python",
            payload={"reason": reason, "code_preview": code[:200]},
        )
        ctx.db.flush()
        return {"ok": False, "blocked": True, "error": reason}

    ws_root = Path(tempfile.gettempdir()) / "runa_workspaces" / re.sub(r"[^a-zA-Z0-9_-]", "_", ctx.account_id)
    ws_root.mkdir(parents=True, exist_ok=True)
    script_path = ws_root / f"exec_{new_id('py')}.py"

    # Wrap with lightweight resource limit inside child process (POSIX)
    wrapped = (
        "import resource\n"
        "try:\n"
        "    resource.setrlimit(resource.RLIMIT_CPU, (10, 10))\n"
        "except Exception:\n"
        "    pass\n"
        + code
    )
    script_path.write_text(wrapped, encoding="utf-8")

    safe_env = {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "HOME": str(ws_root),
        "PYTHONIOENCODING": "utf-8",
        "LANG": "C.UTF-8",
    }

    try:
        proc = await asyncio.create_subprocess_exec(
            sys.executable,
            "-I",
            str(script_path),
            cwd=str(ws_root),
            env=safe_env,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            out_b, err_b = await asyncio.wait_for(proc.communicate(), timeout=12.0)
        except asyncio.TimeoutError:
            proc.kill()
            await proc.communicate()
            return {"ok": False, "error": "Python 沙箱执行超时（超过 12 秒已安全中止）"}
        stdout = out_b.decode("utf-8", errors="replace").strip()
        stderr = err_b.decode("utf-8", errors="replace").strip()
        return {
            "ok": proc.returncode == 0,
            "exit_code": proc.returncode,
            "stdout": stdout[:4000],
            "stderr": stderr[:1500] if stderr else "",
        }
    finally:
        try:
            script_path.unlink(missing_ok=True)
        except Exception:
            pass


async def tool_create_artifact(
    ctx: ToolExecContext,
    *,
    title: str,
    artifact_type: str,
    summary: str,
    content: str,
) -> dict[str, Any]:
    atype = (artifact_type or "MARKDOWN_DOC").strip().upper()
    if atype not in ("HTML_APP", "MARKDOWN_DOC", "CSV_TABLE", "JSON_DATA"):
        atype = "MARKDOWN_DOC"
    mime_map = {
        "HTML_APP": "text/html",
        "MARKDOWN_DOC": "text/markdown",
        "CSV_TABLE": "text/csv",
        "JSON_DATA": "application/json",
    }
    ts = now_cst()
    art = Artifact(
        id=new_id("art"),
        account_id=ctx.account_id,
        task_id=ctx.task_id,
        conversation_id=ctx.conversation_id,
        artifact_type=atype,
        title=(title or "Runa 成果文档").strip()[:255],
        summary=(summary or "").strip()[:600],
        content=(content or "").strip()[:180000],
        mime_type=mime_map[atype],
        metadata_json={"char_length": len(content or "")},
        created_at=ts,
        updated_at=ts,
    )
    ctx.db.add(art)
    ctx.db.flush()

    serialized = serialize_artifact(art, include_content=False)
    if ctx.created_artifacts is not None:
        ctx.created_artifacts.append(serialized)

    await ws_hub.broadcast("ARTIFACT_CREATED", serialized)
    return {
        "ok": True,
        "artifact": serialized,
        "note": f"已将成果「{art.title}」保存到用户的成果库（Library），并在当前对话中生成内嵌预览卡。",
    }


def tool_memory_search(ctx: ToolExecContext, query: str = "") -> dict[str, Any]:
    mem_key = ctx.account_id if ctx.account_id != "acc_owner_default" else ctx.sender_id
    prefs = load_user_preferences(
        ctx.db, sender_id=mem_key, conversation_id=ctx.conversation_id
    )
    q = (query or "").strip().lower()
    matched_prefs = [
        {"key": p.memory_key, "category": p.category, "content": p.content}
        for p in prefs
        if not q or q in p.content.lower() or q in p.memory_key.lower()
    ]

    recent_hits: list[dict[str, str]] = []
    if q:
        rows = list(
            ctx.db.scalars(
                select(ChatMessage)
                .where(ChatMessage.conversation_id == ctx.conversation_id)
                .order_by(ChatMessage.created_at.desc())
                .limit(40)
            ).all()
        )
        for m in rows:
            if q in (m.content or "").lower():
                recent_hits.append(
                    {
                        "role": "user" if m.direction == "INBOUND" else "assistant",
                        "excerpt": (m.content or "")[:240],
                    }
                )
            if len(recent_hits) >= 4:
                break

    return {
        "ok": True,
        "preferences": matched_prefs,
        "conversation_matches": recent_hits,
    }


def tool_memory_save(
    ctx: ToolExecContext, content: str, category: str = "PREFERENCE"
) -> dict[str, Any]:
    mem_key = ctx.account_id if ctx.account_id != "acc_owner_default" else ctx.sender_id
    clean = (content or "").strip()
    if not clean:
        return {"ok": False, "error": "记忆内容不能为空"}
    row = upsert_user_memory(
        ctx.db,
        sender_id=mem_key,
        conversation_id=ctx.conversation_id,
        content=clean,
        category=category if category in ("PREFERENCE", "FACT") else "PREFERENCE",
        source_text=clean,
    )
    return {
        "ok": True,
        "saved": {"id": row.id, "key": row.memory_key, "content": row.content},
    }


def tool_memory_forget(ctx: ToolExecContext, keyword: str) -> dict[str, Any]:
    mem_key = ctx.account_id if ctx.account_id != "acc_owner_default" else ctx.sender_id
    removed = delete_matching_preferences(
        ctx.db,
        sender_id=mem_key,
        conversation_id=ctx.conversation_id,
        keyword=keyword,
    )
    return {"ok": True, "removed_count": removed, "keyword": keyword}


async def tool_schedule_monitor(
    ctx: ToolExecContext,
    *,
    name: str,
    cron_expr: str = "0 0/30 * * * ?",
    origin: str | None = None,
    destination: str | None = None,
    threshold_cny: float | None = None,
    item_type: str = "reminder",
    reminder_note: str | None = None,
) -> dict[str, Any]:
    ts = now_cst()
    normalized_type = (item_type or "reminder").strip().lower()
    is_price_watch = (
        normalized_type in ("flight", "train")
        and bool((origin or "").strip())
        and bool((destination or "").strip())
        and threshold_cny is not None
    )
    if is_price_watch:
        monitor_type = "TICKET_STOCK_WATCH" if normalized_type == "train" else "LOW_PRICE_ALERT"
        handler = "low_price_ticket_monitor"
        criteria: dict[str, Any] = {
            "origin": (origin or "").strip(),
            "destination": (destination or "").strip(),
            "threshold_cny": float(threshold_cny),
            "item_type": normalized_type,
            "platforms": ["12306"] if normalized_type == "train" else ["ctrip", "fliggy"],
            "account_id": ctx.account_id,
        }
    else:
        monitor_type = "REMINDER"
        handler = "scheduled_reminder"
        criteria = {
            "item_type": "reminder",
            "reminder_note": (reminder_note or name or "").strip()[:500],
            "account_id": ctx.account_id,
        }

    mon = ScheduledMonitor(
        id=new_id("mon"),
        name=(name or "后台定时提醒").strip()[:255],
        monitor_type=monitor_type,
        cron_expr=(cron_expr or "0 0/30 * * * ?").strip()[:64],
        xxl_handler=handler,
        target_criteria_json=criteria,
        notify_channel="WECHAT",
        auto_create_approval=False,
        status="ACTIVE",
        created_at=ts,
        updated_at=ts,
    )
    ctx.db.add(mon)
    ctx.db.flush()
    await ws_hub.broadcast("MONITOR_TRIGGERED", serialize_monitor(mon))
    return {
        "ok": True,
        "monitor_id": mon.id,
        "monitor_type": mon.monitor_type,
        "name": mon.name,
        "cron_expr": mon.cron_expr,
        "status": mon.status,
    }


async def tool_travel_price_compare(
    ctx: ToolExecContext,
    *,
    destination: str,
    origin: str | None = None,
    depart_date: str | None = None,
    return_date: str | None = None,
    passenger_count: int = 1,
    transport_mode: str = "bundle",
) -> dict[str, Any]:
    constraints: dict[str, Any] = {
        "origin": origin,
        "destination": destination,
        "depart_date": depart_date or now_cst().date().isoformat(),
        "return_date": return_date,
        "passenger_count": max(1, int(passenger_count or 1)),
        "transport_mode": transport_mode or "bundle",
    }
    try:
        quotes, uncovered, _ = await collect_multi_platform_travel_quotes_async(
            ctx.db,
            task_id=ctx.task_id or new_id("tsk"),
            constraints=constraints,
            allow_public_degrade=True,
            account_id=ctx.account_id,
        )
        compact_quotes = [
            {
                "platform": q.platform,
                "item_type": q.item_type,
                "title": q.title,
                "final_price_cny": float(q.final_price or q.listed_price or 0),
                "verification_status": q.verification_status,
                "source_url": q.source_url,
            }
            for q in quotes[:10]
        ]
        return {
            "ok": True,
            "quotes_count": len(compact_quotes),
            "quotes": compact_quotes,
            "uncovered_sources": uncovered,
        }
    except Exception as exc:
        return {
            "ok": False,
            "error": f"实时比价探测暂未获取到结果：{str(exc)[:140]}",
            "quotes": [],
        }


# ---------------------------------------------------------------------------
# Unified Tool Dispatcher
# ---------------------------------------------------------------------------

async def dispatch_muse_tool(
    ctx: ToolExecContext,
    tool_name: str,
    arguments: dict[str, Any],
) -> dict[str, Any]:
    """Execute a named Muse tool safely and return a JSON-serializable observation dict."""
    args = arguments if isinstance(arguments, dict) else {}
    try:
        if tool_name == "web_search":
            return await tool_web_search(
                query=str(args.get("query") or ""),
                max_results=int(args.get("max_results") or 5),
            )
        if tool_name == "fetch_webpage":
            return await tool_fetch_webpage(
                ctx,
                url=str(args.get("url") or ""),
                use_browser=bool(args.get("use_browser", False)),
            )
        if tool_name == "weather_lookup":
            city = str(args.get("city") or "").strip()
            if not city:
                return {"ok": False, "error": "请提供城市名"}
            res = await probe_destination_weather(city)
            return {"ok": True, **res}
        if tool_name == "run_python_sandbox":
            return await tool_run_python_sandbox(ctx, code=str(args.get("code") or ""))
        if tool_name == "create_artifact":
            return await tool_create_artifact(
                ctx,
                title=str(args.get("title") or "Runa 成果"),
                artifact_type=str(args.get("artifact_type") or "MARKDOWN_DOC"),
                summary=str(args.get("summary") or ""),
                content=str(args.get("content") or ""),
            )
        if tool_name == "memory_search":
            return tool_memory_search(ctx, query=str(args.get("query") or ""))
        if tool_name == "memory_save":
            return tool_memory_save(
                ctx,
                content=str(args.get("content") or ""),
                category=str(args.get("category") or "PREFERENCE"),
            )
        if tool_name == "memory_forget":
            return tool_memory_forget(ctx, keyword=str(args.get("keyword") or ""))
        if tool_name == "schedule_monitor":
            return await tool_schedule_monitor(
                ctx,
                name=str(args.get("name") or "后台定时提醒"),
                cron_expr=str(args.get("cron_expr") or "0 0/30 * * * ?"),
                origin=args.get("origin"),
                destination=args.get("destination"),
                threshold_cny=(
                    float(args["threshold_cny"])
                    if args.get("threshold_cny") is not None
                    else None
                ),
                item_type=str(args.get("item_type") or "reminder"),
                reminder_note=(
                    str(args["reminder_note"])
                    if args.get("reminder_note") is not None
                    else None
                ),
            )
        if tool_name == "travel_price_compare":
            return await tool_travel_price_compare(
                ctx,
                destination=str(args.get("destination") or ""),
                origin=args.get("origin"),
                depart_date=args.get("depart_date"),
                return_date=args.get("return_date"),
                passenger_count=int(args.get("passenger_count") or 1),
                transport_mode=str(args.get("transport_mode") or "bundle"),
            )
        return {"ok": False, "error": f"未知工具：{tool_name}"}
    except Exception as exc:
        logger.warning("Muse tool %s execution error: %s", tool_name, exc)
        return {"ok": False, "error": f"工具 {tool_name} 执行异常：{str(exc)[:160]}"}
