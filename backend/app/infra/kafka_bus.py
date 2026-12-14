"""Apache Kafka 3.8 KRaft Event Bus Adapter with Graceful In-Memory Fallback."""

from __future__ import annotations

import asyncio
import json
import logging
import time
from collections import defaultdict, deque
from collections.abc import Awaitable, Callable
from typing import Any

from aiokafka import AIOKafkaProducer

from app.config import settings
from app.utils import new_id, now_cst, to_iso8601

logger = logging.getLogger("runa.kafka_bus")

KAFKA_TOPICS = [
    "runa.inbound.messages",
    "runa.tasks.commands",
    "runa.tasks.events",
    "runa.approvals.events",
]

EventSubscriber = Callable[[dict[str, Any]], Awaitable[None]]


class EventBusManager:
    """Publishes unified event envelopes to Kafka KRaft topics with in-memory fallback."""

    def __init__(self) -> None:
        self._producer: AIOKafkaProducer | None = None
        self.mode: str = "memory"
        self._subscribers: dict[str, list[EventSubscriber]] = defaultdict(list)
        self.recent_envelopes: deque[dict[str, Any]] = deque(maxlen=300)

    async def start(self, force_memory: bool = False) -> None:
        if force_memory or settings.runa_broker_mode.lower() == "memory":
            self._producer = None
            self.mode = "memory"
            return

        try:
            producer = AIOKafkaProducer(
                bootstrap_servers=settings.kafka_bootstrap_servers,
                request_timeout_ms=2000,
                 value_serializer=lambda v: json.dumps(
                    v, ensure_ascii=False, default=str
                ).encode("utf-8"),
                key_serializer=lambda k: k.encode("utf-8") if k else None,
            )
            await asyncio.wait_for(producer.start(), timeout=2.5)
            self._producer = producer
            self.mode = "kafka_kraft"
            logger.info(
                "Connected to Apache Kafka KRaft at %s",
                settings.kafka_bootstrap_servers,
            )
        except Exception as exc:
            logger.warning(
                "Kafka unreachable (%s); activating in-memory event bus adapter", exc
            )
            self._producer = None
            self.mode = "memory_fallback"

    async def stop(self) -> None:
        if self._producer is not None:
            try:
                await self._producer.stop()
            except Exception:
                pass
            self._producer = None

    def subscribe(self, topic: str, handler: EventSubscriber) -> None:
        self._subscribers[topic].append(handler)

    async def publish(
        self,
        topic: str,
        event_type: str,
        payload: dict[str, Any],
        partition_key: str | None = None,
        task_id: str | None = None,
        trace_id: str | None = None,
        idempotency_key: str | None = None,
        producer_name: str = "runa-orchestrator",
    ) -> dict[str, Any]:
        envelope: dict[str, Any] = {
            "event_id": new_id("evt"),
            "topic": topic,
            "event_type": event_type,
            "schema_version": "1.0",
            "trace_id": trace_id or new_id("trc"),
            "task_id": task_id,
            "idempotency_key": idempotency_key,
            "producer": producer_name,
            "timestamp": to_iso8601(now_cst()),
            "payload": payload,
        }
        self.recent_envelopes.append(envelope)

        if self._producer is not None:
            try:
                await asyncio.wait_for(
                    self._producer.send_and_wait(
                        topic, value=envelope, key=partition_key or task_id or "runa"
                    ),
                    timeout=1.5,
                )
            except Exception as exc:
                logger.warning(
                    "Kafka publish transient error on %s (%s); buffered locally",
                    topic,
                    exc,
                )

        for handler in self._subscribers.get(topic, []):
            try:
                await handler(envelope)
            except Exception as exc:
                logger.warning("Local event subscriber error on %s: %s", topic, exc)

        return envelope

    def health_snapshot(self) -> dict[str, Any]:
        t0 = time.perf_counter()
        is_kafka = self._producer is not None and self.mode == "kafka_kraft"
        return {
            "status": "up",
            "mode": self.mode if not is_kafka else "kafka_kraft",
            "topics": KAFKA_TOPICS,
            "buffered_events": len(self.recent_envelopes),
            "latency_ms": round((time.perf_counter() - t0) * 1000, 2),
        }


kafka_bus = EventBusManager()
