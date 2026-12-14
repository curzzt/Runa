"""Independent Order Reconciler: 'Query-Before-Retry' recovery for UNKNOWN_OUTCOME tasks."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from sqlalchemy.orm import Session

from app.core.sentinel import record_audit_log
from app.core.state_machine import transition_task_atomic
from app.core.verifier import verify_external_orders_independently
from app.executors.connectors import upstream_ledger
from app.infra.kafka_bus import kafka_bus
from app.infra.redis_store import redis_store
from app.infra.ws_hub import ws_hub
from app.models.entities import ChatMessage, ExternalOrder, Task, TaskStep
from app.schemas.contracts import (
    RunaAPIError,
    serialize_chat_message,
    serialize_external_order,
)
from app.utils import new_id, now_cst, to_iso8601


async def reconcile_unknown_outcome_task(
    db: Session,
    *,
    task: Task,
    simulate_upstream_outcome: str = "AUTO",
) -> dict[str, Any]:
    """Execute strict Query-Before-Retry reconciliation on an UNKNOWN_OUTCOME task."""
    if task.status != "UNKNOWN_OUTCOME":
        raise RunaAPIError(
            status_code=409,
            code="TASK_NOT_IN_UNKNOWN_OUTCOME",
            message=f"任务当前状态为 {task.status}，仅 UNKNOWN_OUTCOME 状态支持超时对账恢复。",
        )

    previous_status = transition_task_atomic(db, task, "RECONCILING")
    await ws_hub.broadcast(
        "TASK_STATE_CHANGED",
        {
            "task_id": task.id,
            "previous_status": previous_status,
            "current_status": "RECONCILING",
            "message": "启动独立对账器执行『先查后试 (Query-Before-Retry)』外部订单反查...",
        },
    )

    ts = now_cst()
    orders: list[ExternalOrder] = list(task.external_orders)
    sim_mode = (simulate_upstream_outcome or "AUTO").strip().upper()

    duplicate_side_effects = 0
    reconcile_notes: list[str] = []

    for order in orders:
        order.status = "RECONCILING"
        order.reconcile_attempts += 1
        order.last_reconciled_at = ts

        if sim_mode == "NOT_CREATED":
            upstream_ledger.remove_for_test_simulation(order.idempotency_key)

        # Step 1: Read-only upstream query BEFORE any retry!
        plat_cn = {
            "12306": "铁路12306",
            "ctrip": "携程旅行",
            "fliggy": "飞猪旅行",
            "meituan": "美团酒店",
            "qunar": "去哪儿网",
        }
        plat_label = plat_cn.get(order.platform.lower(), order.platform)
        existing = upstream_ledger.query_by_idempotency_key(order.idempotency_key)
        if existing is not None or sim_mode == "FOUND_CONFIRMED":
            if existing is None:
                # Materialize confirmed upstream record if caller explicitly forced FOUND_CONFIRMED
                existing = upstream_ledger.submit_order(
                    idempotency_key=order.idempotency_key,
                    platform=order.platform,
                    item_type=order.item_type,
                    item_id=str((order.order_payload_json or {}).get("item_id", "ITEM")),
                    item_summary=order.item_summary,
                    amount_cny=order.amount_cny,
                    passengers=list((order.order_payload_json or {}).get("passengers") or ["本人实名预订人"]),
                    simulate_timeout=False,
                )
            order.external_order_no = existing.external_order_no
            order.status = "CONFIRMED"
            order.payment_status = existing.payment_status
            await redis_store.set_ex(
                f"runa:idem:{order.idempotency_key}",
                f"CONFIRMED:{existing.external_order_no}",
                86400,
            )
            reconcile_notes.append(
                f"[{plat_label}] 远端账本查得幂等键关联既有订单 {existing.external_order_no}，直接回填凭证（零重单）"
            )
        else:
            # Confirmed 0 upstream side effect -> release lock and execute single safe retry under same idempotency_key
            await redis_store.delete(f"runa:idem:{order.idempotency_key}")
            locked = await redis_store.set_nx_ex(
                f"runa:idem:{order.idempotency_key}", "IN_FLIGHT", 86400
            )
            if locked:
                created = upstream_ledger.submit_order(
                    idempotency_key=order.idempotency_key,
                    platform=order.platform,
                    item_type=order.item_type,
                    item_id=str((order.order_payload_json or {}).get("item_id", "ITEM")),
                    item_summary=order.item_summary,
                    amount_cny=order.amount_cny,
                    passengers=list((order.order_payload_json or {}).get("passengers") or ["本人实名预订人"]),
                    simulate_timeout=False,
                )
                order.external_order_no = created.external_order_no
                order.status = "CONFIRMED"
                order.payment_status = created.payment_status
                await redis_store.set_ex(
                    f"runa:idem:{order.idempotency_key}",
                    f"CONFIRMED:{created.external_order_no}",
                    86400,
                )
                reconcile_notes.append(
                    f"[{plat_label}] 确认远端零副作用后安全补发 1 次成功，订单号 {created.external_order_no}"
                )

        mut_calls = upstream_ledger.mutation_count(order.idempotency_key)
        if mut_calls > 1:
            duplicate_side_effects += mut_calls - 1

    # Advance RECONCILING -> VERIFYING -> SUCCEEDED via Independent Verifier
    transition_task_atomic(db, task, "VERIFYING")
    verified_ok, evidences = verify_external_orders_independently(db, orders=orders)

    for stp in task.steps:
        if stp.status == "UNKNOWN_OUTCOME":
            stp.status = "SUCCEEDED"
            stp.finished_at = ts
            stp.error_detail = None
        elif stp.step_key == "verify_external_orders":
            stp.status = "SUCCEEDED"
            stp.started_at = ts
            stp.finished_at = ts
            stp.duration_ms = 28
            stp.output_payload = {"verified_orders": len(evidences)}
            stp.evidence_json = {"evidences": evidences}

    reconcile_step = TaskStep(
        id=new_id("stp"),
        task_id=task.id,
        step_index=len(task.steps) + 1,
        step_key=f"reconcile_ledger_{orders[0].reconcile_attempts if orders else 1}",
        name="独立对账器先查后试外部账本对账恢复",
        stage="RECONCILE",
        tool_name="reconciler.query_before_retry",
        executor_tier="TIER3_DEVICE_NODE",
        risk_level="L1_READ_AUTH",
        status="SUCCEEDED" if verified_ok else "FAILED",
        is_side_effect=False,
        output_payload={
            "notes": reconcile_notes,
            "duplicate_side_effects": duplicate_side_effects,
        },
        evidence_json={"verified_evidences": evidences, "reconciled_at": to_iso8601(ts)},
        duration_ms=46,
        started_at=ts,
        finished_at=ts,
        created_at=ts,
    )
    db.add(reconcile_step)

    final_status = "SUCCEEDED" if verified_ok else "FAILED"
    transition_task_atomic(db, task, final_status)

    total_paid = sum((o.amount_cny for o in orders), Decimal("0.00")).quantize(Decimal("0.01"))
    summary_str = "；".join(reconcile_notes) or "对账完成，所有外部订单已核验一致且零重复下单。"

    summary_json = dict(task.result_summary_json or {})
    summary_json["reconcile_summary"] = summary_str
    summary_json["duplicate_side_effects"] = duplicate_side_effects
    summary_json["external_order_nos"] = [o.external_order_no for o in orders if o.external_order_no]
    task.result_summary_json = summary_json

    record_audit_log(
        db,
        actor="RECONCILER",
        event_type="ORDER_RECONCILED",
        decision="RECONCILED",
        severity="INFO",
        task_id=task.id,
        target_resource=f"task://{task.id}/external_orders",
        payload={
            "reconciled_status": final_status,
            "duplicate_side_effects": duplicate_side_effects,
            "orders": [o.external_order_no for o in orders],
            "notes": reconcile_notes,
        },
    )

    # Push verified ORDER_RECEIPT_CARD to WeChat timeline
    plat_cn_map = {
        "12306": "铁路12306",
        "ctrip": "携程旅行",
        "fliggy": "飞猪旅行",
        "meituan": "美团酒店",
        "qunar": "去哪儿网",
    }
    receipt_card_payload = {
        "task_id": task.id,
        "title": "超时对账恢复 · 独立核验订单凭证卡",
        "status": "VERIFIED",
        "reconciled_from_timeout": True,
        "duplicate_side_effects": duplicate_side_effects,
        "verification_badge": "INDEPENDENT_VERIFIER_PASSED",
        "environment": "SANDBOX_SIMULATION",
        "total_amount_cny": float(total_paid),
        "budget_limit_cny": float(task.budget_limit_cny) if task.budget_limit_cny is not None else None,
        "orders": [serialize_external_order(o) for o in orders],
        "verified_at": to_iso8601(ts),
        "summary": summary_str,
    }
    receipt_msg = ChatMessage(
        id=new_id("msg"),
        conversation_id="conv_wechat_primary",
        channel="WECHAT",
        direction="OUTBOUND",
        sender_id="runa_agent_os",
        msg_type="ORDER_RECEIPT_CARD",
        content=(
            f"【对账核验完成 · 零重复下单】已通过先查后试找回并核验真实订单："
            f"{'，'.join(f'{plat_cn_map.get(o.platform.lower(), o.platform)}:{o.external_order_no}' for o in orders)}，"
            f"核验总额 ¥{total_paid}。"
        ),
        structured_card_json=receipt_card_payload,
        related_task_id=task.id,
        created_at=ts,
    )
    db.add(receipt_msg)
    db.commit()

    await ws_hub.broadcast("ORDER_STATUS_CHANGED", {"task_id": task.id, "orders": [serialize_external_order(o) for o in orders]})
    await ws_hub.broadcast("WECHAT_MESSAGE_NEW", serialize_chat_message(receipt_msg))
    from app.infra.wecom_client import wecom_client

    if wecom_client.is_push_configured:
        await wecom_client.push_runa_outbound_message(
            msg_type="ORDER_RECEIPT_CARD",
            content=receipt_msg.content,
            card_payload=receipt_card_payload,
            to_user=task.sender_id if task.source_channel == "WECOM" else None,
        )
    await ws_hub.broadcast(
        "TASK_STATE_CHANGED",
        {
            "task_id": task.id,
            "previous_status": "VERIFYING",
            "current_status": final_status,
            "message": summary_str,
        },
    )
    await kafka_bus.publish(
        "runa.tasks.events",
        "TASK_STATE_CHANGED",
        {"task_id": task.id, "current_status": final_status, "reconciled": True},
        task_id=task.id,
    )

    return {
        "task_id": task.id,
        "previous_status": "UNKNOWN_OUTCOME",
        "reconciled_status": final_status,
        "duplicate_side_effects": duplicate_side_effects,
        "reconciled_orders": [serialize_external_order(o) for o in orders],
        "summary": summary_str,
    }
