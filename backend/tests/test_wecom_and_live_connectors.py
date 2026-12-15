"""Comprehensive tests for Route A (Enterprise WeChat / WeCom) & Real 5-Platform Live Travel Connectors."""

from __future__ import annotations

import base64
import os
from decimal import Decimal
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from httpx import ASGITransport, AsyncClient

from app.config import runtime_config, settings
from app.database import db_manager
from app.executors.browser_pool import detect_auth_or_captcha_wall
from app.executors.live_connectors import (
    build_official_checkout_url,
    extract_flights_from_xhr_payloads,
    extract_hotels_from_xhr_payloads,
    extract_quotes_from_dom_text,
    parse_12306_left_ticket_rows,
    parse_12306_station_js,
)
from app.infra.kafka_bus import kafka_bus
from app.infra.redis_store import redis_store
from app.infra.wecom_client import WeComCrypto, WeComCryptoError
from app.main import app
from app.utils import now_cst

TEST_CORP_ID = "wwtestcorp001"
TEST_TOKEN = "runa_wecom_callback_token"
TEST_AES_KEY = base64.b64encode(os.urandom(32)).decode("ascii").rstrip("=")


@pytest.fixture()
async def live_client(tmp_path: Path):
    test_db_path = tmp_path / "runa_live_test.db"
    db_manager.configure(f"sqlite:///{test_db_path}")
    db_manager.ensure_ready_and_seed()
    runtime_config.update(
        {
            "planner_mode": "auto",
            "llm_api_key": "",
            "default_budget_limit_cny": 4000.00,
            "travel_connector_mode": "live",
            "wecom_enabled": True,
            "wecom_corp_id": TEST_CORP_ID,
            "wecom_agent_id": "1000002",
            "wecom_corp_secret": "wecom_super_secret_9988",
            "wecom_token": TEST_TOKEN,
            "wecom_encoding_aes_key": TEST_AES_KEY,
            "wecom_allowed_users": "owner_zhang",
            "wecom_default_to_user": "owner_zhang",
            "wechat_allowed_users": "wxid_runa_owner_01",
        }
    )
    await redis_store.start(force_memory=True)
    await kafka_bus.start(force_memory=True)

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as ac:
        yield ac

    await kafka_bus.stop()
    await redis_store.stop()


def test_wecom_crypto_roundtrip_and_tamper_guards() -> None:
    crypto = WeComCrypto(
        token=TEST_TOKEN,
        encoding_aes_key=TEST_AES_KEY,
        corp_id=TEST_CORP_ID,
    )
    ts = "1734166500"
    nonce = "nonce12345"
    encrypted, sig = crypto.encrypt("hello_wecom_echostr_42", timestamp=ts, nonce=nonce)

    assert crypto.decrypt(sig, ts, nonce, encrypted) == "hello_wecom_echostr_42"

    # Tampered signature must fail
    with pytest.raises(WeComCryptoError):
        crypto.decrypt("0" * 40, ts, nonce, encrypted)

    # Wrong CorpID must fail
    wrong_corp_crypto = WeComCrypto(
        token=TEST_TOKEN,
        encoding_aes_key=TEST_AES_KEY,
        corp_id="ww_wrong_corp",
    )
    with pytest.raises(WeComCryptoError):
        wrong_corp_crypto.decrypt(sig, ts, nonce, encrypted)


async def test_wecom_callback_verify_receive_dedup_and_push(live_client: AsyncClient) -> None:
    crypto = WeComCrypto(
        token=TEST_TOKEN,
        encoding_aes_key=TEST_AES_KEY,
        corp_id=TEST_CORP_ID,
    )
    ts = "1734166600"
    nonce = "abc987"
    echostr_enc, sig = crypto.encrypt("verify_ok_998877", timestamp=ts, nonce=nonce)

    # 1. Official GET callback URL verification
    r_ver = await live_client.get(
        "/api/v1/wechat/wecom/callback",
        params={
            "msg_signature": sig,
            "timestamp": ts,
            "nonce": nonce,
            "echostr": echostr_enc,
        },
    )
    assert r_ver.status_code == 200
    assert r_ver.text == "verify_ok_998877"

    # 2. Check masked WeCom status (secret must never leak)
    r_st = await live_client.get("/api/v1/wechat/wecom/status")
    assert r_st.status_code == 200
    st = r_st.json()
    assert st["wecom_callback_ready"] is True
    assert st["wecom_push_ready"] is True
    assert "wecom_super_secret" not in r_st.text

    # 3. Encrypted POST message from allowed user -> processes and pushes outbound reply to WeCom
    inner_xml = (
        f"<xml><ToUserName><![CDATA[{TEST_CORP_ID}]]></ToUserName>"
        f"<FromUserName><![CDATA[owner_zhang]]></FromUserName>"
        f"<CreateTime>1734166601</CreateTime>"
        f"<MsgType><![CDATA[text]]></MsgType>"
        f"<Content><![CDATA[你好，介绍一下你能做什么]]></Content>"
        f"<MsgId>wecom_msg_001</MsgId>"
        f"<AgentID>1000002</AgentID></xml>"
    )
    msg_enc, msg_sig = crypto.encrypt(inner_xml, timestamp=ts, nonce=nonce)
    outer_xml = f"<xml><ToUserName><![CDATA[{TEST_CORP_ID}]]></ToUserName><Encrypt><![CDATA[{msg_enc}]]></Encrypt></xml>"

    pushed: list[dict[str, Any]] = []

    async def _fake_push(**kwargs: Any) -> dict[str, Any]:
        pushed.append(kwargs)
        return {"sent": True, "to_user": kwargs.get("to_user")}

    with patch("app.infra.wecom_client.wecom_client.push_runa_outbound_message", side_effect=_fake_push):
        r_post = await live_client.post(
            "/api/v1/wechat/wecom/callback",
            params={"msg_signature": msg_sig, "timestamp": ts, "nonce": nonce},
            content=outer_xml.encode("utf-8"),
            headers={"Content-Type": "application/xml"},
        )
        assert r_post.status_code == 200
        assert r_post.text == "success"

        # Duplicate MsgId must be deduplicated cleanly
        r_dup = await live_client.post(
            "/api/v1/wechat/wecom/callback",
            params={"msg_signature": msg_sig, "timestamp": ts, "nonce": nonce},
            content=outer_xml.encode("utf-8"),
            headers={"Content-Type": "application/xml"},
        )
        assert r_dup.status_code == 200
        assert r_dup.text == "success"

    assert len(pushed) == 1
    assert pushed[0]["to_user"] == "owner_zhang"
    assert "Runa" in pushed[0]["content"]

    # 4. Unauthorized sender must be blocked and logged
    unauth_xml = (
        f"<xml><ToUserName><![CDATA[{TEST_CORP_ID}]]></ToUserName>"
        f"<FromUserName><![CDATA[stranger_999]]></FromUserName>"
        f"<CreateTime>1734166602</CreateTime>"
        f"<MsgType><![CDATA[text]]></MsgType>"
        f"<Content><![CDATA[帮我订机票]]></Content>"
        f"<MsgId>wecom_msg_002</MsgId>"
        f"<AgentID>1000002</AgentID></xml>"
    )
    u_enc, u_sig = crypto.encrypt(unauth_xml, timestamp=ts, nonce=nonce)
    u_outer = f"<xml><Encrypt><![CDATA[{u_enc}]]></Encrypt></xml>"
    r_unauth = await live_client.post(
        "/api/v1/wechat/wecom/callback",
        params={"msg_signature": u_sig, "timestamp": ts, "nonce": nonce},
        content=u_outer.encode("utf-8"),
    )
    assert r_unauth.status_code == 200
    logs = (await live_client.get("/api/v1/audit-logs?limit=20")).json()
    log_items = logs if isinstance(logs, list) else logs.get("logs", [])
    assert any(
        (l.get("redacted_payload_json") or {}).get("reason") == "WECOM_SENDER_NOT_IN_ALLOWLIST"
        for l in log_items
    )


async def test_openclaw_webhook_enforces_token_and_allowlist(live_client: AsyncClient) -> None:
    payload = {
        "event": "message.receive",
        "external_msg_id": "oc_sec_test_1",
        "from_wxid": "wxid_runa_owner_01",
        "msg_type": "text",
        "text": "你好",
    }
    # Missing X-OpenClaw-Token header must now be strictly rejected (401)
    r_no_tok = await live_client.post("/api/v1/wechat/openclaw/webhook", json=payload)
    assert r_no_tok.status_code == 401

    # Non-allowlisted sender with valid token must be rejected (403)
    r_bad_user = await live_client.post(
        "/api/v1/wechat/openclaw/webhook",
        headers={"X-OpenClaw-Token": settings.openclaw_webhook_token},
        json={**payload, "external_msg_id": "oc_sec_test_2", "from_wxid": "wxid_stranger"},
    )
    assert r_bad_user.status_code == 403


def test_real_12306_station_and_left_ticket_parsers() -> None:
    sample_js = "var station_names ='@bjb|北京北|VAP|beijingbei|bjb|0@hzd|杭州东|HGH|hangzhoudong|hzd|1@cdd|成都东|ICW|chengdudong|cdd|2';"
    stations = parse_12306_station_js(sample_js)
    assert stations["杭州东"] == "HGH"
    assert stations["成都东"] == "ICW"

    # Official 36+ field 12306 pipe-delimited row
    fields = [""] * 38
    fields[2] = "5l000G218901"
    fields[3] = "G2189"
    fields[6] = "HGH"
    fields[7] = "ICW"
    fields[8] = "08:15"
    fields[9] = "19:33"
    fields[10] = "11:18"
    fields[11] = "Y"
    fields[16] = "01"
    fields[17] = "18"
    fields[30] = "14"  # 二等座
    fields[35] = "O9M"
    rows = parse_12306_left_ticket_rows(
        ["|".join(fields)],
        {"HGH": "杭州东", "ICW": "成都东"},
        depart_date="2026-12-18",
    )
    assert len(rows) == 1
    assert rows[0]["train_code"] == "G2189"
    assert rows[0]["seat_label"] == "二等座"
    assert rows[0]["remaining_stock"] == 14
    assert rows[0]["duration_minutes"] == 678


def test_real_xhr_dom_extractors_and_captcha_wall_detection() -> None:
    # Flight XHR extraction (Ctrip/Fliggy)
    flight_payload = {
        "data": {
            "flightItineraryList": [
                {
                    "flightNumber": "3U8926",
                    "airlineName": "四川航空",
                    "lowestPrice": 680,
                    "tax": 70,
                    "departureDate": "2026-12-18 19:35",
                    "arrivalDate": "2026-12-18 22:40",
                    "seatCount": 5,
                }
            ]
        }
    }
    flights = extract_flights_from_xhr_payloads(
        [flight_payload],
        platform="ctrip",
        origin="杭州",
        destination="成都",
        depart_date="2026-12-18",
        leg="outbound",
        passenger_count=2,
        source_url="https://flights.ctrip.com/online/list/oneway-hgh-ctu?depdate=2026-12-18",
        is_authorized=True,
    )
    assert len(flights) == 1
    assert flights[0]["final_price"] == Decimal("1500.00")  # (680 + 70) * 2
    assert flights[0]["platform"] == "ctrip"

    # Atour Official Hotel XHR extraction
    atour_payload = {
        "data": {
            "hotelList": [
                {
                    "hotelId": "51010401",
                    "hotelName": "成都春熙路太古里亚朵S酒店",
                    "roomTypeName": "几木高级大床房",
                    "memberPrice": 368,
                }
            ]
        }
    }
    hotels = extract_hotels_from_xhr_payloads(
        [atour_payload],
        platform="atour",
        destination="成都",
        check_in="2026-12-18",
        check_out="2026-12-20",
        nights=2,
        passenger_count=2,
        source_url="https://www.yaduo.com/hotel/list?cityName=%E6%88%90%E9%83%BD",
        is_authorized=True,
    )
    assert len(hotels) == 1
    assert hotels[0]["platform"] == "atour"
    assert hotels[0]["final_price"] == Decimal("736.00")  # 368 * 2 nights

    # DOM fallback extraction (Meituan)
    dom_quotes = extract_quotes_from_dom_text(
        "成都太古里亚朵S酒店\n距离春熙路200米\n¥399 起",
        platform="meituan",
        item_type="hotel",
        origin="杭州",
        destination="成都",
        depart_date="2026-12-18",
        return_date="2026-12-20",
        nights=2,
        passenger_count=2,
        source_url="https://hotel.meituan.com/chengdu/",
        is_authorized=False,
    )
    assert len(dom_quotes) == 1
    assert dom_quotes[0]["final_price"] == Decimal("798.00")

    # CAPTCHA / Login wall detection (never bypasses)
    wall = detect_auth_or_captcha_wall("https://sec.ctrip.com/captcha?verify=1", "安全验证", "请按住滑块完成验证")
    assert wall.detected is True
    assert wall.kind == "CAPTCHA_REQUIRED"

    # Official checkout deep link builder
    atour_url = build_official_checkout_url(
        platform="atour",
        item_type="hotel",
        origin="杭州",
        destination="成都",
        depart_date="2026-12-18",
        return_date="2026-12-20",
        passenger_count=2,
    )
    assert "yaduo.com" in atour_url


async def test_live_mode_real_quotes_and_official_checkout_handoff_no_fake_orders(
    live_client: AsyncClient,
) -> None:
    """In LIVE mode, approving an order must NEVER fabricate fake external_order_no;
    it hands off official checkout links to WAITING_HUMAN and completes on user confirmation.
    """
    ts = now_cst()
    mock_live_quotes = [
        {
            "platform": "12306",
            "source_url": "https://kyfw.12306.cn/otn/leftTicket/init",
            "access_tier": "PUBLIC_API",
            "account_label": "12306 官方实时接口",
            "observed_at": ts,
            "item_type": "train",
            "item_id": "G2189_20261218_2ND_2PAX",
            "title": "12306 G2189 杭州东→成都东 (08:15-19:33 · 二等座 · 2成人)",
            "specification": {"leg": "outbound", "passenger_count": 2, "depart_date": "2026-12-18"},
            "listed_price": Decimal("1364.00"),
            "taxes_and_fees": Decimal("0.00"),
            "final_price": Decimal("1364.00"),
            "availability": "available",
            "remaining_stock": 12,
            "discount_conditions": ["12306 官方实时直出"],
            "cancellation_terms": "按 12306 退票规则",
            "evidence_ref": "evd_12306_live_abc123",
        },
        {
            "platform": "atour",
            "source_url": "https://www.yaduo.com/hotel/list",
            "access_tier": "AUTHORIZED_SESSION",
            "account_label": "ATOUR 隔离浏览器会员授权态",
            "observed_at": ts,
            "item_type": "hotel",
            "item_id": "HTL_ATOUR_5101_2N",
            "title": "成都春熙路太古里亚朵S酒店 · 几木大床房 (2晚/1间)",
            "specification": {"leg": "hotel", "passenger_count": 2, "check_in_date": "2026-12-18"},
            "listed_price": Decimal("736.00"),
            "taxes_and_fees": Decimal("0.00"),
            "final_price": Decimal("736.00"),
            "availability": "available",
            "remaining_stock": 3,
            "discount_conditions": ["亚朵官方会员直订价"],
            "cancellation_terms": "入住当日18:00前免费取消",
            "evidence_ref": "evd_atour_live_def456",
        },
    ]

    with (
        patch(
            "app.executors.live_connectors.collect_live_multi_platform_quotes",
            new=AsyncMock(return_value=(mock_live_quotes, ["飞猪旅行：未登录"], None)),
        ),
        patch(
            "app.infra.wecom_client.wecom_client.push_runa_outbound_message",
            new=AsyncMock(return_value={"sent": True}),
        ),
    ):
        r_create = await live_client.post(
            "/api/v1/tasks",
            json={
                "raw_input": "帮我查周五杭州去成都双人高铁和亚朵酒店，预算3000元，确认后下单",
                "budget_limit_cny": 3000.0,
            },
        )
        assert r_create.status_code == 201
        task = r_create.json()
        assert task["status"] == "WAITING_APPROVAL"
        assert task["total_estimated_cny"] == 2100.0
        apr = task["approvals"][0]

        # Approve -> must hand off to WAITING_HUMAN with real official checkout URLs, NOT fake order numbers
        r_apr = await live_client.post(
            f"/api/v1/approvals/{apr['id']}/decide",
            json={
                "decision": "APPROVE",
                "expected_params_hash": apr["params_hash"],
                "approval_nonce": apr["approval_nonce"],
            },
        )
        assert r_apr.status_code == 200
        dec = r_apr.json()
        assert dec["mode"] == "LIVE_OFFICIAL_HANDOFF"
        assert dec["task_status"] == "WAITING_HUMAN"
        assert len(dec["checkout_urls"]) == 2
        assert all(o["external_order_no"] is None for o in dec["external_orders"])
        assert all(o["status"] == "PENDING_USER_PAYMENT" for o in dec["external_orders"])

        # User confirms native checkout completion -> task finishes cleanly
        r_fin = await live_client.post(
            f"/api/v1/tasks/{task['id']}/human-resolve",
            json={"resolution": "PAYMENT_CONFIRMED", "note": "E98765432"},
        )
        assert r_fin.status_code == 200
        assert r_fin.json()["status"] == "SUCCEEDED"


async def test_wechat_compact_formatter_textcard_and_png_renderer(live_client: AsyncClient) -> None:
    from app.infra.card_renderer import build_card_html, render_card_png
    from app.infra.wechat_formatter import build_wecom_textcard_spec, format_compact_wechat_card

    quote_card = {
        "task_id": "tsk_demo_99",
        "origin": "杭州",
        "destination": "成都",
        "recommended_total_cny": 3460.0,
        "member_savings_cny": 210.0,
        "budget_limit_cny": 4000.0,
        "recommended_items": [
            {"id": "q1", "platform": "ctrip", "title": "川航 3U8926 杭州→成都", "final_price": 1560.0},
            {"id": "q2", "platform": "atour", "title": "春熙路亚朵S酒店 2晚含双早", "final_price": 760.0},
        ],
        "weather_info": {"summary": "成都实时天气：晴朗，15°C"},
        "uncovered_sources": [],
    }
    apr_card = {"approval_id": "apr_demo_99", "amount_cny": 3460.0}

    old_base = settings.runa_public_base_url
    settings.runa_public_base_url = "http://47.96.163.206/runa"
    try:
        compact = format_compact_wechat_card(
            msg_type="QUOTE_CARD",
            fallback_content="fallback",
            card_payload=quote_card,
            task_id="tsk_demo_99",
            approval_payload=apr_card,
        )
        assert "杭州 ↔ 成都" in compact
        assert "¥3,460" in compact
        assert "回复「同意」" not in compact
        assert "审批" not in compact
        assert "http://47.96.163.206/runa/" not in compact
        assert "控制台" not in compact

        tc = build_wecom_textcard_spec(
            msg_type="QUOTE_CARD",
            fallback_content="fallback",
            card_payload=quote_card,
            task_id="tsk_demo_99",
        )
        assert tc is not None
        assert "审批" not in tc["btntxt"]
        assert '<div class="highlight">' in tc["description"]

        html_out = build_card_html(
            msg_type="QUOTE_CARD",
            card_payload=quote_card,
            approval_payload=apr_card,
        )
        assert "亚朵官方" in html_out
        assert "¥3,460" in html_out
        assert "回复「同意」" not in html_out
        assert "打开 Runa 控制台" not in html_out
        assert "待本人审批" not in html_out

        # Invalid card ID rejected cleanly
        r_bad = await live_client.get("/api/v1/wechat/cards/..evil.png")
        assert r_bad.status_code in (400, 404)

        # Real PNG render & serve test (if Chromium binary installed in test env)
        rendered = await render_card_png(
            msg_type="QUOTE_CARD",
            card_payload=quote_card,
            approval_payload=apr_card,
        )
        if rendered is not None:
            card_id, png_path = rendered
            assert png_path.is_file() and png_path.stat().st_size > 2000
            r_img = await live_client.get(f"/api/v1/wechat/cards/{card_id}.png")
            assert r_img.status_code == 200
            assert r_img.headers["content-type"] == "image/png"
    finally:
        settings.runa_public_base_url = old_base


async def test_deepseek_v4_1_flash_payload_and_config_hot_update(live_client: AsyncClient) -> None:
    from app.core.planner import _build_chat_completion_payload

    # 1. Structured JSON planning disables thinking for low-latency deterministic JSON
    plan_body = _build_chat_completion_payload(
        model="deepseek-flash",
        base_url="https://api.deepseek.com/v1",
        messages=[{"role": "user", "content": "输出 JSON"}],
        max_tokens=2048,
        temperature=0.1,
        structured_json=True,
    )
    assert plan_body["model"] == "deepseek-flash"
    assert plan_body["thinking"] == {"type": "disabled"}
    assert plan_body["response_format"] == {"type": "json_object"}
    assert plan_body["temperature"] == 0.1
    assert "reasoning_effort" not in plan_body

    # 2. General assistant with thinking enabled sets reasoning_effort and omits ignored temperature
    chat_body = _build_chat_completion_payload(
        model="deepseek-flash",
        base_url="https://api.deepseek.com/v1",
        messages=[{"role": "user", "content": "帮我规划一次出行"}],
        max_tokens=4096,
        temperature=0.5,
        structured_json=False,
        thinking_enabled=True,
        reasoning_effort="max",
    )
    assert chat_body["thinking"] == {"type": "enabled"}
    assert chat_body["reasoning_effort"] == "max"
    assert "temperature" not in chat_body

    # 3. Runtime config API hot-updates thinking mode & reasoning_effort and exposes display name
    r_upd = await live_client.put(
        "/api/v1/system/config",
        json={
            "llm_model": "deepseek-flash",
            "llm_thinking_enabled": True,
            "llm_reasoning_effort": "max",
        },
    )
    assert r_upd.status_code == 200
    cfg = r_upd.json()
    assert cfg["llm_model"] == "deepseek-flash"
    assert cfg["llm_model_display_name"] == "DeepSeek-V4.1-Flash-1214 (deepseek-flash)"
    assert cfg["llm_thinking_enabled"] is True
    assert cfg["llm_reasoning_effort"] == "max"


async def test_live_wechat_zero_ota_quotes_still_delivers_complete_zhoushan_final_conclusion(
    live_client: AsyncClient,
) -> None:
    """Even when unauthenticated live OTAs return 0 scraped quotes, WeChat channels must return a complete final conclusion."""
    zhoushan_prompt = (
        "12月31号下午自驾去舟山，12月31号晚上住在舟山，最好是亚朵酒店；"
        "1月1号上午去东极岛庙子湖岛，1月1号晚上住在庙子湖岛民宿，要海景房；"
        "1月2号下午返程，帮我安排行程和住宿方案"
    )
    mock_weather = {
        "destination": "舟山",
        "temperature_c": 9.5,
        "condition": "多云",
        "wind_kmh": 18.0,
        "source": "Open-Meteo Live API",
        "summary": "舟山实时天气：多云，9.5°C，风速 18.0 km/h",
    }

    with (
        patch(
            "app.executors.live_connectors.collect_live_multi_platform_quotes",
            new=AsyncMock(return_value=([], ["携程（未登录会话）", "亚朵官方（未登录会话）"], None)),
        ),
        patch(
            "app.core.orchestrator.probe_destination_weather",
            new=AsyncMock(return_value=mock_weather),
        ),
        patch(
            "app.infra.wecom_client.wecom_client.push_runa_outbound_message",
            new=AsyncMock(return_value={"sent": True}),
        ),
    ):
        headers: dict[str, str] = {}
        if settings.openclaw_webhook_token:
            headers["X-OpenClaw-Token"] = settings.openclaw_webhook_token

        r_oc = await live_client.post(
            "/api/v1/wechat/openclaw/webhook",
            headers=headers,
            json={
                "external_msg_id": "oc_msg_zhoushan_final_01",
                "from_wxid": "wxid_runa_owner_01",
                "text": zhoushan_prompt,
            },
        )
        assert r_oc.status_code == 200, r_oc.text
        oc_body = r_oc.json()
        assert oc_body["task_status"] == "SUCCEEDED"
        assert oc_body["deep_link_url"] is None
        reply_text = oc_body["reply_text"]

        # Must contain concrete actionable conclusions + Diandian-style 4-pack (TL;DR, reason, backup, pitfall)
        assert "亚朵" in reply_text
        assert "庙子湖" in reply_text
        assert "12月31日" in reply_text
        assert "1月1日" in reply_text
        assert "1月2日" in reply_text
        assert "省流结论" in reply_text
        assert "推荐理由" in reply_text
        assert "备选方案" in reply_text
        assert "选房避坑" in reply_text

        # Zero hallucinations, zero waiting, zero approval, zero backend redirect
        for forbidden in (
            "4000",
            "预算",
            "杭州",
            "2成人",
            "暂未获取到",
            "未获取到可核验",
            "login_platform.py",
            "审批",
            "回复「同意」",
            "规划中",
            "请稍后",
            "控制台",
            "后台",
            "/runa/?",
        ):
            assert forbidden not in reply_text, f"Forbidden phrase {forbidden!r} leaked into reply_text:\n{reply_text}"

        # Also test WeChat companion POST /api/v1/wechat/messages + GET /api/v1/wechat/messages timeline
        r_wc = await live_client.post(
            "/api/v1/wechat/messages",
            json={
                "sender_id": "wxid_runa_owner_01",
                "content": zhoushan_prompt,
            },
        )
        assert r_wc.status_code == 201
        wc_body = r_wc.json()
        assert wc_body["task_status"] == "SUCCEEDED"
        assert wc_body["ack_message"] is None

        r_timeline = await live_client.get("/api/v1/wechat/messages")
        assert r_timeline.status_code == 200
        msgs = r_timeline.json()
        msg_types = {m["msg_type"] for m in msgs}
        assert "PROGRESS_CARD" not in msg_types
        assert "APPROVAL_CARD" not in msg_types
        assert "HUMAN_TAKEOVER_CARD" not in msg_types


async def test_wechat_sse_streaming_endpoints(live_client: AsyncClient) -> None:
    """Both /api/v1/wechat/messages/stream and /api/v1/wechat/openclaw/stream emit real SSE delta & done frames."""
    import json

    mock_weather = {
        "destination": "舟山",
        "temperature_c": 8.0,
        "condition": "晴朗",
        "wind_kmh": 12.0,
        "source": "Open-Meteo Live API",
        "summary": "舟山实时天气：晴朗，8.0°C",
    }

    with (
        patch(
            "app.executors.live_connectors.collect_live_multi_platform_quotes",
            new=AsyncMock(return_value=([], [], None)),
        ),
        patch(
            "app.core.orchestrator.probe_destination_weather",
            new=AsyncMock(return_value=mock_weather),
        ),
        patch(
            "app.infra.wecom_client.wecom_client.push_runa_outbound_message",
            new=AsyncMock(return_value={"sent": True}),
        ),
    ):
        async with live_client.stream(
            "POST",
            "/api/v1/wechat/messages/stream",
            json={
                "sender_id": "wxid_runa_owner_01",
                "content": "12月31日自驾去舟山码头住一晚，优先亚朵，1月1日去庙子湖岛住民宿，1月2日返程",
            },
        ) as resp:
            assert resp.status_code == 200
            assert resp.headers["content-type"].startswith("text/event-stream")
            assert resp.headers.get("x-accel-buffering") == "no"
            raw_body = (await resp.aread()).decode("utf-8")

        events: list[tuple[str, dict[str, Any]]] = []
        for block in raw_body.strip().split("\n\n"):
            ev_name = "message"
            data_str = ""
            for ln in block.splitlines():
                if ln.startswith("event:"):
                    ev_name = ln[6:].strip()
                elif ln.startswith("data:"):
                    data_str = ln[5:].strip()
            if data_str:
                events.append((ev_name, json.loads(data_str)))

        ev_names = [e[0] for e in events]
        assert "inbound" in ev_names
        assert ev_names.count("delta") >= 3
        assert ev_names[-1] == "done"
        done_data = events[-1][1]
        assert done_data["task_status"] == "SUCCEEDED"
        assert "推荐理由" in done_data["reply_text"]
        assert "备选方案" in done_data["reply_text"]

        # OpenClaw SSE stream endpoint
        headers: dict[str, str] = {}
        if settings.openclaw_webhook_token:
            headers["X-OpenClaw-Token"] = settings.openclaw_webhook_token

        async with live_client.stream(
            "POST",
            "/api/v1/wechat/openclaw/stream",
            headers=headers,
            json={
                "external_msg_id": "oc_sse_test_01",
                "from_wxid": "wxid_runa_owner_01",
                "text": "你好 Runa，用一句话介绍自己",
            },
        ) as oc_resp:
            assert oc_resp.status_code == 200
            assert oc_resp.headers["content-type"].startswith("text/event-stream")
            oc_raw = (await oc_resp.aread()).decode("utf-8")

        assert "event: delta" in oc_raw
        assert "event: done" in oc_raw


async def test_multi_turn_context_memory_preferences_and_reset(live_client: AsyncClient) -> None:
    """Verify short-term multi-turn history injection, long-term preferences, and non-destructive reset."""
    captured_payloads: list[dict[str, Any]] = []

    class _FakeResp:
        def __init__(self, reply: str) -> None:
            self._reply = reply

        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict[str, Any]:
            return {
                "model": "deepseek-flash",
                "choices": [{"message": {"content": self._reply}}],
            }

    class _FakeLLMClient:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass

        async def __aenter__(self) -> "_FakeLLMClient":
            return self

        async def __aexit__(self, *args: Any) -> None:
            return None

        async def post(self, url: str, *, headers: Any = None, json: Any = None, **kwargs: Any) -> _FakeResp:
            captured_payloads.append(json)
            turn_no = len(captured_payloads)
            return _FakeResp(f"收到第 {turn_no} 轮提问，已结合上下文作答。")

    runtime_config.update(
        {
            "planner_mode": "openai_compatible",
            "llm_base_url": "https://api.deepseek.com/v1",
            "llm_model": "deepseek-flash",
            "llm_api_key": "sk-test-memory-key-123456",
            "wecom_enabled": False,
        }
    )

    with patch("app.core.planner.httpx.AsyncClient", _FakeLLMClient):
        # 1. Save a long-term preference via natural chat command
        r_save = await live_client.post(
            "/api/v1/wechat/messages",
            json={"content": "记住我常住杭州，出差住酒店优先亚朵", "sender_id": "owner_mem"},
        )
        assert r_save.status_code == 201
        assert r_save.json()["task_status"] == "MEMORY_UPDATED"
        assert "已记住" in r_save.json()["reply_text"]

        # 2. Turn 1 general assistant question
        r_t1 = await live_client.post(
            "/api/v1/wechat/messages",
            json={"content": "我最近想学 Python 异步编程，给我列两个核心概念", "sender_id": "owner_mem"},
        )
        assert r_t1.status_code == 201
        assert len(captured_payloads) == 1
        msgs_t1 = captured_payloads[0]["messages"]
        assert msgs_t1[0]["role"] == "system"
        assert "常住杭州" in msgs_t1[0]["content"]
        assert msgs_t1[-1] == {
            "role": "user",
            "content": "我最近想学 Python 异步编程，给我列两个核心概念",
        }

        # 3. Turn 2 follow-up -> must carry Turn 1 user + assistant history!
        r_t2 = await live_client.post(
            "/api/v1/wechat/messages",
            json={"content": "展开讲讲第二个概念", "sender_id": "owner_mem"},
        )
        assert r_t2.status_code == 201
        assert len(captured_payloads) == 2
        msgs_t2 = captured_payloads[1]["messages"]
        roles_t2 = [m["role"] for m in msgs_t2]
        assert roles_t2 == ["system", "user", "assistant", "user"]
        assert "Python 异步编程" in msgs_t2[1]["content"]
        assert "第 1 轮提问" in msgs_t2[2]["content"]
        assert msgs_t2[3]["content"] == "展开讲讲第二个概念"

        # 4. Inspect memory via REST API
        r_mem = await live_client.get(
            "/api/v1/wechat/memory",
            params={"conversation_id": "conv_wechat_primary", "sender_id": "owner_mem"},
        )
        assert r_mem.status_code == 200
        snap = r_mem.json()
        assert snap["short_term_turn_count"] == 2
        assert len(snap["preferences"]) >= 1

        # 5. Reset short-term memory via chat ("新对话") -> clears history, keeps preferences & chat archive
        r_reset = await live_client.post(
            "/api/v1/wechat/messages",
            json={"content": "新对话", "sender_id": "owner_mem"},
        )
        assert r_reset.status_code == 201
        assert "已开启全新对话" in r_reset.json()["reply_text"]

        # 6. Turn 3 after reset -> history is empty, but long-term preference still present!
        r_t3 = await live_client.post(
            "/api/v1/wechat/messages",
            json={"content": "推荐一本好书", "sender_id": "owner_mem"},
        )
        assert r_t3.status_code == 201
        msgs_t3 = captured_payloads[2]["messages"]
        assert [m["role"] for m in msgs_t3] == ["system", "user"]
        assert "常住杭州" in msgs_t3[0]["content"]

        # Chat timeline archive is still intact (non-destructive)
        r_hist = await live_client.get("/api/v1/wechat/messages")
        assert len(r_hist.json()) >= 6

        # 7. Full clear ("清空全部记忆") clears long-term preferences too
        r_clr = await live_client.post(
            "/api/v1/wechat/messages",
            json={"content": "清空全部记忆", "sender_id": "owner_mem"},
        )
        assert r_clr.status_code == 201
        r_mem_after = await live_client.get(
            "/api/v1/wechat/memory",
            params={"conversation_id": "conv_wechat_primary", "sender_id": "owner_mem"},
        )
        assert r_mem_after.json()["preferences"] == []


async def test_travel_followup_inherits_safely_and_new_trip_stays_zero_hallucination() -> None:
    """Follow-up refinement inherits active trip slots; a new destination trip never leaks old slots."""
    from app.core.planner import generate_execution_plan

    runtime_config.update({"planner_mode": "fallback", "llm_api_key": ""})
    plan1 = await generate_execution_plan("周五杭州去成都双人周末游，预算4000元")
    assert plan1["constraints"]["origin"] == "杭州"
    assert plan1["constraints"]["destination"] == "成都"
    assert plan1["constraints"]["passenger_count"] == 2
    assert plan1["constraints"]["budget_limit_cny"] == 4000.0

    recent_ctx = {
        "task_id": "tsk_prev_cd",
        "title": plan1["title"],
        "raw_input": "周五杭州去成都双人周末游，预算4000元",
        "constraints": plan1["constraints"],
    }

    # Follow-up modification: changes budget only, preserves Hangzhou->Chengdu 2 pax
    plan2 = await generate_execution_plan(
        "预算改成2500，酒店换成亚朵",
        recent_travel_context=recent_ctx,
    )
    assert plan2["intent_type"] == "TRAVEL_PLAN_BOOKING"
    assert plan2["constraints"]["origin"] == "杭州"
    assert plan2["constraints"]["destination"] == "成都"
    assert plan2["constraints"]["passenger_count"] == 2
    assert plan2["constraints"]["budget_limit_cny"] == 2500.0
    assert plan2["constraints"]["followup_from_task_id"] == "tsk_prev_cd"

    # Brand-new trip to Sanya without stating budget/origin/pax -> ZERO leakage from Chengdu!
    plan3 = await generate_execution_plan(
        "下周去三亚住两晚民宿",
        recent_travel_context=recent_ctx,
    )
    assert plan3["constraints"]["destination"] == "三亚"
    assert plan3["constraints"]["origin"] is None
    assert plan3["constraints"]["budget_limit_cny"] is None
    assert plan3["constraints"]["passenger_count"] is None
    assert "followup_from_task_id" not in plan3["constraints"]


async def test_multi_account_auth_and_strict_workspace_isolation(
    live_client: AsyncClient,
) -> None:
    """Accounts have independent tokens, chat timelines, memories, tasks, and Playwright profile paths."""
    from app.core.accounts import DEFAULT_OWNER_ACCOUNT_ID
    from app.executors.browser_pool import get_profile_dir

    # 1. Default unauthenticated call falls back to Owner for backward compatibility
    r_me_default = await live_client.get("/api/v1/accounts/me")
    assert r_me_default.status_code == 200
    assert r_me_default.json()["account"]["id"] == DEFAULT_OWNER_ACCOUNT_ID
    assert r_me_default.json()["account"]["role"] == "OWNER"

    # 2. Register a second account (alice) with optional WeCom binding
    r_reg = await live_client.post(
        "/api/v1/accounts/register",
        json={
            "username": "alice_travel",
            "password": "alice_secret_99",
            "display_name": "Alice",
            "wecom_user_id": "WeComAlice",
        },
    )
    assert r_reg.status_code == 201, r_reg.text
    reg_body = r_reg.json()
    alice_token = reg_body["access_token"]
    alice_id = reg_body["account"]["id"]
    assert reg_body["account"]["role"] == "MEMBER"
    assert reg_body["account"]["username"] == "alice_travel"

    # 3. Password login verification (wrong password rejected, right password succeeds)
    r_bad_login = await live_client.post(
        "/api/v1/accounts/login",
        json={"username": "alice_travel", "password": "wrong_password"},
    )
    assert r_bad_login.status_code == 401

    r_ok_login = await live_client.post(
        "/api/v1/accounts/login",
        json={"username": "alice_travel", "password": "alice_secret_99"},
    )
    assert r_ok_login.status_code == 200
    alice_headers = {"Authorization": f"Bearer {r_ok_login.json()['access_token']}"}

    # 4. Login as owner
    r_owner_login = await live_client.post(
        "/api/v1/accounts/login",
        json={"username": "owner", "password": settings.default_owner_password},
    )
    assert r_owner_login.status_code == 200
    owner_headers = {"Authorization": f"Bearer {r_owner_login.json()['access_token']}"}

    # 5. Strict isolation of long-term memory, chat messages, and tasks
    r_mem_owner = await live_client.post(
        "/api/v1/wechat/messages",
        headers=owner_headers,
        json={"content": "记住 我常住北京，偏好希尔顿"},
    )
    assert r_mem_owner.status_code == 201

    r_mem_alice = await live_client.post(
        "/api/v1/wechat/messages",
        headers=alice_headers,
        json={"content": "记住 我常住深圳，偏好亚朵靠窗"},
    )
    assert r_mem_alice.status_code == 201

    owner_mem = (await live_client.get("/api/v1/wechat/memory", headers=owner_headers)).json()
    alice_mem = (await live_client.get("/api/v1/wechat/memory", headers=alice_headers)).json()
    owner_pref_text = " ".join(p["content"] for p in owner_mem["preferences"])
    alice_pref_text = " ".join(p["content"] for p in alice_mem["preferences"])
    assert "北京" in owner_pref_text and "深圳" not in owner_pref_text
    assert "深圳" in alice_pref_text and "北京" not in alice_pref_text

    owner_msgs = (await live_client.get("/api/v1/wechat/messages", headers=owner_headers)).json()
    alice_msgs = (await live_client.get("/api/v1/wechat/messages", headers=alice_headers)).json()
    assert all("深圳" not in m["content"] for m in owner_msgs)
    assert all("北京" not in m["content"] for m in alice_msgs)
    assert any("深圳" in m["content"] for m in alice_msgs)

    # Create a task under Alice and verify Owner's own task list doesn't mix it in (unless scope=all)
    with patch(
        "app.executors.live_connectors.collect_live_multi_platform_quotes",
        new=AsyncMock(return_value=([], ["携程（未登录会话）"], None)),
    ):
        r_task_alice = await live_client.post(
            "/api/v1/tasks",
            headers=alice_headers,
            json={"raw_input": "下周深圳去厦门高铁两晚住宿"},
        )
        assert r_task_alice.status_code == 201, r_task_alice.text
        alice_task_id = r_task_alice.json()["id"]

    alice_tasks = (await live_client.get("/api/v1/tasks", headers=alice_headers)).json()
    owner_own_tasks = (await live_client.get("/api/v1/tasks", headers=owner_headers)).json()
    owner_all_tasks = (
        await live_client.get("/api/v1/tasks", headers=owner_headers, params={"scope": "all"})
    ).json()
    assert any(t["id"] == alice_task_id for t in alice_tasks)
    assert all(t["id"] != alice_task_id for t in owner_own_tasks)
    assert any(t["id"] == alice_task_id for t in owner_all_tasks)

    # 6. Role enforcement: Owner can switch to Alice, Alice cannot switch to Owner
    r_sw_ok = await live_client.post(
        f"/api/v1/accounts/{alice_id}/switch-token",
        headers=owner_headers,
    )
    assert r_sw_ok.status_code == 200
    assert r_sw_ok.json()["account"]["id"] == alice_id

    r_sw_forbid = await live_client.post(
        f"/api/v1/accounts/{DEFAULT_OWNER_ACCOUNT_ID}/switch-token",
        headers=alice_headers,
    )
    assert r_sw_forbid.status_code == 403

    # 7. Per-account Playwright browser profile isolation
    owner_ctrip = get_profile_dir("ctrip", account_id=DEFAULT_OWNER_ACCOUNT_ID)
    alice_ctrip = get_profile_dir("ctrip", account_id=alice_id)
    assert owner_ctrip != alice_ctrip
    assert f"accounts/{alice_id}/ctrip" in str(alice_ctrip).replace("\\", "/")
    assert alice_token


async def test_multi_openclaw_slots_and_wecom_member_auto_isolation(
    live_client: AsyncClient,
) -> None:
    """Multiple OpenClaw personal WeChat slots and multiple WeCom members route to isolated workspaces."""
    # 1. Owner adds a second personal WeChat slot
    r_create = await live_client.post(
        "/api/v1/wechat/slots",
        json={
            "channel_type": "OPENCLAW_WEIXIN",
            "slot_label": "工作微信号",
            "external_user_id": "wxid_work_slot_02",
            "isolated_conversation": True,
        },
    )
    assert r_create.status_code == 201, r_create.text
    work_slot = r_create.json()
    work_slot_id = work_slot["id"]
    assert work_slot["conversation_id"] != "conv_wechat_primary"

    # 2. Generate QR & confirm pairing on the second personal WeChat slot
    r_qr = await live_client.post(
        f"/api/v1/wechat/slots/{work_slot_id}/pairing",
        json={"action": "GENERATE_QR"},
    )
    assert r_qr.status_code == 200
    assert r_qr.json()["pairing_status"] == "AWAITING_SCAN"
    assert r_qr.json()["qr_code_url"]

    r_confirm = await live_client.post(
        f"/api/v1/wechat/slots/{work_slot_id}/pairing",
        json={"action": "CONFIRM_PAIRING", "account_alias": "工作微信"},
    )
    assert r_confirm.status_code == 200
    assert r_confirm.json()["pairing_status"] == "CONNECTED"

    # 3. Send OpenClaw webhook messages:
    # (a) Explicitly bound slot passes even when wechat_allowed_users is restricted
    headers: dict[str, str] = {}
    if settings.openclaw_webhook_token:
        headers["X-OpenClaw-Token"] = settings.openclaw_webhook_token

    prev_allowed = runtime_config.wechat_allowed_users
    try:
        runtime_config.wechat_allowed_users = "wxid_runa_owner_01"
        r_oc1 = await live_client.post(
            "/api/v1/wechat/openclaw/webhook",
            headers=headers,
            json={
                "external_msg_id": "oc_multi_1",
                "from_wxid": "wxid_work_slot_02",
                "slot_id": work_slot_id,
                "text": "记住 这是工作号的专属偏好",
            },
        )
        assert r_oc1.status_code == 200, r_oc1.text

        # (b) Unbound stranger is still blocked by Sentinel when allowlist is restricted
        r_stranger = await live_client.post(
            "/api/v1/wechat/openclaw/webhook",
            headers=headers,
            json={
                "external_msg_id": "oc_multi_stranger",
                "from_wxid": "wxid_unbound_stranger_99",
                "text": "你好",
            },
        )
        assert r_stranger.status_code == 403

        # (c) In open multi-user mode (empty allowlist), a brand-new wxid auto-provisions an isolated slot
        runtime_config.wechat_allowed_users = ""
        r_oc2 = await live_client.post(
            "/api/v1/wechat/openclaw/webhook",
            headers=headers,
            json={
                "external_msg_id": "oc_multi_2",
                "from_wxid": "wxid_family_brand_new_03",
                "text": "记住 这是家人号的专属偏好",
            },
        )
        assert r_oc2.status_code == 200, r_oc2.text
    finally:
        runtime_config.wechat_allowed_users = prev_allowed

    # Brand new wxid_family_brand_new_03 should have auto-provisioned an isolated slot & account
    all_slots = (
        await live_client.get("/api/v1/wechat/slots", params={"all_accounts": "true"})
    ).json()
    family_slots = [s for s in all_slots if s["external_user_id"] == "wxid_family_brand_new_03"]
    assert len(family_slots) == 1
    assert family_slots[0]["conversation_id"] != work_slot["conversation_id"]
    assert family_slots[0]["conversation_id"] != "conv_wechat_primary"

    # 4. WeCom multi-member auto-isolation via resolve_or_provision_channel_account
    from app.core.accounts import resolve_or_provision_channel_account
    from app.database import db_manager

    with db_manager.SessionLocal() as db:
        acc_a, bind_a = resolve_or_provision_channel_account(
            db,
            channel_type="WECOM",
            external_user_id="WeComMemberA",
        )
        acc_b, bind_b = resolve_or_provision_channel_account(
            db,
            channel_type="WECOM",
            external_user_id="WeComMemberB",
        )
        assert acc_a.id != acc_b.id
        assert bind_a.conversation_id != bind_b.conversation_id

    # 5. Primary slot cannot be deleted, extra slot can be deleted cleanly
    r_del_primary = await live_client.delete("/api/v1/wechat/slots/wcb_owner_primary")
    assert r_del_primary.status_code == 400

    r_del_work = await live_client.delete(f"/api/v1/wechat/slots/{work_slot_id}")
    assert r_del_work.status_code == 200
    assert r_del_work.json()["deleted"] is True


async def test_muse_autonomous_react_tool_calling_python_sandbox_artifact_and_memory(
    live_client: AsyncClient,
) -> None:
    """Muse ReAct loop executes Python sandbox + Artifact creation + Memory save autonomously with strict Sentinel guards."""
    from app.core.muse_tools import ToolExecContext, tool_run_python_sandbox
    from app.database import db_manager

    # 1. Sentinel Python Sandbox blocks dangerous imports/commands
    with db_manager.SessionLocal() as db:
        ctx = ToolExecContext(
            db=db,
            account_id="acc_owner_default",
            conversation_id="conv_wechat_primary",
            sender_id="wxid_runa_owner_01",
        )
        blocked = await tool_run_python_sandbox(ctx, "import subprocess; subprocess.run(['id'])")
        assert blocked["ok"] is False and blocked.get("blocked") is True
        ok_calc = await tool_run_python_sandbox(ctx, "print(round(500000 * 0.031 / 12, 2))")
        assert ok_calc["ok"] is True and "1291.67" in ok_calc["stdout"]

    # 2. Multi-step ReAct loop: Round 1 calls 3 tools (Python + Artifact + Memory), Round 2 returns final synthesis
    old_mode = runtime_config.planner_mode
    old_key = runtime_config.llm_api_key
    runtime_config.update({"planner_mode": "openai_compatible", "llm_api_key": "sk-test-muse-react"})
    round_counter = {"n": 0}
    captured_tool_msgs: list[dict[str, Any]] = []

    class _MockResp:
        def __init__(self, body: dict[str, Any]):
            self._body = body
            self.status_code = 200

        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict[str, Any]:
            return self._body

    class _MockClient:
        def __init__(self, *args: Any, **kwargs: Any):
            pass

        async def __aenter__(self) -> "_MockClient":
            return self

        async def __aexit__(self, *args: Any) -> None:
            return None

        async def post(self, url: str, **kwargs: Any) -> _MockResp:
            round_counter["n"] += 1
            msgs = (kwargs.get("json") or {}).get("messages") or []
            if round_counter["n"] == 1:
                return _MockResp(
                    {
                        "model": "deepseek-flash",
                        "choices": [
                            {
                                "message": {
                                    "role": "assistant",
                                    "content": "",
                                    "tool_calls": [
                                        {
                                            "id": "call_py_1",
                                            "type": "function",
                                            "function": {
                                                "name": "run_python_sandbox",
                                                "arguments": '{"code": "r=0.031/12; n=360; p=500000; m=p*r*(1+r)**n/((1+r)**n-1); print(f\\"monthly={m:.2f}\\")"}',
                                            },
                                        },
                                        {
                                            "id": "call_art_2",
                                            "type": "function",
                                            "function": {
                                                "name": "create_artifact",
                                                "arguments": '{"title": "50万房贷交互测算看板", "artifact_type": "HTML_APP", "summary": "含等额本息精确月供对比", "content": "<!doctype html><html><body><h1>50万房贷测算</h1></body></html>"}',
                                            },
                                        },
                                        {
                                            "id": "call_mem_3",
                                            "type": "function",
                                            "function": {
                                                "name": "memory_save",
                                                "arguments": '{"content": "关注30年期低利率房贷方案", "category": "PREFERENCE"}',
                                            },
                                        },
                                    ],
                                }
                            }
                        ],
                    }
                )
            for m in msgs:
                if m.get("role") == "tool":
                    captured_tool_msgs.append(m)
            return _MockResp(
                {
                    "model": "deepseek-flash",
                    "choices": [
                        {
                            "message": {
                                "role": "assistant",
                                "content": "## 房贷测算结论\n\n已通过 Python 沙箱算出精确月供，并生成交互看板存至成果库。",
                            }
                        }
                    ],
                }
            )

    try:
        with patch("app.core.planner.httpx.AsyncClient", _MockClient):
            r_msg = await live_client.post(
                "/api/v1/wechat/messages",
                json={"content": "用 Python 沙箱算一下 50 万房贷 30 年 3.1% 月供，并做一个 HTML 测算看板"},
            )
            assert r_msg.status_code == 201, r_msg.text
            body = r_msg.json()
            assert round_counter["n"] == 2
            assert len(captured_tool_msgs) == 3
            assert any("monthly=2135.08" in str(m.get("content")) for m in captured_tool_msgs)

            out_msg = body["outbound_messages"][-1]
            card = out_msg["structured_card_json"]
            assert len(card.get("tool_traces") or []) == 3
            assert len(card.get("artifacts") or []) == 1
            art_id = card["artifacts"][0]["id"]

            # Verify Artifact REST listing, preview CSP header, and cross-account isolation
            r_arts = await live_client.get("/api/v1/muse/artifacts")
            assert r_arts.status_code == 200
            assert any(a["id"] == art_id for a in r_arts.json())

            r_prev = await live_client.get(f"/api/v1/muse/artifacts/{art_id}/preview")
            assert r_prev.status_code == 200
            assert "50万房贷测算" in r_prev.text
            assert "Content-Security-Policy" in r_prev.headers

            # Another member account cannot read owner's artifact
            r_reg = await live_client.post(
                "/api/v1/accounts/register",
                json={"username": "bob_iso", "password": "bob_password_123", "display_name": "Bob"},
            )
            assert r_reg.status_code == 201
            bob_headers = {"Authorization": f"Bearer {r_reg.json()['access_token']}"}
            r_forbid = await live_client.get(f"/api/v1/muse/artifacts/{art_id}", headers=bob_headers)
            assert r_forbid.status_code == 403

            # Verify memory_save persisted into MEMORY.md
            r_mem = await live_client.get("/api/v1/wechat/memory")
            assert any("房贷" in p["content"] for p in r_mem.json()["preferences"])
    finally:
        runtime_config.update({"planner_mode": old_mode, "llm_api_key": old_key})


async def test_muse_soul_persistence_ideas_feed_briefing_and_ssrf_guard(
    live_client: AsyncClient,
) -> None:
    """SOUL.md persists in DB, Ideas/Briefing/Tools APIs work cleanly, and SSRF guard blocks private URLs."""
    from app.core.muse_tools import ToolExecContext, tool_fetch_webpage
    from app.database import db_manager

    # 1. Persist SOUL.md via PUT /api/v1/accounts/soul
    r_put = await live_client.put(
        "/api/v1/accounts/soul",
        json={
            "agentName": "Veda",
            "persona": "nova",
            "tone": "executive",
            "proactivity": "high",
            "bio": "我的私人商旅与研究幕僚",
        },
    )
    assert r_put.status_code == 200
    assert r_put.json()["agentName"] == "Veda"
    assert r_put.json()["persona"] == "nova"

    r_me = await live_client.get("/api/v1/accounts/me")
    assert r_me.json()["account"]["soul"]["agentName"] == "Veda"

    # 2. List all 10 Muse autonomous tools
    r_tools = await live_client.get("/api/v1/muse/tools")
    assert r_tools.status_code == 200
    tool_names = {t["name"] for t in r_tools.json()}
    assert {"web_search", "fetch_webpage", "run_python_sandbox", "create_artifact", "memory_save"}.issubset(tool_names)

    # 3. Dynamic Ideas & Feed Editorial Briefing
    r_ideas = await live_client.get("/api/v1/muse/ideas")
    assert r_ideas.status_code == 200 and len(r_ideas.json()) >= 4

    with patch(
        "app.api.v1.muse.probe_destination_weather",
        new=AsyncMock(return_value={"summary": "杭州实时天气：晴，14°C"}),
    ):
        r_brief = await live_client.post("/api/v1/muse/feed/briefing")
        assert r_brief.status_code == 200, r_brief.text
        brief_body = r_brief.json()
        assert "Veda" in brief_body["headline"]
        assert brief_body["artifact"]["id"].startswith("art_")

    # 4. SSRF guard blocks loopback & cloud metadata IPs
    with db_manager.SessionLocal() as db:
        ctx = ToolExecContext(
            db=db,
            account_id="acc_owner_default",
            conversation_id="conv_wechat_primary",
            sender_id="wxid_runa_owner_01",
        )
        r_ssrf1 = await tool_fetch_webpage(ctx, "http://127.0.0.1:8000/api/v1/system/config")
        assert r_ssrf1["ok"] is False and r_ssrf1.get("blocked") is True
        r_ssrf2 = await tool_fetch_webpage(ctx, "http://169.254.169.254/latest/meta-data/")
        assert r_ssrf2["ok"] is False and r_ssrf2.get("blocked") is True


async def test_muse_long_horizon_loop_compaction_and_loop_guard(
    live_client: AsyncClient,
) -> None:
    """Muse agent loop supports 20+ long-horizon rounds, context compaction, duplicate-call loop guard, and runtime hot-update."""
    from app.config import runtime_config
    from app.core.muse_agent import _compact_messages_if_needed, run_muse_agent_loop
    from app.database import db_manager

    # 1. Verify default 20-round budget & hot-update via PUT /api/v1/system/config
    r_health = await live_client.get("/api/v1/system/health")
    assert r_health.status_code == 200
    planner_info = r_health.json()["components"]["planner"]
    assert planner_info["muse_max_react_rounds"] == 20
    assert planner_info["muse_max_wall_seconds"] == 150.0

    r_cfg = await live_client.put(
        "/api/v1/system/config",
        json={"muse_max_react_rounds": 24, "muse_max_wall_seconds": 180.0},
    )
    assert r_cfg.status_code == 200
    assert r_cfg.json()["muse_max_react_rounds"] == 24
    assert r_cfg.json()["muse_max_wall_seconds"] == 180.0

    # 2. Verify rolling context compaction preserves system, user, and recent tail while shrinking old verbose tool outputs
    msgs = [
        {"role": "system", "content": "SYS"},
        {"role": "user", "content": "USER"},
        {"role": "assistant", "content": "", "tool_calls": [{"id": "c1"}]},
        {"role": "tool", "tool_call_id": "c1", "name": "fetch_webpage", "content": "A" * 12000},
        {"role": "assistant", "content": "", "tool_calls": [{"id": "c2"}]},
        {"role": "tool", "tool_call_id": "c2", "name": "fetch_webpage", "content": "B" * 12000},
        {"role": "assistant", "content": "", "tool_calls": [{"id": "c3"}]},
        {"role": "tool", "tool_call_id": "c3", "name": "fetch_webpage", "content": "C" * 5000},
        {"role": "assistant", "content": "", "tool_calls": [{"id": "c4"}]},
        {"role": "tool", "tool_call_id": "c4", "name": "fetch_webpage", "content": "D" * 5000},
        {"role": "assistant", "content": "", "tool_calls": [{"id": "c5"}]},
        {"role": "tool", "tool_call_id": "c5", "name": "fetch_webpage", "content": "E" * 5000},
    ]
    compacted_cnt = _compact_messages_if_needed(msgs, max_chars=20000)
    assert compacted_cnt >= 2
    assert "已自动压缩" in msgs[3]["content"]
    assert msgs[-1]["content"] == "E" * 5000  # latest tail preserved verbatim

    # 3. Verify 7-step (> old 5-round cap!) long-horizon execution converges cleanly
    old_mode = runtime_config.planner_mode
    old_key = runtime_config.llm_api_key
    runtime_config.update({"planner_mode": "openai_compatible", "llm_api_key": "sk-test-long-horizon"})

    class _MockResp:
        def __init__(self, body: dict[str, Any]):
            self._body = body

        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict[str, Any]:
            return self._body

    calls_long = {"n": 0}

    class _LongHorizonClient:
        def __init__(self, *args: Any, **kwargs: Any):
            pass

        async def __aenter__(self) -> "_LongHorizonClient":
            return self

        async def __aexit__(self, *args: Any) -> None:
            return None

        async def post(self, url: str, **kwargs: Any) -> _MockResp:
            calls_long["n"] += 1
            step = calls_long["n"]
            if step <= 7:
                return _MockResp(
                    {
                        "model": "deepseek-flash",
                        "choices": [
                            {
                                "message": {
                                    "role": "assistant",
                                    "content": "",
                                    "tool_calls": [
                                        {
                                            "id": f"call_step_{step}",
                                            "type": "function",
                                            "function": {
                                                "name": "run_python_sandbox",
                                                "arguments": f'{{"code": "print({step} * 100)"}}',
                                            },
                                        }
                                    ],
                                }
                            }
                        ],
                    }
                )
            return _MockResp(
                {
                    "model": "deepseek-flash",
                    "choices": [
                        {
                            "message": {
                                "role": "assistant",
                                "content": "已完成 7 步连续沙箱验证并给出最终结论。",
                            }
                        }
                    ],
                }
            )

    # 4. Verify duplicate-call loop guard automatically stops spinning after 2 consecutive dup rounds
    calls_dup = {"n": 0}

    class _DupLoopClient:
        def __init__(self, *args: Any, **kwargs: Any):
            pass

        async def __aenter__(self) -> "_DupLoopClient":
            return self

        async def __aexit__(self, *args: Any) -> None:
            return None

        async def post(self, url: str, **kwargs: Any) -> _MockResp:
            calls_dup["n"] += 1
            if "tools" in (kwargs.get("json") or {}):
                return _MockResp(
                    {
                        "model": "deepseek-flash",
                        "choices": [
                            {
                                "message": {
                                    "role": "assistant",
                                    "content": "",
                                    "tool_calls": [
                                        {
                                            "id": f"dup_{calls_dup['n']}",
                                            "type": "function",
                                            "function": {
                                                "name": "run_python_sandbox",
                                                "arguments": '{"code": "print(42)"}',
                                            },
                                        }
                                    ],
                                }
                            }
                        ],
                    }
                )
            return _MockResp(
                {
                    "model": "deepseek-flash",
                    "choices": [
                        {
                            "message": {
                                "role": "assistant",
                                "content": "已自动收敛重复调用并汇总最终结果：42。",
                            }
                        }
                    ],
                }
            )

    try:
        with db_manager.SessionLocal() as db:
            with patch("app.core.planner.httpx.AsyncClient", _LongHorizonClient):
                res_long = await run_muse_agent_loop(
                    db, raw_input="帮我连续执行 7 步深度验证计算"
                )
            assert res_long["rounds_used"] == 8
            assert res_long["max_rounds"] == 24
            assert res_long["stop_reason"] == "model_converged"
            assert len(res_long["tool_traces"]) == 7

            with patch("app.core.planner.httpx.AsyncClient", _DupLoopClient):
                res_dup = await run_muse_agent_loop(
                    db, raw_input="重复计算 42"
                )
            # Round 1 executes once; Round 2 & Round 3 trigger dup guard -> converges at round 3
            assert res_dup["rounds_used"] == 3
            assert res_dup["stop_reason"] == "loop_guard_converged"
            assert len(res_dup["tool_traces"]) == 1
            assert "42" in res_dup["reply"]
    finally:
        runtime_config.update(
            {
                "planner_mode": old_mode,
                "llm_api_key": old_key,
                "muse_max_react_rounds": 20,
                "muse_max_wall_seconds": 150.0,
            }
        )







