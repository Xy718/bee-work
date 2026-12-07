from __future__ import annotations

import json
from pathlib import Path

from bee_bridge.config import BridgeConfig
from bee_bridge.providers.registry import ProviderRegistry
from bee_bridge.session_store import ClaudeJsonlSessionAdapter, CodexJsonlSessionAdapter
from bee_bridge.session_watcher import SessionWatchManager
from bee_bridge.skill_store import discover_local_skills


def test_claude_and_codex_session_discovery_respects_allowed_roots(tmp_path: Path):
    allowed_dir = tmp_path / "workspace" / "proj-a"
    blocked_dir = tmp_path / "private" / "secret"
    allowed_dir.mkdir(parents=True)
    blocked_dir.mkdir(parents=True)

    # 1. Claude JSONL
    claude_base = tmp_path / "claude_projects" / "-proj-a"
    claude_base.mkdir(parents=True)
    c_allowed = claude_base / "11111111-2222-3333-4444-555555555555.jsonl"
    c_allowed.write_text(
        "\n".join(
            [
                json.dumps(
                    {
                        "type": "user",
                        "uuid": "u1",
                        "isSidechain": False,
                        "cwd": str(allowed_dir),
                        "sessionId": "11111111-2222-3333-4444-555555555555",
                        "message": {"role": "user", "content": "重构认证模块接口"},
                    }
                ),
                json.dumps(
                    {
                        "type": "assistant",
                        "uuid": "a1",
                        "isSidechain": False,
                        "cwd": str(allowed_dir),
                        "message": {
                            "id": "msg_01",
                            "role": "assistant",
                            "content": [{"type": "text", "text": "已完成认证模块重构"}],
                        },
                    }
                ),
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    c_blocked = claude_base / "99999999-2222-3333-4444-555555555555.jsonl"
    c_blocked.write_text(
        json.dumps(
            {
                "type": "user",
                "uuid": "u2",
                "isSidechain": False,
                "cwd": str(blocked_dir),
                "message": {"role": "user", "content": "不应暴露的私密目录会话"},
            }
        )
        + "\n",
        encoding="utf-8",
    )

    claude_adapter = ClaudeJsonlSessionAdapter(base_dir=tmp_path / "claude_projects")
    found_claude = claude_adapter.list_sessions(allowed_roots=[str(tmp_path / "workspace")])
    assert len(found_claude) == 1
    assert found_claude[0].external_session_id == "11111111-2222-3333-4444-555555555555"
    assert found_claude[0].title == "重构认证模块接口"

    # 2. Codex rollout JSONL (skipping <environment_context> wrapper)
    codex_base = tmp_path / "codex_sessions" / "2026" / "12" / "07"
    codex_base.mkdir(parents=True)
    x_file = codex_base / "rollout-2026-12-07T15-00-00-01a0e67c-54de-7bd0-ba47-55a94f20008a.jsonl"
    x_file.write_text(
        "\n".join(
            [
                json.dumps(
                    {
                        "type": "session_meta",
                        "payload": {
                            "id": "01a0e67c-54de-7bd0-ba47-55a94f20008a",
                            "cwd": str(allowed_dir),
                        },
                    }
                ),
                json.dumps(
                    {
                        "type": "response_item",
                        "ordinal": 1,
                        "payload": {
                            "type": "message",
                            "role": "user",
                            "content": [{"type": "input_text", "text": "<environment_context>\n</environment_context>"}],
                        },
                    }
                ),
                json.dumps(
                    {
                        "type": "response_item",
                        "ordinal": 2,
                        "payload": {
                            "type": "message",
                            "role": "user",
                            "content": [{"type": "input_text", "text": "优化前端三维蜂巢渲染帧率"}],
                        },
                    }
                ),
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    codex_adapter = CodexJsonlSessionAdapter(base_dir=tmp_path / "codex_sessions")
    found_codex = codex_adapter.list_sessions(allowed_roots=[str(tmp_path / "workspace")])
    assert len(found_codex) == 1
    assert found_codex[0].external_session_id == "01a0e67c-54de-7bd0-ba47-55a94f20008a"
    assert found_codex[0].title == "优化前端三维蜂巢渲染帧率"


async def test_session_watcher_eof_watermark_and_anti_echo(tmp_path: Path):
    work_root = tmp_path / "workspace"
    work_root.mkdir()
    claude_dir = tmp_path / "claude_projects" / "-ws"
    claude_dir.mkdir(parents=True)
    sid = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
    sfile = claude_dir / f"{sid}.jsonl"

    # Pre-existing history before mount (must NOT be emitted)
    sfile.write_text(
        json.dumps(
            {
                "type": "user",
                "uuid": "old-u1",
                "isSidechain": False,
                "cwd": str(work_root),
                "message": {"role": "user", "content": "挂载之前的历史消息"},
            }
        )
        + "\n",
        encoding="utf-8",
    )

    cfg = BridgeConfig(server_url="http://127.0.0.1:4510", token="t", allowed_roots=[str(work_root)])
    reg = ProviderRegistry(cfg)
    claude_prov = reg.get_provider("claude")
    assert claude_prov is not None
    claude_prov.session_adapter = ClaudeJsonlSessionAdapter(base_dir=tmp_path / "claude_projects")

    emitted: list[dict] = []

    async def on_ext(ev: dict) -> None:
        emitted.append(ev)

    watcher = SessionWatchManager(cfg, reg, on_external_turn=on_ext)
    watcher.sync_bindings(
        [
            {
                "agent_profile_id": "seat-1",
                "workspace_id": "ws-1",
                "slug": "api",
                "display_name": "API Session",
                "provider_id": "claude",
                "external_session_id": sid,
                "working_dir": str(work_root),
            }
        ]
    )

    # Initial poll at EOF -> zero old messages
    await watcher.poll_once()
    assert emitted == []

    # Simulate managed turn from bee-work itself -> must be suppressed
    watcher.begin_managed_turn("claude", sid, "来自网页群聊的托管提问")
    with sfile.open("a", encoding="utf-8") as fp:
        fp.write(
            json.dumps(
                {
                    "type": "user",
                    "uuid": "managed-u1",
                    "isSidechain": False,
                    "cwd": str(work_root),
                    "message": {"role": "user", "content": "来自网页群聊的托管提问"},
                }
            )
            + "\n"
        )
    await watcher.poll_once()
    assert emitted == []
    watcher.end_managed_turn("claude", sid, "托管回复")
    # Clear cooldown manually to test immediate subsequent external terminal input
    watcher._guards[("claude", sid)].cooldown_until = 0.0

    # Simulate genuine external terminal chat -> must be projected
    with sfile.open("a", encoding="utf-8") as fp:
        fp.write(
            json.dumps(
                {
                    "type": "user",
                    "uuid": "term-u2",
                    "isSidechain": False,
                    "cwd": str(work_root),
                    "message": {"role": "user", "content": "我在本机终端直接敲的指令"},
                }
            )
            + "\n"
        )
        fp.write(
            json.dumps(
                {
                    "type": "assistant",
                    "uuid": "term-a2",
                    "isSidechain": False,
                    "cwd": str(work_root),
                    "message": {
                        "id": "m2",
                        "role": "assistant",
                        "content": [{"type": "text", "text": "终端侧直接产出的回复"}],
                    },
                }
            )
            + "\n"
        )

    await watcher.poll_once()
    assert len(emitted) == 2
    assert emitted[0]["role"] == "human"
    assert emitted[0]["content"] == "我在本机终端直接敲的指令"
    assert emitted[1]["role"] == "agent"
    assert emitted[1]["content"] == "终端侧直接产出的回复"


def test_bridge_session_share_permissions():
    cfg = BridgeConfig(server_url="http://127.0.0.1:4510", token="t")
    assert cfg.is_session_shared("claude", "s1") is True

    # Hide s1 in default "all" mode
    cfg.set_session_shared("claude", "s1", False)
    assert cfg.is_session_shared("claude", "s1") is False
    assert cfg.is_session_shared("claude", "s2") is True

    # Switch to strict allowlist mode
    cfg.session_share_mode = "allowlist"
    assert cfg.is_session_shared("claude", "s2") is False
    cfg.set_session_shared("claude", "s2", True)
    assert cfg.is_session_shared("claude", "s2") is True


def test_local_skill_discovery_follows_symlinks_and_respects_sharing(tmp_path: Path):
    real_skill_store = tmp_path / "real_skills" / "ego-browser"
    real_skill_store.mkdir(parents=True)
    (real_skill_store / "SKILL.md").write_text(
        "---\nname: ego-browser\ndescription: Browser automation skill\n---\n\n# Steps\nOpen page.\n",
        encoding="utf-8",
    )
    scripts_dir = real_skill_store / "scripts"
    scripts_dir.mkdir()
    (scripts_dir / "helper.py").write_text("print('ok')\n", encoding="utf-8")

    # Symlink into custom skill dir + nested .system skill dir
    link_root = tmp_path / "custom_skills"
    link_root.mkdir()
    (link_root / "ego-browser").symlink_to(real_skill_store, target_is_directory=True)

    nested_sys = link_root / ".system" / "review-agent"
    nested_sys.mkdir(parents=True)
    (nested_sys / "SKILL.md").write_text(
        "---\nname: review-agent\ndescription: Code review helper\n---\n\n# Review\n",
        encoding="utf-8",
    )

    ws_root = tmp_path / "empty_ws"
    ws_root.mkdir()
    cfg = BridgeConfig(
        server_url="http://127.0.0.1:4510",
        token="t",
        allowed_roots=[str(ws_root)],
        extra_skill_dirs=[str(link_root)],
    )
    reg = ProviderRegistry(cfg)
    for p in reg.list_providers():
        p.global_skill_dirs = []

    found = discover_local_skills(cfg, reg, shared_only=True)
    slugs = [s.slug for s in found]
    assert slugs == ["ego-browser", "review-agent"]
    assert found[0].description == "Browser automation skill"
    assert "scripts/helper.py" in found[0].files

    # Hide ego-browser via bridge sharing permission
    cfg.set_skill_shared("ego-browser", False)
    filtered = discover_local_skills(cfg, reg, shared_only=True)
    assert [s.slug for s in filtered] == ["review-agent"]
