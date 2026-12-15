"""Master API v1 Router aggregating all Runa REST sub-routers."""

from fastapi import APIRouter

from app.api.v1 import (
    accounts,
    approvals,
    monitors,
    muse,
    nodes,
    quotes,
    security,
    skills,
    system,
    tasks,
    wechat,
)

api_v1_router = APIRouter(prefix="/api/v1")
api_v1_router.include_router(accounts.router)
api_v1_router.include_router(muse.router)
api_v1_router.include_router(system.router)
api_v1_router.include_router(wechat.router)
api_v1_router.include_router(tasks.router)
api_v1_router.include_router(approvals.router)
api_v1_router.include_router(quotes.router)
api_v1_router.include_router(nodes.router)
api_v1_router.include_router(skills.router)
api_v1_router.include_router(monitors.router)
api_v1_router.include_router(security.router)
