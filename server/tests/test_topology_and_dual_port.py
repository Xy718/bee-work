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

    # 1. Unmentioned Blackboard Workspace message wakes ONLY Ring-1 arch directly on Main Session (coder at (0,2) stays untouched!)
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
    assert sent_turns[0]["execution_mode"] == "trunk"
    assert sent_turns[0]["system_prompt"] == ""  # Prefix frozen because external_session_id exists!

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
    # Verify shadow_fork consultation NEVER overwrote coder's bound main external_session_id
    ws_after_consult = (await client.get(f"/api/v1/workspaces/{ws_id}", headers=headers)).json()
    coder_detail = next(x for x in ws_after_consult["agents"] if x["slug"] == "coder")
    assert coder_detail["external_session_id"] == "main-sid-coder"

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


async def test_blackboard_multi_objective_auto_flow_blocker_and_human_rules(
    client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
):
    headers = {"Host": "127.0.0.1:4510"}
    dev_resp = await client.post("/api/v1/devices", json={"name": "bb-mac"}, headers=headers)
    device_id = dev_resp.json()["device"]["id"]
    monkeypatch.setattr(bridge_hub, "is_online", lambda did: did == device_id)

    turn_mode = {"reply": "Completed FOB quotation sheet."}

    async def _fake_send(did: str, payload: dict[str, Any]) -> bool:
        if payload.get("type") == "turn.start":
            tid = payload["turn_id"]

            async def _emit() -> None:
                await asyncio.sleep(0.02)
                await bridge_hub.dispatch_turn_event(
                    {
                        "turn_id": tid,
                        "driver_id": "codex.cli",
                        "event": {"type": "text_delta", "content": turn_mode["reply"]},
                    }
                )
                await bridge_hub.dispatch_turn_event(
                    {
                        "turn_id": tid,
                        "driver_id": "codex.cli",
                        "event": {"type": "done"},
                    }
                )

            asyncio.create_task(_emit())
        return True

    monkeypatch.setattr(bridge_hub, "send_json", _fake_send)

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

    # 1. Human sets Office Rules (bb.content) — strictly human-owned
    rules_md = "# Office Rules\n\n- Payment: 30% T/T deposit + 70% before shipment\n- Quote validity: 15 days"
    r1 = await client.put(
        f"/api/v1/workspaces/{ws_id}/blackboard",
        json={"content": rules_md, "summary": "Init office rules"},
        headers=headers,
    )
    assert r1.status_code == 200
    v_init = r1.json()["version"]

    # 2. Isolated worker is blocked from updating Blackboard; seated worker updates Progress WITHOUT touching Office Rules
    iso_res = await orchestrator.handle_corridor_mcp_call(
        device_id,
        {
            "agent_profile_id": isolated["id"],
            "tool": "bee_blackboard_update",
            "arguments": {"section_title": "DE 500pcs Quote", "content": "FOB $11"},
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
                "content": "Calculate FOB Shenzhen tiered pricing",
                "status": "in_progress",
            },
            "execution_mode": "trunk",
        },
    )
    assert upd_res["ok"] is True

    bb_now = (await client.get(f"/api/v1/workspaces/{ws_id}/blackboard", headers=headers)).json()
    assert bb_now["content"] == rules_md  # Office Rules remain 100% untouched by AI progress updates!

    objs = (await client.get(f"/api/v1/workspaces/{ws_id}/objectives", headers=headers)).json()["items"]
    assert len(objs) == 1
    assert objs[0]["title"] == "DE 500pcs Quote"

    # 3. Create second concurrent Objective + inline @Quoter step -> dispatch -> auto-transitions to done!
    obj2 = (
        await client.post(
            f"/api/v1/workspaces/{ws_id}/objectives",
            json={"title": "US Sample Follow-up"},
            headers=headers,
        )
    ).json()
    t2 = (
        await client.post(
            f"/api/v1/workspaces/{ws_id}/tasks",
            json={"title": "Prepare sample proforma invoice @Quoter", "objective_id": obj2["id"]},
            headers=headers,
        )
    ).json()
    assert t2["title"] == "Prepare sample proforma invoice"
    assert t2["assignee_agent_id"] == seated["id"]

    disp = await client.post(f"/api/v1/workspaces/{ws_id}/tasks/{t2['id']}/dispatch", headers=headers)
    assert disp.status_code == 200
    assert disp.json()["status"] == "in_progress"

    await asyncio.sleep(0.12)
    tasks_after = (await client.get(f"/api/v1/workspaces/{ws_id}/tasks", headers=headers)).json()["items"]
    t2_now = next(t for t in tasks_after if t["id"] == t2["id"])
    assert t2_now["status"] == "done"
    objs_after = (await client.get(f"/api/v1/workspaces/{ws_id}/objectives", headers=headers)).json()["items"]
    obj2_now = next(o for o in objs_after if o["id"] == obj2["id"])
    assert obj2_now["progress"] == 100

    # 4. Worker raises Blocker -> step becomes blocked -> Human resolves blocker -> dispatches & completes!
    dec_res = await orchestrator.handle_corridor_mcp_call(
        device_id,
        {
            "agent_profile_id": seated["id"],
            "tool": "bee_blackboard_raise_decision",
            "arguments": {
                "question": "Buyer requests 60d OA terms; allow Sight L/C?",
                "context": "Order value $28,000",
            },
            "execution_mode": "trunk",
        },
    )
    assert dec_res["ok"] is True
    tasks_blocked = (await client.get(f"/api/v1/workspaces/{ws_id}/tasks", headers=headers)).json()["items"]
    blocked_item = next(t for t in tasks_blocked if t["status"] == "blocked")
    assert "60d OA" in blocked_item["description"]

    unblock_resp = await client.post(
        f"/api/v1/workspaces/{ws_id}/tasks/{blocked_item['id']}/resolve-blocker",
        json={"resolution": "Approve Sight L/C for orders above $25k", "dispatch": True},
        headers=headers,
    )
    assert unblock_resp.status_code == 200
    assert unblock_resp.json()["status"] == "in_progress"

    await asyncio.sleep(0.12)
    tasks_resolved = (await client.get(f"/api/v1/workspaces/{ws_id}/tasks", headers=headers)).json()["items"]
    assert next(t for t in tasks_resolved if t["id"] == blocked_item["id"])["status"] == "done"

    # 5. Pin rule section & Rollback Office Rules to v_init
    pinned = await client.post(
        f"/api/v1/workspaces/{ws_id}/blackboard/pin",
        json={"title": "Shipping Port", "content": "Default FOB Yantian", "source_author": "Admin"},
        headers=headers,
    )
    assert pinned.status_code == 200
    assert "Default FOB Yantian" in pinned.json()["content"]

    rolled = await client.post(
        f"/api/v1/workspaces/{ws_id}/blackboard/rollback",
        json={"target_version": v_init},
        headers=headers,
    )
    assert rolled.status_code == 200
    assert rolled.json()["content"] == rules_md

    # 6. Direct Objective Launch (auto_dispatch=True) auto-creates lead step, dispatches, and converges to 100%
    obj3 = (
        await client.post(
            f"/api/v1/workspaces/{ws_id}/objectives",
            json={"title": "Audit EU CE Packaging", "auto_dispatch": True},
            headers=headers,
        )
    ).json()
    await asyncio.sleep(0.12)
    objs_final = (await client.get(f"/api/v1/workspaces/{ws_id}/objectives", headers=headers)).json()["items"]
    obj3_now = next(o for o in objs_final if o["id"] == obj3["id"])
    assert obj3_now["progress"] == 100

    # 7. Structured Office Rules toggle & per-worker scope filtering
    rules_upd = await client.put(
        f"/api/v1/workspaces/{ws_id}/blackboard",
        json={
            "rules": [
                {
                    "title": "Payment Baseline",
                    "content": "30% T/T deposit",
                    "enabled": True,
                    "require_approval": True,
                    "agent_ids": [],
                },
                {
                    "title": "Promo Discount",
                    "content": "Allow 5% seasonal discount",
                    "enabled": False,
                    "require_approval": False,
                    "agent_ids": [],
                },
                {
                    "title": "Island Only Rule",
                    "content": "Only for island worker",
                    "enabled": True,
                    "require_approval": False,
                    "agent_ids": [isolated["id"]],
                },
            ],
            "summary": "Configure structured rules",
        },
        headers=headers,
    )
    assert rules_upd.status_code == 200
    assert len(rules_upd.json()["rules"]) == 3

    neighbors_res = await orchestrator.handle_corridor_mcp_call(
        device_id,
        {
            "agent_profile_id": seated["id"],
            "tool": "bee_corridor_neighbors",
            "arguments": {},
            "execution_mode": "trunk",
        },
    )
    assert neighbors_res["ok"] is True
    quoter_rules = neighbors_res["result"]["office_rules"]
    assert "Payment Baseline" in quoter_rules
    assert "Promo Discount" not in quoter_rules  # Disabled rule is excluded!
    assert "Island Only Rule" not in quoter_rules  # Scoped to another worker is excluded!

    # 8. Group-chat @worker objective skill MCP tool (`bee_blackboard_create_objective`) + worker available-skills endpoint
    await client.post(
        f"/api/v1/workspaces/{ws_id}/agents",
        json={
            "slug": "compliance",
            "display_name": "Compliance",
            "device_id": device_id,
            "provider_id": "codex",
            "working_dir": "/Users/your-user/workspace/compliance",
            "hex_q": 0,
            "hex_r": -1,
        },
        headers=headers,
    )
    # Lay a corridor at (1, -1) so Quoter (1, 0) and Compliance (0, -1) are directly connected too
    await client.post(
        f"/api/v1/workspaces/{ws_id}/corridors",
        json={"hex_q": 1, "hex_r": -1, "label": "Compliance Link"},
        headers=headers,
    )

    create_obj_res = await orchestrator.handle_corridor_mcp_call(
        device_id,
        {
            "agent_profile_id": seated["id"],
            "tool": "bee_blackboard_create_objective",
            "arguments": {
                "title": "UK 1000pcs Pendant Lamp Inquiry",
                "description": "FOB Shenzhen + UKCA compliance check",
                "steps": [
                    {"title": "Calculate FOB 1000pcs quote", "assignee_slug": "quoter", "status": "in_progress"},
                    {"title": "Verify UKCA certificate", "assignee_slug": "compliance", "status": "todo"},
                ],
            },
            "execution_mode": "trunk",
        },
    )
    assert create_obj_res["ok"] is True
    created_obj_id = create_obj_res["result"]["objective_id"]
    step_ids = [s["task_id"] for s in create_obj_res["result"]["steps"]]
    assert len(step_ids) == 2

    # Handoff reuses the pre-created todo Kanban card instead of creating an orphan duplicate
    handoff_res = await orchestrator.handle_corridor_mcp_call(
        device_id,
        {
            "agent_profile_id": seated["id"],
            "tool": "bee_handoff_task",
            "arguments": {
                "peer_slug": "compliance",
                "objective_id": created_obj_id,
                "task_id": step_ids[1],
                "contract_summary": "1000pcs 24V LED pendant lamp",
                "task_instruction": "Verify UKCA & RoHS requirements",
            },
            "execution_mode": "trunk",
        },
    )
    assert handoff_res["ok"] is True
    await asyncio.sleep(0.12)

    obj_tasks = [
        t
        for t in (await client.get(f"/api/v1/workspaces/{ws_id}/tasks", headers=headers)).json()["items"]
        if t["objective_id"] == created_obj_id
    ]
    assert len(obj_tasks) == 2  # No duplicate card created!
    assert next(t for t in obj_tasks if t["id"] == step_ids[1])["status"] == "done"

    avail_skills_resp = await client.get(f"/api/v1/agents/{seated['id']}/available-skills", headers=headers)
    assert avail_skills_resp.status_code == 200
    avail_slugs = [s["slug"] for s in avail_skills_resp.json()["items"]]
    assert "bee-objective" in avail_slugs


async def test_roundtable_order_new_worker_appended_last_and_all_pass_fallback(
    client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
):
    headers = {"Host": "127.0.0.1:4510"}
    dev_resp = await client.post("/api/v1/devices", json={"name": "rt-order-mac"}, headers=headers)
    device_id = dev_resp.json()["device"]["id"]
    monkeypatch.setattr(bridge_hub, "is_online", lambda did: did == device_id)

    ws_id = (
        await client.post("/api/v1/workspaces", json={"slug": "rt-order", "name": "RT Order"}, headers=headers)
    ).json()["id"]

    w1 = (
        await client.post(
            f"/api/v1/workspaces/{ws_id}/agents",
            json={
                "slug": "sales",
                "display_name": "Sales",
                "device_id": device_id,
                "provider_id": "codex",
                "hex_q": 1,
                "hex_r": 0,
            },
            headers=headers,
        )
    ).json()
    w2 = (
        await client.post(
            f"/api/v1/workspaces/{ws_id}/agents",
            json={
                "slug": "docs",
                "display_name": "Docs",
                "device_id": device_id,
                "provider_id": "codex",
                "hex_q": 0,
                "hex_r": -1,
            },
            headers=headers,
        )
    ).json()
    # Newly added worker MUST default to the very end even if marked coordinator
    w3 = (
        await client.post(
            f"/api/v1/workspaces/{ws_id}/agents",
            json={
                "slug": "newcomer",
                "display_name": "Newcomer",
                "device_id": device_id,
                "provider_id": "codex",
                "is_coordinator": True,
                "hex_q": -1,
                "hex_r": 0,
            },
            headers=headers,
        )
    ).json()

    ws_data = (await client.get(f"/api/v1/workspaces/{ws_id}", headers=headers)).json()
    assert ws_data["roundtable_order"] == [w1["id"], w2["id"], w3["id"]]

    call_log: list[tuple[str, bool]] = []
    mode_state = {"topic": "domain_docs"}

    async def _fake_rt_send(did: str, payload: dict[str, Any]) -> bool:
        if payload.get("type") != "turn.start":
            return True
        tid = payload["turn_id"]
        aid = payload["agent_profile_id"]
        prompt_str = str(payload.get("prompt") or "")
        is_fb = "Fallback responder rule:" in prompt_str
        call_log.append((aid, is_fb))

        if is_fb:
            reply_text = f"Fallback reply from {aid}"
        elif mode_state["topic"] == "domain_docs":
            reply_text = "CE certificate checklist ready." if aid == w2["id"] else "[PASS]"
        else:
            reply_text = "[PASS]"

        async def _emit() -> None:
            await asyncio.sleep(0.02)
            await bridge_hub.dispatch_turn_event(
                {
                    "turn_id": tid,
                    "agent_profile_id": aid,
                    "driver_id": "codex.cli",
                    "event": {"type": "text_delta", "content": reply_text},
                }
            )
            await bridge_hub.dispatch_turn_event(
                {
                    "turn_id": tid,
                    "agent_profile_id": aid,
                    "driver_id": "codex.cli",
                    "event": {"type": "done"},
                }
            )

        asyncio.create_task(_emit())
        return True

    monkeypatch.setattr(bridge_hub, "send_json", _fake_rt_send)

    # Case 1: Specialist w2 answers directly -> ZERO fallback turn triggered!
    await client.post(f"/api/v1/workspaces/{ws_id}/chat", json={"content": "Check CE requirements"}, headers=headers)
    await asyncio.sleep(0.16)
    assert not any(is_fb for _, is_fb in call_log)
    msgs_1 = (await client.get(f"/api/v1/workspaces/{ws_id}/messages", headers=headers)).json()["items"]
    replies_1 = [m for m in msgs_1 if m["sender_type"] == "agent"]
    assert len(replies_1) == 1
    assert replies_1[0]["sender_id"] == w2["id"]

    # Case 2: Reorder group chat sequence to [w2, w3, w1], then send general greeting where all 3 PASS -> w2 (#1) answers!
    reorder_res = await client.put(
        f"/api/v1/workspaces/{ws_id}/roundtable-order",
        json={"agent_ids": [w2["id"], w3["id"], w1["id"]]},
        headers=headers,
    )
    assert reorder_res.status_code == 200
    assert reorder_res.json()["roundtable_order"] == [w2["id"], w3["id"], w1["id"]]

    # Adding a 4th worker appends strictly to the end of custom order
    w4 = (
        await client.post(
            f"/api/v1/workspaces/{ws_id}/agents",
            json={
                "slug": "late-joiner",
                "display_name": "Late Joiner",
                "device_id": device_id,
                "provider_id": "codex",
                "hex_q": 0,
                "hex_r": 1,
            },
            headers=headers,
        )
    ).json()
    ws_after_add = (await client.get(f"/api/v1/workspaces/{ws_id}", headers=headers)).json()
    assert ws_after_add["roundtable_order"] == [w2["id"], w3["id"], w1["id"], w4["id"]]

    call_log.clear()
    mode_state["topic"] = "greeting"
    await client.post(f"/api/v1/workspaces/{ws_id}/chat", json={"content": "你们好？"}, headers=headers)
    await asyncio.sleep(0.22)
    fb_calls = [aid for aid, is_fb in call_log if is_fb]
    assert fb_calls == [w2["id"]]
    msgs_2 = (await client.get(f"/api/v1/workspaces/{ws_id}/messages", headers=headers)).json()["items"]
    replies_2 = [m for m in msgs_2 if m["sender_type"] == "agent"]
    assert len(replies_2) == 2
    assert replies_2[-1]["sender_id"] == w2["id"]
    assert f"Fallback reply from {w2['id']}" in replies_2[-1]["content"]


async def test_task_proposal_human_and_peer_ai_confirmation_with_blackboard_kanban_sync(
    client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
):
    headers = {"Host": "127.0.0.1:4510"}
    dev_resp = await client.post("/api/v1/devices", json={"name": "task-prop-mac"}, headers=headers)
    device_id = dev_resp.json()["device"]["id"]
    bridge_token = dev_resp.json()["bridge_token"]
    monkeypatch.setattr(bridge_hub, "is_online", lambda did: did == device_id)

    dispatched_prompts: list[tuple[str, str]] = []

    async def _fake_send(did: str, payload: dict[str, Any]) -> bool:
        if payload.get("type") != "turn.start":
            return True
        tid = payload["turn_id"]
        aid = payload["agent_profile_id"]
        prompt_str = str(payload.get("prompt") or "")
        dispatched_prompts.append((aid, prompt_str))

        async def _emit() -> None:
            await asyncio.sleep(0.02)
            await bridge_hub.dispatch_turn_event(
                {
                    "turn_id": tid,
                    "agent_profile_id": aid,
                    "driver_id": "codex.cli",
                    "event": {"type": "text_delta", "content": "Task executed cleanly."},
                }
            )
            await bridge_hub.dispatch_turn_event(
                {
                    "turn_id": tid,
                    "agent_profile_id": aid,
                    "driver_id": "codex.cli",
                    "event": {"type": "done"},
                }
            )

        asyncio.create_task(_emit())
        return True

    monkeypatch.setattr(bridge_hub, "send_json", _fake_send)

    ws = (
        await client.post(
            "/api/v1/workspaces",
            json={"slug": "trade-room", "name": "Trade Room"},
            headers=headers,
        )
    ).json()
    ws_id = ws["id"]

    costing = (
        await client.post(
            f"/api/v1/workspaces/{ws_id}/agents",
            json={
                "slug": "costing",
                "display_name": "Costing",
                "device_id": device_id,
                "provider_id": "codex",
                "hex_q": 1,
                "hex_r": 0,
            },
            headers=headers,
        )
    ).json()
    lead = (
        await client.post(
            f"/api/v1/workspaces/{ws_id}/agents",
            json={
                "slug": "lead",
                "display_name": "Lead",
                "device_id": device_id,
                "provider_id": "codex",
                "hex_q": 1,
                "hex_r": -1,
            },
            headers=headers,
        )
    ).json()
    docs = (
        await client.post(
            f"/api/v1/workspaces/{ws_id}/agents",
            json={
                "slug": "docs",
                "display_name": "Docs",
                "device_id": device_id,
                "provider_id": "codex",
                "hex_q": 0,
                "hex_r": -1,
            },
            headers=headers,
        )
    ).json()

    # 1. Worker proposes a task via Bridge Device Bearer token targeting workspace by slug ("trade-room") for human confirmation
    bridge_headers = {**headers, "Authorization": f"Bearer {bridge_token}"}
    prop_http = await client.post(
        "/api/v1/workspaces/trade-room/task-proposals",
        json={
            "title": "Generate DE 500pcs formal PI",
            "summary": "FOB $12.40, gross margin 24%",
            "instruction": "Draft formal PI and CE checklist",
            "assignee": "@docs",
            "confirm_by": "human",
            "proposer_slug": "costing",
        },
        headers=bridge_headers,
    )
    assert prop_http.status_code == 201
    p1 = prop_http.json()["proposal"]
    assert p1["state"] == "pending"
    assert p1["confirm_mode"] == "human"
    assert p1["assignee_slug"] == "docs"

    # AI worker MUST NOT be allowed to approve a human-confirmation proposal
    unauth_ai = await orchestrator.handle_corridor_mcp_call(
        device_id,
        {
            "agent_profile_id": lead["id"],
            "tool": "bee_decide_task",
            "arguments": {"proposal_id": p1["id"], "action": "approve", "note": "Trying to bypass human"},
            "execution_mode": "trunk",
        },
    )
    assert unauth_ai["ok"] is False
    assert "human confirmation" in unauth_ai["error"]

    # Human approves via REST endpoint -> creates Central Blackboard Kanban card -> executes -> auto-completes to done!
    human_app = await client.post(
        f"/api/v1/workspaces/trade-room/task-proposals/{p1['id']}/decision",
        json={"action": "approve", "note": "Margin approved"},
        headers=headers,
    )
    assert human_app.status_code == 200
    linked_tid = human_app.json()["task_id"]
    assert linked_tid

    await asyncio.sleep(0.14)
    tasks_list = (await client.get(f"/api/v1/workspaces/{ws_id}/tasks", headers=headers)).json()["items"]
    kanban_card = next(t for t in tasks_list if t["id"] == linked_tid)
    assert kanban_card["status"] == "done"
    assert kanban_card["assignee_agent_id"] == docs["id"]

    props_after = (await client.get("/api/v1/workspaces/trade-room/task-proposals", headers=headers)).json()["items"]
    p1_after = next(p for p in props_after if p["id"] == p1["id"])
    assert p1_after["state"] == "done"
    assert p1_after["decided_by_type"] == "human"

    # 2. Worker proposes a task requiring specific peer AI (@lead) confirmation -> wakes @lead -> @lead approves via MCP
    dispatched_prompts.clear()
    prop_peer = await orchestrator.handle_corridor_mcp_call(
        device_id,
        {
            "agent_profile_id": costing["id"],
            "tool": "bee_propose_task",
            "arguments": {
                "title": "Verify UKCA lighting label spec",
                "summary": "24V DC indoor fixture",
                "instruction": "Produce UKCA label checklist",
                "assignee": "@docs",
                "confirm_by": "@lead",
            },
            "execution_mode": "trunk",
        },
    )
    assert prop_peer["ok"] is True
    p2 = prop_peer["result"]
    assert p2["confirm_mode"] == "agent"
    assert p2["confirm_agent_slug"] == "lead"

    await asyncio.sleep(0.08)
    # Confirm @lead received the automatic review turn
    assert any(aid == lead["id"] and p2["id"] in prm for aid, prm in dispatched_prompts)

    # Wrong AI (@docs) cannot approve a proposal designated for @lead
    wrong_ai = await orchestrator.handle_corridor_mcp_call(
        device_id,
        {
            "agent_profile_id": docs["id"],
            "tool": "bee_decide_task",
            "arguments": {"proposal_id": p2["id"], "action": "approve"},
            "execution_mode": "trunk",
        },
    )
    assert wrong_ai["ok"] is False

    # Designated reviewer (@lead) approves -> dispatches to @docs -> converges to done
    lead_ok = await orchestrator.handle_corridor_mcp_call(
        device_id,
        {
            "agent_profile_id": lead["id"],
            "tool": "bee_decide_task",
            "arguments": {"proposal_id": p2["id"], "action": "approve", "note": "Spec verified"},
            "execution_mode": "trunk",
        },
    )
    assert lead_ok["ok"] is True
    await asyncio.sleep(0.14)

    props_final = (await client.get("/api/v1/workspaces/trade-room/task-proposals", headers=headers)).json()["items"]
    p2_final = next(p for p in props_final if p["id"] == p2["id"])
    assert p2_final["state"] == "done"
    assert p2_final["decided_by_slug"] == "lead"

    # 3. Rule conflict flag forces human confirmation even if confirm_by="@lead" was passed
    prop_conflict = await orchestrator.handle_corridor_mcp_call(
        device_id,
        {
            "agent_profile_id": costing["id"],
            "tool": "bee_propose_task",
            "arguments": {
                "title": "Special 60-day OA credit quote",
                "confirm_by": "@lead",
                "rule_conflict": True,
            },
            "execution_mode": "trunk",
        },
    )
    assert prop_conflict["ok"] is True
    assert prop_conflict["result"]["confirm_mode"] == "human"
    assert prop_conflict["result"]["forced_human_confirm"] is True


async def test_phase1_roster_context_and_other_colleagues_self_intro_rule(
    client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
):
    headers = {"Host": "127.0.0.1:4510"}
    dev_resp = await client.post("/api/v1/devices", json={"name": "intro-mac"}, headers=headers)
    device_id = dev_resp.json()["device"]["id"]
    monkeypatch.setattr(bridge_hub, "is_online", lambda did: did == device_id)

    ws_id = (
        await client.post("/api/v1/workspaces", json={"slug": "intro-room", "name": "Intro Room"}, headers=headers)
    ).json()["id"]

    lead = (
        await client.post(
            f"/api/v1/workspaces/{ws_id}/agents",
            json={
                "slug": "trade-lead",
                "display_name": "外贸业务主管",
                "role_title": "B2B Sales Lead",
                "device_id": device_id,
                "provider_id": "codex",
                "hex_q": 1,
                "hex_r": 0,
            },
            headers=headers,
        )
    ).json()
    costing = (
        await client.post(
            f"/api/v1/workspaces/{ws_id}/agents",
            json={
                "slug": "costing-supply",
                "display_name": "核价与供应链",
                "role_title": "Costing",
                "device_id": device_id,
                "provider_id": "codex",
                "hex_q": 0,
                "hex_r": -1,
            },
            headers=headers,
        )
    ).json()
    docs = (
        await client.post(
            f"/api/v1/workspaces/{ws_id}/agents",
            json={
                "slug": "docs-compliance",
                "display_name": "单证与合规专员",
                "role_title": "Compliance",
                "device_id": device_id,
                "provider_id": "codex",
                "hex_q": -1,
                "hex_r": 0,
            },
            headers=headers,
        )
    ).json()

    captured_prompts: dict[str, str] = {}
    phase = {"step": "greeting_all"}

    async def _fake_send(did: str, payload: dict[str, Any]) -> bool:
        if payload.get("type") != "turn.start":
            return True
        tid = payload["turn_id"]
        aid = payload["agent_profile_id"]
        prm = str(payload.get("prompt") or "")
        captured_prompts[aid] = prm

        if phase["step"] == "greeting_all":
            # Default behavior under negative-only filter: room-wide '你们好呀' is NOT irrelevant -> everyone replies!
            assert "[When NOT to Reply — Negative-Only `[PASS]` Filter" in prm
            assert "'你们好', '你们好呀'" in prm
            text = f"你好呀，我是 {aid}。"
        elif phase["step"] == "single_reply_lead":
            text = "我刚盘点完询盘优先级。" if aid == lead["id"] else "[PASS]"
        elif phase["step"] == "others_intro":
            if "YOU @trade-lead were the most recent worker who spoke" in prm:
                text = "[PASS]"
            elif "exclude @trade-lead and INCLUDE you!" in prm:
                text = f"我是 {aid}，负责本岗位工作。"
            else:
                text = "[PASS]"
        elif phase["step"] == "at_exclude_lead":
            text = "[PASS]" if aid == lead["id"] else f"在的，我是 {aid}。"
        elif phase["step"] == "third_person_at":
            # "@trade-lead 你先拿 @costing-supply 算好的底价汇总一下" -> Rule #2: costing-supply passes, trade-lead answers!
            assert "[When NOT to Reply — Negative-Only `[PASS]` Filter" in prm
            text = "收到，我来汇总底价。" if aid == lead["id"] else "[PASS]"
        elif phase["step"] == "plain_name_plus_at":
            # "外贸业务主管，你先拿 @costing-supply 算好的底价汇总一下" -> lead answers, others pass!
            text = "好的，马上整合。" if aid == lead["id"] else "[PASS]"
        else:
            # Pure 1-on-1 direct @mention -> raw trunk prompt without [PASS] filter
            assert "[When NOT to Reply" not in prm
            text = "FOB 深圳 $12.40。"

        async def _emit() -> None:
            await asyncio.sleep(0.02)
            await bridge_hub.dispatch_turn_event(
                {
                    "turn_id": tid,
                    "agent_profile_id": aid,
                    "driver_id": "codex.cli",
                    "event": {"type": "text_delta", "content": text},
                }
            )
            await bridge_hub.dispatch_turn_event(
                {
                    "turn_id": tid,
                    "agent_profile_id": aid,
                    "driver_id": "codex.cli",
                    "event": {"type": "done"},
                }
            )

        asyncio.create_task(_emit())
        return True

    monkeypatch.setattr(bridge_hub, "send_json", _fake_send)

    # Round 1: "你们好呀" -> all 3 seated workers reply in Phase 1 (zero fallback needed!)
    await client.post(f"/api/v1/workspaces/{ws_id}/chat", json={"content": "你们好呀"}, headers=headers)
    await asyncio.sleep(0.18)
    msgs_r1 = [
        m
        for m in (await client.get(f"/api/v1/workspaces/{ws_id}/messages", headers=headers)).json()["items"]
        if m["sender_type"] == "agent"
    ]
    assert {m["sender_id"] for m in msgs_r1} == {lead["id"], costing["id"], docs["id"]}

    # Round 2: Specialist lead speaks alone so lead becomes the most recent speaker
    phase["step"] = "single_reply_lead"
    await client.post(f"/api/v1/workspaces/{ws_id}/chat", json={"content": "汇报下询盘优先级"}, headers=headers)
    await asyncio.sleep(0.18)

    # Round 3: "除了你呢？这个办公室的其他人都介绍一下自己" -> lead passes, both colleagues reply for themselves!
    captured_prompts.clear()
    phase["step"] = "others_intro"
    await client.post(
        f"/api/v1/workspaces/{ws_id}/chat",
        json={"content": "除了你呢？这个办公室的其他人都介绍一下自己"},
        headers=headers,
    )
    await asyncio.sleep(0.18)

    assert "[Blackboard Workspace Roster (Reply Order)]" in captured_prompts[costing["id"]]
    assert "1. @trade-lead (外贸业务主管)" in captured_prompts[costing["id"]]
    assert "2. @costing-supply (核价与供应链) [Costing] <-- YOU" in captured_prompts[costing["id"]]

    msgs_r3 = [
        m
        for m in (await client.get(f"/api/v1/workspaces/{ws_id}/messages", headers=headers)).json()["items"]
        if m["sender_type"] == "agent"
    ][4:]
    assert {m["sender_id"] for m in msgs_r3} == {costing["id"], docs["id"]}

    # Round 4: Explicit @ exclusion ("除了 @trade-lead 其他人都在吗") -> routes to roundtable, NOT 1-worker trunk!
    captured_prompts.clear()
    phase["step"] = "at_exclude_lead"
    await client.post(
        f"/api/v1/workspaces/{ws_id}/chat",
        json={"content": "除了 @trade-lead 其他人都在吗"},
        headers=headers,
    )
    await asyncio.sleep(0.18)
    assert set(captured_prompts.keys()) == {lead["id"], costing["id"], docs["id"]}

    # Round 5: Rule #2 third-person @mention ("@trade-lead 你先拿 @costing-supply 算好的底价汇总一下")
    # Only wakes the 2 @mentioned targets (docs is untouched!), and costing-supply can [PASS]!
    captured_prompts.clear()
    phase["step"] = "third_person_at"
    await client.post(
        f"/api/v1/workspaces/{ws_id}/chat",
        json={"content": "@trade-lead 你先拿 @costing-supply 算好的底价汇总一下"},
        headers=headers,
    )
    await asyncio.sleep(0.18)
    assert set(captured_prompts.keys()) == {lead["id"], costing["id"]}

    # Round 6: Plain display_name + third-person @mention ("外贸业务主管，你先拿 @costing-supply 算好的底价汇总一下")
    captured_prompts.clear()
    phase["step"] = "plain_name_plus_at"
    await client.post(
        f"/api/v1/workspaces/{ws_id}/chat",
        json={"content": "外贸业务主管，你先拿 @costing-supply 算好的底价汇总一下"},
        headers=headers,
    )
    await asyncio.sleep(0.18)
    assert lead["id"] in captured_prompts and costing["id"] in captured_prompts

    # Round 7: Pure 1-on-1 direct @mention ("@costing-supply 算一下 FOB 底价") -> ONLY wakes costing-supply directly!
    captured_prompts.clear()
    phase["step"] = "pure_direct_at"
    await client.post(
        f"/api/v1/workspaces/{ws_id}/chat",
        json={"content": "@costing-supply 算一下 FOB 底价"},
        headers=headers,
    )
    await asyncio.sleep(0.18)
    assert set(captured_prompts.keys()) == {costing["id"]}




