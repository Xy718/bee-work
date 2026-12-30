from __future__ import annotations

import argparse
import asyncio
import json
import logging
import platform
import subprocess
from pathlib import Path

import httpx

from bee_bridge.client import BridgeClient
from bee_bridge.config import DEFAULT_CONFIG_PATH, load_config, save_config
from bee_bridge.mcp_corridor import run_stdio_server
from bee_bridge.providers.registry import ProviderRegistry

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s [%(name)s] %(message)s")


def _cmd_pair(args: argparse.Namespace) -> int:
    cfg = load_config(Path(args.config))
    cfg.server_url = args.server.rstrip("/")
    cfg.token = args.token.strip()
    cfg.device_name = args.name or cfg.device_name or platform.node()
    if args.connect_host is not None:
        cfg.connect_host = args.connect_host.strip() or None
    if args.allow_root:
        cfg.allowed_roots = [str(Path(p).expanduser().resolve()) for p in args.allow_root]
    saved = save_config(cfg, Path(args.config))
    print(f"Paired config saved to {saved}")
    return 0


def _cmd_probe(args: argparse.Namespace) -> int:
    cfg = load_config(Path(args.config))
    registry = ProviderRegistry(cfg)
    report = asyncio.run(registry.probe_all())
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


def _cmd_status(args: argparse.Namespace) -> int:
    cfg = load_config(Path(args.config))
    url = f"http://127.0.0.1:{cfg.local_status_port}/status"
    try:
        resp = httpx.get(url, timeout=3.0)
        resp.raise_for_status()
        print(resp.text)
        return 0
    except Exception as exc:
        print(json.dumps({"connected": False, "error": f"Bridge daemon not reachable at {url}: {exc}"}, ensure_ascii=False))
        return 1


def _cmd_run(args: argparse.Namespace) -> int:
    cfg = load_config(Path(args.config))
    if not cfg.token:
        print("Error: bridge token is empty. Run `bee-bridge pair --server <url> --token <token>` first.")
        return 1
    client = BridgeClient(cfg)
    try:
        asyncio.run(client.run_forever())
    except KeyboardInterrupt:
        pass
    return 0


def _cmd_mcp_corridor(args: argparse.Namespace) -> int:
    return run_stdio_server(
        agent_id=args.agent_id,
        workspace_id=args.workspace_id,
        port=args.port,
        working_dir=args.working_dir,
        execution_mode=args.execution_mode,
    )


def _cmd_corridor(args: argparse.Namespace) -> int:
    cfg = load_config(Path(args.config))
    work_dir = Path(args.working_dir).expanduser().resolve() if args.working_dir else Path.cwd()
    ctx_file = work_dir / ".bee" / "corridor-context.json"
    local_ctx: dict = {}
    if ctx_file.exists():
        try:
            local_ctx = json.loads(ctx_file.read_text(encoding="utf-8"))
        except Exception:
            local_ctx = {}

    agent_id = args.agent_id or str(local_ctx.get("agent_profile_id") or "")
    workspace_id = args.workspace_id or str(local_ctx.get("workspace_id") or "")
    port = int(args.port or local_ctx.get("local_status_port") or cfg.local_status_port)
    if not agent_id:
        print("Error: --agent-id not provided and no .bee/corridor-context.json found in working directory.")
        return 1

    action = args.corridor_action
    if action == "neighbors":
        tool_name = "bee_corridor_neighbors"
        tool_args: dict = {}
    elif action == "consult":
        tool_name = "bee_consult_peer"
        tool_args = {"peer_slug": args.peer_slug.lstrip("@"), "question": args.question}
    elif action == "handoff":
        tool_name = "bee_handoff_task"
        tool_args = {
            "peer_slug": args.peer_slug.lstrip("@"),
            "contract_summary": args.summary or "",
            "task_instruction": args.instruction,
        }
    elif action == "update-blackboard":
        tool_name = "bee_blackboard_update"
        tool_args = {
            "section_title": args.title,
            "content": args.content,
            "summary": args.summary or "",
            "deliverable_path": args.deliverable_path or "",
            "deliverable_title": args.deliverable_title or "",
        }
    elif action == "raise-decision":
        tool_name = "bee_blackboard_raise_decision"
        tool_args = {
            "question": args.question,
            "context": args.context or "",
            "options": list(args.option or []),
        }
    else:
        print(f"Unknown corridor action: {action}")
        return 1

    try:
        resp = httpx.post(
            f"http://127.0.0.1:{port}/api/local/corridor/call",
            json={
                "agent_profile_id": agent_id,
                "workspace_id": workspace_id,
                "tool": tool_name,
                "arguments": tool_args,
                "execution_mode": "trunk",
            },
            timeout=180.0,
        )
        data = resp.json()
    except Exception as exc:
        print(f"Error calling local bridge corridor IPC: {exc}")
        return 1

    if not data.get("ok"):
        print(f"Error: {data.get('error') or 'Corridor call failed'}")
        return 1

    if isinstance(data.get("text"), str):
        print(data["text"])
    else:
        print(json.dumps(data.get("result") or data, ensure_ascii=False, indent=2))
    return 0


def _cmd_menubar(args: argparse.Namespace) -> int:
    if platform.system() != "Darwin":
        print("Error: menu bar app is only supported on macOS.")
        return 1
    app_path = Path.home() / "Applications" / "BeeBridge.app"
    if args.rebuild or not app_path.exists():
        script = Path(__file__).resolve().parents[2] / "macos" / "build_menubar_app.sh"
        if not script.exists():
            print(f"Error: build script not found at {script}")
            return 1
        subprocess.run(["bash", str(script), str(app_path)], check=True)
    subprocess.run(["open", "-a", str(app_path)], check=True)
    print(f"Opened {app_path}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(prog="bee-bridge", description="bee-work lightweight bridge & status agent")
    parser.add_argument("--config", default=str(DEFAULT_CONFIG_PATH), help="Path to bridge.json")
    sub = parser.add_subparsers(dest="command", required=True)

    pair_p = sub.add_parser("pair", help="Pair this device with a bee-work server")
    pair_p.add_argument("--server", required=True, help="Server base URL")
    pair_p.add_argument("--token", required=True, help="Device bridge token")
    pair_p.add_argument("--name", default="", help="Display name for this device")
    pair_p.add_argument("--connect-host", default=None, help="Optional underlying TCP/TLS connect host")
    pair_p.add_argument("--allow-root", action="append", default=[], help="Allowed root directory (repeatable)")
    pair_p.set_defaults(func=_cmd_pair)

    probe_p = sub.add_parser("probe", help="Probe local personal Agent providers and drivers")
    probe_p.set_defaults(func=_cmd_probe)

    status_p = sub.add_parser("status", help="Query running local bridge daemon status")
    status_p.set_defaults(func=_cmd_status)

    run_p = sub.add_parser("run", help="Run the bridge daemon")
    run_p.set_defaults(func=_cmd_run)

    mb_p = sub.add_parser("menubar", help="Build and open the macOS menu bar status app")
    mb_p.add_argument("--rebuild", action="store_true", help="Force rebuild BeeBridge.app before opening")
    mb_p.set_defaults(func=_cmd_menubar)

    mcp_p = sub.add_parser("mcp-corridor", help="Run stdio MCP server for 3D corridor neighbor collaboration")
    mcp_p.add_argument("--agent-id", required=True, help="Caller agent profile ID")
    mcp_p.add_argument("--workspace-id", default="", help="Caller workspace ID")
    mcp_p.add_argument("--port", type=int, default=4519, help="Local bridge IPC port")
    mcp_p.add_argument("--working-dir", default="", help="Caller working directory")
    mcp_p.add_argument("--execution-mode", default="trunk", help="trunk or shadow_fork")
    mcp_p.set_defaults(func=_cmd_mcp_corridor)

    corr_p = sub.add_parser("corridor", help="Interact with 3D corridor neighbors directly from terminal")
    corr_p.add_argument("--agent-id", default="", help="Caller agent profile ID (auto-read from .bee/ if omitted)")
    corr_p.add_argument("--workspace-id", default="", help="Workspace ID (auto-read from .bee/ if omitted)")
    corr_p.add_argument("--port", type=int, default=0, help="Local bridge IPC port")
    corr_p.add_argument("--working-dir", default="", help="Working directory")
    corr_sub = corr_p.add_subparsers(dest="corridor_action", required=True)
    corr_sub.add_parser("neighbors", help="List connected 3D corridor neighbors and blackboard status")
    c_consult = corr_sub.add_parser("consult", help="Consult a corridor neighbor's read-only Shadow Fork")
    c_consult.add_argument("peer_slug", help="Connected peer slug")
    c_consult.add_argument("question", help="Question to ask")
    c_handoff = corr_sub.add_parser("handoff", help="Dispatch a task ticket to a corridor neighbor's Main Trunk")
    c_handoff.add_argument("peer_slug", help="Connected peer slug")
    c_handoff.add_argument("instruction", help="Task instruction for the peer")
    c_handoff.add_argument("--summary", default="", help="Upstream contract summary")
    c_bb_upd = corr_sub.add_parser("update-blackboard", help="Update a section in the shared Central Blackboard Ledger")
    c_bb_upd.add_argument("title", help="Ledger section title")
    c_bb_upd.add_argument("content", help="Markdown section content")
    c_bb_upd.add_argument("--summary", default="", help="Version history summary")
    c_bb_upd.add_argument("--deliverable-path", default="", help="Optional relative file path to index")
    c_bb_upd.add_argument("--deliverable-title", default="", help="Optional deliverable label")
    c_bb_dec = corr_sub.add_parser("raise-decision", help="Escalate a decision item to the human on Central Blackboard")
    c_bb_dec.add_argument("question", help="Decision question for human")
    c_bb_dec.add_argument("--context", default="", help="Supporting context")
    c_bb_dec.add_argument("--option", action="append", default=[], help="Suggested option (repeatable)")
    corr_p.set_defaults(func=_cmd_corridor)

    args = parser.parse_args()
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
