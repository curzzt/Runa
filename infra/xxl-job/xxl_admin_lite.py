"""
Lightweight XXL-Job v2.4.1 Admin Protocol-Compatible Server (backed by MariaDB xxl_job schema).
Used automatically when Docker Hub xuxueli/xxl-job-admin image pull is rate-limited or in lightweight local deployments.
Implements official XXL-Job v2.4.1 Admin REST endpoints:
  - GET  /xxl-job-admin/toLogin
  - POST /xxl-job-admin/api/registry
  - POST /xxl-job-admin/api/registryRemove
  - POST /xxl-job-admin/api/callback
  - GET  /xxl-job-admin/api/jobs
  - POST /xxl-job-admin/api/trigger
Plus background cron schedule loop dispatching POST {executor_address}/run with XXL-JOB-ACCESS-TOKEN.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import time
from datetime import datetime
from typing import Any

import httpx
import pymysql
import pymysql.cursors
from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import HTMLResponse

logging.basicConfig(level=logging.INFO, format="%(asctime)s [xxl-admin] %(levelname)s %(message)s")
logger = logging.getLogger("xxl-admin")

DB_HOST = os.getenv("XXL_DB_HOST", "127.0.0.1")
DB_PORT = int(os.getenv("XXL_DB_PORT", "3306"))
DB_USER = os.getenv("XXL_DB_USER", "xxl_job")
DB_PASS = os.getenv("XXL_DB_PASSWORD", "xxl_job_secret")
DB_NAME = os.getenv("XXL_DB_NAME", "xxl_job")
ACCESS_TOKEN = os.getenv("XXL_JOB_ACCESS_TOKEN", "runa_xxl_token")


def get_conn() -> pymysql.connections.Connection:
    return pymysql.connect(
        host=DB_HOST,
        port=DB_PORT,
        user=DB_USER,
        password=DB_PASS,
        database=DB_NAME,
        charset="utf8mb4",
        cursorclass=pymysql.cursors.DictCursor,
        autocommit=True,
    )


def verify_token(token: str | None) -> None:
    if ACCESS_TOKEN and token != ACCESS_TOKEN:
        raise HTTPException(status_code=403, detail={"code": 500, "msg": "The access token is wrong."})


def normalize_executor_url(addr: str) -> str:
    cleaned = addr.strip().rstrip("/")
    # When running on same Linux host, translate host.docker.internal -> 127.0.0.1
    if "host.docker.internal" in cleaned:
        cleaned = cleaned.replace("host.docker.internal", "127.0.0.1")
    return cleaned


async def dispatch_job(job: dict[str, Any], executor_param_override: str | None = None) -> dict[str, Any]:
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute("SELECT * FROM xxl_job_group WHERE id = %s", (job["job_group"],))
        group = cur.fetchone()
        address_list: list[str] = []
        if group and group.get("address_list"):
            address_list = [a for a in str(group["address_list"]).split(",") if a.strip()]
        if not address_list:
            cur.execute(
                "SELECT registry_value FROM xxl_job_registry WHERE registry_group='EXECUTOR' ORDER BY update_time DESC"
            )
            address_list = [r["registry_value"] for r in cur.fetchall()]

        now = datetime.now()
        param = executor_param_override if executor_param_override is not None else (job.get("executor_param") or "")
        if not address_list:
            cur.execute(
                """INSERT INTO xxl_job_log
                   (job_group, job_id, executor_address, executor_handler, executor_param,
                    trigger_time, trigger_code, trigger_msg, handle_code)
                   VALUES (%s, %s, %s, %s, %s, %s, 500, 'No active executor registered', 0)""",
                (job["job_group"], job["id"], None, job["executor_handler"], param, now),
            )
            return {"code": 500, "msg": "No active executor registered"}

        target_addr = normalize_executor_url(address_list[0])
        cur.execute(
            """INSERT INTO xxl_job_log
               (job_group, job_id, executor_address, executor_handler, executor_param,
                trigger_time, trigger_code, trigger_msg, handle_code)
               VALUES (%s, %s, %s, %s, %s, %s, 200, 'Dispatched by XXL-Job Admin', 0)""",
            (job["job_group"], job["id"], target_addr, job["executor_handler"], param, now),
        )
        log_id = cur.lastrowid
        now_ms = int(time.time() * 1000)
        cur.execute(
            "UPDATE xxl_job_info SET trigger_last_time=%s, trigger_next_time=%s WHERE id=%s",
            (now_ms, now_ms + 120_000, job["id"]),
        )

    payload = {
        "jobId": job["id"],
        "executorHandler": job["executor_handler"],
        "executorParams": param,
        "executorBlockStrategy": job.get("executor_block_strategy") or "SERIAL_EXECUTION",
        "executorTimeout": job.get("executor_timeout") or 60,
        "logId": log_id,
        "logDateTime": int(time.time() * 1000),
        "glueType": job.get("glue_type") or "BEAN",
        "glueSource": "",
        "glueUpdatetime": int(time.time() * 1000),
        "broadcastIndex": 0,
        "broadcastTotal": 1,
    }
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(
                f"{target_addr}/run",
                json=payload,
                headers={"XXL-JOB-ACCESS-TOKEN": ACCESS_TOKEN},
            )
            data = resp.json()
            return {"code": data.get("code", 200), "msg": data.get("msg", "ok"), "logId": log_id}
    except Exception as exc:
        logger.warning("Dispatch to %s failed: %s", target_addr, exc)
        with get_conn() as conn, conn.cursor() as cur:
            cur.execute(
                "UPDATE xxl_job_log SET trigger_code=500, trigger_msg=%s WHERE id=%s",
                (str(exc)[:500], log_id),
            )
        return {"code": 500, "msg": str(exc), "logId": log_id}


async def scheduler_loop() -> None:
    await asyncio.sleep(5)
    while True:
        try:
            now_ms = int(time.time() * 1000)
            with get_conn() as conn, conn.cursor() as cur:
                # Refresh active executor addresses onto xxl_job_group
                cur.execute(
                    """SELECT registry_key, GROUP_CONCAT(DISTINCT registry_value) AS addrs
                       FROM xxl_job_registry
                       WHERE registry_group='EXECUTOR' AND update_time >= DATE_SUB(NOW(), INTERVAL 120 SECOND)
                       GROUP BY registry_key"""
                )
                for row in cur.fetchall():
                    cur.execute(
                        "UPDATE xxl_job_group SET address_list=%s, update_time=NOW() WHERE app_name=%s AND address_type=0",
                        (row["addrs"], row["registry_key"]),
                    )
                cur.execute("SELECT * FROM xxl_job_info WHERE trigger_status=1")
                jobs = cur.fetchall()

            for job in jobs:
                # Parse interval from cron (default every 120s for */2, 300s for */5, 60s for *)
                conf = str(job.get("schedule_conf") or "")
                interval_ms = 120_000
                if "*/5" in conf:
                    interval_ms = 300_000
                elif "*/2" in conf:
                    interval_ms = 120_000
                elif "0 * * * *" in conf:
                    interval_ms = 60_000
                last_ms = int(job.get("trigger_last_time") or 0)
                if now_ms - last_ms >= interval_ms:
                    await dispatch_job(job)
        except Exception as exc:
            logger.debug("Scheduler tick error: %s", exc)
        await asyncio.sleep(15)


@contextlib.asynccontextmanager
async def lifespan(_: FastAPI):
    task = asyncio.create_task(scheduler_loop())
    yield
    task.cancel()


app = FastAPI(title="XXL-Job Admin v2.4.1 Protocol Server", lifespan=lifespan)


@app.get("/xxl-job-admin/toLogin", response_class=HTMLResponse)
async def to_login() -> str:
    return "<html><head><title>XXL-JOB Admin v2.4.1 (Runa Protocol Compatible)</title></head><body>XXL-JOB Admin Ready</body></html>"


@app.get("/xxl-job-admin/api/health")
async def health() -> dict[str, Any]:
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute("SELECT COUNT(*) AS cnt FROM xxl_job_info")
        jobs_cnt = cur.fetchone()["cnt"]
        cur.execute("SELECT COUNT(*) AS cnt FROM xxl_job_registry WHERE registry_group='EXECUTOR'")
        exec_cnt = cur.fetchone()["cnt"]
    return {"code": 200, "status": "UP", "jobs": jobs_cnt, "registered_executors": exec_cnt}


@app.post("/xxl-job-admin/api/registry")
async def api_registry(
    request: Request,
    xxl_job_access_token: str | None = Header(default=None, alias="XXL-JOB-ACCESS-TOKEN"),
) -> dict[str, Any]:
    verify_token(xxl_job_access_token)
    body = await request.json()
    group = body.get("registryGroup", "EXECUTOR")
    key = body.get("registryKey", "runa-agent-executor")
    val = normalize_executor_url(body.get("registryValue", ""))
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT id FROM xxl_job_registry WHERE registry_group=%s AND registry_key=%s AND registry_value=%s",
            (group, key, val),
        )
        existing = cur.fetchone()
        if existing:
            cur.execute("UPDATE xxl_job_registry SET update_time=NOW() WHERE id=%s", (existing["id"],))
        else:
            cur.execute(
                "INSERT INTO xxl_job_registry (registry_group, registry_key, registry_value, update_time) VALUES (%s, %s, %s, NOW())",
                (group, key, val),
            )
        cur.execute(
            "UPDATE xxl_job_group SET address_list=%s, update_time=NOW() WHERE app_name=%s AND address_type=0",
            (val, key),
        )
    return {"code": 200, "msg": None}


@app.post("/xxl-job-admin/api/registryRemove")
async def api_registry_remove(
    request: Request,
    xxl_job_access_token: str | None = Header(default=None, alias="XXL-JOB-ACCESS-TOKEN"),
) -> dict[str, Any]:
    verify_token(xxl_job_access_token)
    body = await request.json()
    val = normalize_executor_url(body.get("registryValue", ""))
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute(
            "DELETE FROM xxl_job_registry WHERE registry_group=%s AND registry_key=%s AND registry_value=%s",
            (body.get("registryGroup", "EXECUTOR"), body.get("registryKey", "runa-agent-executor"), val),
        )
    return {"code": 200, "msg": None}


@app.post("/xxl-job-admin/api/callback")
async def api_callback(
    request: Request,
    xxl_job_access_token: str | None = Header(default=None, alias="XXL-JOB-ACCESS-TOKEN"),
) -> dict[str, Any]:
    verify_token(xxl_job_access_token)
    items = await request.json()
    if isinstance(items, dict):
        items = [items]
    with get_conn() as conn, conn.cursor() as cur:
        for item in items:
            log_id = item.get("logId")
            res = item.get("handleResult") or {}
            code = item.get("handleCode") or res.get("code", 200)
            msg = item.get("handleMsg") or res.get("msg", "OK")
            cur.execute(
                "UPDATE xxl_job_log SET handle_time=NOW(), handle_code=%s, handle_msg=%s WHERE id=%s",
                (code, str(msg)[:2000], log_id),
            )
    return {"code": 200, "msg": None}


@app.get("/xxl-job-admin/api/jobs")
async def list_jobs() -> dict[str, Any]:
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute("SELECT * FROM xxl_job_info ORDER BY id ASC")
        jobs = cur.fetchall()
        cur.execute("SELECT * FROM xxl_job_log ORDER BY id DESC LIMIT 20")
        logs = cur.fetchall()
    return {"code": 200, "jobs": jobs, "recent_logs": logs}


@app.post("/xxl-job-admin/api/trigger")
async def manual_trigger(
    request: Request,
    xxl_job_access_token: str | None = Header(default=None, alias="XXL-JOB-ACCESS-TOKEN"),
) -> dict[str, Any]:
    verify_token(xxl_job_access_token)
    body = await request.json()
    job_id = body.get("jobId", 1)
    handler = body.get("executorHandler")
    with get_conn() as conn, conn.cursor() as cur:
        if handler:
            cur.execute("SELECT * FROM xxl_job_info WHERE executor_handler=%s LIMIT 1", (handler,))
        else:
            cur.execute("SELECT * FROM xxl_job_info WHERE id=%s", (job_id,))
        job = cur.fetchone()
    if not job:
        raise HTTPException(status_code=404, detail={"code": 404, "msg": "Job not found"})
    return await dispatch_job(job, executor_param_override=body.get("executorParam"))
