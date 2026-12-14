"""WebSocket endpoint /ws/events for real-time dual-end event synchronization."""

from __future__ import annotations

import json

from fastapi import APIRouter, Query, WebSocket, WebSocketDisconnect

from app.infra.kafka_bus import kafka_bus
from app.infra.ws_hub import ws_hub
from app.utils import canonical_json, new_id, now_cst, to_iso8601

ws_router = APIRouter(tags=["WebSocket"])


@ws_router.websocket("/ws/events")
async def websocket_events_endpoint(
    websocket: WebSocket,
    client_id: str | None = Query(default=None),
) -> None:
    cid = client_id or new_id("wsc")
    await ws_hub.connect(cid, websocket, broker_mode=kafka_bus.mode)
    try:
        while True:
            raw = await websocket.receive_text()
            msg_type = raw.strip().upper()
            try:
                parsed = json.loads(raw)
                if isinstance(parsed, dict):
                    msg_type = str(parsed.get("type") or parsed.get("event_type") or "").upper()
            except Exception:
                pass

            if msg_type == "PING":
                pong = {
                    "event_type": "PONG",
                    "timestamp": to_iso8601(now_cst()),
                    "payload": {"client_id": cid},
                }
                await websocket.send_text(canonical_json(pong))
    except WebSocketDisconnect:
        await ws_hub.disconnect(cid)
    except Exception:
        await ws_hub.disconnect(cid)
