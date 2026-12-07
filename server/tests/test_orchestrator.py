from __future__ import annotations

import asyncio
import os
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

from app.core.config import get_settings
from app.core.database import get_engine, reset_engine
from app.main import create_app
from app.models import Base
from app.services.orchestrator import parse_collaboration_directives, parse_mentions


@pytest.fixture
async def client(tmp_path: Path):
    db_file = tmp_path / "test_orch.db"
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


def test_parse_mentions_and_collaboration_directives():
    assert parse_mentions("请 @Architect 和 @coder 看下 @architect") == ["architect", "coder"]
    delegates, escalate = parse_collaboration_directives(
        "分析完毕。\ndelegate:coder 请补全单元测试\nescalate:human 需要确认发布窗口"
    )
    assert delegates == [("coder", "请补全单元测试")]
    assert escalate == "需要确认发布窗口"


async def test_workspace_agent_crud_and_offline_chat(client: AsyncClient):
    ws_resp = await client.post(
        "/api/v1/workspaces",
        json={"slug": "demo-lab", "name": "Demo Lab"},
        headers={"Host": "127.0.0.1:4510"},
    )
    assert ws_resp.status_code == 201
    ws_id = ws_resp.json()["id"]

    agent_resp = await client.post(
        f"/api/v1/workspaces/{ws_id}/agents",
        json={
            "slug": "coder",
            "display_name": "Coder",
            "provider_id": "codex",
            "is_coordinator": True,
            "hex_q": 1,
            "hex_r": 0,
        },
        headers={"Host": "127.0.0.1:4510"},
    )
    assert agent_resp.status_code == 201

    chat_resp = await client.post(
        f"/api/v1/workspaces/{ws_id}/chat",
        json={"content": "@coder hello"},
        headers={"Host": "127.0.0.1:4510"},
    )
    assert chat_resp.status_code == 200
    assert chat_resp.json()["mentions"] == ["coder"]

    await asyncio.sleep(0.15)
    ws_detail = await client.get(f"/api/v1/workspaces/{ws_id}", headers={"Host": "127.0.0.1:4510"})
    assert ws_detail.status_code == 200
    assert ws_detail.json()["agents"][0]["runtime_state"] == "offline"
