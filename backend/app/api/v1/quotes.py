"""Standardized Multi-Platform Price Quotes & Parity Matrix Endpoint (/api/v1/quotes)."""

from __future__ import annotations

from collections import defaultdict
from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.entities import PriceQuote, Task
from app.schemas.contracts import serialize_quote

router = APIRouter(prefix="/quotes", tags=["Standardized Quotes"])


@router.get("")
async def list_quotes(
    task_id: str | None = Query(default=None),
    item_type: str | None = Query(default=None),
    platform: str | None = Query(default=None),
    verified_only: bool = Query(default=False),
    deduplicate: bool | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    should_deduplicate = deduplicate if deduplicate is not None else (task_id is None)
    scan_limit = min(max(limit * 5, 200), 1000) if should_deduplicate else limit

    stmt = select(PriceQuote)
    if task_id:
        stmt = stmt.where(PriceQuote.task_id == task_id)
    if item_type:
        stmt = stmt.where(PriceQuote.item_type == item_type)
    if platform:
        stmt = stmt.where(PriceQuote.platform == platform)
    if verified_only:
        stmt = stmt.where(PriceQuote.verification_status == "verified")

    stmt = stmt.order_by(PriceQuote.created_at.desc()).limit(scan_limit)
    rows = list(db.scalars(stmt).all())

    uncovered_sources: list[str] = [
        "航司官方原生 App 专享闪促券未接入手机节点，未纳入本次自动核算"
    ]
    if task_id:
        t = db.get(Task, task_id)
        if t and isinstance(t.result_summary_json, dict):
            unc = t.result_summary_json.get("uncovered_sources")
            if isinstance(unc, list) and unc:
                uncovered_sources = [str(u) for u in unc]

    serialized_raw = [serialize_quote(q) for q in rows]
    if should_deduplicate:
        dedup_map: dict[tuple[str, str, str], dict[str, Any]] = {}
        for sq in serialized_raw:
            price_val = sq.get("final_price")
            if price_val is None:
                price_val = sq.get("listed_price")
            price_key = f"{float(price_val):.2f}" if price_val is not None else ""
            dkey = (
                str(sq.get("platform") or "").strip().lower(),
                str(sq.get("title") or "").strip(),
                price_key,
            )
            existing = dedup_map.get(dkey)
            if existing is None:
                dedup_map[dkey] = sq
            elif not existing.get("is_recommended") and sq.get("is_recommended"):
                existing["is_recommended"] = True
        serialized_all = list(dedup_map.values())[:limit]
    else:
        serialized_all = serialized_raw[:limit]

    # Group by canonical_spec_hash or (item_type, leg, origin, destination)
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    group_meta: dict[str, tuple[str, str]] = {}

    for sq in serialized_all:
        spec = sq.get("specification") or {}
        leg = spec.get("leg") or sq["item_type"]
        orig = spec.get("origin", "")
        dest = spec.get("destination", "")
        pax = spec.get("passenger_count")
        pax_suffix = f" | {pax}成人" if pax is not None else ""
        c_hash = spec.get("canonical_spec_hash") or f"{sq['item_type']}:{leg}:{orig}:{dest}"

        if sq["item_type"] == "hotel":
            checkin = spec.get("check_in_date")
            checkin_prefix = f"[{checkin}] " if checkin else ""
            meal_lbl = spec.get("meal") or "标准房态"
            label = f"{checkin_prefix}{spec.get('standard_hotel_name', sq['title'])} | {spec.get('nights', 1)}晚·{meal_lbl}{pax_suffix}"
        else:
            leg_cn = "去程" if leg == "outbound" else ("返程" if leg == "return" else "单程")
            type_cn = "航班" if sq["item_type"] == "flight" else ("高铁" if sq["item_type"] == "train" else "交通")
            label = f"{leg_cn} {orig}->{dest} | {type_cn}{pax_suffix}同规格"

        grouped[c_hash].append(sq)
        group_meta[c_hash] = (label, sq["item_type"])

    comparison_groups: list[dict[str, Any]] = []
    for g_hash, g_quotes in grouped.items():
        g_quotes.sort(
            key=lambda x: x["final_price"] if x["final_price"] is not None else 999999.0
        )
        valid_prices = [x["final_price"] for x in g_quotes if x["final_price"] is not None]
        lowest = min(valid_prices) if valid_prices else None
        rec = next((x["id"] for x in g_quotes if x.get("is_recommended")), None)
        if rec is None and g_quotes:
            rec = g_quotes[0]["id"]
        label, i_type = group_meta[g_hash]
        comparison_groups.append(
            {
                "group_key": label,
                "canonical_spec_hash": g_hash,
                "item_type": i_type,
                "lowest_final_price": lowest,
                "recommended_quote_id": rec,
                "quotes": g_quotes,
            }
        )

    return {
        "total": len(serialized_all),
        "uncovered_sources": uncovered_sources,
        "comparison_groups": comparison_groups,
        "quotes": serialized_all,
        "items": serialized_all,
    }
