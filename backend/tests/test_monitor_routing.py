"""Regression tests ensuring non-ticket monitor requests are never misrouted into flight/¥650 monitors."""

from __future__ import annotations

from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

from app.config import runtime_config
from app.core.muse_tools import ToolExecContext, tool_schedule_monitor
from app.core.planner import _deterministic_extract_and_plan
from app.database import db_manager
from app.executors.connectors import upstream_ledger
from app.infra.kafka_bus import kafka_bus
from app.infra.redis_store import redis_store
from app.infra.xxl_executor import xxl_runtime
from app.main import app


@pytest.fixture()
async def client(tmp_path: Path):
    test_db_path = tmp_path / "runa_monitor_routing.db"
    db_manager.configure(f"sqlite:///{test_db_path}")
    db_manager.ensure_ready_and_seed()
    upstream_ledger.reset()
    runtime_config.update(
        {
            "planner_mode": "auto",
            "llm_api_key": "",
            "travel_connector_mode": "simulation",
            "wecom_enabled": False,
        }
    )
    await redis_store.start(force_memory=True)
    await kafka_bus.start(force_memory=True)

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as ac:
        yield ac

    await kafka_bus.stop()
    await redis_store.stop()


@pytest.mark.parametrize(
    "prompt",
    [
        "帮我监控、杭州第三医院的毛发门诊，在周六日，有号的副主任医师以上，提醒给我，时间范围3周",
        "帮我监控去杭州第三医院毛发门诊的号，有副主任医师就提醒我",
        "帮我盯一下茅台股价跌破1400提醒我",
        "每天定时查一下杭州天气提醒我带伞",
    ],
)
def test_non_ticket_monitor_requests_route_to_general_assistant(prompt: str) -> None:
    plan = _deterministic_extract_and_plan(prompt)
    assert plan["intent_type"] == "GENERAL_ASSISTANT"


@pytest.mark.parametrize(
    "prompt,expected_item_type",
    [
        ("帮我监控周五晚杭州飞成都低于 650 元的特价机票，每 10 分钟巡检一次，降价发微信提醒我", "flight"),
        ("帮我盯一下周五晚杭州飞成都的单人含税机票，一旦低于 650 元立刻微信通知我", "flight"),
        ("帮我监控上海到北京高铁余票，每 10 分钟查一次", "train"),
    ],
)
def test_genuine_ticket_monitor_requests_route_to_ticket_monitor(
    prompt: str, expected_item_type: str
) -> None:
    plan = _deterministic_extract_and_plan(prompt)
    assert plan["intent_type"] == "TICKET_MONITOR"
    assert plan["constraints"]["item_type"] == expected_item_type


async def test_hospital_monitor_message_does_not_create_fake_flight_monitor(
    client: AsyncClient,
) -> None:
    before_monitors = (await client.get("/api/v1/monitors")).json()
    before_ids = {m["id"] for m in before_monitors}

    r = await client.post(
        "/api/v1/wechat/messages",
        json={
            "content": "帮我监控、杭州第三医院的毛发门诊，在周六日，有号的副主任医师以上，提醒给我，时间范围3周"
        },
    )
    assert r.status_code == 201
    payload = r.json()
    assert payload["task_status"] == "SUCCEEDED"

    after_monitors = (await client.get("/api/v1/monitors")).json()
    new_monitors = [m for m in after_monitors if m["id"] not in before_ids]
    assert new_monitors == []

    outbound = payload.get("outbound_messages") or []
    combined = "\n".join(m.get("content", "") for m in outbound)
    assert "特价机票" not in combined
    assert "650" not in combined


async def test_reminder_monitor_creation_trigger_and_low_price_handler_isolation(
    client: AsyncClient,
) -> None:
    # 1. Create a REMINDER monitor via REST API without injecting flight/650 defaults
    r_create = await client.post(
        "/api/v1/monitors",
        json={
            "name": "每周五14:55提醒抢杭州三院周末号",
            "monitor_type": "REMINDER",
            "cron_expr": "0 55 14 ? * FRI",
            "target_criteria_json": {
                "item_type": "reminder",
                "reminder_note": "请打开杭州市第三人民医院官方渠道查看毛发门诊周末副主任医师放号。",
            },
        },
    )
    assert r_create.status_code == 201
    mon = r_create.json()
    assert mon["monitor_type"] == "REMINDER"
    assert mon["xxl_handler"] == "scheduled_reminder"
    assert "threshold_cny" not in (mon["target_criteria_json"] or {})
    assert "origin" not in (mon["target_criteria_json"] or {})

    # 2. Triggering a REMINDER monitor works cleanly without crashing or probing flights
    r_trig = await client.post(f"/api/v1/monitors/{mon['id']}/trigger")
    assert r_trig.status_code == 200
    trig = r_trig.json()
    assert trig["alert_triggered"] is True
    assert trig["threshold_cny"] is None
    assert trig["observed_lowest_price_cny"] is None
    assert trig["notified_wechat_msg_id"] is not None

    # 3. Also verify tool_schedule_monitor creates a clean REMINDER
    with db_manager.session_scope() as db:
        ctx = ToolExecContext(
            db=db,
            account_id="acc_owner_default",
            conversation_id="conv_test",
            sender_id="wxid_test",
            task_id="tsk_test",
        )
        tool_res = await tool_schedule_monitor(
            ctx,
            name="每周五下午提醒整理周报",
            cron_expr="0 0 17 ? * FRI",
            item_type="reminder",
            reminder_note="整理本周工作周报",
        )
        assert tool_res["ok"] is True
        assert tool_res["monitor_type"] == "REMINDER"

    # 4. low_price_ticket_monitor handler must NOT scan REMINDER monitors
    summary = await xxl_runtime.execute_handler_direct("low_price_ticket_monitor", "{}")
    assert "每周五14:55提醒抢杭州三院周末号" not in summary
    assert "每周五下午提醒整理周报" not in summary
