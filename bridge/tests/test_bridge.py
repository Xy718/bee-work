from __future__ import annotations

from pathlib import Path

import pytest

from bee_bridge.client import build_ws_target
from bee_bridge.config import BridgeConfig, CustomProviderConfig, build_enhanced_env
from bee_bridge.drivers.base import TurnRequest
from bee_bridge.fs_tools import git_diff, git_status, read_text_file, write_attachment
from bee_bridge.providers.antigravity import _build_agy_cmd, parse_agy_stream_line
from bee_bridge.providers.claude import _build_claude_cmd, parse_claude_stream_line
from bee_bridge.providers.codex import _build_codex_cmd, parse_codex_stream_line
from bee_bridge.providers.registry import ProviderRegistry
from bee_bridge.security import PathAccessError, validate_path_in_roots
from bee_bridge.skill_sync import sync_skills_to_working_dir
from bee_bridge.status_server import BridgeRuntimeStatus, LocalStatusServer


async def test_local_status_server_and_probe_refresh(tmp_path: Path):
    import httpx

    refreshed = {"called": False}

    async def _on_refresh() -> None:
        refreshed["called"] = True

    cfg_file = tmp_path / "bridge.json"
    cfg = BridgeConfig(local_status_port=14519, allowed_roots=[str(tmp_path)])
    state = BridgeRuntimeStatus(connected=True, server_url="https://example.com")
    srv = LocalStatusServer(cfg, state, on_refresh_probe=_on_refresh, config_path=cfg_file)
    await srv.start()
    try:
        async with httpx.AsyncClient() as ac:
            r0 = await ac.get("http://127.0.0.1:14519/")
            assert r0.status_code == 200
            assert r0.json()["ui"] == "BeeBridge.app"

            r1 = await ac.get("http://127.0.0.1:14519/status")
            assert r1.status_code == 200
            assert r1.json()["connected"] is True

            r2 = await ac.post("http://127.0.0.1:14519/api/local/probe-refresh")
            assert r2.status_code == 200
            assert r2.json()["ok"] is True
            assert refreshed["called"] is True

            r3 = await ac.post(
                "http://127.0.0.1:14519/api/local/config",
                json={"device_name": "tactical-mac", "extra_skill_dirs": [str(tmp_path)]},
            )
            assert r3.status_code == 200
            assert r3.json()["config"]["device_name"] == "tactical-mac"
            assert r3.json()["config"]["extra_skill_dirs"] == [str(tmp_path)]
    finally:
        await srv.stop()


def test_allowed_roots_sandbox(tmp_path: Path):
    allowed = tmp_path / "workspace"
    allowed.mkdir()
    sub = allowed / "project"
    sub.mkdir()
    outside = tmp_path / "secret"
    outside.mkdir()

    assert validate_path_in_roots(str(sub), [str(allowed)]) == sub.resolve()
    with pytest.raises(PathAccessError):
        validate_path_in_roots(str(outside), [str(allowed)])


def test_build_ws_target_with_connect_host():
    uri, kwargs = build_ws_target("https://bee-work.example.com", "alb.example.net")
    assert uri == "wss://bee-work.example.com/api/v1/bridge/ws"
    assert kwargs["host"] == "alb.example.net"
    assert kwargs["port"] == 443
    assert kwargs["server_hostname"] == "bee-work.example.com"


def test_parse_claude_and_codex_jsonl():
    c_state: dict = {}
    c_events = parse_claude_stream_line(
        '{"type":"stream_event","session_id":"sess-1","event":{"type":"content_block_delta","delta":{"type":"text_delta","text":"hello"}}}',
        c_state,
    )
    assert [e.type for e in c_events] == ["session_ref", "text_delta"]
    assert c_events[1].content == "hello"

    x_state: dict = {}
    x1 = parse_codex_stream_line('{"type":"thread.started","thread_id":"th-99"}', x_state)
    x2 = parse_codex_stream_line('{"type":"item.completed","item":{"type":"agent_message","text":"ok"}}', x_state)
    x3 = parse_codex_stream_line(
        '{"type":"turn.completed","usage":{"input_tokens":10,"output_tokens":5,"cached_input_tokens":2}}',
        x_state,
    )
    assert x1[0].type == "session_ref" and x1[0].content == "th-99"
    assert x2[0].type == "text_delta" and x2[0].content == "ok"
    assert x3[0].type == "usage" and x3[0].data["prompt_tokens"] == 10


async def test_provider_registry_cli_only_drivers(tmp_path: Path):
    cfg = BridgeConfig(allowed_roots=[str(tmp_path)])
    reg = ProviderRegistry(cfg)
    report = await reg.probe_all()
    for p in report:
        for drv in p["drivers"]:
            assert drv["driver_id"].endswith(".cli")


def test_permission_mode_command_builders():
    req_plan = TurnRequest(
        turn_id="t1",
        agent_profile_id="ag-1",
        provider_id="claude",
        driver_id="claude.cli",
        model="sonnet",
        working_dir="/tmp",
        prompt="inspect code",
        permission_mode="plan",
    )
    claude_args, _ = _build_claude_cmd("claude", req_plan)
    assert "--permission-mode" in claude_args
    assert claude_args[claude_args.index("--permission-mode") + 1] == "plan"

    codex_exec_args, _ = _build_codex_cmd(
        "codex",
        TurnRequest(
            turn_id="t2",
            agent_profile_id="ag-2",
            provider_id="codex",
            driver_id="codex.cli",
            model="",
            working_dir="/tmp",
            prompt="edit",
            permission_mode="acceptEdits",
        ),
    )
    assert "-s" not in codex_exec_args and "--approve-for-me" in codex_exec_args

    codex_resume_args, _ = _build_codex_cmd(
        "codex",
        TurnRequest(
            turn_id="t3",
            agent_profile_id="ag-3",
            provider_id="codex",
            driver_id="codex.cli",
            model="",
            working_dir="/tmp",
            prompt="continue",
            external_session_id="sess-9",
            permission_mode="plan",
        ),
    )
    assert "-s" not in codex_resume_args
    assert "-c" in codex_resume_args
    assert 'sandbox_mode="read-only"' in codex_resume_args

    agy_bypass_args, _ = _build_agy_cmd(
        "agy",
        TurnRequest(
            turn_id="t4",
            agent_profile_id="ag-4",
            provider_id="antigravity",
            driver_id="antigravity.cli",
            model="",
            working_dir="/tmp",
            prompt="ship",
            permission_mode="bypassPermissions",
        ),
    )
    assert "--dangerously-skip-permissions" in agy_bypass_args


def test_fs_tools_binary_attachment_and_git_diff(tmp_path: Path):
    import base64
    import subprocess

    repo = tmp_path / "repo"
    repo.mkdir()
    cfg = BridgeConfig(allowed_roots=[str(tmp_path)])

    # Binary vs text detection
    bin_file = repo / "compiled.pyc"
    bin_file.write_bytes(b"\xcb\r\r\n\x00\x00\x00\x00binary-payload")
    bin_res = read_text_file(cfg, str(bin_file))
    assert bin_res["is_binary"] is True
    assert bin_res["content"] == ""

    txt_file = repo / "README.md"
    txt_file.write_text("# Hello\nLine 1\n", encoding="utf-8")
    txt_res = read_text_file(cfg, str(txt_file))
    assert txt_res["is_binary"] is False
    assert "# Hello" in txt_res["content"]

    # Attachment upload inside sandbox
    png_b64 = "data:image/png;base64," + base64.b64encode(b"\x89PNG\r\n\x1a\nfake").decode("ascii")
    att = write_attachment(cfg, str(repo), "quote sheet?.png", png_b64)
    assert att["rel_path"].startswith(".bee-attachments/")
    assert Path(att["path"]).exists()

    # Git status & diff (including modified + untracked files, excluding .bee-attachments)
    subprocess.run(["git", "-C", str(repo), "init", "-b", "main"], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(repo), "config", "user.email", "test@example.com"], check=True)
    subprocess.run(["git", "-C", str(repo), "config", "user.name", "Test"], check=True)
    subprocess.run(["git", "-C", str(repo), "add", "README.md"], check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-m", "init"], check=True, capture_output=True)

    txt_file.write_text("# Hello\nLine 1\nLine 2\n", encoding="utf-8")
    (repo / "notes.txt").write_text("untracked note\n", encoding="utf-8")

    st = git_status(cfg, str(repo))
    assert st["is_git"] is True
    assert st["branch"] == "main"
    paths = {f["path"]: f["status"] for f in st["files"]}
    assert paths.get("README.md") == "M"
    assert paths.get("notes.txt") == "U"
    assert not any(p.startswith(".bee-attachments/") for p in paths)

    diff_all = git_diff(cfg, str(repo))
    assert diff_all["is_git"] is True
    assert "+Line 2" in diff_all["diff"]
    assert "+untracked note" in diff_all["diff"]


def test_skill_sync_writes_and_removes(tmp_path: Path):
    project = tmp_path / "proj"
    project.mkdir()
    cfg = BridgeConfig(allowed_roots=[str(tmp_path)])
    reg = ProviderRegistry(cfg)

    res = sync_skills_to_working_dir(
        config=cfg,
        registry=reg,
        provider_id="claude",
        working_dir=str(project),
        skills=[{"slug": "code-review", "content_md": "# Review\nCheck diff"}],
    )
    skill_path = project / ".claude/skills/code-review/SKILL.md"
    assert skill_path.exists()
    assert len(res["synced"]) == 1

    res2 = sync_skills_to_working_dir(
        config=cfg,
        registry=reg,
        provider_id="claude",
        working_dir=str(project),
        skills=[],
        remove_slugs=["code-review"],
    )
    assert not skill_path.exists()
    assert res2["removed"] == ["code-review"]


def test_parse_agy_stream_json():
    state: dict = {}
    e1 = parse_agy_stream_line('{"event":"init","conversation_id":"agy-conv-1","init":{"cwd":"/tmp"}}', state)
    e2 = parse_agy_stream_line(
        '{"event":"step_update","step_update":{"conversation_id":"agy-conv-1","step_index":2,"state":"ACTIVE","step_type":"agent_response","text_delta":"Hello "}}',
        state,
    )
    e3 = parse_agy_stream_line(
        '{"event":"step_update","step_update":{"conversation_id":"agy-conv-1","step_index":2,"state":"DONE","step_type":"agent_response","text_delta":"Hello world"}}',
        state,
    )
    e4 = parse_agy_stream_line(
        '{"event":"result","result":{"conversation_id":"agy-conv-1","status":"SUCCESS","response":"Hello ","duration_seconds":1.2,"usage":{"input_tokens":100,"output_tokens":12,"cache_read_tokens":40}}}',
        state,
    )
    assert e1[0].type == "session_ref" and e1[0].content == "agy-conv-1"
    assert e2[0].type == "text_delta" and e2[0].content == "Hello "
    assert e3 == []
    assert [ev.type for ev in e4] == ["usage", "done"]
    assert e4[0].data["prompt_tokens"] == 100


async def test_cli_install_background_job_and_auto_reprobe(tmp_path: Path):
    import asyncio

    import httpx

    reprobed = {"count": 0}

    async def _on_refresh() -> None:
        reprobed["count"] += 1

    cfg = BridgeConfig(
        local_status_port=14521,
        allowed_roots=[str(tmp_path)],
        custom_providers=[
            CustomProviderConfig(
                provider_id="mockcli",
                display_name="MockCLI",
                command="echo",
                cli_label="Mock CLI",
                cli_install_cmd="echo 'Installing Mock CLI v9.9.9'",
            )
        ],
    )
    reg = ProviderRegistry(cfg)
    state = BridgeRuntimeStatus(connected=True)
    srv = LocalStatusServer(cfg, state, registry=reg, on_refresh_probe=_on_refresh, config_path=tmp_path / "bridge.json")
    await srv.start()
    try:
        async with httpx.AsyncClient() as ac:
            r = await ac.post("http://127.0.0.1:14521/api/local/cli/install", json={"provider_id": "mockcli"})
            assert r.status_code == 200
            assert r.json()["ok"] is True

            for _ in range(25):
                await asyncio.sleep(0.08)
                st = (await ac.get("http://127.0.0.1:14521/status")).json()
                job = st["cli_install_jobs"].get("mockcli")
                if job and job["status"] != "running":
                    break

            assert job["status"] == "succeeded"
            assert "Installing Mock CLI v9.9.9" in job["log"]
            assert reprobed["count"] >= 1
    finally:
        await srv.stop()


def test_build_enhanced_env_strips_dead_local_proxy():
    env = build_enhanced_env(
        extra_env={
            "HTTP_PROXY": "http://127.0.0.1:59997",
            "HTTPS_PROXY": "http://127.0.0.1:59997",
        },
        auto_system_proxy=False,
    )
    assert env.get("HTTP_PROXY") != "http://127.0.0.1:59997"
    assert env.get("HTTPS_PROXY") != "http://127.0.0.1:59997"


def test_dual_port_shadow_fork_and_prefix_freeze_builders():
    # 1. Claude trunk initial vs trunk resume vs shadow_fork
    c_init, c_init_stdin = _build_claude_cmd(
        "claude",
        TurnRequest(
            turn_id="c1",
            agent_profile_id="ag-c",
            provider_id="claude",
            driver_id="claude.cli",
            model="",
            working_dir="/tmp",
            prompt="init work",
            system_prompt="You are Architect",
            permission_mode="acceptEdits",
            execution_mode="trunk",
            ephemeral_mcp_json='{"mcpServers":{"bee_corridor":{}}}',
        ),
    )
    assert "--append-system-prompt" in c_init
    assert "--mcp-config" in c_init
    assert "init work" not in c_init  # Passed via stdin so variadic --mcp-config never swallows prompt!
    assert c_init_stdin == "init work"

    c_resume, _ = _build_claude_cmd(
        "claude",
        TurnRequest(
            turn_id="c2",
            agent_profile_id="ag-c",
            provider_id="claude",
            driver_id="claude.cli",
            model="sonnet",
            working_dir="/tmp",
            prompt="next step",
            system_prompt="Dynamic text that MUST NOT be injected on resume",
            external_session_id="claude-sid-1",
            permission_mode="acceptEdits",
            execution_mode="trunk",
        ),
    )
    assert "--resume" in c_resume
    assert "--append-system-prompt" not in c_resume

    c_fork, _ = _build_claude_cmd(
        "claude",
        TurnRequest(
            turn_id="c3",
            agent_profile_id="ag-c",
            provider_id="claude",
            driver_id="claude.cli",
            model="sonnet",
            working_dir="/tmp",
            prompt="roundtable question",
            system_prompt="Ignored on resumed fork",
            external_session_id="claude-sid-1",
            permission_mode="bypassPermissions",
            execution_mode="shadow_fork",
        ),
    )
    assert "--resume" in c_fork
    assert "--fork-session" in c_fork
    assert "--no-session-persistence" in c_fork
    assert c_fork[c_fork.index("--permission-mode") + 1] == "plan"
    assert "--append-system-prompt" not in c_fork

    # 2. Codex shadow_fork with & without existing session
    x_fork, x_stdin = _build_codex_cmd(
        "codex",
        TurnRequest(
            turn_id="x1",
            agent_profile_id="ag-x",
            provider_id="codex",
            driver_id="codex.cli",
            model="gpt-5.4",
            working_dir="/tmp",
            prompt="consult question",
            system_prompt="Should not prepend on resumed fork",
            external_session_id="codex-thread-9",
            execution_mode="shadow_fork",
            codex_mcp_override='mcp_servers.bee_corridor={command="python", args=[]}',
        ),
    )
    assert x_fork[:3] == ["codex", "exec", "fork"]
    assert "--ephemeral" in x_fork
    assert 'sandbox_mode="read-only"' in x_fork
    assert x_fork[-2:] == ["codex-thread-9", "-"]
    assert x_stdin == "consult question"

    # 3. Antigravity native --mode & sidecar digest shadow_fork (never passes --conversation)
    a_fork, _ = _build_agy_cmd(
        "agy",
        TurnRequest(
            turn_id="a1",
            agent_profile_id="ag-a",
            provider_id="antigravity",
            driver_id="antigravity.cli",
            model="pro",
            working_dir="/tmp",
            prompt="review api contract",
            external_session_id="agy-main-cid",
            permission_mode="bypassPermissions",
            execution_mode="shadow_fork",
            extra={"session_digest": "- [User]: Build auth\n- [Agent]: Implemented JWT"},
        ),
    )
    assert "--conversation" not in a_fork
    assert a_fork[a_fork.index("--mode") + 1] == "plan"
    assert "[Read-Only Shadow Fork of Your Ongoing Session Memory]" in a_fork[2]


def test_corridor_mailbox_git_info_exclude_and_agy_digest(tmp_path: Path):
    import json
    import subprocess

    from bee_bridge.fs_tools import list_directory
    from bee_bridge.mailbox import extract_session_digest, sync_corridor_mailbox

    repo = tmp_path / "clean-repo"
    repo.mkdir()
    (repo / "app.py").write_text("print('ok')\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(repo), "init", "-b", "main"], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(repo), "config", "user.email", "test@example.com"], check=True)
    subprocess.run(["git", "-C", str(repo), "config", "user.name", "Test"], check=True)
    subprocess.run(["git", "-C", str(repo), "add", "app.py"], check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-m", "init"], check=True, capture_output=True)

    cfg = BridgeConfig(allowed_roots=[str(tmp_path)])
    ctx_path = sync_corridor_mailbox(
        cfg,
        str(repo),
        {
            "connected_to_blackboard": True,
            "reachable_peers": [{"slug": "coder", "display_name": "Coder", "provider_id": "codex"}],
        },
    )
    assert ctx_path is not None and ctx_path.exists()
    assert not (repo / ".gitignore").exists()
    exclude_text = (repo / ".git" / "info" / "exclude").read_text(encoding="utf-8")
    assert ".bee/" in exclude_text

    # git status, git diff, and list_directory stay 100% clean
    st = git_status(cfg, str(repo))
    assert st["changed_count"] == 0
    assert git_diff(cfg, str(repo))["diff"] == ""
    names = [e["name"] for e in list_directory(cfg, str(repo))["entries"]]
    assert ".bee" not in names

    # Antigravity transcript digest extraction & mtime caching
    brain_root = tmp_path / "brain"
    logs_dir = brain_root / "cid-123" / ".system_generated" / "logs"
    logs_dir.mkdir(parents=True)
    transcript = logs_dir / "transcript.jsonl"
    transcript.write_text(
        json.dumps({"role": "user", "content": "<USER_REQUEST>Design order schema</USER_REQUEST>"})
        + "\n"
        + json.dumps({"role": "assistant", "response": "Created orders and order_items tables."})
        + "\n",
        encoding="utf-8",
    )
    digest = extract_session_digest("antigravity", "cid-123", agy_brain_root=brain_root)
    assert "Design order schema" in digest
    assert "Created orders and order_items tables." in digest


async def test_mcp_corridor_jsonrpc_and_shadow_fork_session_ref_suppression(tmp_path: Path):
    import httpx

    from bee_bridge.client import BridgeClient
    from bee_bridge.drivers.base import DriverProbeResult, TurnStreamEvent
    from bee_bridge.mcp_corridor import handle_mcp_jsonrpc_request

    # 1. MCP JSON-RPC initialize, tools/list (static cache-safe schema), and tools/call via LocalStatusServer
    calls: list[dict] = []

    async def _on_corridor(payload: dict) -> dict:
        calls.append(payload)
        return {"ok": True, "text": "Peer @coder says: schema is ready"}

    cfg = BridgeConfig(local_status_port=14523, allowed_roots=[str(tmp_path)])
    srv = LocalStatusServer(
        cfg,
        BridgeRuntimeStatus(connected=True),
        on_corridor_call=_on_corridor,
        config_path=tmp_path / "bridge.json",
    )
    await srv.start()
    try:
        init_resp = handle_mcp_jsonrpc_request(
            {"jsonrpc": "2.0", "id": 1, "method": "initialize"},
            agent_id="ag-1",
            workspace_id="ws-1",
            port=14523,
            working_dir=str(tmp_path),
        )
        assert init_resp is not None
        assert init_resp["result"]["serverInfo"]["name"] == "bee-corridor"

        tools_a = handle_mcp_jsonrpc_request(
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
            agent_id="ag-1",
            workspace_id="ws-1",
            port=14523,
            working_dir=str(tmp_path),
        )
        assert tools_a is not None
        tool_names = [t["name"] for t in tools_a["result"]["tools"]]
        assert tool_names == [
            "bee_corridor_neighbors",
            "bee_consult_peer",
            "bee_handoff_task",
            "bee_blackboard_create_objective",
            "bee_blackboard_update",
            "bee_propose_task",
            "bee_decide_task",
            "bee_list_task_proposals",
            "bee_blackboard_raise_decision",
        ]

        async with httpx.AsyncClient() as ac:
            r = await ac.post(
                "http://127.0.0.1:14523/api/local/corridor/call",
                json={
                    "agent_profile_id": "ag-1",
                    "workspace_id": "ws-1",
                    "tool": "bee_consult_peer",
                    "arguments": {"peer_slug": "coder", "question": "status?"},
                },
            )
            assert r.status_code == 200
            assert r.json()["ok"] is True
            assert len(calls) == 1
    finally:
        await srv.stop()

    # 2. BridgeClient._handle_turn_start MUST suppress session_ref during shadow_fork
    sent_messages: list[dict] = []
    bc = BridgeClient(cfg)

    async def _capture_send(payload: dict) -> None:
        sent_messages.append(payload)

    class _FakeForkDriver:
        driver_id = "claude.cli"
        driver_kind = "cli_stream"

        async def probe(self) -> DriverProbeResult:
            return DriverProbeResult(driver_id="claude.cli", driver_kind="cli_stream", available=True, status="ready")

        async def run_turn(self, request: TurnRequest, cancel_event):
            assert request.execution_mode == "shadow_fork"
            yield TurnStreamEvent(type="session_ref", content="ephemeral-fork-sid-999")
            yield TurnStreamEvent(type="text_delta", content="Fork reply")
            yield TurnStreamEvent(type="done")

    async def _fake_select_driver(provider_id: str, driver_id: str | None = None):
        return (None, _FakeForkDriver())

    bc._send_json = _capture_send  # type: ignore[method-assign]
    bc._registry.select_driver = _fake_select_driver  # type: ignore[method-assign]

    await bc._handle_turn_start(
        {
            "turn_id": "turn-fork-1",
            "agent_profile_id": "ag-1",
            "workspace_id": "ws-1",
            "provider_id": "claude",
            "working_dir": str(tmp_path),
            "external_session_id": "primary-sid-001",
            "prompt": "Roundtable check",
            "execution_mode": "shadow_fork",
            "corridor_context": {"connected_to_blackboard": True, "reachable_peers": []},
        }
    )
    emitted_types = [m["event"]["type"] for m in sent_messages if m.get("type") == "turn.event"]
    assert "session_ref" not in emitted_types
    assert "text_delta" in emitted_types
    assert (tmp_path / ".bee" / "corridor-context.json").exists()


def test_worker_scoped_skill_discovery_and_invocation(tmp_path):
    from bee_bridge.providers.registry import ProviderRegistry
    from bee_bridge.skill_store import augment_prompt_with_invoked_skills, discover_local_skills

    # 模拟两层嵌套的工位目录 (如 ~/workspace/office/worker-a) 与另一个无关项目目录
    worker_a = tmp_path / "office" / "worker-a"
    other_proj = tmp_path / "other-project"
    (worker_a / ".agents" / "skills" / "fob-quote").mkdir(parents=True)
    (worker_a / ".agents" / "skills" / "fob-quote" / "SKILL.md").write_text(
        "---\nname: FOB 阶梯核价\ndescription: 计算 FOB 深圳与 DDP 报价\n---\n核价步骤正文\n",
        encoding="utf-8",
    )
    (other_proj / ".agents" / "skills" / "unrelated-skill").mkdir(parents=True)
    (other_proj / ".agents" / "skills" / "unrelated-skill" / "SKILL.md").write_text(
        "---\nname: Unrelated\ndescription: Other repo skill\n---\nBody\n",
        encoding="utf-8",
    )

    cfg = BridgeConfig(allowed_roots=[str(tmp_path)])
    reg = ProviderRegistry(cfg)
    skills = discover_local_skills(
        cfg,
        reg,
        shared_only=True,
        include_content=True,
        provider_id="codex",
        working_dir=str(worker_a),
    )
    slugs = [s.slug for s in skills]
    assert slugs[0] == "bee-objective"
    assert "fob-quote" in slugs
    assert "unrelated-skill" not in slugs

    augmented = augment_prompt_with_invoked_skills("@trade-lead /bee-objective 接下德国 2000 件壁灯询盘", skills)
    assert "[Invoked Skill: bee-objective (目标下达)]" in augmented
    assert "bee_blackboard_create_objective" in augmented


async def test_bee_work_task_cli_via_local_ipc(tmp_path):
    import asyncio
    import json as _json

    from bee_bridge.cli import bee_work_main
    from bee_bridge.status_server import BridgeRuntimeStatus, LocalStatusServer

    received: list[dict] = []

    async def _fake_corridor_call(payload: dict) -> dict:
        received.append(payload)
        tool = payload.get("tool")
        args = payload.get("arguments") or {}
        if tool == "bee_propose_task":
            return {"ok": True, "result": {"id": "prop-101", "state": "pending", "title": args.get("title")}}
        if tool == "bee_decide_task":
            return {"ok": True, "result": {"id": args.get("proposal_id"), "state": "executing"}}
        return {"ok": True, "result": {"items": []}}

    cfg = BridgeConfig(local_status_port=14529, allowed_roots=[str(tmp_path)])
    srv = LocalStatusServer(cfg, BridgeRuntimeStatus(), on_corridor_call=_fake_corridor_call)
    await srv.start()
    try:
        work_dir = tmp_path / "costing"
        (work_dir / ".bee").mkdir(parents=True)
        (work_dir / ".bee" / "corridor-context.json").write_text(
            _json.dumps(
                {
                    "workspace_id": "ws-trade",
                    "workspace_slug": "foreign-trade-office",
                    "agent_profile_id": "ag-costing",
                    "agent_slug": "costing",
                    "local_status_port": 14529,
                }
            ),
            encoding="utf-8",
        )
        cfg_file = tmp_path / "bridge.json"
        cfg_file.write_text("{}", encoding="utf-8")

        rc1 = await asyncio.to_thread(
            bee_work_main,
            [
                "--config",
                str(cfg_file),
                "task",
                "--working-dir",
                str(work_dir),
                "propose",
                "--title",
                "Draft PI for DE 500pcs",
                "--assignee",
                "@docs",
                "--confirm-by",
                "@lead",
            ],
        )
        assert rc1 == 0
        assert received[0]["tool"] == "bee_propose_task"
        assert received[0]["arguments"]["confirm_by"] == "@lead"

        rc2 = await asyncio.to_thread(
            bee_work_main,
            [
                "--config",
                str(cfg_file),
                "task",
                "--working-dir",
                str(work_dir),
                "approve",
                "prop-101",
                "--note",
                "LGTM",
            ],
        )
        assert rc2 == 0
        assert received[1]["tool"] == "bee_decide_task"
        assert received[1]["arguments"]["action"] == "approve"
    finally:
        await srv.stop()


async def test_codex_app_server_driver_streams_token_deltas_and_thoughts(tmp_path: Path, monkeypatch):
    import asyncio
    import stat

    from bee_bridge.providers.codex import build_codex_provider

    fake_bin = tmp_path / "fake_bin"
    fake_bin.mkdir()
    fake_codex = fake_bin / "codex"
    fake_codex.write_text(
        "#!/usr/bin/env python3\n"
        "import json, sys\n"
        "if '--version' in sys.argv:\n"
        "    print('codex 0.178.0')\n"
        "    sys.exit(0)\n"
        "for raw in sys.stdin:\n"
        "    msg = json.loads(raw)\n"
        "    mid = msg.get('id')\n"
        "    method = msg.get('method')\n"
        "    if method == 'initialize':\n"
        "        print(json.dumps({'id': mid, 'result': {'userAgent': 'fake'}}), flush=True)\n"
        "    elif method in ('thread/start', 'thread/resume', 'thread/fork'):\n"
        "        print(json.dumps({'id': mid, 'result': {'thread': {'id': 'thread-live-001'}}}), flush=True)\n"
        "    elif method == 'turn/start':\n"
        "        print(json.dumps({'id': mid, 'result': {}}), flush=True)\n"
        "        print(json.dumps({'method': 'item/reasoning/summaryTextDelta', 'params': {'itemId': 'r1', 'delta': 'Checking inquiry...'}}), flush=True)\n"
        "        print(json.dumps({'method': 'item/started', 'params': {'item': {'id': 't1', 'type': 'commandExecution', 'command': 'ls -la'}}}), flush=True)\n"
        "        print(json.dumps({'method': 'item/agentMessage/delta', 'params': {'itemId': 'm1', 'delta': '你好，'}}), flush=True)\n"
        "        print(json.dumps({'method': 'item/agentMessage/delta', 'params': {'itemId': 'm1', 'delta': '随时待命。'}}), flush=True)\n"
        "        print(json.dumps({'method': 'item/completed', 'params': {'item': {'id': 'm1', 'type': 'agentMessage', 'text': '你好，随时待命。'}}}), flush=True)\n"
        "        print(json.dumps({'method': 'thread/tokenUsage/updated', 'params': {'tokenUsage': {'last': {'inputTokens': 1200, 'outputTokens': 18, 'cachedInputTokens': 900}}}}), flush=True)\n"
        "        print(json.dumps({'method': 'turn/completed', 'params': {'turn': {'id': 'turn-1', 'status': 'completed'}}}), flush=True)\n"
        "        sys.exit(0)\n",
        encoding="utf-8",
    )
    fake_codex.chmod(fake_codex.stat().st_mode | stat.S_IEXEC)

    # Use bridge virtualenv python in fake script shebang so it never hits system /usr/bin/python3 stub
    fake_codex.write_text(
        fake_codex.read_text(encoding="utf-8").replace(
            "#!/usr/bin/env python3",
            f"#!{Path(__file__).resolve().parents[1] / '.venv' / 'bin' / 'python'}",
        ),
        encoding="utf-8",
    )

    monkeypatch.setenv("PATH", f"{fake_bin}:/usr/bin:/bin")
    cfg = BridgeConfig(allowed_roots=[str(tmp_path)], extra_paths=[str(fake_bin)])
    prov = build_codex_provider(cfg)
    drv = prov.drivers[0]

    req = TurnRequest(
        turn_id="t-stream-1",
        agent_profile_id="ag-1",
        provider_id="codex",
        driver_id="codex.cli",
        model="",
        working_dir=str(tmp_path),
        prompt="你们好呀",
    )
    events = [ev async for ev in drv.run_turn(req, asyncio.Event())]
    types = [e.type for e in events]
    assert "session_ref" in types
    assert "thought_delta" in types
    assert "tool_call" in types
    text_deltas = [e.content for e in events if e.type == "text_delta"]
    # Must emit the 2 streaming deltas without duplicating on item/completed!
    assert text_deltas == ["你好，", "随时待命。"]
    usage_ev = next(e for e in events if e.type == "usage")
    assert usage_ev.data["cached_tokens"] == 900
    assert events[-1].type == "done"



