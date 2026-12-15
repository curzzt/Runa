"""Regression tests ensuring displayed counts match rendered/returned items across APIs."""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest
from httpx import ASGITransport, AsyncClient

from app.config import runtime_config
from app.core.memory import execute_memory_command
from app.database import db_manager
from app.executors.connectors import upstream_ledger
from app.infra.kafka_bus import kafka_bus
from app.infra.redis_store import redis_store
from app.main import app
from app.models.entities import PriceQuote, ScheduledMonitor, Task
from app.utils import new_id, now_cst


@pytest.fixture()
async def client(tmp_path: Path):
    test_db_path = tmp_path / "runa_count_consistency.db"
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


async def test_quotes_global_list_deduplicates_and_matches_total(client: AsyncClient) -> None:
    """Global /api/v1/quotes deduplicates repeated monitor probes so total matches unique cards."""
    base_ts = now_cst()
    with db_manager.session_scope() as db:
        # Insert 25 duplicate copies of 4 unique 12306 offers (100 rows total)
        offers = [
            ("12306 G237 杭州东→成都东 (09:53-19:35 · 二等座 · 2成人)", Decimal("1974.00"), True),
            ("12306 G3091 上海松江→苏州南 (06:38-06:53 · 二等座 · 1成人)", Decimal("15.00"), False),
            ("12306 G8359 练塘→苏州南 (14:56-15:06 · 二等座 · 1成人)", Decimal("12.00"), False),
            ("12306 C3031 练塘→苏州南 (12:18-12:28 · 二等座 · 1成人)", Decimal("10.00"), True),
        ]
        for run_idx in range(25):
            for idx, (title, price, rec) in enumerate(offers):
                ts = base_ts + timedelta(seconds=run_idx * 10 + idx)
                db.add(
                    PriceQuote(
                        id=new_id("qt"),
                        platform="12306",
                        source_url="https://kyfw.12306.cn",
                        access_tier="PUBLIC_API",
                        observed_at=ts,
                        item_type="train",
                        item_id=f"train_{idx}",
                        title=title,
                        specification={},
                        currency="CNY",
                        listed_price=price,
                        final_price=price,
                        taxes_and_fees=Decimal("0.00"),
                        availability="available",
                        discount_conditions=[],
                        evidence_ref=f"ev_{run_idx}_{idx}",
                        verification_status="verified",
                        is_recommended=rec if run_idx == 0 else False,
                        created_at=ts,
                    )
                )
        db.commit()

    # Default global query deduplicates to 4 unique offers and promotes is_recommended
    r_dedup = await client.get("/api/v1/quotes")
    assert r_dedup.status_code == 200
    body = r_dedup.json()
    assert body["total"] == len(body["quotes"]) == 4
    rec_titles = {q["title"] for q in body["quotes"] if q["is_recommended"]}
    assert len(rec_titles) == 2

    # Explicit deduplicate=false still exposes raw rows
    r_raw = await client.get("/api/v1/quotes?deduplicate=false&limit=100")
    assert r_raw.status_code == 200
    raw_body = r_raw.json()
    assert raw_body["total"] == len(raw_body["quotes"]) == 100


async def test_owner_account_me_preferences_match_wechat_memory_and_list_shows_all(
    client: AsyncClient,
) -> None:
    """/api/v1/accounts/me and /api/v1/wechat/memory return the same preference count,
    and memory LIST outputs all counted items even when > 10."""
    for i in range(12):
        r = await client.post(
            "/api/v1/wechat/memory",
            json={"content": f"测试偏好第 {i + 1} 条：优先选择直达与免费取消"},
        )
        assert r.status_code == 201

    r_mem = await client.get("/api/v1/wechat/memory")
    r_me = await client.get("/api/v1/accounts/me")
    assert r_mem.status_code == 200
    assert r_me.status_code == 200

    mem_prefs = r_mem.json()["preferences"]
    me_prefs = r_me.json()["memory"]["preferences"]
    assert len(mem_prefs) == 12
    assert len(me_prefs) == len(mem_prefs)

    with db_manager.session_scope() as db:
        reply = execute_memory_command(
            db,
            ("LIST", ""),
            conversation_id="conv_wechat_primary",
            sender_id="wxid_runa_owner_01",
        )
    assert "（12 条）" in reply
    assert "12. " in reply


async def test_feed_briefing_reports_exact_active_monitors_and_listed_tasks(
    client: AsyncClient,
) -> None:
    """Feed briefing counts all ACTIVE monitors (not capped at 5) and aligns listed tasks with summary."""
    ts = now_cst()
    with db_manager.session_scope() as db:
        for i in range(7):
            db.add(
                ScheduledMonitor(
                    id=new_id("mon"),
                    name=f"巡检任务 {i + 1}",
                    monitor_type="LOW_PRICE_ALERT",
                    cron_expr="0 */15 * * * ?",
                    xxl_handler="low_price_ticket_monitor",
                    target_criteria_json={"threshold_cny": 600 + i},
                    notify_channel="WECHAT",
                    auto_create_approval=False,
                    status="ACTIVE",
                    created_at=ts,
                    updated_at=ts,
                )
            )
        for i in range(6):
            db.add(
                Task(
                    id=new_id("tsk"),
                    account_id="acc_owner_default",
                    title=f"测试目标 {i + 1}",
                    raw_input=f"测试目标 {i + 1}",
                    source_channel="WEB_CONSOLE",
                    status="SUCCEEDED",
                    created_at=ts + timedelta(seconds=i),
                    updated_at=ts + timedelta(seconds=i),
                )
            )
        db.commit()

    with patch(
        "app.api.v1.muse.probe_destination_weather",
        new=AsyncMock(return_value={"summary": "杭州 晴 22°C"}),
    ):
        r = await client.post("/api/v1/muse/feed/briefing")
    assert r.status_code == 200
    data = r.json()
    # Seeded active monitor(s) + 7 new active monitors > 5
    content = data["content"]
    summary = data["artifact"]["summary"]
    assert "当前有 5 项持续运行的定时任务" not in content
    # Summary and content task list both reflect 4 listed recent tasks
    listed_task_lines = [ln for ln in content.splitlines() if ln.startswith("- **测试目标")]
    assert len(listed_task_lines) == 4
    assert "追踪 4 项近期目标" in summary
