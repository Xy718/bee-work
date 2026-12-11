from __future__ import annotations

import asyncio

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.bridge_hub.hub import bridge_hub
from app.core.auth import AuthContext, generate_bridge_token, hash_bridge_token, require_auth
from app.core.database import get_db
from app.models.agent import AgentProfile
from app.models.base import utc_now
from app.models.device import BridgeDevice

router = APIRouter(prefix="/devices", tags=["devices"])
sessions_router = APIRouter(tags=["sessions"])


class CreateDeviceRequest(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    notes: str = Field(default="", max_length=500)


class CreateDeviceDirRequest(BaseModel):
    path: str = Field(min_length=1, max_length=1024)


class RenameWorkerSessionRequest(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    device_id: str | None = None
    provider_id: str = Field(default="", max_length=64)
    external_session_id: str | None = None
    agent_id: str | None = None


def _serialize_device(dev: BridgeDevice) -> dict:
    online = bridge_hub.is_online(dev.id)
    return {
        "id": dev.id,
        "name": dev.name,
        "hostname": dev.hostname,
        "os_type": dev.os_type,
        "arch": dev.arch,
        "bridge_version": dev.bridge_version,
        "status": "online" if online else "offline",
        "last_seen_at": dev.last_seen_at.isoformat() if dev.last_seen_at else None,
        "allowed_roots": dev.allowed_roots or [],
        "providers_report": dev.providers_report or [],
        "notes": dev.notes,
        "created_at": dev.created_at.isoformat() if dev.created_at else None,
    }


@router.get("")
async def list_devices(
    _ctx: AuthContext = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    stmt = select(BridgeDevice).where(BridgeDevice.deleted_at.is_(None)).order_by(BridgeDevice.created_at.desc())
    devices = (await db.execute(stmt)).scalars().all()
    return {"items": [_serialize_device(d) for d in devices]}


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_device(
    payload: CreateDeviceRequest,
    request: Request,
    _ctx: AuthContext = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    existing = (
        await db.execute(
            select(BridgeDevice).where(BridgeDevice.name == payload.name.strip(), BridgeDevice.deleted_at.is_(None))
        )
    ).scalar_one_or_none()
    if existing:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Device name already exists")

    raw_token = generate_bridge_token()
    device = BridgeDevice(
        name=payload.name.strip(),
        token_hash=hash_bridge_token(raw_token),
        status="offline",
        notes=payload.notes.strip(),
    )
    db.add(device)
    await db.commit()
    await db.refresh(device)

    origin = str(request.base_url).rstrip("/")
    pair_command = f"bee-bridge pair --server {origin} --name {device.name} --token {raw_token}"
    return {
        "device": _serialize_device(device),
        "bridge_token": raw_token,
        "pair_command": pair_command,
    }


@router.get("/{device_id}/dirs")
async def list_device_directories(
    device_id: str,
    path: str = "",
    _ctx: AuthContext = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    dev = (
        await db.execute(select(BridgeDevice).where(BridgeDevice.id == device_id, BridgeDevice.deleted_at.is_(None)))
    ).scalar_one_or_none()
    if not dev:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Device not found")
    if not bridge_hub.is_online(device_id):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Device is offline")

    roots = dev.allowed_roots or []
    target_path = path.strip() or (roots[0] if roots else "")
    if not target_path:
        return {"path": "", "directories": []}

    try:
        resp = await bridge_hub.call_rpc(device_id, "fs.list", {"path": target_path}, timeout=8.0)
    except Exception as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

    if not resp.get("ok"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(resp.get("error") or "Failed to browse directory"),
        )
    result = resp.get("result") or {}
    entries = result.get("entries") or []
    dirs = [e for e in entries if isinstance(e, dict) and e.get("is_dir") and not str(e.get("name", "")).startswith(".")]
    return {"path": result.get("path") or target_path, "directories": dirs}


@router.post("/{device_id}/dirs")
async def create_device_dir(
    device_id: str,
    req: CreateDeviceDirRequest,
    _ctx: AuthContext = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    dev = (
        await db.execute(select(BridgeDevice).where(BridgeDevice.id == device_id, BridgeDevice.deleted_at.is_(None)))
    ).scalar_one_or_none()
    if not dev:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Device not found")
    if not bridge_hub.is_online(device_id):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Device is offline")

    try:
        resp = await bridge_hub.call_rpc(device_id, "fs.mkdir", {"path": req.path.strip()}, timeout=8.0)
    except Exception as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

    if not resp.get("ok"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(resp.get("error") or "Failed to create directory"),
        )
    result = resp.get("result") or {}
    return {"path": result.get("path") or req.path.strip()}


@router.get("/{device_id}/sessions")
async def list_device_sessions(
    device_id: str,
    provider_id: str = "",
    working_dir: str = "",
    limit: int = 30,
    _ctx: AuthContext = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    dev = (
        await db.execute(select(BridgeDevice).where(BridgeDevice.id == device_id, BridgeDevice.deleted_at.is_(None)))
    ).scalar_one_or_none()
    if not dev:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Device not found")
    if not bridge_hub.is_online(device_id):
        return {"items": [], "online": False}

    try:
        resp = await bridge_hub.call_rpc(
            device_id,
            "session.list",
            {
                "provider_id": provider_id.strip(),
                "working_dir": working_dir.strip(),
                "limit": max(1, min(limit, 100)),
            },
            timeout=10.0,
        )
    except Exception as exc:
        return {"items": [], "online": True, "error": str(exc)}

    if not resp.get("ok"):
        return {"items": [], "online": True, "error": str(resp.get("error") or "Session list failed")}
    return {"items": resp.get("items") or [], "online": True}


@router.post("/{device_id}/refresh-probe")
async def refresh_device_probe(
    device_id: str,
    _ctx: AuthContext = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    dev = (
        await db.execute(select(BridgeDevice).where(BridgeDevice.id == device_id, BridgeDevice.deleted_at.is_(None)))
    ).scalar_one_or_none()
    if not dev:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Device not found")
    sent = await bridge_hub.send_json(device_id, {"type": "probe.refresh"})
    if not sent:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Device is offline")
    return {"ok": True}


@router.delete("/{device_id}")
async def delete_device(
    device_id: str,
    _ctx: AuthContext = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    dev = (
        await db.execute(select(BridgeDevice).where(BridgeDevice.id == device_id, BridgeDevice.deleted_at.is_(None)))
    ).scalar_one_or_none()
    if not dev:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Device not found")
    dev.deleted_at = utc_now()
    dev.status = "offline"
    await db.commit()
    return {"ok": True}


@sessions_router.get("/sessions")
async def list_aggregated_sessions(
    provider_id: str = "",
    limit: int = 40,
    _ctx: AuthContext = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    """跨所有在线 Bridge 节点聚合可用 Agent 产品与本机原生 Session 列表（隐藏底层设备选择）。"""
    stmt = select(BridgeDevice).where(BridgeDevice.deleted_at.is_(None)).order_by(BridgeDevice.created_at.asc())
    all_devices = (await db.execute(stmt)).scalars().all()
    dev_map = {d.id: d for d in all_devices}
    online_devices = [d for d in all_devices if bridge_hub.is_online(d.id)]

    agent_rows = (
        await db.execute(
            select(AgentProfile).where(AgentProfile.deleted_at.is_(None)).order_by(AgentProfile.updated_at.desc())
        )
    ).scalars().all()

    agent_by_session_key: dict[str, AgentProfile] = {}
    pending_agents: list[AgentProfile] = []
    for ag in agent_rows:
        if provider_id.strip() and ag.provider_id != provider_id.strip():
            continue
        if ag.external_session_id:
            skey = f"{ag.device_id or ''}:{ag.provider_id}:{ag.external_session_id}"
            agent_by_session_key.setdefault(skey, ag)
        else:
            pending_agents.append(ag)

    providers_map: dict[str, dict] = {}
    for dev in online_devices:
        for p in dev.providers_report or []:
            if not isinstance(p, dict):
                continue
            pid = str(p.get("provider_id") or "")
            if not pid:
                continue
            avail = bool(p.get("available"))
            entry = providers_map.setdefault(
                pid,
                {
                    "provider_id": pid,
                    "display_name": str(p.get("display_name") or pid),
                    "available": False,
                    "resume_cmd_template": str(p.get("resume_cmd_template") or ""),
                    "supports_session_discovery": bool(p.get("supports_session_discovery")),
                    "targets": [],
                },
            )
            if avail:
                entry["available"] = True
                if p.get("resume_cmd_template"):
                    entry["resume_cmd_template"] = str(p["resume_cmd_template"])
                if p.get("supports_session_discovery"):
                    entry["supports_session_discovery"] = True
                entry["targets"].append(
                    {
                        "device_id": dev.id,
                        "device_name": dev.name,
                        "preferred_driver_id": p.get("preferred_driver_id"),
                        "allowed_roots": dev.allowed_roots or [],
                    }
                )

    capped_limit = max(1, min(limit, 100))

    async def _query_one(dev: BridgeDevice) -> list[dict]:
        try:
            resp = await bridge_hub.call_rpc(
                dev.id,
                "session.list",
                {"provider_id": provider_id.strip(), "working_dir": "", "limit": capped_limit},
                timeout=8.0,
            )
        except Exception:
            return []
        if not resp.get("ok"):
            return []
        out: list[dict] = []
        alias_map = (dev.capabilities or {}).get("session_names") or {}
        for item in resp.get("items") or []:
            if isinstance(item, dict):
                pid = str(item.get("provider_id") or "")
                ext_sid = str(item.get("external_session_id") or "")
                raw_title = str(item.get("title") or "")
                bound_ag = agent_by_session_key.get(f"{dev.id}:{pid}:{ext_sid}")
                custom_name = str(
                    alias_map.get(f"{pid}:{ext_sid}")
                    or (bound_ag.display_name if bound_ag else "")
                    or ""
                ).strip()
                out.append(
                    {
                        **item,
                        "name": custom_name or raw_title,
                        "custom_name": custom_name,
                        "raw_title": raw_title,
                        "agent_id": bound_ag.id if bound_ag else None,
                        "is_pending_session": False,
                        "device_id": dev.id,
                        "device_name": dev.name,
                    }
                )
        return out

    per_device = await asyncio.gather(*(_query_one(d) for d in online_devices))
    merged_items = [item for group in per_device for item in group]

    for ag in pending_agents:
        dev = dev_map.get(ag.device_id or "")
        if ag.device_id and (not dev or not bridge_hub.is_online(dev.id)):
            continue
        merged_items.append(
            {
                "provider_id": ag.provider_id,
                "external_session_id": "",
                "agent_id": ag.id,
                "is_pending_session": True,
                "name": ag.display_name,
                "custom_name": ag.display_name,
                "title": ag.display_name,
                "raw_title": "待首条消息激活会话",
                "working_dir": ag.working_dir,
                "updated_at": ag.updated_at.isoformat() if ag.updated_at else "",
                "git_branch": "",
                "device_id": ag.device_id or "",
                "device_name": dev.name if dev else "",
            }
        )

    merged_items.sort(key=lambda x: str(x.get("updated_at") or ""), reverse=True)

    return {
        "online_nodes": len(online_devices),
        "providers": list(providers_map.values()),
        "items": merged_items[:capped_limit],
    }


@sessions_router.put("/sessions/name")
async def rename_worker_session(
    req: RenameWorkerSessionRequest,
    _ctx: AuthContext = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    clean_name = req.name.strip()
    if not clean_name:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Name cannot be empty")

    updated_agents = 0
    if req.agent_id:
        ag = (
            await db.execute(
                select(AgentProfile).where(AgentProfile.id == req.agent_id, AgentProfile.deleted_at.is_(None))
            )
        ).scalar_one_or_none()
        if ag:
            ag.display_name = clean_name
            updated_agents += 1

    ext_sid = (req.external_session_id or "").strip()
    pid = req.provider_id.strip()
    if ext_sid:
        q = select(AgentProfile).where(
            AgentProfile.external_session_id == ext_sid,
            AgentProfile.deleted_at.is_(None),
        )
        if pid:
            q = q.where(AgentProfile.provider_id == pid)
        if req.device_id:
            q = q.where(AgentProfile.device_id == req.device_id)
        for ag in (await db.execute(q)).scalars().all():
            ag.display_name = clean_name
            updated_agents += 1

    if req.device_id and ext_sid and pid:
        dev = (
            await db.execute(
                select(BridgeDevice).where(BridgeDevice.id == req.device_id, BridgeDevice.deleted_at.is_(None))
            )
        ).scalar_one_or_none()
        if dev:
            caps = dict(dev.capabilities or {})
            names_map = dict(caps.get("session_names") or {})
            names_map[f"{pid}:{ext_sid}"] = clean_name
            caps["session_names"] = names_map
            dev.capabilities = caps

    await db.commit()
    return {"ok": True, "name": clean_name, "updated_agents": updated_agents}
