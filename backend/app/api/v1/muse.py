"""Muse Core Capabilities API: Artifacts/Spaces Library, Personalized Ideas, Editorial Feed Briefings & Active Tools (/api/v1/muse/*)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query, status
from fastapi.responses import HTMLResponse, PlainTextResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.accounts import get_current_account, resolve_account_soul
from app.core.memory import load_user_preferences
from app.core.muse_tools import (
    MUSE_TOOL_SCHEMAS,
    TOOL_DISPLAY_META,
    ToolExecContext,
    serialize_artifact,
    tool_create_artifact,
)
from app.database import get_db
from app.executors.live_probe import probe_destination_weather
from app.models.entities import Account, Artifact, ScheduledMonitor, Task
from app.schemas.contracts import RunaAPIError
from app.utils import now_cst, to_iso8601

router = APIRouter(prefix="/muse", tags=["Muse Agent Capabilities"])


class ArtifactCreateRequest(BaseModel):
    title: str = Field(..., min_length=1, max_length=255)
    artifact_type: str = Field(default="MARKDOWN_DOC")
    summary: str = Field(default="", max_length=600)
    content: str = Field(..., min_length=1, max_length=180000)
    task_id: str | None = Field(default=None)


@router.get("/tools")
async def list_muse_tools() -> list[dict[str, Any]]:
    """Expose active Muse autonomous tools for UI transparency."""
    out: list[dict[str, Any]] = []
    for schema in MUSE_TOOL_SCHEMAS:
        fn = schema.get("function") or {}
        name = str(fn.get("name") or "")
        meta = TOOL_DISPLAY_META.get(name, {"label": name, "icon": "⚙️"})
        out.append(
            {
                "name": name,
                "label": meta["label"],
                "icon": meta["icon"],
                "description": str(fn.get("description") or ""),
            }
        )
    return out


@router.get("/artifacts")
async def list_artifacts(
    artifact_type: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    current: Account = Depends(get_current_account),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    """List account-isolated Artifacts & Spaces saved in Library."""
    stmt = select(Artifact).where(Artifact.account_id == current.id)
    if artifact_type:
        stmt = stmt.where(Artifact.artifact_type == artifact_type.strip().upper())
    stmt = stmt.order_by(Artifact.created_at.desc()).limit(limit)
    rows = list(db.scalars(stmt).all())
    return [serialize_artifact(r, include_content=False) for r in rows]


@router.post("/artifacts", status_code=status.HTTP_201_CREATED)
async def create_artifact_manual(
    req: ArtifactCreateRequest,
    current: Account = Depends(get_current_account),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Create a persistent Artifact / Space directly via REST API."""
    ctx = ToolExecContext(
        db=db,
        account_id=current.id,
        conversation_id=current.default_conversation_id,
        sender_id=current.id,
        task_id=req.task_id,
    )
    res = await tool_create_artifact(
        ctx,
        title=req.title,
        artifact_type=req.artifact_type,
        summary=req.summary,
        content=req.content,
    )
    db.commit()
    return res["artifact"]


@router.get("/artifacts/{artifact_id}")
async def get_artifact(
    artifact_id: str,
    current: Account = Depends(get_current_account),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    art = db.get(Artifact, artifact_id)
    if art is None:
        raise RunaAPIError(status_code=404, code="ARTIFACT_NOT_FOUND", message="未找到该成果文件")
    if current.role != "OWNER" and art.account_id != current.id:
        raise RunaAPIError(status_code=403, code="ARTIFACT_FORBIDDEN", message="无权查看其他账号的成果")
    return serialize_artifact(art, include_content=True)


@router.get("/artifacts/{artifact_id}/preview")
async def preview_artifact(
    artifact_id: str,
    current: Account = Depends(get_current_account),
    db: Session = Depends(get_db),
) -> Any:
    """Render an HTML_APP artifact inside a strict CSP sandbox header, or serve raw text/markdown/csv."""
    art = db.get(Artifact, artifact_id)
    if art is None:
        raise RunaAPIError(status_code=404, code="ARTIFACT_NOT_FOUND", message="未找到该成果文件")
    if current.role != "OWNER" and art.account_id != current.id:
        raise RunaAPIError(status_code=403, code="ARTIFACT_FORBIDDEN", message="无权查看其他账号的成果")
    if art.artifact_type == "HTML_APP":
        return HTMLResponse(
            content=art.content,
            headers={
                "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; img-src data: https:; font-src data:;",
                "X-Content-Type-Options": "nosniff",
            },
        )
    return PlainTextResponse(content=art.content, media_type=art.mime_type or "text/plain; charset=utf-8")


@router.delete("/artifacts/{artifact_id}")
async def delete_artifact(
    artifact_id: str,
    current: Account = Depends(get_current_account),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    art = db.get(Artifact, artifact_id)
    if art is None:
        raise RunaAPIError(status_code=404, code="ARTIFACT_NOT_FOUND", message="未找到该成果文件")
    if current.role != "OWNER" and art.account_id != current.id:
        raise RunaAPIError(status_code=403, code="ARTIFACT_FORBIDDEN", message="无权删除其他账号的成果")
    db.delete(art)
    db.commit()
    return {"deleted": True, "artifact_id": artifact_id}


@router.get("/ideas")
async def list_personalized_ideas(
    current: Account = Depends(get_current_account),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    """Generate dynamic proactive Muse Ideas based on the user's MEMORY.md, recent tasks, and active monitors."""
    mem_key = current.id if current.id != "acc_owner_default" else "wxid_runa_owner_01"
    prefs = load_user_preferences(
        db, sender_id=mem_key, conversation_id=current.default_conversation_id
    )
    recent_tasks = list(
        db.scalars(
            select(Task)
            .where(Task.account_id == current.id)
            .order_by(Task.created_at.desc())
            .limit(4)
        ).all()
    )

    ideas: list[dict[str, Any]] = []

    if prefs:
        top_pref = prefs[0].content
        ideas.append(
            {
                "id": "idea_mem_trip",
                "tag": "基于你的 MEMORY.md",
                "emoji": "🧠",
                "title": "按你的个人偏好定制本周末轻松出行",
                "desc": f"结合长期记忆「{top_pref[:42]}」，联网核验天气与口碑并直接生成交互式行程页。",
                "prompt": f"结合我保存在记忆里的偏好（{top_pref}），帮我联网调研并推荐 2 个这周末 2 天 1 晚轻松方案，并生成一个精美的 HTML 交互行程单放到成果库。",
            }
        )

    if recent_tasks:
        latest_title = (recent_tasks[0].title or "")[:36]
        ideas.append(
            {
                "id": "idea_followup_space",
                "tag": "延续最近目标",
                "emoji": "✨",
                "title": f"把「{latest_title}」升级为可交互清单看板",
                "desc": "把你刚讨论过的目标整理成一份带勾选进度、预算汇总与避坑卡的专属 Space 页面。",
                "prompt": f"把我刚才讨论的目标「{latest_title}」整理成一份结构清晰、带可勾选待办清单与关键提醒的交互式 HTML 看板（Artifact）存到成果库。",
            }
        )

    ideas.extend(
        [
            {
                "id": "idea_deep_research",
                "tag": "联网深度调研",
                "emoji": "🔍",
                "title": "实时联网对比 2026 主流个人 AI Agent 产品",
                "desc": "多源联网搜索并净读权威报道，输出带真实来源链接与可视化对比表格的深度报告。",
                "prompt": "帮我实时联网调研 2026 年底 Meta Muse、OpenAI Dots 和 Google Gemini Agent 的最新能力与收费差异，附真实来源链接，并生成一份交互式 HTML 对比看板存到成果库。",
            },
            {
                "id": "idea_python_calc",
                "tag": "Python 沙箱精算",
                "emoji": "🐍",
                "title": "50 万房贷 30 年等额本息 vs 等额本金精算看板",
                "desc": "调用隔离 Python 沙箱算出精确到分的利息差，并自动生成可拖动利率滑块的交互仪表盘。",
                "prompt": "用 Python 沙箱帮我精确计算 50 万元房贷、30 年、年利率 3.1% 下等额本息与等额本金的月供、总利息和前 5 年还款对比，并做一个可调整金额和利率的交互式 HTML 测算看板。",
            },
            {
                "id": "idea_travel_parity",
                "tag": "多平台真实比价",
                "emoji": "🚄",
                "title": "杭州 → 成都周末双人游全网比价（4000 预算）",
                "desc": "并行核查 12306、携程、飞猪、美团与亚朵官方同规格方案，省流给出最优组合。",
                "scenario": "travel",
            },
            {
                "id": "idea_monitor_watch",
                "tag": "后台 7×24 盯盘",
                "emoji": "📉",
                "title": "杭州飞成都低于 ¥650 自动低价提醒",
                "desc": "注册后台定时巡检任务，即使关闭网页也会持续盯盘并在触发时推送微信。",
                "scenario": "monitor",
            },
        ]
    )
    return ideas


@router.post("/feed/briefing")
async def generate_editorial_feed_briefing(
    current: Account = Depends(get_current_account),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Generate a personalized Muse Feed editorial briefing summarizing active goals, monitors, weather & memory."""
    soul = resolve_account_soul(current)
    mem_key = current.id if current.id != "acc_owner_default" else "wxid_runa_owner_01"
    prefs = load_user_preferences(
        db, sender_id=mem_key, conversation_id=current.default_conversation_id
    )
    recent_tasks = list(
        db.scalars(
            select(Task)
            .where(Task.account_id == current.id)
            .order_by(Task.created_at.desc())
            .limit(5)
        ).all()
    )
    active_monitors = list(
        db.scalars(
            select(ScheduledMonitor)
            .where(ScheduledMonitor.status == "ACTIVE")
            .order_by(ScheduledMonitor.updated_at.desc())
            .limit(5)
        ).all()
    )
    artifacts_count = len(
        list(db.scalars(select(Artifact.id).where(Artifact.account_id == current.id)).all())
    )

    # Infer home city from MEMORY.md if mentioned, default to 杭州
    city = "杭州"
    for p in prefs:
        for cand in ("北京", "上海", "深圳", "广州", "成都", "杭州", "南京", "武汉", "舟山", "厦门"):
            if cand in p.content:
                city = cand
                break

    weather_line = ""
    try:
        w = await probe_destination_weather(city)
        weather_line = str(w.get("summary") or "")
    except Exception:
        weather_line = f"{city} 实时气象暂不可达"

    today_label = now_cst().strftime("%Y年%m月%d日 %H:%M")
    lines = [
        f"## ☀️ {soul['agentName']} 为你整理的个人动态简报（{today_label}）",
        "",
        f"- **本地气象**：{weather_line}",
        f"- **长期记忆库**：已为你保存 {len(prefs)} 条个人偏好；成果库已归档 {artifacts_count} 份交互成果。",
        f"- **后台盯盘巡检**：当前有 {len(active_monitors)} 项持续运行的定时任务。",
    ]
    if recent_tasks:
        lines.append("")
        lines.append("### 近期推进目标")
        for t in recent_tasks[:4]:
            lines.append(f"- **{t.title[:48]}**（{t.status}）")

    md_content = "\n".join(lines)
    ctx = ToolExecContext(
        db=db,
        account_id=current.id,
        conversation_id=current.default_conversation_id,
        sender_id=current.id,
    )
    art_res = await tool_create_artifact(
        ctx,
        title=f"个人动态简报 · {now_cst().strftime('%m月%d日 %H:%M')}",
        artifact_type="MARKDOWN_DOC",
        summary=f"{weather_line} · 追踪 {len(recent_tasks)} 项近期目标与 {len(active_monitors)} 项后台巡检",
        content=md_content,
    )
    db.commit()
    return {
        "generated_at": to_iso8601(now_cst()),
        "headline": f"{soul['agentName']} 今日个人简报",
        "weather_summary": weather_line,
        "content": md_content,
        "artifact": art_res["artifact"],
    }
