"""Independent Verifier: Cross-Platform Quote Parity Verification, Pre-Commit Repricing & Order Ledger Audit."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from sqlalchemy.orm import Session

from app.core.sentinel import compute_booking_params_hash
from app.executors.connectors import (
    collect_multi_platform_travel_quotes,
    upstream_ledger,
)
from app.models.entities import Approval, ExternalOrder, PriceQuote, Task
from app.utils import now_cst, sha256_hex, to_iso8601


@dataclass
class ParityOptimizationResult:
    verified_quotes: list[PriceQuote]
    recommended_quotes: list[PriceQuote]
    total_estimated_cny: Decimal
    public_baseline_total_cny: Decimal
    member_savings_cny: Decimal
    recommended_summary: str
    canonical_booking_params: dict[str, Any]


@dataclass
class RepriceCheckResult:
    passed: bool
    previous_amount_cny: Decimal
    current_amount_cny: Decimal
    expected_hash: str
    actual_hash: str
    updated_canonical_params: dict[str, Any]


def verify_and_optimize_quotes(
    db: Session,
    *,
    task: Task,
    quotes: list[PriceQuote],
) -> ParityOptimizationResult:
    """Independently verify quote data quality and compute global optimal same-spec bundle."""
    constraints = task.constraints_json or {}
    raw_pax = constraints.get("passenger_count")
    expected_pax = int(raw_pax) if raw_pax is not None else None

    verified: list[PriceQuote] = []
    for q in quotes:
        spec = q.specification or {}
        has_valid_price = q.final_price is not None and q.final_price > Decimal("0.00")
        has_provenance = bool(q.source_url and q.evidence_ref and q.observed_at)
        pax_aligned = (
            True
            if expected_pax is None or spec.get("passenger_count") is None
            else int(spec.get("passenger_count")) == expected_pax
        )

        if has_valid_price and has_provenance and pax_aligned and q.currency == "CNY":
            q.verification_status = "verified"
            verified.append(q)
        else:
            q.verification_status = "failed"

    outbound_flights = [
        q for q in verified if q.item_type == "flight" and (q.specification or {}).get("leg") == "outbound"
    ]
    outbound_trains = [
        q for q in verified if q.item_type == "train" and (q.specification or {}).get("leg") == "outbound"
    ]
    return_flights = [
        q for q in verified if q.item_type == "flight" and (q.specification or {}).get("leg") == "return"
    ]
    hotels = [q for q in verified if q.item_type == "hotel"]

    recommended: list[PriceQuote] = []
    if outbound_flights:
        best_out = min(outbound_flights, key=lambda x: x.final_price or Decimal("999999"))
        best_out.is_recommended = True
        recommended.append(best_out)
    elif outbound_trains:
        best_out_tr = min(outbound_trains, key=lambda x: x.final_price or Decimal("999999"))
        best_out_tr.is_recommended = True
        recommended.append(best_out_tr)

    if return_flights:
        best_ret = min(return_flights, key=lambda x: x.final_price or Decimal("999999"))
        best_ret.is_recommended = True
        recommended.append(best_ret)

    if hotels:
        hotel_groups: dict[str, list[PriceQuote]] = {}
        for hq in hotels:
            h_leg = str((hq.specification or {}).get("leg") or "hotel")
            hotel_groups.setdefault(h_leg, []).append(hq)
        for leg_quotes in hotel_groups.values():
            best_htl = min(leg_quotes, key=lambda x: x.final_price or Decimal("999999"))
            best_htl.is_recommended = True
            recommended.append(best_htl)

    total_cny = sum(
        ((q.final_price or Decimal("0.00")) for q in recommended),
        Decimal("0.00"),
    ).quantize(Decimal("0.01"))

    public_total = sum(
        (
            (
                ((q.listed_price or Decimal("0.00")) + (q.taxes_and_fees or Decimal("0.00")))
                if q.listed_price is not None
                else (q.final_price or Decimal("0.00"))
            )
            for q in recommended
        ),
        Decimal("0.00"),
    ).quantize(Decimal("0.01"))

    member_savings = max(Decimal("0.00"), public_total - total_cny).quantize(Decimal("0.01"))

    plat_cn = {
        "12306": "铁路12306",
        "ctrip": "携程旅行",
        "fliggy": "飞猪旅行",
        "meituan": "美团酒店",
        "atour": "亚朵官方",
        "qunar": "去哪儿网",
    }
    parts = [f"{plat_cn.get(q.platform.lower(), q.platform)} {q.title} (¥{q.final_price})" for q in recommended]
    summary = " + ".join(parts) + f" = 总计 ¥{total_cny}"

    canonical_items = [
        {
            "platform": q.platform,
            "item_type": q.item_type,
            "item_id": q.item_id,
            "title": q.title,
            "final_price": f"{(q.final_price or Decimal('0.00')):.2f}",
            "service_date": (q.specification or {}).get("depart_date")
            or (q.specification or {}).get("check_in_date")
            or constraints.get("depart_date", "2026-12-31"),
        }
        for q in recommended
    ]
    canonical_booking_params: dict[str, Any] = {
        "task_id": task.id,
        "origin": constraints.get("origin"),
        "destination": constraints.get("destination") or "目的地",
        "passenger_count": expected_pax,
        "passengers": constraints.get("passengers_redacted") or ["本人实名预订人"],
        "currency": "CNY",
        "total_amount_cny": f"{total_cny:.2f}",
        "items": canonical_items,
    }

    db.flush()
    return ParityOptimizationResult(
        verified_quotes=verified,
        recommended_quotes=recommended,
        total_estimated_cny=total_cny,
        public_baseline_total_cny=public_total,
        member_savings_cny=member_savings,
        recommended_summary=summary,
        canonical_booking_params=canonical_booking_params,
    )


def reprice_before_commit(
    db: Session,
    *,
    task: Task,
    approval: Approval,
    allow_public_degrade: bool = False,
) -> RepriceCheckResult:
    """Re-verify real-time prices right before order submission; detect price drift."""
    constraints = task.constraints_json or {}
    fault = (task.fault_injection or "").strip().lower()
    drift_active = fault in ("price_drift_on_commit", "price_drift")

    drift_delta = Decimal("180.00") if drift_active else Decimal("0.00")
    raw_pax = constraints.get("passenger_count")

    fresh_raw, _ = collect_multi_platform_travel_quotes(
        db,
        origin=constraints.get("origin"),
        destination=str(constraints.get("destination") or "目的地"),
        depart_date=str(constraints.get("depart_date") or "2026-12-31"),
        return_date=constraints.get("return_date"),
        passenger_count=int(raw_pax) if raw_pax is not None else None,
        nights=int(constraints.get("nights", 1)),
        prefer_rail_only=bool(constraints.get("prefer_rail_only", False)),
        transport_mode=str(constraints.get("transport_mode", "bundle")),
        hotel_requests=constraints.get("hotel_requests"),
        allow_public_degrade=allow_public_degrade,
        price_drift_amount=drift_delta,
    )

    # Match the exact items bound in approval.canonical_params_json
    bound_params = dict(approval.canonical_params_json or {})
    bound_items: list[dict[str, Any]] = list(bound_params.get("items") or [])
    fresh_by_key = {(r["platform"], r["item_id"]): r for r in fresh_raw}

    recomputed_items: list[dict[str, Any]] = []
    recomputed_total = Decimal("0.00")

    for b_item in bound_items:
        key = (b_item["platform"], b_item["item_id"])
        fresh = fresh_by_key.get(key)
        if fresh is not None:
            new_price = Decimal(str(fresh["final_price"])).quantize(Decimal("0.01"))
        else:
            new_price = (Decimal(str(b_item["final_price"])) + drift_delta).quantize(Decimal("0.01"))
        recomputed_total += new_price
        updated_item = dict(b_item)
        updated_item["final_price"] = f"{new_price:.2f}"
        recomputed_items.append(updated_item)

    updated_canonical = dict(bound_params)
    updated_canonical["items"] = recomputed_items
    updated_canonical["total_amount_cny"] = f"{recomputed_total:.2f}"

    actual_hash = compute_booking_params_hash(updated_canonical)
    passed = (
        actual_hash == approval.params_hash
        and recomputed_total <= approval.amount_cny
    )
    return RepriceCheckResult(
        passed=passed,
        previous_amount_cny=approval.amount_cny,
        current_amount_cny=recomputed_total,
        expected_hash=approval.params_hash,
        actual_hash=actual_hash,
        updated_canonical_params=updated_canonical,
    )


async def reprice_before_commit_async(
    db: Session,
    *,
    task: Task,
    approval: Approval,
    allow_public_degrade: bool = False,
) -> RepriceCheckResult:
    """Async pre-commit repricing supporting both live connectors and simulation mode."""
    from app.config import runtime_config
    from app.executors.connectors import collect_multi_platform_travel_quotes_async

    if (runtime_config.travel_connector_mode or "live").strip().lower() == "simulation":
        return reprice_before_commit(
            db, task=task, approval=approval, allow_public_degrade=allow_public_degrade
        )

    constraints = task.constraints_json or {}
    raw_pax = constraints.get("passenger_count")
    fresh_raw, _ = await collect_multi_platform_travel_quotes_async(
        db,
        origin=constraints.get("origin"),
        destination=str(constraints.get("destination") or "目的地"),
        depart_date=str(constraints.get("depart_date") or "2026-12-31"),
        return_date=constraints.get("return_date"),
        passenger_count=int(raw_pax) if raw_pax is not None else None,
        nights=int(constraints.get("nights", 1)),
        prefer_rail_only=bool(constraints.get("prefer_rail_only", False)),
        transport_mode=str(constraints.get("transport_mode", "bundle")),
        hotel_requests=constraints.get("hotel_requests"),
        allow_public_degrade=True,
    )

    bound_params = dict(approval.canonical_params_json or {})
    bound_items: list[dict[str, Any]] = list(bound_params.get("items") or [])
    fresh_by_key = {(r["platform"], r["item_id"]): r for r in fresh_raw}

    recomputed_items: list[dict[str, Any]] = []
    recomputed_total = Decimal("0.00")

    for b_item in bound_items:
        key = (b_item["platform"], b_item["item_id"])
        fresh = fresh_by_key.get(key)
        if fresh is not None:
            new_price = Decimal(str(fresh["final_price"])).quantize(Decimal("0.01"))
        else:
            new_price = Decimal(str(b_item["final_price"])).quantize(Decimal("0.01"))
        recomputed_total += new_price
        updated_item = dict(b_item)
        updated_item["final_price"] = f"{new_price:.2f}"
        recomputed_items.append(updated_item)

    updated_canonical = dict(bound_params)
    updated_canonical["items"] = recomputed_items
    updated_canonical["total_amount_cny"] = f"{recomputed_total:.2f}"

    actual_hash = compute_booking_params_hash(updated_canonical)
    passed = actual_hash == approval.params_hash and recomputed_total <= approval.amount_cny
    return RepriceCheckResult(
        passed=passed,
        previous_amount_cny=approval.amount_cny,
        current_amount_cny=recomputed_total,
        expected_hash=approval.params_hash,
        actual_hash=actual_hash,
        updated_canonical_params=updated_canonical,
    )



def verify_external_orders_independently(
    db: Session,
    *,
    orders: list[ExternalOrder],
) -> tuple[bool, list[dict[str, Any]]]:
    """Independently query upstream platform order center to verify real external_order_no."""
    all_verified = True
    evidences: list[dict[str, Any]] = []
    ts = now_cst()

    for order in orders:
        if not order.external_order_no:
            all_verified = False
            continue

        upstream_rec = upstream_ledger.query_by_order_no(order.external_order_no)
        if (
            upstream_rec is None
            or upstream_rec.idempotency_key != order.idempotency_key
            or upstream_rec.amount_cny != order.amount_cny.quantize(Decimal("0.01"))
        ):
            all_verified = False
            order.verification_evidence_json = {
                "verifier_status": "VERIFIED_MISMATCH",
                "checked_at": to_iso8601(ts),
                "reason": "UPSTREAM_ORDER_NOT_FOUND_OR_AMOUNT_MISMATCH",
            }
            continue

        ev_ref = f"EV-{sha256_hex(f'{order.external_order_no}:{order.idempotency_key}')[:12].upper()}"
        evidence = {
            "verifier_status": "VERIFIED_MATCH",
            "verifier_evidence_ref": ev_ref,
            "external_order_no": upstream_rec.external_order_no,
            "platform": upstream_rec.platform,
            "verified_amount_cny": float(upstream_rec.amount_cny),
            "upstream_status": upstream_rec.status,
            "payment_status": upstream_rec.payment_status,
            "checked_at": to_iso8601(ts),
        }
        order.status = "CONFIRMED"
        order.payment_status = upstream_rec.payment_status
        order.verification_evidence_json = evidence
        evidences.append(evidence)

    db.flush()
    return all_verified and len(orders) > 0, evidences
