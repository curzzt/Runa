"""FastAPI WebSocket Event Hub (/ws/events) for real-time dual-end synchronization."""

from __future__ import annotations

import asyncio
import json
import logging
from collections import deque
from typing import Any

from fastapi import WebSocket

from app.utils import canonical_json, now_cst, to_iso8601

logger = logging.getLogger("runa.ws_hub")


class WebSocketHub:
    """Manages connected WebSocket clients and broadcasts structured events."""

    def __init__(self) -> None:
        self._connections: dict[str, WebSocket] = {}
        self._lock = asyncio.Lock()
        self.recent_events: deque[dict[str, Any]] = deque(maxlen=200)

    async def connect(self, client_id: str, websocket: WebSocket, broker_mode: str) -> None:
        await websocket.accept()
        async with self._lock:
            self._connections[client_id] = websocket
        handshake = {
            "event_type": "WS_CONNECTED",
            "timestamp": to_iso8601(now_cst()),
            "payload": {
                "client_id": client_id,
                "broker_mode": broker_mode,
            },
        }
        await websocket.send_text(canonical_json(handshake))

    async def disconnect(self, client_id: str) -> None:
        async with self._lock:
            self._connections.pop(client_id, None)

    async def broadcast(self, event_type: str, payload: dict[str, Any]) -> dict[str, Any]:
        envelope = {
            "event_type": event_type,
            "timestamp": to_iso8601(now_cst()),
            "payload": payload,
        }
        self.recent_events.append(envelope)
        serialized = json.dumps(envelope, ensure_ascii=False, default=str)

        async with self._lock:
            targets = list(self._connections.items())

        stale_clients: list[str] = []
        for cid, ws in targets:
            try:
                await ws.send_text(serialized)
            except Exception:
                stale_clients.append(cid)

        if stale_clients:
            async with self._lock:
                for cid in stale_clients:
                    self._connections.pop(cid, None)

        return envelope

    @property
    def active_count(self) -> int:
        return len(self._connections)


ws_hub = WebSocketHub()
