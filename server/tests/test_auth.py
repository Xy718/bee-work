from __future__ import annotations

import os
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

from app.core.config import get_settings
from app.core.database import get_engine, get_session_factory, reset_engine
from app.main import create_app
from app.models import Base
from app.services.auth_service import ensure_initial_admin


@pytest.fixture
async def client(tmp_path: Path):
    db_file = tmp_path / "test_phase0.db"
    os.environ["DATABASE_URL"] = f"sqlite+aiosqlite:///{db_file}"
    os.environ["AUTH_MODE"] = "auto"
    os.environ["TRUSTED_PROXIES"] = "127.0.0.1/32,::1/128"
    os.environ["INIT_ADMIN_USERNAME"] = "admin"
    os.environ["INIT_ADMIN_PASSWORD"] = "TestPass123!"
    get_settings.cache_clear()
    reset_engine()

    engine = get_engine()
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    factory = get_session_factory()
    async with factory() as db:
        await ensure_initial_admin(db)

    app = create_app()
    transport = ASGITransport(app=app, client=("127.0.0.1", 50000))
    async with AsyncClient(transport=transport, base_url="http://127.0.0.1:4510") as ac:
        yield ac

    await engine.dispose()
    reset_engine()
    get_settings.cache_clear()


async def test_health(client: AsyncClient):
    resp = await client.get("/api/v1/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"


async def test_local_loopback_bypass(client: AsyncClient):
    resp = await client.get("/api/v1/auth/session", headers={"Host": "127.0.0.1:4510"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["auth_required"] is False
    assert body["authenticated"] is True
    assert body["mode"] == "local_bypass"


async def test_remote_host_requires_auth(client: AsyncClient):
    resp = await client.get("/api/v1/auth/session", headers={"Host": "bee-work.example.com"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["auth_required"] is True
    assert body["authenticated"] is False


async def test_spoofed_xff_from_untrusted_proxy_rejected(tmp_path: Path):
    db_file = tmp_path / "test_spoof.db"
    os.environ["DATABASE_URL"] = f"sqlite+aiosqlite:///{db_file}"
    os.environ["AUTH_MODE"] = "auto"
    os.environ["TRUSTED_PROXIES"] = "127.0.0.1/32"
    os.environ["INIT_ADMIN_PASSWORD"] = "TestPass123!"
    get_settings.cache_clear()
    reset_engine()

    engine = get_engine()
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    app = create_app()
    transport = ASGITransport(app=app, client=("203.0.113.10", 50000))
    async with AsyncClient(transport=transport, base_url="http://127.0.0.1:4510") as ac:
        resp = await ac.get(
            "/api/v1/auth/session",
            headers={"Host": "127.0.0.1:4510", "X-Forwarded-For": "127.0.0.1"},
        )
        assert resp.status_code == 200
        assert resp.json()["auth_required"] is True
        assert resp.json()["authenticated"] is False

    await engine.dispose()
    reset_engine()
    get_settings.cache_clear()


async def test_remote_login_and_jwt_flow(client: AsyncClient):
    login_resp = await client.post(
        "/api/v1/auth/login",
        json={"username": "admin", "password": "TestPass123!"},
        headers={"Host": "bee-work.example.com"},
    )
    assert login_resp.status_code == 200
    token = login_resp.json()["access_token"]

    sess_resp = await client.get(
        "/api/v1/auth/session",
        headers={"Host": "bee-work.example.com", "Authorization": f"Bearer {token}"},
    )
    assert sess_resp.status_code == 200
    assert sess_resp.json()["authenticated"] is True
    assert sess_resp.json()["mode"] == "jwt"

    sse_resp = await client.post(
        "/api/v1/auth/sse-token",
        headers={"Host": "bee-work.example.com", "Authorization": f"Bearer {token}"},
    )
    assert sse_resp.status_code == 200
    assert sse_resp.json()["sse_token"]
