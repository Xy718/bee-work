from fastapi import APIRouter

from app.api.agents import router as agents_router
from app.api.auth import router as auth_router
from app.api.bridge_ws import router as bridge_ws_router
from app.api.devices import router as devices_router
from app.api.workspaces import router as workspaces_router

api_router = APIRouter(prefix="/api/v1")
api_router.include_router(auth_router)
api_router.include_router(bridge_ws_router)
api_router.include_router(devices_router)
api_router.include_router(workspaces_router)
api_router.include_router(agents_router)


@api_router.get("/health", tags=["system"])
async def health():
    return {"status": "ok", "service": "bee-work-server"}
