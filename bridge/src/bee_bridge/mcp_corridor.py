from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

import httpx

PROTOCOL_VERSION = "2024-11-05"


def _load_local_corridor_context(working_dir: str) -> dict[str, Any]:
    if not working_dir:
        return {}
    ctx_file = Path(working_dir) / ".bee" / "corridor-context.json"
    if not ctx_file.exists():
        return {}
    try:
        return json.loads(ctx_file.read_text(encoding="utf-8"))
    except Exception:
        return {}


def build_mcp_tools_list(working_dir: str = "") -> list[dict[str, Any]]:
    _ = working_dir
    return [
        {
            "name": "bee_corridor_neighbors",
            "description": (
                "Inspect your current 3D hexagonal corridor topology: list which neighbor worker sessions "
                "are physically reachable across connected corridors and read the central Workspace Blackboard "
                "if your station is connected to (0, 0)."
            ),
            "inputSchema": {
                "type": "object",
                "properties": {},
                "additionalProperties": False,
            },
        },
        {
            "name": "bee_consult_peer",
            "description": (
                "Ask a corridor-connected neighbor worker session a read-only question via its Shadow Fork. "
                "Reuses 100% of that neighbor's accumulated session memory and Prompt Cache without interrupting "
                "or polluting its main session. Call bee_corridor_neighbors first if unsure which slugs are connected."
            ),
            "inputSchema": {
                "type": "object",
                "properties": {
                    "peer_slug": {
                        "type": "string",
                        "description": "Slug of the corridor-connected neighbor worker (without leading @).",
                    },
                    "question": {
                        "type": "string",
                        "description": "Concrete technical or business question for the neighbor session.",
                    },
                },
                "required": ["peer_slug", "question"],
                "additionalProperties": False,
            },
        },
        {
            "name": "bee_handoff_task",
            "description": (
                "Dispatch a clean, structured action ticket across the 3D corridor into a connected neighbor worker's "
                "Main Trunk execution queue so it modifies files or executes follow-up work serially once idle."
            ),
            "inputSchema": {
                "type": "object",
                "properties": {
                    "peer_slug": {
                        "type": "string",
                        "description": "Slug of the corridor-connected neighbor worker (without leading @).",
                    },
                    "objective_id": {
                        "type": "string",
                        "description": "Optional Objective ID on the Central Blackboard that this handoff belongs to.",
                    },
                    "task_id": {
                        "type": "string",
                        "description": "Optional Kanban step task_id already created under the objective for this peer.",
                    },
                    "contract_summary": {
                        "type": "string",
                        "description": "Concise upstream decisions, interface contracts, or constraints.",
                    },
                    "task_instruction": {
                        "type": "string",
                        "description": "Specific action items for the neighbor worker to execute in its working directory.",
                    },
                },
                "required": ["peer_slug", "task_instruction"],
                "additionalProperties": False,
            },
        },
        {
            "name": "bee_blackboard_create_objective",
            "description": (
                "Create a new Office Objective on the shared (0, 0) Central Blackboard Kanban board and decompose it "
                "into concrete Kanban step cards assigned across yourself and reachable corridor workers."
            ),
            "inputSchema": {
                "type": "object",
                "properties": {
                    "title": {
                        "type": "string",
                        "description": "Concise human-readable Objective title.",
                    },
                    "description": {
                        "type": "string",
                        "description": "Optional scope or context summary for the objective.",
                    },
                    "steps": {
                        "type": "array",
                        "description": "Decomposed Kanban swimlane cards under this objective.",
                        "items": {
                            "type": "object",
                            "properties": {
                                "title": {
                                    "type": "string",
                                    "description": "Concise Kanban card title.",
                                },
                                "description": {
                                    "type": "string",
                                    "description": "Optional step acceptance criteria or constraints.",
                                },
                                "assignee_slug": {
                                    "type": "string",
                                    "description": "Worker slug responsible for this step (without leading @).",
                                },
                                "status": {
                                    "type": "string",
                                    "enum": ["todo", "in_progress", "blocked", "done"],
                                    "description": "Initial Kanban lane (default: in_progress for your active step, todo for queued steps).",
                                },
                            },
                            "required": ["title"],
                            "additionalProperties": False,
                        },
                    },
                },
                "required": ["title"],
                "additionalProperties": False,
            },
        },
        {
            "name": "bee_blackboard_update",
            "description": (
                "Update progress on an objective or step on the shared (0, 0) Central Blackboard Progress view. "
                "Note: Office Rules are owned exclusively by the human operator and cannot be modified by workers."
            ),
            "inputSchema": {
                "type": "object",
                "properties": {
                    "objective_id": {
                        "type": "string",
                        "description": "Optional Objective ID when adding or updating steps under an active objective.",
                    },
                    "task_id": {
                        "type": "string",
                        "description": "Optional ID of an assigned task step to update directly.",
                    },
                    "section_title": {
                        "type": "string",
                        "description": "Objective title (or step title when objective_id is set).",
                    },
                    "step_title": {
                        "type": "string",
                        "description": "Optional distinct sub-step title to add or update under the objective.",
                    },
                    "assignee_slug": {
                        "type": "string",
                        "description": "Optional worker slug to assign this step to (defaults to yourself).",
                    },
                    "content": {
                        "type": "string",
                        "description": "Concise step title or progress note.",
                    },
                    "status": {
                        "type": "string",
                        "enum": ["todo", "in_progress", "blocked", "done"],
                        "description": "Optional step status transition.",
                    },
                },
                "required": ["content"],
                "additionalProperties": False,
            },
        },
        {
            "name": "bee_propose_task",
            "description": (
                "Propose a structured Task Card in the office chat window for confirmation before execution. "
                "Supports confirmation by the human operator ('human'), a specific corridor-connected peer ('@slug'), "
                "or any connected peer worker ('any-agent'). Once confirmed, the task is automatically added to the "
                "Central Blackboard Kanban ('in_progress') and dispatched to the assignee's Main Session."
            ),
            "inputSchema": {
                "type": "object",
                "properties": {
                    "title": {
                        "type": "string",
                        "description": "Concise, actionable task title.",
                    },
                    "summary": {
                        "type": "string",
                        "description": "Intermediate findings, calculation basis, or context for the reviewer.",
                    },
                    "instruction": {
                        "type": "string",
                        "description": "Concrete execution instructions for the assignee once confirmed.",
                    },
                    "assignee": {
                        "type": "string",
                        "description": "Worker slug to execute the task once confirmed (defaults to yourself).",
                    },
                    "confirm_by": {
                        "type": "string",
                        "description": "Who should confirm execution: 'human', 'any-agent', or a specific '@peer-slug'.",
                    },
                    "objective_id": {
                        "type": "string",
                        "description": "Optional Central Blackboard Objective ID to link this task under.",
                    },
                    "rule_conflict": {
                        "type": "boolean",
                        "description": "Set true if this task requires an Office Rule exception (enforces human confirmation).",
                    },
                },
                "required": ["title"],
                "additionalProperties": False,
            },
        },
        {
            "name": "bee_decide_task",
            "description": (
                "Approve or reject a pending Task Proposal Card in the office chat window when you are the designated "
                "AI reviewer (or a connected peer on an 'any-agent' proposal)."
            ),
            "inputSchema": {
                "type": "object",
                "properties": {
                    "proposal_id": {
                        "type": "string",
                        "description": "ID of the pending task proposal.",
                    },
                    "action": {
                        "type": "string",
                        "enum": ["approve", "reject"],
                        "description": "Confirmation decision: 'approve' to execute or 'reject' to decline.",
                    },
                    "note": {
                        "type": "string",
                        "description": "Brief confirmation note or rejection reason.",
                    },
                },
                "required": ["proposal_id", "action"],
                "additionalProperties": False,
            },
        },
        {
            "name": "bee_list_task_proposals",
            "description": "List Task Proposal Cards in the current office (optionally filtered by state such as 'pending').",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "state": {
                        "type": "string",
                        "description": "Optional state filter: 'pending', 'executing', 'done', 'blocked', or 'rejected'.",
                    },
                },
                "additionalProperties": False,
            },
        },
        {
            "name": "bee_blackboard_raise_decision",
            "description": (
                "Flag a blocker or open decision requiring human ruling on the (0, 0) Central Blackboard "
                "(for example when a request conflicts with Office Rules or needs human sign-off)."
            ),
            "inputSchema": {
                "type": "object",
                "properties": {
                    "question": {
                        "type": "string",
                        "description": "Clear blocker or decision question requiring human ruling.",
                    },
                    "context": {
                        "type": "string",
                        "description": "Supporting numbers, trade-offs, or rule conflict details.",
                    },
                    "task_id": {
                        "type": "string",
                        "description": "Optional task step ID that is blocked by this decision.",
                    },
                    "objective_id": {
                        "type": "string",
                        "description": "Optional objective ID to attach the blocker under.",
                    },
                    "options": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Optional 2-4 concrete choices for human approval.",
                    },
                },
                "required": ["question"],
                "additionalProperties": False,
            },
        },
    ]


def handle_mcp_jsonrpc_request(
    req: dict[str, Any],
    *,
    agent_id: str,
    workspace_id: str,
    port: int,
    working_dir: str,
    execution_mode: str = "trunk",
    rpc_caller: Any | None = None,
) -> dict[str, Any] | None:
    method = str(req.get("method") or "")
    req_id = req.get("id")

    # JSON-RPC notifications have no id and expect no response
    if req_id is None or method.startswith("notifications/"):
        return None

    if method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "bee-corridor", "version": "0.2.0"},
            },
        }

    if method == "ping":
        return {"jsonrpc": "2.0", "id": req_id, "result": {}}

    if method == "tools/list":
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {"tools": build_mcp_tools_list(working_dir)},
        }

    if method == "tools/call":
        params = req.get("params") or {}
        tool_name = str(params.get("name") or "")
        arguments = params.get("arguments") if isinstance(params.get("arguments"), dict) else {}

        try:
            if rpc_caller is not None:
                data = rpc_caller(tool_name, arguments)
            else:
                resp = httpx.post(
                    f"http://127.0.0.1:{port}/api/local/corridor/call",
                    json={
                        "agent_profile_id": agent_id,
                        "workspace_id": workspace_id,
                        "tool": tool_name,
                        "arguments": arguments,
                        "execution_mode": execution_mode,
                    },
                    timeout=180.0,
                )
                data = resp.json()
        except Exception as exc:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "isError": True,
                    "content": [{"type": "text", "text": f"Corridor bridge call failed: {exc}"}],
                },
            }

        if not data.get("ok"):
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "isError": True,
                    "content": [{"type": "text", "text": str(data.get("error") or "Corridor call rejected")}],
                },
            }

        result_text = data.get("text")
        if not isinstance(result_text, str):
            result_text = json.dumps(data.get("result") or data, ensure_ascii=False, indent=2)
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "isError": False,
                "content": [{"type": "text", "text": result_text}],
            },
        }

    return {
        "jsonrpc": "2.0",
        "id": req_id,
        "error": {"code": -32601, "message": f"Method not found: {method}"},
    }


def run_stdio_server(
    agent_id: str,
    workspace_id: str,
    port: int,
    working_dir: str,
    execution_mode: str = "trunk",
) -> int:
    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(req, dict):
            continue
        resp = handle_mcp_jsonrpc_request(
            req,
            agent_id=agent_id,
            workspace_id=workspace_id,
            port=port,
            working_dir=working_dir,
            execution_mode=execution_mode,
        )
        if resp is not None:
            sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
            sys.stdout.flush()
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="bee-bridge mcp-corridor")
    parser.add_argument("--agent-id", required=True)
    parser.add_argument("--workspace-id", default="")
    parser.add_argument("--port", type=int, default=4519)
    parser.add_argument("--working-dir", default="")
    parser.add_argument("--execution-mode", default="trunk")
    args = parser.parse_args(argv)
    return run_stdio_server(args.agent_id, args.workspace_id, args.port, args.working_dir, args.execution_mode)


if __name__ == "__main__":
    raise SystemExit(main())
