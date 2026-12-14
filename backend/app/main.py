"""FastAPI Application Entrypoint, Lifespan Orchestration, CORS & Unified Error Handling."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.v1.router import api_v1_router
from app.api.ws import ws_router
from app.database import db_manager
from app.infra.kafka_bus import kafka_bus
from app.infra.redis_store import redis_store
from app.infra.xxl_executor import xxl_router, xxl_runtime
from app.schemas.contracts import RunaAPIError

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
)
logger = logging.getLogger("runa.main")


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """Initialize DB tables + seed data, Redis 7, Kafka KRaft, and XXL-Job Python Executor."""
    db_manager.ensure_ready_and_seed()
    await redis_store.start()
    await kafka_bus.start()
    await xxl_runtime.start(enable_background_loops=True)
    logger.info(
        "Runa Agent OS started (DB=%s, Cache=%s, Broker=%s, XXL_Registered=%s)",
        db_manager.engine_kind,
        redis_store.mode,
        kafka_bus.mode,
        xxl_runtime.xxl_registered,
    )
    try:
        yield
    finally:
        await xxl_runtime.stop()
        await kafka_bus.stop()
        await redis_store.stop()
        logger.info("Runa Agent OS shut down cleanly")


app = FastAPI(
    title="Runa Personal Execution AI Agent OS",
    description="Goal-driven personal execution AI Agent OS for WeChat & Chinese Internet Ecosystem",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(RunaAPIError)
async def handle_runa_api_error(_request: Request, exc: RunaAPIError) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status_code,
        content={
            "detail": exc.message,
            "error": {
                "code": exc.code,
                "message": exc.message,
                "trace_id": exc.trace_id,
                "details": exc.details,
            },
        },
    )


@app.get("/")
async def root() -> dict[str, Any]:
    return {
        "service": "runa-agent-os",
        "version": "1.0.0",
        "docs": "/docs",
        "health": "/api/v1/system/health",
    }


app.include_router(api_v1_router)
app.include_router(ws_router)
app.include_router(xxl_router)
