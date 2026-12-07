from __future__ import annotations

import os
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

from app.core.config import get_settings
from app.core.database import get_engine, get_session_factory, reset_engine
from app.main import create_app
from app.models import Base
from app.models.usage import UsageLog
from app.services.seed_service import ensure_seed_data


@pytest.fixture
async def client(tmp_path: Path):
    db_file = tmp_path / "test_phase4.db"
    os.environ["DATABASE_URL"] = f"sqlite+aiosqlite:///{db_file}"
    os.environ["AUTH_MODE"] = "auto"
    get_settings.cache_clear()
    reset_engine()

    engine = get_engine()
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    factory = get_session_factory()
    async with factory() as db:
        await ensure_seed_data(db)

    app = create_app()
    transport = ASGITransport(app=app, client=("127.0.0.1", 50000))
    async with AsyncClient(transport=transport, base_url="http://127.0.0.1:4510") as ac:
        yield ac

    await engine.dispose()
    reset_engine()
    get_settings.cache_clear()


async def test_seed_templates_and_usage_summary(client: AsyncClient):
    h = {"Host": "127.0.0.1:4510"}

    tpls = await client.get("/api/v1/workspace-templates", headers=h)
    assert tpls.status_code == 200
    assert len(tpls.json()["items"]) == 3

    created = await client.post(
        "/api/v1/workspaces/from-template",
        json={"template_slug": "dev-duo", "slug": "team-alpha", "name": "Team Alpha"},
        headers=h,
    )
    assert created.status_code == 201
    ws_id = created.json()["id"]
    assert len(created.json()["agents"]) == 2

    factory = get_session_factory()
    async with factory() as db:
        db.add(
            UsageLog(
                workspace_id=ws_id,
                provider_id="codex",
                driver_id="codex.cli",
                model="gpt-5.4",
                prompt_tokens=120,
                completion_tokens=45,
                cached_tokens=20,
                latency_ms=850,
                estimated_cost_usd=0.002,
            )
        )
        await db.commit()

    usage = await client.get("/api/v1/usage/summary", headers=h)
    assert usage.status_code == 200
    assert usage.json()["totals"]["turns"] == 1
    assert usage.json()["totals"]["prompt_tokens"] == 120
