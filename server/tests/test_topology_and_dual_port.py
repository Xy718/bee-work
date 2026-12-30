from __future__ import annotations

import asyncio
import os
from pathlib import Path
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient

from app.bridge_hub.hub import bridge_hub
from app.core.config import get_settings
from app.core.database import get_engine, reset_engine
from app.core.events import event_bus
from app.main import create_app
from app.models import Base
from app.models.agent import AgentProfile
from app.services.orchestrator import orchestrator
from app.services.topology_service import build_workspace_topology, hex_distance


@pytest.fixture
async def client(tmp_path: Path):
    db_file = tmp_path / "test_topo.db"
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


def _mk_agent(aid: str, slug: str, q: int, r: int) -> AgentProfile:
    return AgentProfile(
        id=aid,
        workspace_id="ws-1",
        slug=slug,
        display_name=slug.title(),
        provider_id="claude",
        hex_q=q,
        hex_r=r,
    )


def test_hex_spatial_topology_adjacency_and_private_focus_islands():
    assert hex_distance(0, 0, 1, 0) == 1
    assert hex_distance(0, 0, 2, 0) == 2
    assert hex_distance(3, 0, 3, -1) == 1

    ring1 = _mk_agent("a1", "arch", 1, 0)
    ring2_isolated = _mk_agent("a2", "outer", 2, 0)
    focus_left = _mk_agent("a3", "sourcing", -3, 0)
    focus_right = _mk_agent("a4", "pricing", -3, 1)

    # Without corridor at (1,0) does wait: ring1 IS at (1,0)! Put ring2_isolated at (0, 2) where (0, 1) is empty!
    ring2_isolated.hex_q = 0
    ring2_isolated.hex_r = 2

    topo = build_workspace_topology([ring1, ring2_isolated, focus_left, focus_right], corridors=[])
    assert topo.blackboard_agent_ids() == ["a1"]
    assert set(topo.isolated_agent_ids()) == {"a2", "a3", "a4"}
    assert topo.reachable_peers_for("a2") == []

    # Private Ring-3 adjacent pair can talk to each other while isolated from (0,0) Blackboard!
    left_peers = topo.reachable_peers_for("a3")
    assert [p["slug"] for p in left_peers] == ["pricing"]
    assert left_peers[0]["hop_distance"] == 1
    assert left_peers[0]["connected_to_blackboard"] is False

    # Laying corridor tile at (0, 1) bridges (0, 2) into the central Blackboard zone
    topo_bridged = build_workspace_topology(
        [ring1, ring2_isolated, focus_left, focus_right],
        corridors=[{"id": "c1", "hex_q": 0, "hex_r": 1}],
    )
    assert set(topo_bridged.blackboard_agent_ids()) == {"a1", "a2"}
    assert [p["slug"] for p in topo_bridged.reachable_peers_for("a2")] == ["arch"]


async def test_roundtable_shadow_fork_vs_isolated_and_corridor_mcp_and_fifo_queue(
    client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
):
    headers = {"Host": "127.0.0.1:4510"}
    dev_resp = await client.post("/api/v1/devices", json={"name": "mac-studio"}, headers=headers)
    device_id = dev_resp.json()["device"]["id"]

    ws_resp = await client.post("/api/v1/workspaces", json={"slug": "dual-port", "name": "Dual Port"}, headers=headers)
    ws_id = ws_resp.json()["id"]

    # arch at Ring-1 (1, 0) -> connected to Blackboard (0, 0)
    a1 = (
        await client.post(
            f"/api/v1/workspaces/{ws_id}/agents",
            json={
                "slug": "arch",
                "display_name": "Architect",
                "device_id": device_id,
                "provider_id": "claude",
                "external_session_id": "main-sid-arch",
                "working_dir": "/Users/your-user/workspace/arch",
                "hex_q": 1,
                "hex_r": 0,
            },
            headers=headers,
        )
    ).json()

    # coder at Ring-2 (0, 2) with empty (0, 1) -> isolated!
    a2 = (
        await client.post(
            f"/api/v1/workspaces/{ws_id}/agents",
            json={
                "slug": "coder",
                "display_name": "Coder",
                "device_id": device_id,
                "provider_id": "codex",
                "external_session_id": "main-sid-coder",
                "working_dir": "/Users/your-user/workspace/coder",
                "hex_q": 0,
                "hex_r": 2,
            },
            headers=headers,
        )
    ).json()

    sent_turns: list[dict[str, Any]] = []
    trunk_gate = asyncio.Event()
    hold_first_trunk = {"enabled": False}

    monkeypatch.setattr(bridge_hub, "is_online", lambda did: did == device_id)

    async def _fake_send_json(did: str, payload: dict[str, Any]) -> bool:
        if payload.get("type") != "turn.start":
            return True
        sent_turns.append(payload)
        turn_id = payload["turn_id"]
        aid = payload["agent_profile_id"]
        mode = payload.get("execution_mode")

        async def _drive() -> None:
            await asyncio.sleep(0.02)
            if mode == "trunk" and hold_first_trunk["enabled"]:
                hold_first_trunk["enabled"] = False
                await trunk_gate.wait()
            # Even if a shadow_fork emits a rogue session_ref, orchestrator must ignore it
            if mode == "shadow_fork":
                await bridge_hub.dispatch_turn_event(
                    {
                        "turn_id": turn_id,
                        "agent_profile_id": aid,
                        "driver_id": "claude.cli",
                        "event": {"type": "session_ref", "content": "rogue-ephemeral-fork-id"},
                    }
                )
            await bridge_hub.dispatch_turn_event(
                {
                    "turn_id": turn_id,
                    "agent_profile_id": aid,
                    "driver_id": "claude.cli",
                    "event": {"type": "text_delta", "content": f"Reply({mode})"},
                }
            )
            await bridge_hub.dispatch_turn_event(
                {
                    "turn_id": turn_id,
                    "agent_profile_id": aid,
                    "driver_id": "claude.cli",
                    "event": {
                        "type": "usage",
                        "data": {"prompt_tokens": 120, "completion_tokens": 20, "cached_tokens": 100},
                    },
                }
            )
            await bridge_hub.dispatch_turn_event(
                {
                    "turn_id": turn_id,
                    "agent_profile_id": aid,
                    "driver_id": "claude.cli",
                    "event": {"type": "done"},
                }
            )

        asyncio.create_task(_drive())
        return True

    monkeypatch.setattr(bridge_hub, "send_json", _fake_send_json)

    # 1. Unmentioned Roundtable message wakes ONLY Ring-1 arch via shadow_fork (coder at (0,2) stays untouched!)
    chat_res = await client.post(
        f"/api/v1/workspaces/{ws_id}/chat",
        json={"content": "Evaluate order schema"},
        headers=headers,
    )
    assert chat_res.status_code == 200
    assert chat_res.json()["meta"]["routing_mode"] == "roundtable"
    round_id = chat_res.json()["id"]

    await asyncio.sleep(0.15)
    assert len(sent_turns) == 1
    assert sent_turns[0]["agent_profile_id"] == a1["id"]
    assert sent_turns[0]["execution_mode"] == "shadow_fork"
    assert sent_turns[0]["system_prompt"] == ""  # Prefix frozen because external_session_id exists!

    # Verify external_session_id was NOT overwritten by rogue session_ref
    ws_detail = (await client.get(f"/api/v1/workspaces/{ws_id}", headers=headers)).json()
    arch_detail = next(x for x in ws_detail["agents"] if x["slug"] == "arch")
    assert arch_detail["external_session_id"] == "main-sid-arch"
    assert ws_detail["topology"]["blackboard_agent_ids"] == [a1["id"]]
    assert ws_detail["topology"]["isolated_agent_ids"] == [a2["id"]]

    # 2. Corridor MCP consult fails while coder is disconnected, then succeeds after laying corridor at (0, 1)
    blocked = await orchestrator.handle_corridor_mcp_call(
        device_id,
        {
            "agent_profile_id": a1["id"],
            "tool": "bee_consult_peer",
            "arguments": {"peer_slug": "coder", "question": "What DB driver?"},
            "execution_mode": "trunk",
        },
    )
    assert blocked["ok"] is False
    assert "disconnected" in blocked["error"]

    corr_resp = await client.post(
        f"/api/v1/workspaces/{ws_id}/corridors",
        json={"hex_q": 0, "hex_r": 1, "label": "Link"},
        headers=headers,
    )
    assert corr_resp.status_code == 201
    assert set(corr_resp.json()["topology"]["blackboard_agent_ids"]) == {a1["id"], a2["id"]}

    allowed = await orchestrator.handle_corridor_mcp_call(
        device_id,
        {
            "agent_profile_id": a1["id"],
            "tool": "bee_consult_peer",
            "arguments": {"peer_slug": "coder", "question": "What DB driver?"},
            "execution_mode": "trunk",
        },
    )
    assert allowed["ok"] is True
    assert "Reply(shadow_fork)" in allowed["text"]

    # 3. Commit Roundtable + FIFO Main Trunk Queue Auto-Drain
    sent_turns.clear()
    hold_first_trunk["enabled"] = True
    ev_q = await event_bus.subscribe_workspace(ws_id)
    try:
        commit1 = await client.post(
            f"/api/v1/workspaces/{ws_id}/commit-roundtable",
            json={
                "target_agent_ids": [a2["id"]],
                "contract_summary": "Use PostgreSQL UUID primary keys",
                "instruction": "Implement migration 001",
                "round_id": round_id,
            },
            headers=headers,
        )
        assert commit1.status_code == 200
        await asyncio.sleep(0.05)

        # Dispatch a second trunk turn while first trunk turn holds the lock
        handoff2 = await orchestrator.handle_corridor_mcp_call(
            device_id,
            {
                "agent_profile_id": a1["id"],
                "tool": "bee_handoff_task",
                "arguments": {
                    "peer_slug": "coder",
                    "contract_summary": "Follow-up index",
                    "task_instruction": "Add composite index",
                },
                "execution_mode": "trunk",
            },
        )
        assert handoff2["ok"] is True
        await asyncio.sleep(0.05)

        assert orchestrator.get_trunk_queue_counts([a2["id"]])[a2["id"]] == 1
        assert len(sent_turns) == 1  # Second turn is waiting cleanly on lock!

        # Release first trunk turn -> second trunk turn must immediately drain serially
        trunk_gate.set()
        await asyncio.sleep(0.18)

        assert orchestrator.get_trunk_queue_counts([a2["id"]])[a2["id"]] == 0
        assert len(sent_turns) == 2
        assert [t["execution_mode"] for t in sent_turns] == ["trunk", "trunk"]
    finally:
        await event_bus.unsubscribe_workspace(ws_id, ev_q)


async def test_blackboard_human_guardrails_agent_ledger_decisions_and_rollback(
    client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
):
    headers = {"Host": "127.0.0.1:4510"}
    dev_resp = await client.post("/api/v1/devices", json={"name": "bb-mac"}, headers=headers)
    device_id = dev_resp.json()["device"]["id"]
    monkeypatch.setattr(bridge_hub, "is_online", lambda did: did == device_id)

    async def _noop_send(did: str, payload: dict[str, Any]) -> bool:
        return True

    monkeypatch.setattr(bridge_hub, "send_json", _noop_send)

    ws_resp = await client.post("/api/v1/workspaces", json={"slug": "bb-desk", "name": "BB Desk"}, headers=headers)
    ws_id = ws_resp.json()["id"]

    # Seated worker at (1, 0) + isolated worker at (0, 2)
    seated = (
        await client.post(
            f"/api/v1/workspaces/{ws_id}/agents",
            json={
                "slug": "quoter",
                "display_name": "Quoter",
                "device_id": device_id,
                "provider_id": "codex",
                "working_dir": "/Users/your-user/workspace/quoter",
                "hex_q": 1,
                "hex_r": 0,
            },
            headers=headers,
        )
    ).json()
    isolated = (
        await client.post(
            f"/api/v1/workspaces/{ws_id}/agents",
            json={
                "slug": "island",
                "display_name": "Island",
                "device_id": device_id,
                "provider_id": "codex",
                "working_dir": "/Users/your-user/workspace/island",
                "hex_q": 0,
                "hex_r": 2,
            },
            headers=headers,
        )
    ).json()

    # 1. Human sets Charter Guardrails & initial Shared Ledger
    r1 = await client.put(
        f"/api/v1/workspaces/{ws_id}/blackboard",
        json={
            "content": "# Ledger\n\n- [ ] Check buyer domain",
            "guardrails": [
                {"key": "Payment", "value": "30% T/T deposit"},
                {"key": "FX Baseline", "value": "7.18"},
            ],
            "summary": "Init charter",
        },
        headers=headers,
    )
    assert r1.status_code == 200
    v_init = r1.json()["version"]
    assert len(r1.json()["guardrails"]) == 2

    # 2. Isolated worker is blocked from mutating Blackboard; seated worker can update Ledger & register Deliverable
    iso_res = await orchestrator.handle_corridor_mcp_call(
        device_id,
        {
            "agent_profile_id": isolated["id"],
            "tool": "bee_blackboard_update",
            "arguments": {"section_title": "Quote", "content": "FOB $11"},
            "execution_mode": "trunk",
        },
    )
    assert iso_res["ok"] is False

    upd_res = await orchestrator.handle_corridor_mcp_call(
        device_id,
        {
            "agent_profile_id": seated["id"],
            "tool": "bee_blackboard_update",
            "arguments": {
                "section_title": "DE 500pcs Quote",
                "content": "- FOB Shenzhen: $11.40/pc",
                "summary": "Added DE 500pcs FOB quote",
                "deliverable_path": "quotations/de-500pcs.md",
                "deliverable_title": "DE 500pcs Quotation",
            },
            "execution_mode": "trunk",
        },
    )
    assert upd_res["ok"] is True

    # Re-updating same section_title updates in place without duplicating headings, and preserves Human Guardrails!
    await orchestrator.handle_corridor_mcp_call(
        device_id,
        {
            "agent_profile_id": seated["id"],
            "tool": "bee_blackboard_update",
            "arguments": {
                "section_title": "DE 500pcs Quote",
                "content": "- FOB Shenzhen: $11.15/pc (revised)",
            },
            "execution_mode": "trunk",
        },
    )
    bb_now = (await client.get(f"/api/v1/workspaces/{ws_id}/blackboard", headers=headers)).json()
    assert bb_now["content"].count("## DE 500pcs Quote") == 1
    assert "$11.15/pc" in bb_now["content"]
    assert len(bb_now["guardrails"]) == 2
    assert bb_now["deliverables"][0]["path"] == "quotations/de-500pcs.md"
    assert bb_now["updated_by"] == "@quoter"

    # 3. Worker raises Decision -> Human resolves & promotes to Guardrail
    dec_res = await orchestrator.handle_corridor_mcp_call(
        device_id,
        {
            "agent_profile_id": seated["id"],
            "tool": "bee_blackboard_raise_decision",
            "arguments": {
                "question": "Buyer requests 60d OA terms; allow exception?",
                "context": "Order value $28,000",
                "options": ["Keep 30% T/T", "Offer Sight L/C"],
            },
            "execution_mode": "trunk",
        },
    )
    assert dec_res["ok"] is True
    bb_with_dec = (await client.get(f"/api/v1/workspaces/{ws_id}/blackboard", headers=headers)).json()
    dec_id = bb_with_dec["decisions"][0]["id"]
    assert bb_with_dec["decisions"][0]["status"] == "open"

    resolved = await client.post(
        f"/api/v1/workspaces/{ws_id}/blackboard/decisions/{dec_id}/resolve",
        json={
            "resolution": "Offer Sight L/C for orders > $25k",
            "save_as_guardrail_key": "Large Order Exception",
            "dispatch_to_agent": False,
        },
        headers=headers,
    )
    assert resolved.status_code == 200
    assert resolved.json()["decisions"][0]["status"] == "resolved"
    assert any(g["key"] == "Large Order Exception" for g in resolved.json()["guardrails"])

    # 4. Pin message & Rollback to v_init
    pinned = await client.post(
        f"/api/v1/workspaces/{ws_id}/blackboard/pin",
        json={"title": "Shipping Note", "content": "Use Yantian port", "source_author": "Quoter"},
        headers=headers,
    )
    assert pinned.status_code == 200
    assert "Use Yantian port" in pinned.json()["content"]

    rolled = await client.post(
        f"/api/v1/workspaces/{ws_id}/blackboard/rollback",
        json={"target_version": v_init},
        headers=headers,
    )
    assert rolled.status_code == 200
    assert "Use Yantian port" not in rolled.json()["content"]
    assert len(rolled.json()["guardrails"]) == 2
