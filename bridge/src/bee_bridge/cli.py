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


def _discover_corridor_context(working_dir: str = "") -> dict:
    start = Path(working_dir).expanduser().resolve() if working_dir else Path.cwd().resolve()
    for candidate in (start, *start.parents):
        ctx_file = candidate / ".bee" / "corridor-context.json"
        if ctx_file.exists():
            try:
                data = json.loads(ctx_file.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    return data
            except Exception:
                pass
    return {}


def _cmd_corridor(args: argparse.Namespace) -> int:
    cfg = load_config(Path(args.config))
    local_ctx = _discover_corridor_context(args.working_dir)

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
    elif action == "propose-task":
        tool_name = "bee_propose_task"
        tool_args = {
            "title": args.title,
            "summary": args.summary or "",
            "instruction": args.instruction or "",
            "assignee": args.assignee or "",
            "confirm_by": args.confirm_by or "human",
            "objective_id": args.objective_id or "",
            "rule_conflict": bool(args.rule_conflict),
        }
    elif action == "decide-task":
        tool_name = "bee_decide_task"
        tool_args = {
            "proposal_id": args.proposal_id,
            "action": args.decision_action,
            "note": args.note or "",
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


def _cmd_task(args: argparse.Namespace) -> int:
    cfg = load_config(Path(args.config))
    local_ctx = _discover_corridor_context(getattr(args, "working_dir", ""))

    ctx_ws_id = str(local_ctx.get("workspace_id") or "")
    ctx_ws_slug = str(local_ctx.get("workspace_slug") or "")
    ctx_agent_id = str(local_ctx.get("agent_profile_id") or "")
    ctx_agent_slug = str(local_ctx.get("agent_slug") or "")
    port = int(getattr(args, "port", 0) or local_ctx.get("local_status_port") or cfg.local_status_port)

    explicit_ws = str(getattr(args, "workspace", "") or "").strip()
    target_ws = explicit_ws or ctx_ws_id or ctx_ws_slug
    explicit_actor = str(getattr(args, "actor", "") or "").strip().lstrip("@")
    explicit_server = str(getattr(args, "server", "") or "").strip().rstrip("/")
    explicit_token = str(getattr(args, "token", "") or "").strip()

    same_local_workspace = (
        not explicit_server
        and not explicit_token
        and bool(ctx_agent_id)
        and (not explicit_ws or explicit_ws in (ctx_ws_id, ctx_ws_slug))
        and (not explicit_actor or explicit_actor.lower() == ctx_agent_slug.lower() or explicit_actor == ctx_agent_id)
    )

    task_action = args.task_action

    # 优先走本机已连接 Bridge 的环回 IPC 通道（零额外鉴权配置）
    if same_local_workspace:
        if task_action == "propose":
            ipc_tool = "bee_propose_task"
            ipc_args: dict = {
                "title": args.title,
                "summary": args.summary or "",
                "instruction": args.instruction or "",
                "assignee": args.assignee or "",
                "confirm_by": args.confirm_by or "human",
                "objective_id": args.objective_id or "",
                "rule_conflict": bool(args.rule_conflict),
            }
        elif task_action in ("approve", "reject"):
            ipc_tool = "bee_decide_task"
            ipc_args = {
                "proposal_id": args.proposal_id,
                "action": task_action,
                "note": (args.note if task_action == "approve" else args.reason) or "",
            }
        elif task_action == "list":
            ipc_tool = "bee_list_task_proposals"
            ipc_args = {"state": args.state or ""}
        else:
            print(f"Unknown task action: {task_action}")
            return 1

        try:
            ipc_resp = httpx.post(
                f"http://127.0.0.1:{port}/api/local/corridor/call",
                json={
                    "agent_profile_id": ctx_agent_id,
                    "workspace_id": ctx_ws_id,
                    "tool": ipc_tool,
                    "arguments": ipc_args,
                    "execution_mode": "trunk",
                },
                timeout=60.0,
            )
            ipc_data = ipc_resp.json()
            if ipc_data.get("ok"):
                if isinstance(ipc_data.get("text"), str):
                    print(ipc_data["text"])
                else:
                    print(json.dumps(ipc_data.get("result") or ipc_data, ensure_ascii=False, indent=2))
                return 0
            # 若并非本机 IPC 未启动，而是业务校验拒绝，直接输出错误并退出
            err_str = str(ipc_data.get("error") or "")
            if "not connected" not in err_str.lower() and "not attached" not in err_str.lower():
                print(f"Error: {err_str or 'Task command rejected'}")
                return 1
        except Exception:
            pass

    # 回退或跨办公室直连 Server REST 接口（支持 --workspace <slug|id> 指定任意办公室）
    server_url = (explicit_server or cfg.server_url).rstrip("/")
    token = explicit_token or cfg.token
    if not server_url:
        print("Error: server URL not configured. Pass --server <url> or pair bee-bridge first.")
        return 1
    if not target_ws:
        print("Error: target workspace not specified. Pass --workspace <slug|id> or run inside a worker directory.")
        return 1

    headers: dict[str, str] = {}
    if token:
        headers["Authorization"] = f"Bearer {token}"

    actor_slug = explicit_actor or ctx_agent_slug
    actor_id = "" if explicit_actor else ctx_agent_id

    try:
        if task_action == "propose":
            url = f"{server_url}/api/v1/workspaces/{target_ws}/task-proposals"
            body = {
                "title": args.title,
                "summary": args.summary or "",
                "instruction": args.instruction or "",
                "assignee": args.assignee or "",
                "confirm_by": args.confirm_by or "human",
                "objective_id": args.objective_id or None,
                "rule_conflict": bool(args.rule_conflict),
                "proposer_agent_id": actor_id or None,
                "proposer_slug": actor_slug or None,
            }
            resp = httpx.post(url, json=body, headers=headers, timeout=30.0)
        elif task_action in ("approve", "reject"):
            url = f"{server_url}/api/v1/workspaces/{target_ws}/task-proposals/{args.proposal_id}/decision"
            body = {
                "action": task_action,
                "note": (args.note if task_action == "approve" else args.reason) or "",
                "actor_agent_id": actor_id or None,
                "actor_slug": actor_slug or None,
            }
            resp = httpx.post(url, json=body, headers=headers, timeout=30.0)
        elif task_action == "list":
            url = f"{server_url}/api/v1/workspaces/{target_ws}/task-proposals"
            params = {"state": args.state} if args.state else {}
            resp = httpx.get(url, params=params, headers=headers, timeout=20.0)
        else:
            print(f"Unknown task action: {task_action}")
            return 1
    except Exception as exc:
        print(f"Error calling bee-work server at {server_url}: {exc}")
        return 1

    if resp.status_code >= 400:
        try:
            detail = resp.json().get("detail") or resp.text
        except Exception:
            detail = resp.text
        print(f"Error ({resp.status_code}): {detail}")
        return 1

    data = resp.json()
    out = data.get("proposal") or data
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


def _register_task_subcommands(task_p: argparse.ArgumentParser) -> None:
    task_p.add_argument("--workspace", "-w", default="", help="Target office workspace slug or ID (auto-detected from .bee/ if omitted)")
    task_p.add_argument("--as", dest="actor", default="", help="Caller worker @slug when multiple workers share this device")
    task_p.add_argument("--working-dir", default="", help="Working directory for .bee/corridor-context.json lookup")
    task_p.add_argument("--server", default="", help="Override bee-work server URL")
    task_p.add_argument("--token", default="", help="Override auth Bearer token")
    task_p.add_argument("--port", type=int, default=0, help="Local bridge IPC port")

    t_sub = task_p.add_subparsers(dest="task_action", required=True)

    t_prop = t_sub.add_parser("propose", help="Propose a confirmable Task Card in the office chat window")
    t_prop.add_argument("--title", required=True, help="Concise task title")
    t_prop.add_argument("--assignee", default="", help="Executor worker @slug (defaults to caller)")
    t_prop.add_argument(
        "--confirm-by",
        default="human",
        help="Who confirms execution: 'human', 'any-agent', or a specific '@worker-slug'",
    )
    t_prop.add_argument("--summary", default="", help="Intermediate context, findings, or calculation summary")
    t_prop.add_argument("--instruction", default="", help="Concrete execution instruction once confirmed")
    t_prop.add_argument("--objective-id", default="", help="Optional Central Blackboard Objective ID")
    t_prop.add_argument("--rule-conflict", action="store_true", help="Flag an Office Rule conflict (enforces human confirmation)")

    t_app = t_sub.add_parser("approve", help="Approve a pending Task Proposal Card")
    t_app.add_argument("proposal_id", help="Pending task proposal ID")
    t_app.add_argument("--note", default="", help="Optional approval note")

    t_rej = t_sub.add_parser("reject", help="Reject a pending Task Proposal Card")
    t_rej.add_argument("proposal_id", help="Pending task proposal ID")
    t_rej.add_argument("--reason", default="", help="Optional rejection reason")

    t_list = t_sub.add_parser("list", help="List Task Proposal Cards in the target office")
    t_list.add_argument("--state", default="", help="Optional state filter: pending, executing, done, blocked, rejected")

    task_p.set_defaults(func=_cmd_task)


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
    c_prop = corr_sub.add_parser("propose-task", help="Propose a confirmable Task Card in the office chat window")
    c_prop.add_argument("--title", required=True, help="Task title")
    c_prop.add_argument("--assignee", default="", help="Executor worker @slug")
    c_prop.add_argument("--confirm-by", default="human", help="'human', 'any-agent', or '@worker-slug'")
    c_prop.add_argument("--summary", default="", help="Intermediate findings or summary")
    c_prop.add_argument("--instruction", default="", help="Concrete execution instruction")
    c_prop.add_argument("--objective-id", default="", help="Optional Objective ID")
    c_prop.add_argument("--rule-conflict", action="store_true", help="Flag Office Rule conflict")
    c_dec = corr_sub.add_parser("decide-task", help="Approve or reject a pending Task Proposal Card")
    c_dec.add_argument("proposal_id", help="Task proposal ID")
    c_dec.add_argument("decision_action", choices=["approve", "reject"], help="approve or reject")
    c_dec.add_argument("--note", default="", help="Confirmation note or rejection reason")
    corr_p.set_defaults(func=_cmd_corridor)

    task_p = sub.add_parser("task", help="Propose, approve, reject, or list confirmable office tasks")
    _register_task_subcommands(task_p)

    args = parser.parse_args()
    return int(args.func(args))


def bee_work_main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="bee-work", description="bee-work office collaboration & task CLI")
    parser.add_argument("--config", default=str(DEFAULT_CONFIG_PATH), help="Path to bridge.json")
    sub = parser.add_subparsers(dest="command", required=True)

    task_p = sub.add_parser("task", help="Propose, approve, reject, or list confirmable office tasks")
    _register_task_subcommands(task_p)

    status_p = sub.add_parser("status", help="Query running local bridge daemon status")
    status_p.set_defaults(func=_cmd_status)

    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
