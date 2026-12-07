from fastapi import APIRouter

from app.api.agents import router as agents_router
from app.api.auth import router as auth_router
from app.api.blackboard import router as blackboard_router
from app.api.bridge_ws import router as bridge_ws_router
from app.api.devices import router as devices_router
from app.api.devices import sessions_router
from app.api.schedules import router as schedules_router
from app.api.skills import router as skills_router
from app.api.usage import router as usage_router
from app.api.workspaces import router as workspaces_router

api_router = APIRouter(prefix="/api/v1")
api_router.include_router(auth_router)
api_router.include_router(bridge_ws_router)
api_router.include_router(devices_router)
api_router.include_router(sessions_router)
api_router.include_router(workspaces_router)
api_router.include_router(agents_router)
api_router.include_router(blackboard_router)
api_router.include_router(skills_router)
api_router.include_router(schedules_router)
api_router.include_router(usage_router)


@api_router.get("/health", tags=["system"])
async def health():
    return {"status": "ok", "service": "bee-work-server"}
