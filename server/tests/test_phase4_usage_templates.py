from __future__ import annotations

import os
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

from app.bridge_hub.hub import bridge_hub
from app.core.config import get_settings
from app.core.database import get_engine, get_session_factory, reset_engine
from app.main import create_app
from app.models import Base
from app.models.device import BridgeDevice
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
    items = tpls.json()["items"]
    assert len(items) == 4
    slugs = {t["slug"] for t in items}
    assert "foreign-trade-b2b" in slugs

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
                estimated_cost_usd=0.0,
            )
        )
        await db.commit()

    usage = await client.get("/api/v1/usage/summary", headers=h)
    assert usage.status_code == 200
    assert usage.json()["totals"]["turns"] == 1
    assert usage.json()["totals"]["prompt_tokens"] == 120
    assert usage.json()["by_provider"][0]["cached_tokens"] == 20


async def test_foreign_trade_template_auto_provisions_subdirs_and_git_endpoints(
    client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
):
    h = {"Host": "127.0.0.1:4510"}

    factory = get_session_factory()
    async with factory() as db:
        dev = BridgeDevice(
            name="trade-mac",
            token_hash="hash-trade-1",
            status="online",
            allowed_roots=["/srv/workspace"],
            providers_report=[
                {"provider_id": "claude", "available": True},
                {"provider_id": "codex", "available": True},
                {"provider_id": "antigravity", "available": False},
            ],
        )
        db.add(dev)
        await db.commit()
        await db.refresh(dev)
        dev_id = dev.id

    mkdir_calls: list[str] = []

    monkeypatch.setattr(bridge_hub, "is_online", lambda did: did == dev_id)

    async def _fake_rpc(device_id: str, method: str, params: dict, timeout: float = 10.0) -> dict:
        assert device_id == dev_id
        if method == "fs.mkdir":
            mkdir_calls.append(params["path"])
            return {"ok": True, "result": {"path": params["path"]}}
        if method == "fs.write_attachment":
            return {
                "ok": True,
                "result": {
                    "path": f"{params['working_dir']}/.bee-attachments/{params['filename']}",
                    "rel_path": f".bee-attachments/{params['filename']}",
                    "name": params["filename"],
                    "size": 12,
                },
            }
        if method == "fs.git_status":
            return {
                "ok": True,
                "result": {
                    "is_git": True,
                    "branch": "main",
                    "repo_root": params["path"],
                    "changed_count": 1,
                    "files": [{"status": "M", "path": "quote.md"}],
                },
            }
        if method == "fs.git_diff":
            return {
                "ok": True,
                "result": {"is_git": True, "diff": "@@ -1 +1 @@\n-FOB $12\n+FOB $11.4\n", "truncated": False},
            }
        return {"ok": False, "error": f"unexpected {method}"}

    monkeypatch.setattr(bridge_hub, "call_rpc", _fake_rpc)

    res = await client.post(
        "/api/v1/workspaces/from-template",
        json={"template_slug": "foreign-trade-b2b", "slug": "trade-desk", "name": "海外小B外贸组"},
        headers=h,
    )
    assert res.status_code == 201
    ws = res.json()
    ws_id = ws["id"]
    agents = ws["agents"]
    assert len(agents) == 3
    assert set(mkdir_calls) == {
        "/srv/workspace/trade-desk/trade-lead",
        "/srv/workspace/trade-desk/sourcing-quoter",
        "/srv/workspace/trade-desk/outreach-ops",
    }
    for ag in agents:
        assert ag["device_id"] == dev_id
        assert ag["device_online"] is True
        assert ag["permission_mode"] == "acceptEdits"
        # antigravity was unavailable on trade-mac, so outreach-ops fell back to an available provider
        assert ag["provider_id"] in ("claude", "codex")

    bb = await client.get(f"/api/v1/workspaces/{ws_id}/blackboard", headers=h)
    assert "FOB" in bb.json()["content"]

    # Unbound device must be rejected with 403
    forbidden = await client.get(
        f"/api/v1/workspaces/{ws_id}/git-status",
        params={"device_id": "unbound-dev", "path": "/srv/workspace"},
        headers=h,
    )
    assert forbidden.status_code == 403

    gs = await client.get(
        f"/api/v1/workspaces/{ws_id}/git-status",
        params={"device_id": dev_id, "path": "/srv/workspace/trade-desk/trade-lead"},
        headers=h,
    )
    assert gs.status_code == 200
    assert gs.json()["branch"] == "main"
    assert gs.json()["changed_count"] == 1

    gd = await client.get(
        f"/api/v1/workspaces/{ws_id}/git-diff",
        params={"device_id": dev_id, "path": "/srv/workspace/trade-desk/trade-lead", "file": "quote.md"},
        headers=h,
    )
    assert gd.status_code == 200
    assert "+FOB $11.4" in gd.json()["diff"]

    att = await client.post(
        f"/api/v1/workspaces/{ws_id}/attachments",
        json={
            "device_id": dev_id,
            "working_dir": "/srv/workspace/trade-desk/trade-lead",
            "filename": "rfq.png",
            "content_base64": "aGVsbG8=",
        },
        headers=h,
    )
    assert att.status_code == 201
    assert att.json()["rel_path"] == ".bee-attachments/rfq.png"
