"""XXL-Job 2.4.1 Built-in Python Executor (/xxl-job-executor/*) + APScheduler Dual-Insurance."""

from __future__ import annotations

import asyncio
import json
import logging
from collections import deque
from datetime import timezone
from typing import Any

import httpx
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from fastapi import APIRouter, Header, Request
from pydantic import AliasChoices, BaseModel, ConfigDict, Field
from sqlalchemy import select

from app.config import settings
from app.core.orchestrator import _update_approval_cards_in_chat, execute_monitor_probe
from app.core.reconciler import reconcile_unknown_outcome_task
from app.core.sentinel import record_audit_log
from app.core.state_machine import transition_task_atomic
from app.database import db_manager
from app.infra.redis_store import redis_store
from app.infra.ws_hub import ws_hub
from app.models.entities import Approval, ScheduledMonitor, Task
from app.schemas.contracts import serialize_approval
from app.utils import TZ_CST, now_cst, to_iso8601

logger = logging.getLogger("runa.xxl_executor")

xxl_router = APIRouter(prefix="/xxl-job-executor", tags=["XXL-Job Executor"])


class IdleBeatParam(BaseModel):
    model_config = ConfigDict(extra="ignore")
    jobId: int


class TriggerParam(BaseModel):
    model_config = ConfigDict(extra="ignore")

    jobId: int
    executorHandler: str
    executorParams: str | None = ""
    executorBlockStrategy: str = "SERIAL_EXECUTION"
    executorTimeout: int = 120
    logId: int = 1
    logDateTime: int = 0
    glueType: str = "BEAN"
    broadcastIndex: int = 0
    broadcastTotal: int = 1


class KillParam(BaseModel):
    model_config = ConfigDict(extra="ignore")
    jobId: int


class LogParam(BaseModel):
    model_config = ConfigDict(extra="ignore")

    logDateTim: int = Field(
        default=0, validation_alias=AliasChoices("logDateTim", "logDateTime")
    )
    logId: int
    fromLineNum: int = 1


class XXLJobExecutorRuntime:
    """Manages XXL-Job registration, task threads, ring-buffer logs, callbacks & APScheduler standby."""

    def __init__(self) -> None:
        self.xxl_registered: bool = False
        self.admin_reachable: bool = False
        self._running_jobs: dict[int, asyncio.Task[Any]] = {}
        self._logs: dict[int, list[str]] = {}
        self._log_finished: dict[int, bool] = {}
        self._log_order: deque[int] = deque(maxlen=500)
        self._registry_task: asyncio.Task[Any] | None = None
        self._scheduler: AsyncIOScheduler | None = None
        self.callback_history: deque[dict[str, Any]] = deque(maxlen=100)

    def _append_log(self, log_id: int, line: str) -> None:
        if log_id not in self._logs:
            self._logs[log_id] = []
            self._log_order.append(log_id)
            while len(self._logs) > 450 and self._log_order:
                oldest = self._log_order.popleft()
                self._logs.pop(oldest, None)
                self._log_finished.pop(oldest, None)
        ts = to_iso8601(now_cst())
        self._logs[log_id].append(f"[{ts}] {line}")

    async def register_once(self) -> bool:
        url = f"{settings.xxl_job_admin_url.rstrip('/')}/api/registry"
        payload = {
            "registryGroup": "EXECUTOR",
            "registryKey": settings.xxl_job_app_name,
            "registryValue": settings.xxl_job_executor_url,
        }
        try:
            async with httpx.AsyncClient(timeout=2.0) as client:
                resp = await client.post(
                    url,
                    headers={"XXL-JOB-ACCESS-TOKEN": settings.xxl_job_access_token},
                    json=payload,
                )
                data = resp.json()
                ok = resp.status_code == 200 and data.get("code") == 200
                self.xxl_registered = ok
                self.admin_reachable = resp.status_code == 200
                return ok
        except Exception as exc:
            logger.debug("XXL-Job Admin registry probe skipped/failed: %s", exc)
            self.xxl_registered = False
            self.admin_reachable = False
            return False

    async def deregister_once(self) -> None:
        if not self.xxl_registered:
            return
        url = f"{settings.xxl_job_admin_url.rstrip('/')}/api/registryRemove"
        payload = {
            "registryGroup": "EXECUTOR",
            "registryKey": settings.xxl_job_app_name,
            "registryValue": settings.xxl_job_executor_url,
        }
        try:
            async with httpx.AsyncClient(timeout=1.5) as client:
                await client.post(
                    url,
                    headers={"XXL-JOB-ACCESS-TOKEN": settings.xxl_job_access_token},
                    json=payload,
                )
        except Exception:
            pass
        self.xxl_registered = False

    async def _registry_loop(self) -> None:
        while True:
            await self.register_once()
            await asyncio.sleep(25)

    async def start(self, enable_background_loops: bool = True) -> None:
        await self.register_once()
        if not enable_background_loops:
            return

        self._registry_task = asyncio.create_task(self._registry_loop())
        scheduler = AsyncIOScheduler(timezone="Asia/Shanghai")
        scheduler.add_job(
            self._apscheduler_standby_tick,
            "interval",
            minutes=1,
            args=["expired_approval_recycler", 150],
            id="standby_expired_approval_recycler",
            replace_existing=True,
        )
        scheduler.add_job(
            self._apscheduler_standby_tick,
            "interval",
            minutes=2,
            args=["unknown_outcome_reconciler", 300],
            id="standby_unknown_outcome_reconciler",
            replace_existing=True,
        )
        scheduler.add_job(
            self._apscheduler_standby_tick,
            "interval",
            minutes=5,
            args=["low_price_ticket_monitor", 750],
            id="standby_low_price_ticket_monitor",
            replace_existing=True,
        )
        scheduler.start()
        self._scheduler = scheduler

    async def stop(self) -> None:
        if self._scheduler is not None:
            try:
                self._scheduler.shutdown(wait=False)
            except Exception:
                pass
            self._scheduler = None
        if self._registry_task is not None:
            self._registry_task.cancel()
            self._registry_task = None
        for task in list(self._running_jobs.values()):
            task.cancel()
        self._running_jobs.clear()
        await self.deregister_once()

    async def _apscheduler_standby_tick(self, handler_name: str, _lease_ttl: int) -> None:
        lease = await redis_store.get(f"runa:scheduler:lease:{handler_name}")
        if lease is not None:
            # XXL-Job Admin is actively scheduling this handler -> yield cleanly
            return
        await self.execute_handler_direct(handler_name, params_raw="")

    async def execute_handler_direct(self, handler_name: str, params_raw: str = "") -> str:
        """Execute one of the 3 built-in scheduled handlers against the live DB."""
        params: dict[str, Any] = {}
        if params_raw and params_raw.strip():
            try:
                parsed = json.loads(params_raw)
                if isinstance(parsed, dict):
                    params = parsed
            except Exception:
                params = {"raw": params_raw}

        if handler_name in ("low_price_ticket_monitor", "runaQuoteWatchJobHandler"):
            return await self._handle_low_price_monitor(params)
        if handler_name == "scheduled_reminder":
            return await self._handle_scheduled_reminders()
        if handler_name == "expired_approval_recycler":
            return await self._handle_expired_approval_recycler()
        if handler_name == "unknown_outcome_reconciler":
            return await self._handle_unknown_outcome_reconciler()
        raise ValueError(f"Unknown XXL-Job executorHandler: {handler_name}")

    async def _handle_low_price_monitor(self, params: dict[str, Any]) -> str:
        trigger_drop = bool(params.get("trigger_flash_drop", False))
        with db_manager.session_scope() as db:
            monitors = list(
                db.scalars(
                    select(ScheduledMonitor).where(
                        ScheduledMonitor.status == "ACTIVE",
                        ScheduledMonitor.monitor_type != "REMINDER",
                        ScheduledMonitor.xxl_handler != "scheduled_reminder",
                    )
                ).all()
            )
            hits = 0
            details: list[str] = []
            for mon in monitors:
                res = await execute_monitor_probe(
                    db, monitor=mon, trigger_flash_drop=trigger_drop
                )
                if res["alert_triggered"]:
                    hits += 1
                obs = res["observed_lowest_price_cny"]
                obs_label = f"¥{obs}" if obs is not None else "暂无公开报价"
                details.append(
                    f"{mon.name}: {obs_label} ({'命中预警' if res['alert_triggered'] else '未达阈值'})"
                )
            return (
                f"[low_price_ticket_monitor] 扫描 {len(monitors)} 个活跃低价/余票监控项，命中提醒 {hits} 项。"
                + (" | " + "；".join(details) if details else "")
            )

    async def _handle_scheduled_reminders(self) -> str:
        with db_manager.session_scope() as db:
            reminders = list(
                db.scalars(
                    select(ScheduledMonitor).where(
                        ScheduledMonitor.status == "ACTIVE",
                        ScheduledMonitor.monitor_type == "REMINDER",
                    )
                ).all()
            )
            sent = 0
            for mon in reminders:
                res = await execute_monitor_probe(
                    db, monitor=mon, trigger_flash_drop=False
                )
                if res["alert_triggered"]:
                    sent += 1
            return f"[scheduled_reminder] 执行 {len(reminders)} 个活跃定时提醒，已推送 {sent} 条。"

    async def _handle_expired_approval_recycler(self) -> str:
        ts = now_cst()
        recycled = 0
        with db_manager.session_scope() as db:
            pending_list = list(
                db.scalars(select(Approval).where(Approval.status == "PENDING")).all()
            )
            for apr in pending_list:
                exp = (
                    apr.expires_at.replace(tzinfo=timezone.utc).astimezone(TZ_CST)
                    if apr.expires_at.tzinfo is None
                    else apr.expires_at.astimezone(TZ_CST)
                )
                if exp < ts:
                    apr.status = "EXPIRED"
                    apr.decided_at = ts
                    _update_approval_cards_in_chat(
                        db, approval_id=apr.id, new_status="EXPIRED"
                    )
                    if apr.one_time_token:
                        await redis_store.delete(
                            f"runa:approval:token:{apr.one_time_token}"
                        )
                    task = db.get(Task, apr.task_id)
                    if task is not None and task.status == "WAITING_APPROVAL":
                        prev = transition_task_atomic(db, task, "CANCELLED")
                        await ws_hub.broadcast(
                            "TASK_STATE_CHANGED",
                            {
                                "task_id": task.id,
                                "previous_status": prev,
                                "current_status": "CANCELLED",
                            },
                        )
                    record_audit_log(
                        db,
                        actor="XXL_JOB",
                        event_type="APPROVAL_DECIDED",
                        decision="BLOCK",
                        severity="WARN",
                        task_id=apr.task_id,
                        target_resource=f"approval://{apr.id}",
                        payload={"reason": "APPROVAL_TTL_EXPIRED"},
                    )
                    await ws_hub.broadcast("APPROVAL_DECIDED", serialize_approval(apr))
                    recycled += 1
        return f"[expired_approval_recycler] 回收超时过期审批单 {recycled} 笔。"

    async def _handle_unknown_outcome_reconciler(self) -> str:
        reconciled_count = 0
        with db_manager.session_scope() as db:
            unknown_tasks = list(
                db.scalars(
                    select(Task).where(Task.status == "UNKNOWN_OUTCOME")
                ).all()
            )
            for task in unknown_tasks:
                await reconcile_unknown_outcome_task(
                    db, task=task, simulate_upstream_outcome="AUTO"
                )
                reconciled_count += 1
        return f"[unknown_outcome_reconciler] 自动先查后试对账收敛任务 {reconciled_count} 笔（零重单）。"

    async def trigger_async_job(self, param: TriggerParam) -> dict[str, Any]:
        handler = param.executorHandler
        if handler not in (
            "low_price_ticket_monitor",
            "runaQuoteWatchJobHandler",
            "expired_approval_recycler",
            "unknown_outcome_reconciler",
        ):
            return {"code": 500, "msg": f"executorHandler [{handler}] not found."}

        existing = self._running_jobs.get(param.jobId)
        if existing is not None and not existing.done():
            if param.executorBlockStrategy == "DISCARD_LATER":
                return {"code": 500, "msg": "block strategy effect：DISCARD_LATER"}
            if param.executorBlockStrategy == "COVER_EARLY":
                existing.cancel()

        await redis_store.set_ex(
            f"runa:scheduler:lease:{handler}", str(param.logId), 600
        )
        self._log_finished[param.logId] = False
        self._append_log(
            param.logId,
            f"XXL-Job trigger received: jobId={param.jobId}, handler={handler}, params={param.executorParams}",
        )

        async def _runner() -> None:
            handle_code = 200
            try:
                msg = await asyncio.wait_for(
                    self.execute_handler_direct(handler, param.executorParams or ""),
                    timeout=max(5, param.executorTimeout or 120),
                )
                self._append_log(param.logId, f"Execution succeeded: {msg}")
            except Exception as exc:
                handle_code = 500
                msg = f"Execution failed: {exc}"
                self._append_log(param.logId, msg)
            finally:
                self._log_finished[param.logId] = True
                self._running_jobs.pop(param.jobId, None)

            # Strictly serialize "logDateTim" (without 'e') per XXL-Job 2.4.1 HandleCallbackParam!
            callback_body = [
                {
                    "logId": param.logId,
                    "logDateTim": param.logDateTime,
                    "handleCode": handle_code,
                    "handleMsg": msg,
                }
            ]
            self.callback_history.append(callback_body[0])
            cb_url = f"{settings.xxl_job_admin_url.rstrip('/')}/api/callback"
            try:
                async with httpx.AsyncClient(timeout=2.5) as client:
                    await client.post(
                        cb_url,
                        headers={"XXL-JOB-ACCESS-TOKEN": settings.xxl_job_access_token},
                        json=callback_body,
                    )
            except Exception as cb_exc:
                logger.debug("XXL-Job callback post notice: %s", cb_exc)

        bg_task = asyncio.create_task(_runner())
        self._running_jobs[param.jobId] = bg_task
        return {"code": 200, "msg": None}

    def kill_job(self, job_id: int) -> dict[str, Any]:
        running = self._running_jobs.pop(job_id, None)
        if running is not None and not running.done():
            running.cancel()
        return {"code": 200, "msg": None}

    def read_log(self, log_id: int, from_line: int) -> dict[str, Any]:
        lines = self._logs.get(log_id, [])
        start_idx = max(0, from_line - 1)
        sliced = lines[start_idx:]
        to_line = start_idx + len(sliced) if sliced else from_line
        content = "\n".join(sliced)
        is_end = self._log_finished.get(log_id, True)
        return {
            "code": 200,
            "msg": None,
            "content": {
                "fromLineNum": from_line,
                "toLineNum": max(from_line, to_line),
                "logContent": content,
                "isEnd": is_end,
            },
        }

    def is_job_running(self, job_id: int) -> bool:
        t = self._running_jobs.get(job_id)
        return t is not None and not t.done()


xxl_runtime = XXLJobExecutorRuntime()


def _verify_xxl_token(token: str | None) -> dict[str, Any] | None:
    expected = settings.xxl_job_access_token
    if expected and token != expected:
        return {"code": 500, "msg": "The access token is wrong."}
    return None


@xxl_router.post("/beat")
async def xxl_beat(
    xxl_token: str | None = Header(default=None, alias="XXL-JOB-ACCESS-TOKEN"),
) -> dict[str, Any]:
    err = _verify_xxl_token(xxl_token)
    if err:
        return err
    return {"code": 200, "msg": None}


@xxl_router.post("/idleBeat")
async def xxl_idle_beat(
    param: IdleBeatParam,
    xxl_token: str | None = Header(default=None, alias="XXL-JOB-ACCESS-TOKEN"),
) -> dict[str, Any]:
    err = _verify_xxl_token(xxl_token)
    if err:
        return err
    if xxl_runtime.is_job_running(param.jobId):
        return {"code": 500, "msg": "job thread is running."}
    return {"code": 200, "msg": None}


@xxl_router.post("/run")
async def xxl_run(
    param: TriggerParam,
    xxl_token: str | None = Header(default=None, alias="XXL-JOB-ACCESS-TOKEN"),
) -> dict[str, Any]:
    err = _verify_xxl_token(xxl_token)
    if err:
        return err
    return await xxl_runtime.trigger_async_job(param)


@xxl_router.post("/kill")
async def xxl_kill(
    param: KillParam,
    xxl_token: str | None = Header(default=None, alias="XXL-JOB-ACCESS-TOKEN"),
) -> dict[str, Any]:
    err = _verify_xxl_token(xxl_token)
    if err:
        return err
    return xxl_runtime.kill_job(param.jobId)


@xxl_router.post("/log")
async def xxl_log(
    request: Request,
    xxl_token: str | None = Header(default=None, alias="XXL-JOB-ACCESS-TOKEN"),
) -> dict[str, Any]:
    err = _verify_xxl_token(xxl_token)
    if err:
        return err
    body = await request.json()
    param = LogParam.model_validate(body)
    return xxl_runtime.read_log(param.logId, param.fromLineNum)
