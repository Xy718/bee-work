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
    db_file = tmp_path / "test_phase3.db"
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


async def test_blackboard_tasks_skills_and_schedules(client: AsyncClient):
    h = {"Host": "127.0.0.1:4510"}
    ws = (await client.post("/api/v1/workspaces", json={"slug": "ops-room", "name": "Ops Room"}, headers=h)).json()
    ws_id = ws["id"]

    bb = await client.put(f"/api/v1/workspaces/{ws_id}/blackboard", json={"content": "# Goals\nShip v1"}, headers=h)
    assert bb.status_code == 200
    assert bb.json()["version"] == 2

    task = await client.post(
        f"/api/v1/workspaces/{ws_id}/tasks",
        json={"title": "Verify migrations", "priority": "high"},
        headers=h,
    )
    assert task.status_code == 201

    sk = await client.post(
        "/api/v1/skills",
        json={"slug": "qa-check", "name": "QA Check", "content_md": "# QA\nRun tests"},
        headers=h,
    )
    assert sk.status_code == 201

    bad_sched = await client.post(
        f"/api/v1/workspaces/{ws_id}/schedules",
        json={"name": "Bad", "cron_expr": "not-a-cron", "prompt": "hi"},
        headers=h,
    )
    assert bad_sched.status_code == 400

    good_sched = await client.post(
        f"/api/v1/workspaces/{ws_id}/schedules",
        json={"name": "Daily", "cron_expr": "0 9 * * *", "prompt": "Check status"},
        headers=h,
    )
    assert good_sched.status_code == 201
    assert good_sched.json()["next_run_at"]
