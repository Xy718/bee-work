from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.bridge_hub.hub import bridge_hub
from app.models.agent import AgentProfile
from app.models.workspace import Workspace


async def sync_device_watched_sessions(db: AsyncSession, device_id: str | None) -> bool:
    """将指定设备上当前所有活跃挂载的原生 Session 同步给在线 Bridge 进行增量文件监听。"""
    if not device_id or not bridge_hub.is_online(device_id):
        return False

    stmt = (
        select(AgentProfile)
        .join(Workspace, Workspace.id == AgentProfile.workspace_id)
        .where(
            AgentProfile.device_id == device_id,
            AgentProfile.deleted_at.is_(None),
            Workspace.deleted_at.is_(None),
            AgentProfile.external_session_id.is_not(None),
            AgentProfile.external_session_id != "",
        )
    )
    seats = (await db.execute(stmt)).scalars().all()
    bindings = [
        {
            "agent_profile_id": s.id,
            "workspace_id": s.workspace_id,
            "slug": s.slug,
            "display_name": s.display_name,
            "provider_id": s.provider_id,
            "driver_id": s.driver_id,
            "external_session_id": s.external_session_id,
            "working_dir": s.working_dir,
        }
        for s in seats
    ]
    return await bridge_hub.send_json(
        device_id,
        {
            "type": "session.watch.sync",
            "bindings": bindings,
        },
    )
