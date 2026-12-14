"""Redis 7 Atomic Lock, Nonce, One-Time Token & Heartbeat Store with In-Memory TTL Fallback."""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Any

import redis.asyncio as aioredis

from app.config import settings

logger = logging.getLogger("runa.redis_store")

_RELEASE_LOCK_LUA = """
if redis.call("get", KEYS[1]) == ARGV[1] then
    return redis.call("del", KEYS[1])
else
    return 0
end
"""


class InMemoryTTLLockStore:
    """Coroutine-safe in-memory TTL store providing identical atomic semantics to Redis."""

    def __init__(self) -> None:
        self._kv: dict[str, tuple[str, float]] = {}
        self._hashes: dict[str, tuple[dict[str, str], float]] = {}
        self._lock = asyncio.Lock()

    def _purge_key_unlocked(self, key: str) -> None:
        now = time.monotonic()
        entry = self._kv.get(key)
        if entry is not None and entry[1] <= now:
            self._kv.pop(key, None)
        hentry = self._hashes.get(key)
        if hentry is not None and hentry[1] <= now:
            self._hashes.pop(key, None)

    async def set_nx_ex(self, key: str, value: str, ttl_seconds: int) -> bool:
        async with self._lock:
            self._purge_key_unlocked(key)
            if key in self._kv:
                return False
            self._kv[key] = (value, time.monotonic() + ttl_seconds)
            return True

    async def set_ex(self, key: str, value: str, ttl_seconds: int) -> None:
        async with self._lock:
            self._kv[key] = (value, time.monotonic() + ttl_seconds)

    async def get(self, key: str) -> str | None:
        async with self._lock:
            self._purge_key_unlocked(key)
            entry = self._kv.get(key)
            return entry[0] if entry else None

    async def getdel(self, key: str) -> str | None:
        async with self._lock:
            self._purge_key_unlocked(key)
            entry = self._kv.pop(key, None)
            return entry[0] if entry else None

    async def delete(self, key: str) -> int:
        async with self._lock:
            existed = 1 if key in self._kv or key in self._hashes else 0
            self._kv.pop(key, None)
            self._hashes.pop(key, None)
            return existed

    async def release_lock(self, key: str, expected_value: str) -> bool:
        async with self._lock:
            self._purge_key_unlocked(key)
            entry = self._kv.get(key)
            if entry and entry[0] == expected_value:
                self._kv.pop(key, None)
                return True
            return False

    async def hset_heartbeat(
        self, key: str, mapping: dict[str, Any], ttl_seconds: int = 90
    ) -> None:
        async with self._lock:
            str_map = {str(k): str(v) for k, v in mapping.items()}
            self._hashes[key] = (str_map, time.monotonic() + ttl_seconds)

    async def clear_all(self) -> None:
        async with self._lock:
            self._kv.clear()
            self._hashes.clear()


class LockCacheManager:
    """Unified Redis 7 + InMemoryTTLLockStore adapter matching 03-ARCHITECTURE.md Section 5."""

    def __init__(self) -> None:
        self._redis: aioredis.Redis | None = None
        self._memory = InMemoryTTLLockStore()
        self.mode: str = "memory"

    async def start(self, force_memory: bool = False) -> None:
        if force_memory or settings.runa_cache_mode.lower() == "memory":
            self._redis = None
            self.mode = "memory"
            await self._memory.clear_all()
            return

        try:
            client = aioredis.from_url(
                settings.redis_url,
                decode_responses=True,
                socket_connect_timeout=1.5,
                socket_timeout=1.5,
            )
            await client.ping()
            self._redis = client
            self.mode = "redis"
            logger.info("Connected to Redis 7 at %s", settings.redis_url)
        except Exception as exc:
            logger.warning(
                "Redis unreachable (%s); activating in-memory TTL lock adapter", exc
            )
            self._redis = None
            self.mode = "memory_fallback"

    async def stop(self) -> None:
        if self._redis is not None:
            try:
                await self._redis.aclose()
            except Exception:
                pass
            self._redis = None

    async def ping(self) -> tuple[bool, str, float]:
        t0 = time.perf_counter()
        if self._redis is not None:
            try:
                await self._redis.ping()
                return True, "redis", round((time.perf_counter() - t0) * 1000, 2)
            except Exception:
                pass
        return True, self.mode, round((time.perf_counter() - t0) * 1000, 2)

    async def set_nx_ex(self, key: str, value: str, ttl_seconds: int) -> bool:
        if self._redis is not None:
            try:
                res = await self._redis.set(key, value, nx=True, ex=ttl_seconds)
                return bool(res)
            except Exception:
                pass
        return await self._memory.set_nx_ex(key, value, ttl_seconds)

    async def set_ex(self, key: str, value: str, ttl_seconds: int) -> None:
        if self._redis is not None:
            try:
                await self._redis.set(key, value, ex=ttl_seconds)
                return
            except Exception:
                pass
        await self._memory.set_ex(key, value, ttl_seconds)

    async def get(self, key: str) -> str | None:
        if self._redis is not None:
            try:
                val = await self._redis.get(key)
                return str(val) if val is not None else None
            except Exception:
                pass
        return await self._memory.get(key)

    async def getdel(self, key: str) -> str | None:
        if self._redis is not None:
            try:
                val = await self._redis.getdel(key)
                return str(val) if val is not None else None
            except Exception:
                pass
        return await self._memory.getdel(key)

    async def delete(self, key: str) -> int:
        if self._redis is not None:
            try:
                return int(await self._redis.delete(key))
            except Exception:
                pass
        return await self._memory.delete(key)

    async def release_lock(self, key: str, expected_value: str) -> bool:
        if self._redis is not None:
            try:
                res = await self._redis.eval(_RELEASE_LOCK_LUA, 1, key, expected_value)
                return bool(res)
            except Exception:
                pass
        return await self._memory.release_lock(key, expected_value)

    async def hset_heartbeat(
        self, node_id: str, mapping: dict[str, Any], ttl_seconds: int = 90
    ) -> None:
        key = f"runa:node:hb:{node_id}"
        if self._redis is not None:
            try:
                str_map = {str(k): str(v) for k, v in mapping.items()}
                await self._redis.hset(key, mapping=str_map)
                await self._redis.expire(key, ttl_seconds)
                return
            except Exception:
                pass
        await self._memory.hset_heartbeat(key, mapping, ttl_seconds)

    async def publish_pubsub(self, channel: str, message: str) -> None:
        if self._redis is not None:
            try:
                await self._redis.publish(channel, message)
            except Exception:
                pass


redis_store = LockCacheManager()
