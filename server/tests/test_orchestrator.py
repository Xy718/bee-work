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
from app.services.orchestrator import (
    is_pass_response,
    might_be_pass_prefix,
    orchestrator,
    parse_collaboration_directives,
    parse_mentions,
)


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
    assert is_pass_response("[PASS]")
    assert is_pass_response(" `[pass]` ")
    assert not is_pass_response("我来修复这个接口")
    assert might_be_pass_prefix("[PA")
    assert not might_be_pass_prefix("好的，我来处理")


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


async def test_session_seat_rebind_and_terminal_sync_projection(client: AsyncClient):
    dev_resp = await client.post(
        "/api/v1/devices",
        json={"name": "test-mac"},
        headers={"Host": "127.0.0.1:4510"},
    )
    assert dev_resp.status_code == 201
    device_id = dev_resp.json()["device"]["id"]

    ws_resp = await client.post(
        "/api/v1/workspaces",
        json={"slug": "hive-b1", "name": "Hive B1"},
        headers={"Host": "127.0.0.1:4510"},
    )
    ws_id = ws_resp.json()["id"]

    seat_resp = await client.post(
        f"/api/v1/workspaces/{ws_id}/agents",
        json={
            "slug": "server",
            "display_name": "Server Session",
            "device_id": device_id,
            "provider_id": "claude",
            "external_session_id": "sess-alpha-001",
            "session_title": "认证重构",
            "working_dir": "/Users/your-user/workspace/bee-work/server",
            "hex_q": 1,
            "hex_r": 0,
        },
        headers={"Host": "127.0.0.1:4510"},
    )
    assert seat_resp.status_code == 201
    seat_id = seat_resp.json()["id"]
    assert seat_resp.json()["external_session_id"] == "sess-alpha-001"

    # Terminal sync message projection into unified room chat
    await orchestrator.handle_external_session_turn(
        device_id,
        {
            "workspace_id": ws_id,
            "agent_profile_id": seat_id,
            "provider_id": "claude",
            "external_session_id": "sess-alpha-001",
            "record_id": "rec-1",
            "role": "human",
            "content": "终端里直接检查一下路由表",
        },
    )
    await orchestrator.handle_external_session_turn(
        device_id,
        {
            "workspace_id": ws_id,
            "agent_profile_id": seat_id,
            "provider_id": "claude",
            "external_session_id": "sess-alpha-001",
            "record_id": "rec-2",
            "role": "agent",
            "content": "路由表已检查完毕，一切正常。",
            "model": "claude-sonnet-4-6",
        },
    )
    # Later model switch on the seat must NOT overwrite historical message output model
    patch_resp = await client.patch(
        f"/api/v1/agents/{seat_id}",
        json={"model": "claude-opus-4-6"},
        headers={"Host": "127.0.0.1:4510"},
    )
    assert patch_resp.status_code == 200

    msgs_resp = await client.get(f"/api/v1/workspaces/{ws_id}/messages", headers={"Host": "127.0.0.1:4510"})
    items = msgs_resp.json()["items"]
    assert len(items) == 2
    assert items[0]["meta"]["source"] == "terminal_sync"
    assert items[0]["content"] == "终端里直接检查一下路由表"
    assert items[1]["meta"]["provider_id"] == "claude"
    assert items[1]["meta"]["model"] == "claude-sonnet-4-6"

    # Rebind seat to a different native session
    bind_resp = await client.post(
        f"/api/v1/agents/{seat_id}/bind-session",
        json={
            "external_session_id": "sess-beta-002",
            "session_title": "切换后的新会话",
            "working_dir": "/Users/your-user/workspace/bee-work",
        },
        headers={"Host": "127.0.0.1:4510"},
    )
    assert bind_resp.status_code == 200
    assert bind_resp.json()["external_session_id"] == "sess-beta-002"

    # Reset seat to clean unbound session
    reset_resp = await client.post(f"/api/v1/agents/{seat_id}/reset-session", headers={"Host": "127.0.0.1:4510"})
    assert reset_resp.status_code == 200
    ws_detail = await client.get(f"/api/v1/workspaces/{ws_id}", headers={"Host": "127.0.0.1:4510"})
    assert ws_detail.json()["agents"][0]["external_session_id"] is None

    pool_resp = await client.get("/api/v1/sessions", headers={"Host": "127.0.0.1:4510"})
    assert pool_resp.status_code == 200
    assert "items" in pool_resp.json()
    assert "providers" in pool_resp.json()
