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
    assert "-s" in codex_exec_args and "--approve-for-me" in codex_exec_args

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
