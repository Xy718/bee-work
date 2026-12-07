from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.bridge_hub.hub import bridge_hub
from app.core.auth import AuthContext, generate_bridge_token, hash_bridge_token, require_auth
from app.core.database import get_db
from app.models.base import utc_now
from app.models.device import BridgeDevice

router = APIRouter(prefix="/devices", tags=["devices"])


class CreateDeviceRequest(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    notes: str = Field(default="", max_length=500)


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
