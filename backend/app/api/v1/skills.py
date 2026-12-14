"""Versioned Skill Registry & Deterministic Replay Endpoints (/api/v1/skills/*)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Depends, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.orchestrator import execute_skill_replay
from app.database import get_db
from app.models.entities import Skill
from app.schemas.contracts import (
    RunaAPIError,
    SkillExecuteRequest,
    serialize_skill,
)

router = APIRouter(prefix="/skills", tags=["Versioned Skills"])


@router.get("")
async def list_skills(db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    stmt = select(Skill).order_by(Skill.created_at.asc())
    rows = list(db.scalars(stmt).all())
    return [serialize_skill(s) for s in rows]


@router.post("/{skill_id}/execute", status_code=status.HTTP_201_CREATED)
async def execute_skill(
    skill_id: str,
    req: SkillExecuteRequest = Body(default_factory=SkillExecuteRequest),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    skill = db.get(Skill, skill_id)
    if skill is None:
        skill = db.scalar(
            select(Skill).where(Skill.slug == skill_id).order_by(Skill.created_at.desc())
        )
    if skill is None:
        raise RunaAPIError(
            status_code=404,
            code="SKILL_NOT_FOUND",
            message=f"未找到版本化 Skill: {skill_id}",
        )

    combined_inputs = {**req.parameters, **req.inputs}
    return await execute_skill_replay(
        db,
        skill=skill,
        inputs=combined_inputs,
        source_channel=req.source_channel,
        fault_injection=req.fault_injection,
    )
