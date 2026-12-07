from __future__ import annotations

import os
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

from app.core.config import get_settings
from app.core.database import get_engine, reset_engine
from app.main import create_app
from app.models import Base


@pytest.fixture
async def client(tmp_path: Path):
    db_file = tmp_path / "test_devices.db"
    os.environ["DATABASE_URL"] = f"sqlite+aiosqlite:///{db_file}"
    os.environ["AUTH_MODE"] = "auto"
    get_settings.cache_clear()
    reset_engine()

    engine = get_engine()
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    app = create_app()
    transport = ASGITransport(app=app, client=("127.0.0.1", 50000))
    async with AsyncClient(transport=transport, base_url="http://127.0.0.1:4510") as ac:
        yield ac

    await engine.dispose()
    reset_engine()
    get_settings.cache_clear()


async def test_device_crud(client: AsyncClient):
    create_resp = await client.post(
        "/api/v1/devices",
        json={"name": "macmini-test", "notes": "test device"},
        headers={"Host": "127.0.0.1:4510"},
    )
    assert create_resp.status_code == 201
    data = create_resp.json()
    assert data["bridge_token"].startswith("bw_")
    device_id = data["device"]["id"]

    list_resp = await client.get("/api/v1/devices", headers={"Host": "127.0.0.1:4510"})
    assert list_resp.status_code == 200
    assert len(list_resp.json()["items"]) == 1

    del_resp = await client.delete(f"/api/v1/devices/{device_id}", headers={"Host": "127.0.0.1:4510"})
    assert del_resp.status_code == 200

    list_after = await client.get("/api/v1/devices", headers={"Host": "127.0.0.1:4510"})
    assert len(list_after.json()["items"]) == 0
