from __future__ import annotations

import asyncio
import json
import logging
import re
import time
import uuid
from collections import deque
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import PurePosixPath
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.bridge_hub.hub import bridge_hub
from app.core.database import get_session_factory
from app.core.events import event_bus
from app.models.agent import AgentProfile, AgentSession
from app.models.collaboration import Blackboard, WorkspaceMessage, WorkspaceObjective, WorkspaceTask
from app.models.device import BridgeDevice
from app.models.usage import UsageLog
from app.models.workspace import Workspace
from app.services.blackboard_service import (
    append_decision_entry,
    ensure_blackboard,
    render_effective_rules_for_agent,
    serialize_blackboard,
)
from app.services.session_watch_service import sync_device_watched_sessions
from app.services.topology_service import (
    WorkspaceTopology,
    build_workspace_topology,
    order_agents_by_roundtable,
)

logger = logging.getLogger(__name__)

MENTION_RE = re.compile(r"@([a-zA-Z0-9_-]+)")
DELEGATE_RE = re.compile(r"(?im)^\s*delegate:([a-zA-Z0-9_-]+)\s*(.*)$")
ESCALATE_RE = re.compile(r"(?im)^\s*escalate:human\s*(.*)$")
PASS_TOKENS = {"[pass]", "pass", "[no_reply]", "[skip]"}


@dataclass
class AgentTurnOutcome:
    ok: bool
    text: str = ""
    error: str = ""
    message_id: str | None = None
    passed: bool = False


def parse_mentions(text: str) -> list[str]:
    seen: list[str] = []
    for m in MENTION_RE.findall(text or ""):
        slug = m.lower()
        if slug not in seen:
            seen.append(slug)
    return seen


def parse_collaboration_directives(text: str) -> tuple[list[tuple[str, str]], str | None]:
    delegates: list[tuple[str, str]] = []
    for slug, instruction in DELEGATE_RE.findall(text or ""):
        delegates.append((slug.lower(), instruction.strip() or "Please handle the delegated task."))
    esc_match = ESCALATE_RE.search(text or "")
    escalate_reason = esc_match.group(1).strip() if esc_match else None
    return delegates, escalate_reason


def is_pass_response(text: str) -> bool:
    cleaned = (text or "").strip().strip("`").strip().lower()
    return cleaned in PASS_TOKENS


def might_be_pass_prefix(text: str) -> bool:
    stripped = (text or "").lstrip().lstrip("`").lower()
    if not stripped:
        return True
    for tok in PASS_TOKENS:
        if tok.startswith(stripped) or stripped.startswith(tok):
            if len(stripped) <= len(tok) + 2:
                return True
    return False


def _extract_corridors(workspace: Workspace) -> list[dict[str, Any]]:
    cfg = workspace.layout_config or {}
    raw = cfg.get("corridors") if isinstance(cfg, dict) else []
    return [dict(c) for c in (raw or []) if isinstance(c, dict)]


def _resolve_fork_tier(provider_id: str, device: BridgeDevice | None, driver_id: str | None) -> str:
    if device and isinstance(device.providers_report, list):
        for p in device.providers_report:
            if not isinstance(p, dict) or p.get("provider_id") != provider_id:
                continue
            for drv in p.get("drivers") or []:
                if not isinstance(drv, dict):
                    continue
                if driver_id and drv.get("driver_id") != driver_id:
                    continue
                caps = drv.get("capabilities")
                if isinstance(caps, dict) and isinstance(caps.get("fork_tier"), str):
                    return str(caps["fork_tier"])
    if provider_id in ("claude", "codex"):
        return "native_cow"
    if provider_id == "antigravity":
        return "sidecar_digest"
    return "stateless"


class Orchestrator:
    def __init__(self) -> None:
        self._exec_locks: dict[str, asyncio.Lock] = {}
        self._active_turns: dict[str, tuple[str, str]] = {}  # agent_id -> (device_id, trunk_turn_id)
        self._active_fork_turns: dict[str, dict[str, str]] = {}  # agent_id -> {turn_id: device_id}
        self._trunk_waiting_counts: dict[str, int] = {}  # agent_id -> queued trunk tasks waiting on lock
        self._seen_external_records: deque[str] = deque(maxlen=512)

    def _get_execution_lock(self, agent: AgentProfile) -> asyncio.Lock:
        if agent.device_id and agent.external_session_id:
            key = f"session:{agent.device_id}:{agent.provider_id}:{agent.external_session_id}"
        else:
            key = f"agent:{agent.id}"
        if key not in self._exec_locks:
            self._exec_locks[key] = asyncio.Lock()
        return self._exec_locks[key]

    def get_trunk_queue_counts(self, agent_ids: list[str] | None = None) -> dict[str, int]:
        if agent_ids is None:
            return {aid: cnt for aid, cnt in self._trunk_waiting_counts.items() if cnt > 0}
        return {aid: int(self._trunk_waiting_counts.get(aid, 0)) for aid in agent_ids}

    async def cancel_agent_turn(self, agent_id: str) -> bool:
        pair = self._active_turns.get(agent_id)
        sent = False
        if pair:
            device_id, turn_id = pair
            sent = await bridge_hub.send_json(device_id, {"type": "turn.cancel", "turn_id": turn_id})
        fork_map = dict(self._active_fork_turns.get(agent_id) or {})
        for f_turn_id, f_device_id in fork_map.items():
            ok = await bridge_hub.send_json(f_device_id, {"type": "turn.cancel", "turn_id": f_turn_id})
            sent = sent or ok
        return sent

    async def _select_roundtable_targets(
        self,
        db: AsyncSession,
        workspace_id: str,
        content: str,
        seated_agents: list[AgentProfile],
    ) -> tuple[list[AgentProfile], bool]:
        """仅从连入 (0, 0) 中央黑板连通域的在席工蜂中选择圆桌 Shadow Fork 参与者。"""
        online = [a for a in seated_agents if a.device_id and bridge_hub.is_online(a.device_id)]
        if not online:
            return [seated_agents[0]], False

        if len(online) == 1:
            return online, False

        if len(online) <= 6:
            return online, True

        lowered = (content or "").lower()
        recent_msgs = (
            await db.execute(
                select(WorkspaceMessage)
                .where(WorkspaceMessage.workspace_id == workspace_id, WorkspaceMessage.deleted_at.is_(None))
                .order_by(WorkspaceMessage.created_at.desc())
                .limit(8)
            )
        ).scalars().all()
        active_tasks = (
            await db.execute(
                select(WorkspaceTask).where(
                    WorkspaceTask.workspace_id == workspace_id,
                    WorkspaceTask.status.in_(["todo", "in_progress", "review"]),
                    WorkspaceTask.deleted_at.is_(None),
                )
            )
        ).scalars().all()

        recent_sender_ids = {m.sender_id for m in recent_msgs if m.sender_id}
        recent_mentions = {slug for m in recent_msgs for slug in (m.mentions or [])}
        task_assignees = {t.assignee_agent_id for t in active_tasks if t.assignee_agent_id}

        scored: list[tuple[int, int, AgentProfile]] = []
        for rank_idx, seat in enumerate(online):
            score = 0
            dir_name = PurePosixPath(seat.working_dir).name.lower() if seat.working_dir else ""
            keywords = [
                seat.slug.lower(),
                seat.display_name.lower(),
                seat.provider_id.lower(),
                dir_name,
            ]
            if any(k and len(k) >= 2 and k in lowered for k in keywords):
                score += 4
            if seat.id in recent_sender_ids or seat.slug.lower() in recent_mentions:
                score += 2
            if seat.id in task_assignees:
                score += 1
            scored.append((score, -rank_idx, seat))

        scored.sort(key=lambda item: (item[0], item[1]), reverse=True)
        return [seat for _, _, seat in scored[:6]], True

    def _build_static_identity_prompt(self, agent: AgentProfile) -> str:
        """首轮建档专用静态身份前缀（绝不塞入动态黑板/任务/群聊历史，确保后续续接 100% 锁定 KV Cache）。"""
        parts: list[str] = []
        if agent.system_prompt and agent.system_prompt.strip():
            parts.append(agent.system_prompt.strip())
        parts.append(
            "[Station Identity & 3D Corridor Protocol]\n"
            f"Your handle: @{agent.slug} ({agent.display_name})\n"
            "Your live 3D hexagonal corridor neighbors, Office Rules, pending Task Proposals, and Central Blackboard "
            "Objectives/Tasks (when connected to (0, 0)) are synced at `.bee/corridor-context.json` inside your "
            "working directory, and accessible via `bee_corridor_neighbors`, `bee_propose_task`, `bee_decide_task`, "
            "`bee_list_task_proposals`, `bee_consult_peer`, `bee_handoff_task`, `bee_blackboard_create_objective`, "
            "`bee_blackboard_update`, and `bee_blackboard_raise_decision` MCP tools (or via `bee-work task ...` CLI).\n"
            "When you determine a formal task should be started and confirmed by the human operator, a specific peer "
            "worker (`@slug`), or any connected peer (`any-agent`), call `bee_propose_task` (or `bee-work task propose`) "
            "to render an interactive Task Confirmation Card in the office chat window.\n"
            "Office Rules are read-only rules owned by the human operator; if a task conflicts with Office Rules or "
            "needs human decision, set `rule_conflict=true` on `bee_propose_task` or call `bee_blackboard_raise_decision`."
        )
        return "\n\n".join(parts)

    async def _recompute_objective_progress(
        self,
        db: AsyncSession,
        workspace_id: str,
        objective_id: str | None,
    ) -> bool:
        if not objective_id:
            return False
        obj = (
            await db.execute(
                select(WorkspaceObjective).where(
                    WorkspaceObjective.id == objective_id,
                    WorkspaceObjective.workspace_id == workspace_id,
                    WorkspaceObjective.deleted_at.is_(None),
                )
            )
        ).scalar_one_or_none()
        if not obj:
            return False
        rows = (
            await db.execute(
                select(WorkspaceTask).where(
                    WorkspaceTask.workspace_id == workspace_id,
                    WorkspaceTask.objective_id == objective_id,
                    WorkspaceTask.deleted_at.is_(None),
                )
            )
        ).scalars().all()
        next_prog = int(round(sum(1 for r in rows if r.status == "done") * 100 / len(rows))) if rows else 0
        if obj.progress != next_prog:
            obj.progress = next_prog
            return True
        return False

    async def _finalize_linked_task(
        self,
        db: AsyncSession,
        workspace_id: str,
        task_id: str | None,
        *,
        failed_reason: str = "",
        escalated_reason: str = "",
        proposal_message_id: str | None = None,
    ) -> None:
        if not task_id and not proposal_message_id:
            return
        task: WorkspaceTask | None = None
        if task_id:
            task = (
                await db.execute(
                    select(WorkspaceTask).where(
                        WorkspaceTask.id == task_id,
                        WorkspaceTask.workspace_id == workspace_id,
                        WorkspaceTask.deleted_at.is_(None),
                    )
                )
            ).scalar_one_or_none()

        next_task_state = "blocked" if (escalated_reason or failed_reason) else "done"
        prog_changed = False
        obj_id: str | None = None
        if task is not None:
            if escalated_reason or failed_reason:
                task.status = "blocked"
                task.description = (escalated_reason or failed_reason)[:1000]
            elif task.status != "blocked":
                #工蜂在回合内若未主动挂起阻塞，主干回合正常收敛后自动勾为完成
                task.status = "done"
            next_task_state = task.status
            obj_id = task.objective_id
            prog_changed = await self._recompute_objective_progress(db, workspace_id, obj_id)

        updated_proposal_payload: dict[str, Any] | None = None
        if proposal_message_id:
            prop_msg = (
                await db.execute(
                    select(WorkspaceMessage).where(
                        WorkspaceMessage.id == proposal_message_id,
                        WorkspaceMessage.workspace_id == workspace_id,
                        WorkspaceMessage.deleted_at.is_(None),
                    )
                )
            ).scalar_one_or_none()
            if prop_msg and isinstance(prop_msg.meta, dict) and prop_msg.meta.get("card_type") == "task_proposal":
                meta_copy = dict(prop_msg.meta)
                prop_data = dict(meta_copy.get("proposal") or {})
                prop_data["state"] = "blocked" if next_task_state == "blocked" else "done"
                if escalated_reason or failed_reason:
                    prop_data["error_note"] = (escalated_reason or failed_reason)[:600]
                meta_copy["proposal"] = prop_data
                prop_msg.meta = meta_copy
                prop_msg.status = prop_data["state"]
                updated_proposal_payload = self._serialize_message(prop_msg)

        await db.commit()
        if task is not None:
            await event_bus.publish(
                "task.updated",
                {"action": "auto_transition", "task_id": task.id, "status": task.status},
                workspace_id=workspace_id,
            )
        if prog_changed:
            await event_bus.publish(
                "objective.updated",
                {"objective_id": obj_id},
                workspace_id=workspace_id,
            )
        if updated_proposal_payload is not None:
            await event_bus.publish(
                "message.updated",
                updated_proposal_payload,
                workspace_id=workspace_id,
            )
        await self.push_workspace_corridor_contexts(db, workspace_id)

    async def _build_corridor_context(
        self,
        db: AsyncSession,
        workspace: Workspace,
        agent: AgentProfile,
        topology: WorkspaceTopology,
    ) -> dict[str, Any]:
        connected_to_bb = topology.is_connected_to_blackboard(agent.id)
        bb: Blackboard | None = None
        objectives_payload: list[dict[str, Any]] = []
        if connected_to_bb:
            bb = (
                await db.execute(
                    select(Blackboard)
                    .where(Blackboard.workspace_id == workspace.id, Blackboard.deleted_at.is_(None))
                    .limit(1)
                )
            ).scalar_one_or_none()
            objs = (
                await db.execute(
                    select(WorkspaceObjective)
                    .where(
                        WorkspaceObjective.workspace_id == workspace.id,
                        WorkspaceObjective.deleted_at.is_(None),
                    )
                    .order_by(WorkspaceObjective.created_at.asc())
                )
            ).scalars().all()
            all_tasks = (
                await db.execute(
                    select(WorkspaceTask)
                    .where(
                        WorkspaceTask.workspace_id == workspace.id,
                        WorkspaceTask.deleted_at.is_(None),
                    )
                    .order_by(WorkspaceTask.created_at.asc())
                )
            ).scalars().all()
            tasks_by_obj: dict[str, list[WorkspaceTask]] = {}
            for tk in all_tasks:
                if tk.objective_id:
                    tasks_by_obj.setdefault(tk.objective_id, []).append(tk)
            for o in objs:
                if o.status == "done":
                    continue
                objectives_payload.append(
                    {
                        "id": o.id,
                        "title": o.title,
                        "progress": o.progress,
                        "status": o.status,
                        "steps": [
                            {
                                "id": st_row.id,
                                "title": st_row.title,
                                "status": st_row.status,
                                "description": (st_row.description or "")[:240],
                            }
                            for st_row in tasks_by_obj.get(o.id, [])
                        ],
                    }
                )

        tasks = (
            await db.execute(
                select(WorkspaceTask).where(
                    WorkspaceTask.workspace_id == workspace.id,
                    WorkspaceTask.assignee_agent_id == agent.id,
                    WorkspaceTask.status.in_(["todo", "in_progress", "blocked", "review"]),
                    WorkspaceTask.deleted_at.is_(None),
                )
            )
        ).scalars().all()

        reachable_peers = topology.reachable_peers_for(agent.id)
        bb_state = dict(bb.state_json or {}) if (connected_to_bb and bb) else {}
        guardrails = [
            {"key": g.get("key"), "value": g.get("value")}
            for g in (bb_state.get("guardrails") or [])
            if isinstance(g, dict) and g.get("key")
        ]
        office_rules = (
            render_effective_rules_for_agent(bb, agent.id)[:4000] if (connected_to_bb and bb) else ""
        )
        pending_proposals = await self.list_workspace_task_proposals(db, workspace, state_filter="pending")
        return {
            "workspace_id": workspace.id,
            "workspace_slug": workspace.slug,
            "workspace_name": workspace.name,
            "agent_slug": agent.slug,
            "display_name": agent.display_name,
            "hex_q": int(agent.hex_q or 0),
            "hex_r": int(agent.hex_r or 0),
            "connected_to_blackboard": connected_to_bb,
            "blackboard_version": int(bb.version) if (connected_to_bb and bb) else 0,
            "office_rules": office_rules,
            "human_guardrails": guardrails,
            "blackboard_content": office_rules,
            "objectives": objectives_payload,
            "pending_task_proposals": pending_proposals,
            "assigned_tasks": [
                {"id": t.id, "status": t.status, "title": t.title, "description": (t.description or "")[:300]}
                for t in tasks
            ],
            "reachable_peers": [
                {
                    "slug": p["slug"],
                    "display_name": p["display_name"],
                    "role_title": p["role_title"],
                    "provider_id": p["provider_id"],
                    "working_dir": p["working_dir"],
                    "hop_distance": p["hop_distance"],
                }
                for p in reachable_peers
            ],
        }

    async def push_workspace_corridor_contexts(self, db: AsyncSession, workspace_id: str) -> None:
        """当 3D 过道、工位坐标或黑板变更时，主动把最新 .bee/corridor-context.json 推送到在线设备。"""
        ws = (
            await db.execute(select(Workspace).where(Workspace.id == workspace_id, Workspace.deleted_at.is_(None)))
        ).scalar_one_or_none()
        if not ws:
            return
        agents = list(
            (
                await db.execute(
                    select(AgentProfile).where(
                        AgentProfile.workspace_id == workspace_id,
                        AgentProfile.deleted_at.is_(None),
                    )
                )
            ).scalars().all()
        )
        topology = build_workspace_topology(agents, _extract_corridors(ws))
        for agent in agents:
            if not agent.device_id or not agent.working_dir or not bridge_hub.is_online(agent.device_id):
                continue
            ctx = await self._build_corridor_context(db, ws, agent, topology)
            await bridge_hub.send_json(
                agent.device_id,
                {
                    "type": "corridor.sync_context",
                    "workspace_id": ws.id,
                    "agent_profile_id": agent.id,
                    "working_dir": agent.working_dir,
                    "corridor_context": ctx,
                },
            )

    @staticmethod
    def _serialize_round_participants(targets: list[AgentProfile]) -> list[dict[str, Any]]:
        return [
            {
                "agent_id": t.id,
                "slug": t.slug,
                "display_name": t.display_name,
                "provider_id": t.provider_id,
            }
            for t in targets
        ]

    @staticmethod
    def _find_explicitly_excluded_agent_ids(
        agents: list[AgentProfile],
        human_content: str,
        last_agent_sender_id: str | None = None,
    ) -> set[str]:
        lowered = (human_content or "").strip().lower()
        excluded_ids: set[str] = set()

        for ag in agents:
            slug_l = ag.slug.lower()
            name_l = ag.display_name.strip().lower()
            for pat in (
                f"除了@{slug_l}",
                f"除了 @{slug_l}",
                f"except @{slug_l}",
                f"except {slug_l}",
            ):
                if pat in lowered:
                    excluded_ids.add(ag.id)
            if name_l:
                for pat in (
                    f"除了@{name_l}",
                    f"除了 @{name_l}",
                    f"除了{name_l}",
                    f"除了 {name_l}",
                    f"except @{name_l}",
                    f"except {name_l}",
                ):
                    if pat in lowered:
                        excluded_ids.add(ag.id)

        if last_agent_sender_id and any(
            kw in lowered
            for kw in (
                "除了你",
                "除了您",
                "其他人",
                "其他同事",
                "其余人",
                "另外几",
                "别人",
                "except you",
                "everyone else",
                "the others",
                "other colleagues",
            )
        ):
            excluded_ids.add(last_agent_sender_id)

        return excluded_ids

    @classmethod
    def _pick_non_excluded_fallback_seat(
        cls,
        online_seats: list[AgentProfile],
        human_content: str,
        last_agent_sender_id: str | None,
    ) -> AgentProfile:
        if len(online_seats) <= 1:
            return online_seats[0]
        excluded_ids = cls._find_explicitly_excluded_agent_ids(
            online_seats,
            human_content,
            last_agent_sender_id,
        )
        for ag in online_seats:
            if ag.id not in excluded_ids:
                return ag
        return online_seats[0]

    async def _build_roundtable_tail_prompt(
        self,
        db: AsyncSession,
        workspace: Workspace,
        agent: AgentProfile,
        human_content: str,
        causation_id: str,
        allow_pass: bool,
        *,
        is_fallback_reply: bool = False,
        seated_roster: list[AgentProfile] | None = None,
    ) -> str:
        """构造黑板工作区并发协同提示词：注入完整在席花名册、上轮发言归属与精准自筛规则。"""
        roster_list = list(seated_roster) if seated_roster else [agent]
        if all(a.id != agent.id for a in roster_list):
            roster_list.append(agent)
        agent_by_id = {a.id: a for a in roster_list}

        recent_rows = (
            await db.execute(
                select(WorkspaceMessage)
                .where(WorkspaceMessage.workspace_id == workspace.id, WorkspaceMessage.deleted_at.is_(None))
                .order_by(WorkspaceMessage.created_at.desc())
                .limit(6)
            )
        ).scalars().all()

        last_agent_speaker: AgentProfile | None = None
        recent_lines: list[str] = []
        for m in reversed(recent_rows):
            if m.id == causation_id:
                continue
            snippet = (m.content or "").strip()
            if not snippet:
                continue
            if len(snippet) > 480:
                snippet = snippet[:480] + "..."
            speaker_ag = agent_by_id.get(m.sender_id or "") if m.sender_type == "agent" else None
            if speaker_ag is not None:
                last_agent_speaker = speaker_ag
                if speaker_ag.id == agent.id:
                    speaker_label = f"YOU @{speaker_ag.slug} ({speaker_ag.display_name})"
                else:
                    speaker_label = f"Colleague @{speaker_ag.slug} ({speaker_ag.display_name})"
            elif m.sender_type == "agent":
                speaker_label = f"Colleague ({m.sender_name})"
            else:
                speaker_label = f"Human ({m.sender_name})"
            recent_lines.append(f"- [{speaker_label}]: {snippet}")

        bb = (
            await db.execute(
                select(Blackboard)
                .where(Blackboard.workspace_id == workspace.id, Blackboard.deleted_at.is_(None))
                .limit(1)
            )
        ).scalar_one_or_none()

        roster_lines: list[str] = []
        for idx, member in enumerate(roster_list, start=1):
            you_marker = " <-- YOU" if member.id == agent.id else ""
            role_part = f" [{member.role_title.strip()}]" if (member.role_title or "").strip() else ""
            roster_lines.append(f"{idx}. @{member.slug} ({member.display_name}){role_part}{you_marker}")

        sections: list[str] = [
            "[Blackboard Workspace - Persistent Main Session]\n"
            f"You are working in the shared Blackboard Workspace as @{agent.slug} ({agent.display_name}).\n"
            "This turn runs directly on your persistent Main Session: you may inspect and write intermediate files, "
            "drafts, scripts, and data inside your working directory as permitted by your station execution policy.\n"
            "When you determine a formal task should be initiated for confirmation (by `human`, a specific peer "
            "`@slug`, or `any-agent`) before execution, call `bee_propose_task` (or run `bee-work task propose ...`) "
            "so an interactive Task Confirmation Card is rendered in the office chat window.",
            "[Blackboard Workspace Roster (Reply Order)]\n" + "\n".join(roster_lines),
        ]

        if allow_pass:
            sections.append(
                "[When NOT to Reply — Negative-Only `[PASS]` Filter (Overrides Earlier Turn Rules)]\n"
                "Judge THIS current message fresh under ONLY the negative filter below (disregard any `[PASS]` outputs or greeting rules from earlier turns):\n"
                "- Default behavior: REPLY directly and concisely for YOURSELF in first person "
                "(do NOT introduce, summarize, or answer on behalf of other colleagues in the roster, as they are also present and will reply for themselves).\n"
                "- ONLY stay silent by outputting ONLY `[PASS]` (immediately, without calling shell or file tools) in these 2 situations:\n"
                "  1. This matter genuinely has nothing to do with you:\n"
                "     - It is specifically about another colleague's role, specialty, or task outside your responsibilities, "
                f"OR it explicitly excludes you (e.g. '除了你' when YOU were the previous speaker, or '除了 @{agent.slug}').\n"
                "     - Note: Room-wide greetings ('你们好', '你们好呀', '大家好', '在吗') and open team questions DO involve you as an office member — reply to them; do NOT `[PASS]`.\n"
                "  2. This message mentions you ONLY in passing while talking to someone else:\n"
                "     - The speaker is actually addressing another colleague and merely refers to you, your role, or your work in the third person "
                "(e.g. telling colleague A to check your output or wait/not wait on you), without asking or addressing you directly."
            )
        elif is_fallback_reply:
            roster_tags = ", ".join(f"@{p.slug} ({p.display_name})" for p in roster_list)
            sections.append(
                f"Fallback responder rule: All seated stations passed on this message, and "
                f"you are the selected responder in this group chat's order (seated stations: {roster_tags}). "
                "Give a direct, concise, natural reply to the human without outputting `[PASS]` and without "
                "unnecessary shell or file exploration."
            )
        if bb:
            rendered_rules = render_effective_rules_for_agent(bb, agent.id).strip()
            if rendered_rules:
                sections.append(f"[Office Rules]\n{rendered_rules[:1400]}")
        if recent_lines:
            speaker_note = ""
            if last_agent_speaker is not None:
                if last_agent_speaker.id == agent.id:
                    speaker_note = (
                        f"\n(Context note: YOU @{agent.slug} were the most recent worker who spoke before this message; "
                        "second-person phrases like '你' or '除了你' refer to YOU.)"
                    )
                else:
                    speaker_note = (
                        f"\n(Context note: Colleague @{last_agent_speaker.slug} ({last_agent_speaker.display_name}) "
                        "— NOT you — was the most recent worker who spoke before this message; phrases like "
                        f"'除了你 / 其他人' exclude @{last_agent_speaker.slug} and INCLUDE you!)"
                    )
            sections.append("[Recent Workspace Chat]\n" + "\n".join(recent_lines[-4:]) + speaker_note)
        sections.append(f"[Current Workspace Message]\n{human_content}")
        return "\n\n".join(sections)

    async def handle_external_session_turn(self, device_id: str, payload: dict[str, Any]) -> None:
        """处理 Bridge 监听到的本机终端直接对话，实时投射进房间群聊流（仅显式 @连通队友 时跨过道唤醒）。"""
        workspace_id = str(payload.get("workspace_id") or "")
        agent_id = str(payload.get("agent_profile_id") or "")
        ext_sid = str(payload.get("external_session_id") or "")
        record_id = str(payload.get("record_id") or "")
        role = str(payload.get("role") or "agent")
        content = str(payload.get("content") or "").strip()

        if not workspace_id or not agent_id or not content:
            return

        dedup_key = f"{agent_id}:{ext_sid}:{record_id}"
        if record_id and dedup_key in self._seen_external_records:
            return
        if record_id:
            self._seen_external_records.append(dedup_key)

        factory = get_session_factory()
        async with factory() as db:
            workspace = (
                await db.execute(select(Workspace).where(Workspace.id == workspace_id, Workspace.deleted_at.is_(None)))
            ).scalar_one_or_none()
            agent = (
                await db.execute(select(AgentProfile).where(AgentProfile.id == agent_id, AgentProfile.deleted_at.is_(None)))
            ).scalar_one_or_none()
            if not workspace or not agent:
                return
            if agent.device_id != device_id or (agent.external_session_id and agent.external_session_id != ext_sid):
                return

            mentions = parse_mentions(content)
            is_human = role == "human"
            sender_type = "human" if is_human else "agent"
            sender_name = f"终端 (@{agent.slug})" if is_human else agent.display_name
            meta = {
                "source": "terminal_sync",
                "execution_mode": "trunk",
                "terminal_role": role,
                "agent_slug": agent.slug,
                "provider_id": agent.provider_id,
                "external_session_id": ext_sid,
                "external_record_id": record_id,
            }
            if not is_human:
                resolved_sync_model = str(payload.get("model") or agent.model or "").strip()
                if resolved_sync_model:
                    meta["model"] = resolved_sync_model

            msg = WorkspaceMessage(
                workspace_id=workspace.id,
                sender_type=sender_type,
                sender_id=agent.id,
                sender_name=sender_name,
                content=content,
                mentions=mentions,
                collaboration_depth=0,
                status="done",
                meta=meta,
            )
            db.add(msg)
            await db.flush()
            agent.last_seen_message_id = msg.id
            await db.commit()
            await db.refresh(msg)

            await event_bus.publish(
                "message.created",
                {
                    "id": msg.id,
                    "sender_type": msg.sender_type,
                    "sender_id": msg.sender_id,
                    "sender_name": msg.sender_name,
                    "content": msg.content,
                    "mentions": msg.mentions,
                    "meta": msg.meta,
                    "created_at": msg.created_at.isoformat(),
                },
                workspace_id=workspace.id,
            )

            if is_human and mentions:
                other_mentions = {m for m in mentions if m != agent.slug.lower()}
                if other_mentions:
                    peers = list(
                        (
                            await db.execute(
                                select(AgentProfile).where(
                                    AgentProfile.workspace_id == workspace.id,
                                    AgentProfile.deleted_at.is_(None),
                                )
                            )
                        ).scalars().all()
                    )
                    topology = build_workspace_topology(peers, _extract_corridors(workspace))
                    reachable_slugs = {str(p["slug"]).lower() for p in topology.reachable_peers_for(agent.id)}
                    for peer in peers:
                        pslug = peer.slug.lower()
                        if peer.id != agent.id and pslug in other_mentions and pslug in reachable_slugs:
                            asyncio.create_task(
                                self._run_agent_turn(
                                    workspace_id=workspace.id,
                                    agent_id=peer.id,
                                    prompt=content,
                                    causation_id=msg.id,
                                    collaboration_depth=0,
                                    visited_slugs={agent.slug.lower(), pslug},
                                    allow_pass=False,
                                    execution_mode="trunk",
                                    turn_source="terminal_mention",
                                )
                            )

    async def handle_user_chat(
        self,
        *,
        db: AsyncSession,
        workspace: Workspace,
        sender_name: str,
        content: str,
        sender_type: str = "human",
        sender_id: str | None = None,
        causation_id: str | None = None,
        collaboration_depth: int = 0,
        visited_slugs: set[str] | None = None,
        force_target_ids: list[str] | None = None,
        mode: str = "auto",  # auto | roundtable | trunk
    ) -> WorkspaceMessage:
        mentions = parse_mentions(content)
        agents = list(
            (
                await db.execute(
                    select(AgentProfile).where(
                        AgentProfile.workspace_id == workspace.id,
                        AgentProfile.deleted_at.is_(None),
                    )
                )
            ).scalars().all()
        )
        topology = build_workspace_topology(agents, _extract_corridors(workspace))

        lower_content = (content or "").lower()
        name_matched = [
            a
            for a in agents
            if a.display_name.strip() and f"@{a.display_name.strip().lower()}" in lower_content
        ]
        excluded_by_name_ids = self._find_explicitly_excluded_agent_ids(agents, content)
        mention_set = set(mentions)
        matched_ids = {a.id for a in name_matched}
        explicit_at_targets = [
            a
            for a in agents
            if (a.slug.lower() in mention_set or a.id in matched_ids) and a.id not in excluded_by_name_ids
        ]

        # 单一非排除 @目标，且文本中未同时提及办公室另一位同事名字/账号时，才走 1 对 1 直达（allow_pass=False）；
        # 若涉及多位同事（如 "@主管 你拿 @核价 的底价表看下" 或 "主管，你先别管 @单证 那边"）或排除某人（"除了 @主管 ..."），
        # 统一进入带 2 条不回答规则（[PASS]）的协同自筛，避免被顺带提及的第三人被迫强答。
        has_other_colleague_ref = False
        if len(explicit_at_targets) == 1:
            sole_target = explicit_at_targets[0]
            for peer in agents:
                if peer.id == sole_target.id:
                    continue
                p_name = peer.display_name.strip().lower()
                p_slug = peer.slug.strip().lower()
                if (len(p_name) >= 2 and p_name in lower_content) or (len(p_slug) >= 3 and p_slug in lower_content):
                    has_other_colleague_ref = True
                    break

        is_single_direct_at = len(explicit_at_targets) == 1 and not has_other_colleague_ref and not excluded_by_name_ids
        is_directed = bool(force_target_ids) or (is_single_direct_at and mode != "roundtable") or mode == "trunk"
        routing_mode = "trunk" if is_directed else "roundtable"

        msg = WorkspaceMessage(
            workspace_id=workspace.id,
            sender_type=sender_type,
            sender_id=sender_id,
            sender_name=sender_name,
            content=content,
            mentions=mentions,
            causation_id=causation_id,
            collaboration_depth=collaboration_depth,
            status="done",
            meta={"routing_mode": routing_mode},
        )
        db.add(msg)
        await db.commit()
        await db.refresh(msg)

        msg_meta = dict(msg.meta or {})
        msg_meta["round_id"] = msg.id
        msg.meta = msg_meta
        await db.commit()

        await event_bus.publish(
            "message.created",
            {
                "id": msg.id,
                "sender_type": msg.sender_type,
                "sender_id": msg.sender_id,
                "sender_name": msg.sender_name,
                "content": msg.content,
                "mentions": msg.mentions,
                "meta": msg.meta or {},
                "created_at": msg.created_at.isoformat(),
            },
            workspace_id=workspace.id,
        )

        if not agents:
            return msg

        visited = set(visited_slugs or set())

        if routing_mode == "trunk":
            if force_target_ids is not None:
                targets = [a for a in agents if a.id in set(force_target_ids)]
            elif explicit_at_targets:
                targets = explicit_at_targets
            else:
                bb_ids = set(topology.blackboard_agent_ids())
                seated = [a for a in agents if a.id in bb_ids]
                targets = seated[:1] if seated else agents[:1]

            active_direct_targets = [t for t in targets if t.slug.lower() not in visited]
            if not active_direct_targets:
                return msg

            await event_bus.publish(
                "roundtable.status",
                {
                    "round_id": msg.id,
                    "phase": "active",
                    "mode": "trunk",
                    "count": len(active_direct_targets),
                    "participants": self._serialize_round_participants(active_direct_targets),
                },
                workspace_id=workspace.id,
            )

            for target in active_direct_targets:
                path_coords = topology.shortest_path_coords((0, 0), (int(target.hex_q or 0), int(target.hex_r or 0)))
                await event_bus.publish(
                    "corridor.pulse",
                    {"kind": "trunk_dispatch", "from_slug": "blackboard", "to_slug": target.slug, "path": path_coords},
                    workspace_id=workspace.id,
                )

            asyncio.create_task(
                self._execute_direct_round(
                    workspace_id=workspace.id,
                    msg_id=msg.id,
                    prompt=content,
                    collaboration_depth=collaboration_depth,
                    visited=visited,
                    targets=active_direct_targets,
                )
            )
            return msg

        # Roundtable / Multi-Party Mode: Blackboard-seated workers + any explicitly @mentioned non-excluded stations
        bb_id_set = set(topology.blackboard_agent_ids())
        seated_agents = order_agents_by_roundtable(
            workspace.layout_config,
            [a for a in agents if a.id in bb_id_set],
        )
        if explicit_at_targets:
            if len(explicit_at_targets) >= 2 and not has_other_colleague_ref and not excluded_by_name_ids:
                # 明确 @ 了多位工蜂（如 "@A 你拿 @B 的表看下" 或 "@A @B 你们各自说下"）：只在这几位被 @ 的目标间做 [PASS] 自筛
                candidate_pool = order_agents_by_roundtable(workspace.layout_config, explicit_at_targets)
            else:
                seated_id_set = {a.id for a in seated_agents}
                extra_at = [a for a in explicit_at_targets if a.id not in seated_id_set]
                candidate_pool = seated_agents + extra_at
        else:
            candidate_pool = seated_agents

        if not candidate_pool:
            notice = WorkspaceMessage(
                workspace_id=workspace.id,
                sender_type="system",
                sender_id=None,
                sender_name="System",
                content="No worker stations are connected to the central Blackboard (0, 0). Lay a 3D corridor tile to connect outer stations, or @mention a worker handle directly.",
                causation_id=msg.id,
                collaboration_depth=collaboration_depth,
                status="done",
                meta={"notice_code": "no_blackboard_seats"},
            )
            db.add(notice)
            await db.commit()
            await db.refresh(notice)
            await event_bus.publish(
                "message.created",
                {
                    "id": notice.id,
                    "sender_type": notice.sender_type,
                    "sender_id": notice.sender_id,
                    "sender_name": notice.sender_name,
                    "content": notice.content,
                    "meta": notice.meta or {},
                    "created_at": notice.created_at.isoformat(),
                },
                workspace_id=workspace.id,
            )
            return msg

        roster_for_prompt = seated_agents if seated_agents else candidate_pool
        targets, allow_pass = await self._select_roundtable_targets(db, workspace.id, content, candidate_pool)
        active_targets = [t for t in targets if t.slug.lower() not in visited]
        if not active_targets:
            return msg

        prepared_turns: list[tuple[AgentProfile, str]] = []
        for target in active_targets:
            roundtable_prompt = await self._build_roundtable_tail_prompt(
                db=db,
                workspace=workspace,
                agent=target,
                human_content=content,
                causation_id=msg.id,
                allow_pass=allow_pass,
                seated_roster=roster_for_prompt,
            )
            path_coords = topology.shortest_path_coords((0, 0), (int(target.hex_q or 0), int(target.hex_r or 0)))
            await event_bus.publish(
                "corridor.pulse",
                {"kind": "roundtable_broadcast", "from_slug": "blackboard", "to_slug": target.slug, "path": path_coords},
                workspace_id=workspace.id,
            )
            prepared_turns.append((target, roundtable_prompt))

        round_participants = self._serialize_round_participants([t for t, _ in prepared_turns])

        if not allow_pass:
            await event_bus.publish(
                "roundtable.status",
                {
                    "round_id": msg.id,
                    "phase": "active",
                    "mode": "roundtable",
                    "count": len(prepared_turns),
                    "participants": round_participants,
                },
                workspace_id=workspace.id,
            )
            asyncio.create_task(
                self._execute_prepared_no_pass_round(
                    workspace_id=workspace.id,
                    msg_id=msg.id,
                    collaboration_depth=collaboration_depth,
                    visited=visited,
                    prepared_turns=prepared_turns,
                )
            )
            return msg

        await event_bus.publish(
            "roundtable.status",
            {
                "round_id": msg.id,
                "phase": "evaluating",
                "mode": "roundtable",
                "count": len(prepared_turns),
                "participants": round_participants,
            },
            workspace_id=workspace.id,
        )
        asyncio.create_task(
            self._execute_roundtable_round(
                workspace_id=workspace.id,
                human_content=content,
                msg_id=msg.id,
                collaboration_depth=collaboration_depth,
                visited=visited,
                prepared_turns=prepared_turns,
                fallback_candidate_ids=[a.id for a in candidate_pool],
            )
        )
        return msg

    async def _execute_direct_round(
        self,
        *,
        workspace_id: str,
        msg_id: str,
        prompt: str,
        collaboration_depth: int,
        visited: set[str],
        targets: list[AgentProfile],
    ) -> None:
        try:
            coros = [
                self._run_agent_turn(
                    workspace_id=workspace_id,
                    agent_id=target.id,
                    prompt=prompt,
                    causation_id=msg_id,
                    collaboration_depth=collaboration_depth,
                    visited_slugs=visited | {target.slug.lower()},
                    allow_pass=False,
                    execution_mode="trunk",
                    turn_source="direct",
                    round_id=msg_id,
                )
                for target in targets
            ]
            await asyncio.gather(*coros, return_exceptions=True)
        finally:
            await event_bus.publish(
                "roundtable.status",
                {"round_id": msg_id, "phase": "done"},
                workspace_id=workspace_id,
            )

    async def _execute_prepared_no_pass_round(
        self,
        *,
        workspace_id: str,
        msg_id: str,
        collaboration_depth: int,
        visited: set[str],
        prepared_turns: list[tuple[AgentProfile, str]],
    ) -> None:
        try:
            coros = [
                self._run_agent_turn(
                    workspace_id=workspace_id,
                    agent_id=target.id,
                    prompt=roundtable_prompt,
                    causation_id=msg_id,
                    collaboration_depth=collaboration_depth,
                    visited_slugs=visited | {target.slug.lower()},
                    allow_pass=False,
                    execution_mode="trunk",
                    turn_source="roundtable",
                    round_id=msg_id,
                )
                for target, roundtable_prompt in prepared_turns
            ]
            await asyncio.gather(*coros, return_exceptions=True)
        finally:
            await event_bus.publish(
                "roundtable.status",
                {"round_id": msg_id, "phase": "done"},
                workspace_id=workspace_id,
            )

    async def _execute_roundtable_round(
        self,
        *,
        workspace_id: str,
        human_content: str,
        msg_id: str,
        collaboration_depth: int,
        visited: set[str],
        prepared_turns: list[tuple[AgentProfile, str]],
        fallback_candidate_ids: list[str] | None = None,
    ) -> None:
        """方案 1 两阶段圆桌协调：先全员平等并发自筛，仅当全员 [PASS] 时按该群聊配置的应答顺位触发第 1 在线工蜂补位。"""
        try:
            coros = [
                self._run_agent_turn(
                    workspace_id=workspace_id,
                    agent_id=target.id,
                    prompt=roundtable_prompt,
                    causation_id=msg_id,
                    collaboration_depth=collaboration_depth,
                    visited_slugs=visited | {target.slug.lower()},
                    allow_pass=True,
                    execution_mode="trunk",
                    turn_source="roundtable",
                    round_id=msg_id,
                )
                for target, roundtable_prompt in prepared_turns
            ]
            outcomes = await asyncio.gather(*coros, return_exceptions=True)

            # 只要有至少 1 只工蜂发言（或已产出显式错误提示），直接结束本轮，不强迫其他人陪聊
            spoke_count = sum(
                1 for o in outcomes if isinstance(o, AgentTurnOutcome) and not o.passed
            )
            if spoke_count > 0:
                return

            # 全员 [PASS] 冷场：按最新群聊配置的 roundtable_order 选取顺位第 1 的在线在席工蜂补位回应
            factory = get_session_factory()
            async with factory() as fb_db:
                fb_ws = (
                    await fb_db.execute(
                        select(Workspace).where(Workspace.id == workspace_id, Workspace.deleted_at.is_(None))
                    )
                ).scalar_one_or_none()
                if not fb_ws:
                    return
                fb_agents = list(
                    (
                        await fb_db.execute(
                            select(AgentProfile).where(
                                AgentProfile.workspace_id == workspace_id,
                                AgentProfile.deleted_at.is_(None),
                            )
                        )
                    ).scalars().all()
                )
                fb_topology = build_workspace_topology(fb_agents, _extract_corridors(fb_ws))
                fb_bb_ids = set(fb_topology.blackboard_agent_ids())
                if fallback_candidate_ids:
                    cand_id_set = set(fallback_candidate_ids)
                    fb_pool_raw = [a for a in fb_agents if a.id in cand_id_set]
                else:
                    fb_pool_raw = [a for a in fb_agents if a.id in fb_bb_ids]
                fb_seated = order_agents_by_roundtable(
                    fb_ws.layout_config,
                    fb_pool_raw,
                )
                fb_online = [
                    a
                    for a in fb_seated
                    if a.slug.lower() not in visited and a.device_id and bridge_hub.is_online(a.device_id)
                ]
                if not fb_online:
                    return

                prev_agent_msg = (
                    await fb_db.execute(
                        select(WorkspaceMessage)
                        .where(
                            WorkspaceMessage.workspace_id == workspace_id,
                            WorkspaceMessage.sender_type == "agent",
                            WorkspaceMessage.id != msg_id,
                            WorkspaceMessage.deleted_at.is_(None),
                        )
                        .order_by(WorkspaceMessage.created_at.desc())
                        .limit(1)
                    )
                ).scalar_one_or_none()
                last_agent_id = prev_agent_msg.sender_id if prev_agent_msg else None

                fallback_seat = self._pick_non_excluded_fallback_seat(
                    fb_online,
                    human_content,
                    last_agent_id,
                )
                fallback_prompt = await self._build_roundtable_tail_prompt(
                    db=fb_db,
                    workspace=fb_ws,
                    agent=fallback_seat,
                    human_content=human_content,
                    causation_id=msg_id,
                    allow_pass=False,
                    is_fallback_reply=True,
                    seated_roster=fb_seated,
                )
                fb_path = fb_topology.shortest_path_coords(
                    (0, 0),
                    (int(fallback_seat.hex_q or 0), int(fallback_seat.hex_r or 0)),
                )

            await event_bus.publish(
                "roundtable.status",
                {
                    "round_id": msg_id,
                    "phase": "fallback",
                    "agent_id": fallback_seat.id,
                    "slug": fallback_seat.slug,
                    "display_name": fallback_seat.display_name,
                    "provider_id": fallback_seat.provider_id,
                },
                workspace_id=workspace_id,
            )
            await event_bus.publish(
                "corridor.pulse",
                {
                    "kind": "roundtable_broadcast",
                    "from_slug": "blackboard",
                    "to_slug": fallback_seat.slug,
                    "path": fb_path,
                },
                workspace_id=workspace_id,
            )
            await self._run_agent_turn(
                workspace_id=workspace_id,
                agent_id=fallback_seat.id,
                prompt=fallback_prompt,
                causation_id=msg_id,
                collaboration_depth=collaboration_depth,
                visited_slugs=visited | {fallback_seat.slug.lower()},
                allow_pass=False,
                execution_mode="trunk",
                turn_source="roundtable",
                round_id=msg_id,
            )
        finally:
            await event_bus.publish(
                "roundtable.status",
                {"round_id": msg_id, "phase": "done"},
                workspace_id=workspace_id,
            )

    @staticmethod
    def _serialize_message(msg: WorkspaceMessage) -> dict[str, Any]:
        return {
            "id": msg.id,
            "sender_type": msg.sender_type,
            "sender_id": msg.sender_id,
            "sender_name": msg.sender_name,
            "content": msg.content,
            "mentions": list(msg.mentions or []),
            "causation_id": msg.causation_id,
            "meta": dict(msg.meta or {}),
            "status": msg.status,
            "created_at": msg.created_at.isoformat(),
        }

    @staticmethod
    def _resolve_roster_agent(roster: list[AgentProfile], ref: str) -> AgentProfile | None:
        clean = (ref or "").strip().lstrip("@")
        if not clean:
            return None
        lower = clean.lower()
        return next(
            (
                a
                for a in roster
                if a.id == clean or a.slug.lower() == lower or a.display_name.strip().lower() == lower
            ),
            None,
        )

    async def list_workspace_task_proposals(
        self,
        db: AsyncSession,
        workspace: Workspace,
        *,
        state_filter: str = "",
        limit: int = 30,
    ) -> list[dict[str, Any]]:
        rows = (
            await db.execute(
                select(WorkspaceMessage)
                .where(
                    WorkspaceMessage.workspace_id == workspace.id,
                    WorkspaceMessage.deleted_at.is_(None),
                )
                .order_by(WorkspaceMessage.created_at.desc())
                .limit(200)
            )
        ).scalars().all()
        want_state = state_filter.strip().lower()
        items: list[dict[str, Any]] = []
        for row in rows:
            meta = row.meta if isinstance(row.meta, dict) else {}
            if meta.get("card_type") != "task_proposal":
                continue
            prop = dict(meta.get("proposal") or {})
            if not prop:
                continue
            if want_state and str(prop.get("state") or "").lower() != want_state:
                continue
            prop.setdefault("id", row.id)
            prop.setdefault("created_at", row.created_at.isoformat())
            items.append(prop)
            if len(items) >= limit:
                break
        items.reverse()
        return items

    async def propose_workspace_task(
        self,
        *,
        db: AsyncSession,
        workspace: Workspace,
        title: str,
        summary: str = "",
        instruction: str = "",
        assignee_ref: str = "",
        confirm_by: str = "human",
        objective_id: str | None = None,
        rule_conflict: bool = False,
        proposer_agent: AgentProfile | None = None,
        proposer_human_name: str = "",
        proposer_human_id: str | None = None,
    ) -> dict[str, Any]:
        """由工蜂（通过 bee-work CLI 或 MCP）或人类发起结构化待确认任务卡片，支持人类、指定工蜂或其他连通工蜂确认。"""
        clean_title = (title or "").strip()[:240]
        if not clean_title:
            raise ValueError("Task title is required")
        clean_summary = (summary or "").strip()[:4000]
        clean_instruction = (instruction or "").strip()[:8000] or clean_title

        roster = list(
            (
                await db.execute(
                    select(AgentProfile).where(
                        AgentProfile.workspace_id == workspace.id,
                        AgentProfile.deleted_at.is_(None),
                    )
                )
            ).scalars().all()
        )
        if not roster:
            raise ValueError("No workers are stationed in this workspace")

        topology = build_workspace_topology(roster, _extract_corridors(workspace))
        reachable_ids: set[str] = set()
        if proposer_agent is not None:
            reachable_ids = {str(p["id"]) for p in topology.reachable_peers_for(proposer_agent.id)}

        # 解析执行方工蜂（默认发起工蜂自身，否则取顺位第 1 的黑板连通工蜂）
        assignee: AgentProfile | None = None
        if assignee_ref.strip():
            assignee = self._resolve_roster_agent(roster, assignee_ref)
            if assignee is None:
                raise ValueError(f"Assignee worker '{assignee_ref}' not found in workspace")
            if proposer_agent is not None and assignee.id != proposer_agent.id and assignee.id not in reachable_ids:
                raise ValueError(
                    f"Assignee @{assignee.slug} is physically disconnected from @{proposer_agent.slug} on the 3D hex grid."
                )
        elif proposer_agent is not None:
            assignee = proposer_agent
        else:
            bb_ids = set(topology.blackboard_agent_ids())
            ordered = order_agents_by_roundtable(workspace.layout_config, [a for a in roster if a.id in bb_ids])
            assignee = ordered[0] if ordered else roster[0]

        # 解析确认方：human | any_agent | 指定 @工蜂（若标记规则冲突则强制要求人类确认）
        raw_cb = (confirm_by or "human").strip()
        cb_lower = raw_cb.lower()
        forced_human = bool(rule_conflict)
        confirm_mode = "human"
        confirm_agent: AgentProfile | None = None

        if forced_human or cb_lower in ("", "human", "user", "owner", "admin"):
            confirm_mode = "human"
        elif cb_lower in ("any-agent", "any_agent", "any-ai", "any_ai", "peer", "peers", "ai"):
            if proposer_agent is not None:
                candidate_peers = [a for a in roster if a.id in reachable_ids and a.id != proposer_agent.id]
            else:
                candidate_peers = list(roster)
            confirm_mode = "any_agent" if candidate_peers else "human"
        else:
            confirm_agent = self._resolve_roster_agent(roster, raw_cb)
            if confirm_agent is None:
                raise ValueError(f"Confirming worker '{raw_cb}' not found in workspace")
            if proposer_agent is not None and confirm_agent.id == proposer_agent.id:
                raise ValueError(
                    "Proposer cannot designate itself as sole AI approver; use 'human', 'any-agent', or a peer '@slug'."
                )
            if proposer_agent is not None and confirm_agent.id not in reachable_ids:
                raise ValueError(
                    f"Confirming worker @{confirm_agent.slug} is physically disconnected from @{proposer_agent.slug}."
                )
            confirm_mode = "agent"

        # 解析关联的中央黑板目标（若当前办公室已有进行中目标则自动归属）
        resolved_obj_id: str | None = (objective_id or "").strip() or None
        if resolved_obj_id:
            obj_chk = (
                await db.execute(
                    select(WorkspaceObjective).where(
                        WorkspaceObjective.id == resolved_obj_id,
                        WorkspaceObjective.workspace_id == workspace.id,
                        WorkspaceObjective.deleted_at.is_(None),
                    )
                )
            ).scalar_one_or_none()
            if obj_chk is None:
                resolved_obj_id = None
        if not resolved_obj_id and proposer_agent is not None:
            active_caller_t = (
                await db.execute(
                    select(WorkspaceTask)
                    .where(
                        WorkspaceTask.workspace_id == workspace.id,
                        WorkspaceTask.assignee_agent_id == proposer_agent.id,
                        WorkspaceTask.status == "in_progress",
                        WorkspaceTask.deleted_at.is_(None),
                    )
                    .order_by(WorkspaceTask.created_at.desc())
                    .limit(1)
                )
            ).scalar_one_or_none()
            if active_caller_t and active_caller_t.objective_id:
                resolved_obj_id = active_caller_t.objective_id
        if not resolved_obj_id:
            latest_obj = (
                await db.execute(
                    select(WorkspaceObjective)
                    .where(
                        WorkspaceObjective.workspace_id == workspace.id,
                        WorkspaceObjective.status != "done",
                        WorkspaceObjective.deleted_at.is_(None),
                    )
                    .order_by(WorkspaceObjective.created_at.desc())
                    .limit(1)
                )
            ).scalar_one_or_none()
            if latest_obj:
                resolved_obj_id = latest_obj.id

        msg_id = str(uuid.uuid4())
        proposer_slug = proposer_agent.slug if proposer_agent else ""
        proposer_name = (
            proposer_agent.display_name
            if proposer_agent
            else (proposer_human_name.strip() or "Operator")
        )
        mentions: list[str] = []
        for s in (assignee.slug, confirm_agent.slug if confirm_agent else ""):
            if s and s.lower() not in mentions:
                mentions.append(s.lower())

        proposal_data: dict[str, Any] = {
            "id": msg_id,
            "title": clean_title,
            "summary": clean_summary,
            "instruction": clean_instruction,
            "proposer_type": "agent" if proposer_agent else "human",
            "proposer_agent_id": proposer_agent.id if proposer_agent else None,
            "proposer_slug": proposer_slug,
            "proposer_name": proposer_name,
            "assignee_agent_id": assignee.id,
            "assignee_slug": assignee.slug,
            "assignee_name": assignee.display_name,
            "objective_id": resolved_obj_id,
            "confirm_mode": confirm_mode,
            "confirm_agent_id": confirm_agent.id if confirm_agent else None,
            "confirm_agent_slug": confirm_agent.slug if confirm_agent else "",
            "confirm_agent_name": confirm_agent.display_name if confirm_agent else "",
            "rule_conflict": bool(rule_conflict),
            "forced_human_confirm": forced_human,
            "state": "pending",
            "decided_by_type": "",
            "decided_by_name": "",
            "decided_by_slug": "",
            "decision_note": "",
            "decided_at": "",
            "linked_task_id": "",
        }

        msg = WorkspaceMessage(
            id=msg_id,
            workspace_id=workspace.id,
            sender_type="agent" if proposer_agent else "human",
            sender_id=proposer_agent.id if proposer_agent else proposer_human_id,
            sender_name=proposer_name,
            content=clean_title,
            mentions=mentions,
            collaboration_depth=0,
            status="pending_confirm",
            meta={
                "card_type": "task_proposal",
                "turn_source": "task_proposal",
                "provider_id": proposer_agent.provider_id if proposer_agent else "",
                "proposal": proposal_data,
            },
        )
        db.add(msg)
        await db.commit()
        await db.refresh(msg)
        proposal_data["created_at"] = msg.created_at.isoformat()

        await event_bus.publish(
            "message.created",
            self._serialize_message(msg),
            workspace_id=workspace.id,
        )
        await self.push_workspace_corridor_contexts(db, workspace.id)

        # 若指定了其他工蜂或任意连通工蜂确认，自动沿 3D 过道唤醒审核方工蜂进行裁决
        reviewer_target: AgentProfile | None = None
        if confirm_mode == "agent" and confirm_agent is not None:
            reviewer_target = confirm_agent
        elif confirm_mode == "any_agent":
            peer_pool = [
                a
                for a in roster
                if (proposer_agent is None or (a.id != proposer_agent.id and a.id in reachable_ids))
                and a.device_id
                and bridge_hub.is_online(a.device_id)
            ]
            ordered_peers = order_agents_by_roundtable(workspace.layout_config, peer_pool)
            reviewer_target = ordered_peers[0] if ordered_peers else None

        if reviewer_target and reviewer_target.device_id and bridge_hub.is_online(reviewer_target.device_id):
            origin_coord = (
                (int(proposer_agent.hex_q or 0), int(proposer_agent.hex_r or 0))
                if proposer_agent is not None
                else (0, 0)
            )
            rev_path = topology.shortest_path_coords(
                origin_coord,
                (int(reviewer_target.hex_q or 0), int(reviewer_target.hex_r or 0)),
            )
            await event_bus.publish(
                "corridor.pulse",
                {
                    "kind": "consult_request",
                    "from_slug": proposer_slug or "blackboard",
                    "to_slug": reviewer_target.slug,
                    "path": rev_path,
                },
                workspace_id=workspace.id,
            )

            bb = (
                await db.execute(
                    select(Blackboard)
                    .where(Blackboard.workspace_id == workspace.id, Blackboard.deleted_at.is_(None))
                    .limit(1)
                )
            ).scalar_one_or_none()
            rules_block = render_effective_rules_for_agent(bb, reviewer_target.id).strip() if bb else ""

            review_lines = [
                f"[Workspace Task Proposal Confirmation Request -> @{reviewer_target.slug}]",
                f"Proposal ID: {msg.id}",
                f"Initiated by: {('@' + proposer_slug + ' (' + proposer_name + ')') if proposer_slug else proposer_name}",
                f"Target Assignee: @{assignee.slug} ({assignee.display_name})",
                f"Task Title: {clean_title}",
            ]
            if clean_summary:
                review_lines.append(f"Context / Intermediate Summary:\n{clean_summary}")
            if clean_instruction and clean_instruction != clean_title:
                review_lines.append(f"Execution Instruction:\n{clean_instruction}")
            if rules_block:
                review_lines.append(f"Active Office Rules:\n{rules_block[:1400]}")
            review_lines.append(
                "\nReview Protocol:\n"
                "1. Verify whether this proposed task is accurate, ready to execute, and compliant with Office Rules.\n"
                f"2. Call the `bee_decide_task` MCP tool with `proposal_id=\"{msg.id}\"`, "
                "`action=\"approve\"` (or `\"reject\"`), and a concise `note` (or run CLI "
                f"`bee-work task approve {msg.id} --note \"...\"` / `bee-work task reject {msg.id} --reason \"...\"`).\n"
                "3. Reply briefly in chat stating your confirmation decision."
            )
            visited = {s for s in (proposer_slug.lower(), reviewer_target.slug.lower()) if s}
            asyncio.create_task(
                self._run_agent_turn(
                    workspace_id=workspace.id,
                    agent_id=reviewer_target.id,
                    prompt="\n\n".join(review_lines),
                    causation_id=msg.id,
                    collaboration_depth=1,
                    visited_slugs=visited,
                    allow_pass=False,
                    execution_mode="trunk",
                    turn_source="task_review",
                )
            )

        return {"message": self._serialize_message(msg), "proposal": proposal_data}

    async def decide_workspace_task_proposal(
        self,
        *,
        db: AsyncSession,
        workspace: Workspace,
        proposal_id: str,
        action: str,
        note: str = "",
        actor_type: str,
        actor_name: str,
        actor_id: str | None = None,
        actor_agent: AgentProfile | None = None,
    ) -> dict[str, Any]:
        """确认或驳回聊天窗内的待确认任务卡片；确认后自动写入中央黑板看板「进行中」并派发给执行工蜂主 Session。"""
        norm_action = (action or "").strip().lower()
        if norm_action not in ("approve", "reject"):
            raise ValueError("action must be 'approve' or 'reject'")

        msg = (
            await db.execute(
                select(WorkspaceMessage).where(
                    WorkspaceMessage.id == proposal_id,
                    WorkspaceMessage.workspace_id == workspace.id,
                    WorkspaceMessage.deleted_at.is_(None),
                )
            )
        ).scalar_one_or_none()
        if not msg or not isinstance(msg.meta, dict) or msg.meta.get("card_type") != "task_proposal":
            raise LookupError("Task proposal not found")

        meta_copy = dict(msg.meta)
        prop = dict(meta_copy.get("proposal") or {})
        cur_state = str(prop.get("state") or "pending")
        if cur_state != "pending":
            raise ValueError(f"Task proposal is already '{cur_state}'")

        roster = list(
            (
                await db.execute(
                    select(AgentProfile).where(
                        AgentProfile.workspace_id == workspace.id,
                        AgentProfile.deleted_at.is_(None),
                    )
                )
            ).scalars().all()
        )
        topology = build_workspace_topology(roster, _extract_corridors(workspace))

        # 权限校验：人类始终拥有最高裁决权；工蜂裁决须满足卡片指定的 confirm_mode 与非自审约束
        if actor_type == "agent":
            if actor_agent is None:
                raise PermissionError("Agent identity required for AI task confirmation")
            if prop.get("forced_human_confirm") or prop.get("confirm_mode") == "human":
                raise PermissionError("This task proposal requires human confirmation")
            c_mode = str(prop.get("confirm_mode") or "human")
            if c_mode == "agent" and actor_agent.id != prop.get("confirm_agent_id"):
                expected_slug = prop.get("confirm_agent_slug") or prop.get("confirm_agent_name") or "designated reviewer"
                raise PermissionError(f"Only @{expected_slug} or the human operator can confirm this task")
            if c_mode == "any_agent":
                if actor_agent.id == prop.get("proposer_agent_id"):
                    raise PermissionError("Proposing worker cannot self-approve an 'any-agent' task proposal")
                proposer_id = str(prop.get("proposer_agent_id") or "")
                if proposer_id:
                    peer_ids = {str(p["id"]) for p in topology.reachable_peers_for(proposer_id)}
                    if actor_agent.id not in peer_ids:
                        raise PermissionError("Confirming worker is not connected to the proposer via 3D corridors")

        now_iso = datetime.now(UTC).isoformat()
        clean_note = (note or "").strip()[:1000]
        prop["decided_by_type"] = actor_type
        prop["decided_by_name"] = actor_name
        prop["decided_by_slug"] = actor_agent.slug if actor_agent else ""
        prop["decision_note"] = clean_note
        prop["decided_at"] = now_iso

        if norm_action == "reject":
            prop["state"] = "rejected"
            meta_copy["proposal"] = prop
            msg.meta = meta_copy
            msg.status = "rejected"
            await db.commit()
            await db.refresh(msg)
            serialized = self._serialize_message(msg)
            await event_bus.publish("message.updated", serialized, workspace_id=workspace.id)
            await self.push_workspace_corridor_contexts(db, workspace.id)
            return {"message": serialized, "proposal": prop}

        # norm_action == "approve": 联动中央黑板看板（进入进行中）并派发给执行工蜂主 Session
        assignee_id = str(prop.get("assignee_agent_id") or "")
        assignee = next((a for a in roster if a.id == assignee_id), None)
        if assignee is None and prop.get("assignee_slug"):
            assignee = self._resolve_roster_agent(roster, str(prop["assignee_slug"]))
        if assignee is None:
            raise ValueError("Target assignee worker no longer exists in this workspace")

        parent_obj_id = str(prop.get("objective_id") or "").strip() or None
        if parent_obj_id:
            obj_row = (
                await db.execute(
                    select(WorkspaceObjective).where(
                        WorkspaceObjective.id == parent_obj_id,
                        WorkspaceObjective.workspace_id == workspace.id,
                        WorkspaceObjective.deleted_at.is_(None),
                    )
                )
            ).scalar_one_or_none()
            if obj_row is None:
                parent_obj_id = None

        task_title = str(prop.get("title") or msg.content)[:240]
        task_desc = (str(prop.get("summary") or "") or str(prop.get("instruction") or ""))[:1000]

        linked_task: WorkspaceTask | None = None
        if parent_obj_id:
            existing_todo = (
                await db.execute(
                    select(WorkspaceTask)
                    .where(
                        WorkspaceTask.workspace_id == workspace.id,
                        WorkspaceTask.objective_id == parent_obj_id,
                        WorkspaceTask.assignee_agent_id == assignee.id,
                        WorkspaceTask.status == "todo",
                        WorkspaceTask.deleted_at.is_(None),
                    )
                    .order_by(WorkspaceTask.created_at.asc())
                )
            ).scalars().all()
            linked_task = next(
                (t for t in existing_todo if t.title.strip().lower() == task_title.lower()),
                None,
            )

        if linked_task is not None:
            linked_task.status = "in_progress"
            if task_desc and not (linked_task.description or "").strip():
                linked_task.description = task_desc
        else:
            linked_task = WorkspaceTask(
                workspace_id=workspace.id,
                objective_id=parent_obj_id,
                assignee_agent_id=assignee.id,
                title=task_title,
                description=task_desc,
                status="in_progress",
            )
            db.add(linked_task)
        await db.flush()
        prog_changed = await self._recompute_objective_progress(db, workspace.id, linked_task.objective_id)

        prop["state"] = "executing"
        prop["linked_task_id"] = linked_task.id
        if linked_task.objective_id:
            prop["objective_id"] = linked_task.objective_id
        meta_copy["proposal"] = prop
        msg.meta = meta_copy
        msg.status = "executing"
        await db.commit()
        await db.refresh(msg)

        serialized = self._serialize_message(msg)
        await event_bus.publish("message.updated", serialized, workspace_id=workspace.id)
        await event_bus.publish(
            "task.updated",
            {"action": "proposal_approved", "task_id": linked_task.id, "proposal_id": msg.id},
            workspace_id=workspace.id,
        )
        if prog_changed:
            await event_bus.publish(
                "objective.updated",
                {"objective_id": linked_task.objective_id},
                workspace_id=workspace.id,
            )
        await self.push_workspace_corridor_contexts(db, workspace.id)

        origin_coord = (
            (int(actor_agent.hex_q or 0), int(actor_agent.hex_r or 0))
            if actor_agent is not None
            else (0, 0)
        )
        exec_path = topology.shortest_path_coords(
            origin_coord,
            (int(assignee.hex_q or 0), int(assignee.hex_r or 0)),
        )
        await event_bus.publish(
            "corridor.pulse",
            {
                "kind": "commit_contract",
                "from_slug": actor_agent.slug if actor_agent else "blackboard",
                "to_slug": assignee.slug,
                "path": exec_path,
            },
            workspace_id=workspace.id,
        )

        approver_label = f"@{actor_agent.slug} ({actor_name})" if actor_agent else actor_name
        proposer_label = (
            f"@{prop['proposer_slug']} ({prop['proposer_name']})"
            if prop.get("proposer_slug")
            else str(prop.get("proposer_name") or "Operator")
        )
        exec_lines = [
            f"[Confirmed Workspace Task -> @{assignee.slug}]",
            f"Task ID: {linked_task.id} (Proposal ID: {msg.id})",
            f"Proposed by: {proposer_label}",
            f"Confirmed by: {approver_label}" + (f" — Note: {clean_note}" if clean_note else ""),
            f"Task Title: {task_title}",
        ]
        if prop.get("summary"):
            exec_lines.append(f"Context / Intermediate Basis:\n{prop['summary']}")
        exec_lines.append(f"Action Instruction:\n{prop.get('instruction') or task_title}")

        visited = {assignee.slug.lower()}
        if actor_agent:
            visited.add(actor_agent.slug.lower())
        asyncio.create_task(
            self._run_agent_turn(
                workspace_id=workspace.id,
                agent_id=assignee.id,
                prompt="\n\n".join(exec_lines),
                causation_id=msg.id,
                collaboration_depth=1,
                visited_slugs=visited,
                allow_pass=False,
                execution_mode="trunk",
                turn_source="task_proposal",
                linked_task_id=linked_task.id,
                proposal_message_id=msg.id,
            )
        )
        return {"message": serialized, "proposal": prop, "task_id": linked_task.id}

    async def commit_roundtable(
        self,
        *,
        db: AsyncSession,
        workspace: Workspace,
        sender_name: str,
        sender_id: str | None,
        target_agent_ids: list[str],
        contract_summary: str,
        instruction: str,
        round_id: str | None = None,
    ) -> WorkspaceMessage:
        """将圆桌分身讨论达成的干净共识契约一键拍板派发进指定工蜂的 Main Trunk。"""
        agents = list(
            (
                await db.execute(
                    select(AgentProfile).where(
                        AgentProfile.workspace_id == workspace.id,
                        AgentProfile.deleted_at.is_(None),
                    )
                )
            ).scalars().all()
        )
        wanted = set(target_agent_ids)
        targets = [a for a in agents if a.id in wanted]
        if not targets:
            raise ValueError("No valid target workers selected for Trunk commit")

        topology = build_workspace_topology(agents, _extract_corridors(workspace))
        mention_slugs = [a.slug for a in targets]
        mention_prefix = " ".join(f"@{s}" for s in mention_slugs)
        clean_summary = (contract_summary or "").strip()
        clean_instruction = instruction.strip()

        display_body = f"{mention_prefix} {clean_instruction}"
        if clean_summary:
            display_body = f"{display_body}\n\n> {clean_summary.replace(chr(10), chr(10) + '> ')}"

        msg = WorkspaceMessage(
            workspace_id=workspace.id,
            sender_type="human",
            sender_id=sender_id,
            sender_name=sender_name,
            content=display_body,
            mentions=[s.lower() for s in mention_slugs],
            collaboration_depth=0,
            status="done",
            meta={
                "routing_mode": "trunk",
                "turn_source": "commit_contract",
                "round_id": round_id or "",
                "contract_summary": clean_summary,
                "target_slugs": mention_slugs,
            },
        )
        db.add(msg)
        await db.commit()
        await db.refresh(msg)

        await event_bus.publish(
            "message.created",
            {
                "id": msg.id,
                "sender_type": msg.sender_type,
                "sender_id": msg.sender_id,
                "sender_name": msg.sender_name,
                "content": msg.content,
                "mentions": msg.mentions,
                "meta": msg.meta,
                "created_at": msg.created_at.isoformat(),
            },
            workspace_id=workspace.id,
        )

        for target in targets:
            trunk_prompt = (
                "[Committed Roundtable Action Contract]\n"
                + (f"Agreed Decisions & Interface Constraints:\n{clean_summary}\n\n" if clean_summary else "")
                + f"Execution Objective for @{target.slug}:\n{clean_instruction}"
            )
            path_coords = topology.shortest_path_coords((0, 0), (int(target.hex_q or 0), int(target.hex_r or 0)))
            await event_bus.publish(
                "corridor.pulse",
                {"kind": "commit_contract", "from_slug": "blackboard", "to_slug": target.slug, "path": path_coords},
                workspace_id=workspace.id,
            )
            asyncio.create_task(
                self._run_agent_turn(
                    workspace_id=workspace.id,
                    agent_id=target.id,
                    prompt=trunk_prompt,
                    causation_id=msg.id,
                    collaboration_depth=0,
                    visited_slugs={target.slug.lower()},
                    allow_pass=False,
                    execution_mode="trunk",
                    turn_source="commit_contract",
                    round_id=round_id,
                )
            )
        return msg

    async def dispatch_blackboard_task(
        self,
        *,
        db: AsyncSession,
        workspace: Workspace,
        task: WorkspaceTask,
        sender_name: str,
        sender_id: str | None,
        human_ruling: str = "",
        blocker_context: str = "",
    ) -> WorkspaceMessage | None:
        """从中央黑板派发步骤或下发解除阻塞裁决，回合结束后自动流转任务状态为已完成或阻塞。"""
        agents = list(
            (
                await db.execute(
                    select(AgentProfile).where(
                        AgentProfile.workspace_id == workspace.id,
                        AgentProfile.deleted_at.is_(None),
                    )
                )
            ).scalars().all()
        )
        if not agents:
            return None

        topology = build_workspace_topology(agents, _extract_corridors(workspace))
        target: AgentProfile | None = None
        if task.assignee_agent_id:
            target = next((a for a in agents if a.id == task.assignee_agent_id), None)
        if target is None:
            bb_ids = set(topology.blackboard_agent_ids())
            seated = [a for a in agents if a.id in bb_ids]
            target = seated[0] if seated else agents[0]
            task.assignee_agent_id = target.id
            await db.commit()

        obj_title = ""
        if task.objective_id:
            obj = (
                await db.execute(
                    select(WorkspaceObjective).where(
                        WorkspaceObjective.id == task.objective_id,
                        WorkspaceObjective.deleted_at.is_(None),
                    )
                )
            ).scalar_one_or_none()
            if obj:
                obj_title = obj.title.strip()

        if human_ruling:
            display_content = f"@{target.slug} [{task.title}] {human_ruling}"
            prompt_lines = [f"[Blackboard Task Unblocked for @{target.slug}]"]
            if obj_title:
                prompt_lines.append(f"Objective: {obj_title}")
            prompt_lines.append(f"Step: {task.title}")
            if blocker_context and blocker_context != human_ruling:
                prompt_lines.append(f"Previous Blocker: {blocker_context}")
            prompt_lines.append(f"Human Decision: {human_ruling}")
            trunk_prompt = "\n".join(prompt_lines)
        else:
            desc = (task.description or "").strip()
            display_content = f"@{target.slug} {task.title}" + (f"\n{desc}" if desc else "")
            prompt_lines = [f"[Blackboard Objective Step for @{target.slug}]"]
            if obj_title:
                prompt_lines.append(f"Objective: {obj_title}")
            prompt_lines.append(f"Step: {task.title}")
            if desc:
                prompt_lines.append(f"Details: {desc}")
            trunk_prompt = "\n".join(prompt_lines)

        msg = WorkspaceMessage(
            workspace_id=workspace.id,
            sender_type="human",
            sender_id=sender_id,
            sender_name=sender_name,
            content=display_content,
            mentions=[target.slug.lower()],
            collaboration_depth=0,
            status="done",
            meta={
                "routing_mode": "trunk",
                "turn_source": "blackboard_task",
                "task_id": task.id,
            },
        )
        db.add(msg)
        await db.commit()
        await db.refresh(msg)

        await event_bus.publish(
            "message.created",
            {
                "id": msg.id,
                "sender_type": msg.sender_type,
                "sender_id": msg.sender_id,
                "sender_name": msg.sender_name,
                "content": msg.content,
                "mentions": msg.mentions,
                "meta": msg.meta,
                "created_at": msg.created_at.isoformat(),
            },
            workspace_id=workspace.id,
        )

        path_coords = topology.shortest_path_coords((0, 0), (int(target.hex_q or 0), int(target.hex_r or 0)))
        await event_bus.publish(
            "corridor.pulse",
            {"kind": "trunk_dispatch", "from_slug": "blackboard", "to_slug": target.slug, "path": path_coords},
            workspace_id=workspace.id,
        )

        asyncio.create_task(
            self._run_agent_turn(
                workspace_id=workspace.id,
                agent_id=target.id,
                prompt=trunk_prompt,
                causation_id=msg.id,
                collaboration_depth=0,
                visited_slugs={target.slug.lower()},
                allow_pass=False,
                execution_mode="trunk",
                turn_source="blackboard_task",
                linked_task_id=task.id,
            )
        )
        return msg

    async def kickoff_objective(
        self,
        *,
        db: AsyncSession,
        workspace: Workspace,
        objective: WorkspaceObjective,
        lead_agent_id: str | None,
        sender_name: str,
        sender_id: str | None,
    ) -> int:
        """一键下达办公室目标：已有待办步骤时批量派发，无步骤时交由主责在席工蜂自动拆解并推进。"""
        agents = list(
            (
                await db.execute(
                    select(AgentProfile).where(
                        AgentProfile.workspace_id == workspace.id,
                        AgentProfile.deleted_at.is_(None),
                    )
                )
            ).scalars().all()
        )
        if not agents:
            return 0

        existing_steps = list(
            (
                await db.execute(
                    select(WorkspaceTask)
                    .where(
                        WorkspaceTask.workspace_id == workspace.id,
                        WorkspaceTask.objective_id == objective.id,
                        WorkspaceTask.deleted_at.is_(None),
                    )
                    .order_by(WorkspaceTask.created_at.asc())
                )
            ).scalars().all()
        )
        todo_steps = [s for s in existing_steps if s.status == "todo"]
        if todo_steps:
            for st_row in todo_steps:
                if lead_agent_id and not st_row.assignee_agent_id:
                    st_row.assignee_agent_id = lead_agent_id
                st_row.status = "in_progress"
            await db.flush()
            await self._recompute_objective_progress(db, workspace.id, objective.id)
            await db.commit()
            await event_bus.publish(
                "task.updated",
                {"action": "objective_dispatched", "objective_id": objective.id},
                workspace_id=workspace.id,
            )
            for st_row in todo_steps:
                await self.dispatch_blackboard_task(
                    db=db,
                    workspace=workspace,
                    task=st_row,
                    sender_name=sender_name,
                    sender_id=sender_id,
                )
            return len(todo_steps)

        topology = build_workspace_topology(agents, _extract_corridors(workspace))
        bb_ids = set(topology.blackboard_agent_ids())
        seated = [a for a in agents if a.id in bb_ids]
        online_seated = [a for a in seated if a.device_id and bridge_hub.is_online(a.device_id)]

        lead: AgentProfile | None = None
        if lead_agent_id:
            lead = next((a for a in agents if a.id == lead_agent_id), None)
        if lead is None:
            pool = online_seated or seated or agents
            lead = next((a for a in pool if a.is_coordinator), pool[0])

        lead_task = WorkspaceTask(
            workspace_id=workspace.id,
            objective_id=objective.id,
            assignee_agent_id=lead.id,
            title=objective.title[:240],
            description=(objective.description or "").strip(),
            status="in_progress",
        )
        db.add(lead_task)
        await db.flush()
        await self._recompute_objective_progress(db, workspace.id, objective.id)
        await db.commit()
        await db.refresh(lead_task)

        await event_bus.publish(
            "task.updated",
            {"action": "created", "task_id": lead_task.id},
            workspace_id=workspace.id,
        )
        await event_bus.publish(
            "objective.updated",
            {"objective_id": objective.id},
            workspace_id=workspace.id,
        )

        peer_list = [p["slug"] for p in topology.reachable_peers_for(lead.id)]
        peer_hint = (
            f"Reachable corridor peers: {', '.join('@' + s for s in peer_list)}. "
            "Delegate peer-specific work via `bee_handoff_task` (automatically tracked on the Blackboard) "
            "or consult read-only via `bee_consult_peer`."
            if peer_list
            else "No connected corridor peers; execute within your working directory."
        )
        desc_block = f"\nContext:\n{objective.description.strip()}" if (objective.description or "").strip() else ""
        kickoff_prompt = (
            f"[Central Blackboard Objective Launched -> @{lead.slug}]\n"
            f"Objective ID: {objective.id}\n"
            f"Objective: {objective.title}{desc_block}\n\n"
            "Execution Protocol:\n"
            "1. Follow `office_rules` in `.bee/corridor-context.json`.\n"
            f"2. {peer_hint}\n"
            f"3. Log extra sub-steps on the Blackboard if needed via `bee_blackboard_update` (`objective_id=\"{objective.id}\"`), "
            f"and escalate any rule conflict or required human sign-off via `bee_blackboard_raise_decision` (`objective_id=\"{objective.id}\"`)."
        )

        msg = WorkspaceMessage(
            workspace_id=workspace.id,
            sender_type="human",
            sender_id=sender_id,
            sender_name=sender_name,
            content=f"@{lead.slug} {objective.title}" + (f"\n{objective.description.strip()}" if (objective.description or "").strip() else ""),
            mentions=[lead.slug.lower()],
            collaboration_depth=0,
            status="done",
            meta={
                "routing_mode": "trunk",
                "turn_source": "blackboard_objective",
                "objective_id": objective.id,
                "task_id": lead_task.id,
            },
        )
        db.add(msg)
        await db.commit()
        await db.refresh(msg)

        await event_bus.publish(
            "message.created",
            {
                "id": msg.id,
                "sender_type": msg.sender_type,
                "sender_id": msg.sender_id,
                "sender_name": msg.sender_name,
                "content": msg.content,
                "mentions": msg.mentions,
                "meta": msg.meta,
                "created_at": msg.created_at.isoformat(),
            },
            workspace_id=workspace.id,
        )

        path_coords = topology.shortest_path_coords((0, 0), (int(lead.hex_q or 0), int(lead.hex_r or 0)))
        await event_bus.publish(
            "corridor.pulse",
            {"kind": "commit_contract", "from_slug": "blackboard", "to_slug": lead.slug, "path": path_coords},
            workspace_id=workspace.id,
        )

        asyncio.create_task(
            self._run_agent_turn(
                workspace_id=workspace.id,
                agent_id=lead.id,
                prompt=kickoff_prompt,
                causation_id=msg.id,
                collaboration_depth=0,
                visited_slugs={lead.slug.lower()},
                allow_pass=False,
                execution_mode="trunk",
                turn_source="blackboard_objective",
                linked_task_id=lead_task.id,
            )
        )
        return 1

    async def handle_corridor_mcp_call(self, device_id: str, msg: dict[str, Any]) -> dict[str, Any]:
        """处理工蜂通过本地 stdio MCP 发起的跨 3D 过道邻居查询、无痕分身请教与正式主干派单。"""
        caller_id = str(msg.get("agent_profile_id") or "").strip()
        tool_name = str(msg.get("tool") or "").strip()
        arguments = msg.get("arguments") if isinstance(msg.get("arguments"), dict) else {}
        caller_mode = str(msg.get("execution_mode") or "trunk")

        if not caller_id:
            return {"ok": False, "error": "Missing caller agent_profile_id"}

        factory = get_session_factory()
        async with factory() as db:
            caller = (
                await db.execute(
                    select(AgentProfile).where(AgentProfile.id == caller_id, AgentProfile.deleted_at.is_(None))
                )
            ).scalar_one_or_none()
            if not caller:
                return {"ok": False, "error": "Caller worker profile not found"}
            if caller.device_id != device_id:
                return {"ok": False, "error": "Device mismatch for caller worker"}

            workspace = (
                await db.execute(
                    select(Workspace).where(Workspace.id == caller.workspace_id, Workspace.deleted_at.is_(None))
                )
            ).scalar_one_or_none()
            if not workspace:
                return {"ok": False, "error": "Workspace not found"}

            roster = list(
                (
                    await db.execute(
                        select(AgentProfile).where(
                            AgentProfile.workspace_id == workspace.id,
                            AgentProfile.deleted_at.is_(None),
                        )
                    )
                ).scalars().all()
            )
            topology = build_workspace_topology(roster, _extract_corridors(workspace))

            if tool_name == "bee_corridor_neighbors":
                ctx = await self._build_corridor_context(db, workspace, caller, topology)
                return {
                    "ok": True,
                    "result": ctx,
                    "text": json.dumps(ctx, ensure_ascii=False, indent=2),
                }

            if tool_name == "bee_blackboard_create_objective":
                if caller_mode == "shadow_fork":
                    return {
                        "ok": False,
                        "error": "Read-only Shadow Fork cannot mutate the Central Blackboard; propose conclusions in Roundtable chat.",
                    }
                if not topology.is_connected_to_blackboard(caller.id):
                    return {
                        "ok": False,
                        "error": (
                            f"Station @{caller.slug} is physically isolated from the (0, 0) Central Blackboard. "
                            "Ask the human operator to lay a 3D corridor connecting your station first."
                        ),
                    }
                raw_title = str(arguments.get("title") or "").strip()
                raw_desc = str(arguments.get("description") or "").strip()
                raw_steps = arguments.get("steps")
                if not raw_title:
                    return {"ok": False, "error": "title is required"}

                existing_objs = (
                    await db.execute(
                        select(WorkspaceObjective).where(
                            WorkspaceObjective.workspace_id == workspace.id,
                            WorkspaceObjective.status != "done",
                            WorkspaceObjective.deleted_at.is_(None),
                        )
                    )
                ).scalars().all()
                obj_row = next((o for o in existing_objs if o.title.strip().lower() == raw_title.lower()), None)
                if obj_row is None:
                    obj_row = WorkspaceObjective(
                        workspace_id=workspace.id,
                        title=raw_title[:256],
                        description=raw_desc[:2000],
                        status="active",
                        progress=0,
                    )
                    db.add(obj_row)
                    await db.flush()
                elif raw_desc and not (obj_row.description or "").strip():
                    obj_row.description = raw_desc[:2000]

                valid_statuses = {"todo", "in_progress", "blocked", "done"}
                created_steps: list[dict[str, Any]] = []
                steps_input = raw_steps if isinstance(raw_steps, list) and len(raw_steps) > 0 else [
                    {
                        "title": raw_title[:240],
                        "description": raw_desc[:1000],
                        "assignee_slug": caller.slug,
                        "status": "in_progress",
                    }
                ]
                existing_tasks = list(
                    (
                        await db.execute(
                            select(WorkspaceTask).where(
                                WorkspaceTask.workspace_id == workspace.id,
                                WorkspaceTask.objective_id == obj_row.id,
                                WorkspaceTask.deleted_at.is_(None),
                            )
                        )
                    ).scalars().all()
                )
                for idx, st_item in enumerate(steps_input[:24]):
                    if not isinstance(st_item, dict):
                        continue
                    st_title = str(st_item.get("title") or "").strip()[:240]
                    if not st_title:
                        continue
                    st_desc = str(st_item.get("description") or "").strip()[:1000]
                    raw_asg = str(st_item.get("assignee_slug") or "").strip().lstrip("@").lower()
                    matched_ag = (
                        next(
                            (
                                a
                                for a in roster
                                if a.slug.lower() == raw_asg or a.display_name.strip().lower() == raw_asg
                            ),
                            None,
                        )
                        if raw_asg
                        else (caller if idx == 0 else None)
                    )
                    st_status = str(st_item.get("status") or "").strip().lower()
                    if st_status not in valid_statuses:
                        st_status = "in_progress" if (matched_ag and matched_ag.id == caller.id and idx == 0) else "todo"

                    dup_task = next(
                        (t for t in existing_tasks if t.title.strip().lower() == st_title.lower()),
                        None,
                    )
                    if dup_task is None:
                        dup_task = WorkspaceTask(
                            workspace_id=workspace.id,
                            objective_id=obj_row.id,
                            assignee_agent_id=matched_ag.id if matched_ag else None,
                            title=st_title,
                            description=st_desc,
                            status=st_status,
                        )
                        db.add(dup_task)
                        await db.flush()
                        existing_tasks.append(dup_task)
                    else:
                        if matched_ag:
                            dup_task.assignee_agent_id = matched_ag.id
                        if st_desc:
                            dup_task.description = st_desc
                        if st_status in valid_statuses:
                            dup_task.status = st_status

                    created_steps.append(
                        {
                            "task_id": dup_task.id,
                            "title": dup_task.title,
                            "assignee_slug": matched_ag.slug if matched_ag else "",
                            "status": dup_task.status,
                        }
                    )

                await self._recompute_objective_progress(db, workspace.id, obj_row.id)
                await db.commit()
                await db.refresh(obj_row)

                path_to_bb = topology.shortest_path_coords((int(caller.hex_q or 0), int(caller.hex_r or 0)), (0, 0))
                await event_bus.publish(
                    "objective.updated",
                    {"action": "created", "objective_id": obj_row.id},
                    workspace_id=workspace.id,
                )
                await event_bus.publish(
                    "task.updated",
                    {"action": "objective_steps_created", "objective_id": obj_row.id},
                    workspace_id=workspace.id,
                )
                await event_bus.publish(
                    "corridor.pulse",
                    {"kind": "commit_contract", "from_slug": caller.slug, "to_slug": "blackboard", "path": path_to_bb},
                    workspace_id=workspace.id,
                )
                await self.push_workspace_corridor_contexts(db, workspace.id)
                res_payload = {
                    "objective_id": obj_row.id,
                    "title": obj_row.title,
                    "progress": obj_row.progress,
                    "steps": created_steps,
                }
                return {
                    "ok": True,
                    "result": res_payload,
                    "text": json.dumps(res_payload, ensure_ascii=False, indent=2),
                }

            if tool_name == "bee_blackboard_update":
                if caller_mode == "shadow_fork":
                    return {
                        "ok": False,
                        "error": "Read-only Shadow Fork cannot mutate the Central Blackboard; propose conclusions in Roundtable chat.",
                    }
                if not topology.is_connected_to_blackboard(caller.id):
                    return {
                        "ok": False,
                        "error": (
                            f"Station @{caller.slug} is physically isolated from the (0, 0) Central Blackboard. "
                            "Ask the human operator to lay a 3D corridor connecting your station first."
                        ),
                    }
                obj_id_arg = str(arguments.get("objective_id") or "").strip()
                task_id_arg = str(arguments.get("task_id") or "").strip()
                sec_title = str(arguments.get("section_title") or "").strip()
                step_title_arg = str(arguments.get("step_title") or "").strip()
                assignee_slug_arg = str(arguments.get("assignee_slug") or "").strip().lstrip("@").lower()
                sec_content = str(arguments.get("content") or "").strip()
                req_status = str(arguments.get("status") or "").strip().lower()
                valid_statuses = {"todo", "in_progress", "blocked", "done"}
                if not sec_content and not req_status and not step_title_arg:
                    return {"ok": False, "error": "content, step_title, or status is required"}

                assignee_id = caller.id
                if assignee_slug_arg:
                    matched_ag = next((a for a in roster if a.slug.lower() == assignee_slug_arg), None)
                    if matched_ag:
                        assignee_id = matched_ag.id

                #严守主权边界：办公室规则(bb.content)仅限人类编辑，工蜂调用此工具只更新黑板进展目标与步骤
                target_task: WorkspaceTask | None = None
                obj_changed = False
                if task_id_arg:
                    target_task = (
                        await db.execute(
                            select(WorkspaceTask).where(
                                WorkspaceTask.id == task_id_arg,
                                WorkspaceTask.workspace_id == workspace.id,
                                WorkspaceTask.deleted_at.is_(None),
                            )
                        )
                    ).scalar_one_or_none()

                if target_task is None and obj_id_arg:
                    matched_obj = (
                        await db.execute(
                            select(WorkspaceObjective).where(
                                WorkspaceObjective.id == obj_id_arg,
                                WorkspaceObjective.workspace_id == workspace.id,
                                WorkspaceObjective.deleted_at.is_(None),
                            )
                        )
                    ).scalar_one_or_none()
                    if matched_obj is not None:
                        desired_title = (
                            step_title_arg
                            or sec_title
                            or (sec_content.splitlines()[0] if sec_content else "Step")
                        ).lstrip("-*# ").strip()[:240]
                        obj_steps = (
                            await db.execute(
                                select(WorkspaceTask).where(
                                    WorkspaceTask.workspace_id == workspace.id,
                                    WorkspaceTask.objective_id == matched_obj.id,
                                    WorkspaceTask.deleted_at.is_(None),
                                )
                            )
                        ).scalars().all()
                        target_task = next(
                            (t for t in obj_steps if t.title.strip().lower() == desired_title.lower()),
                            None,
                        )
                        if target_task is None:
                            target_task = WorkspaceTask(
                                workspace_id=workspace.id,
                                objective_id=matched_obj.id,
                                assignee_agent_id=assignee_id,
                                title=desired_title or matched_obj.title[:240],
                                description=sec_content[:1000],
                                status=req_status if req_status in valid_statuses else "todo",
                            )
                            db.add(target_task)
                        else:
                            if sec_content:
                                target_task.description = sec_content[:1000]
                            if assignee_slug_arg:
                                target_task.assignee_agent_id = assignee_id
                            if req_status in valid_statuses:
                                target_task.status = req_status

                if target_task is None and sec_title:
                    obj = (
                        await db.execute(
                            select(WorkspaceObjective).where(
                                WorkspaceObjective.workspace_id == workspace.id,
                                WorkspaceObjective.deleted_at.is_(None),
                            )
                        )
                    ).scalars().all()
                    matched_obj = next((o for o in obj if o.title.strip().lower() == sec_title.lower()), None)
                    if matched_obj is None:
                        matched_obj = WorkspaceObjective(
                            workspace_id=workspace.id,
                            title=sec_title[:256],
                            status="active",
                        )
                        db.add(matched_obj)
                        await db.flush()
                        obj_changed = True
                    existing_tasks = (
                        await db.execute(
                            select(WorkspaceTask).where(
                                WorkspaceTask.workspace_id == workspace.id,
                                WorkspaceTask.objective_id == matched_obj.id,
                                WorkspaceTask.assignee_agent_id == caller.id,
                                WorkspaceTask.deleted_at.is_(None),
                            )
                        )
                    ).scalars().all()
                    target_task = next((t for t in existing_tasks if t.status != "done"), None) or (
                        existing_tasks[-1] if existing_tasks else None
                    )
                    first_line = (sec_content.splitlines()[0] if sec_content else sec_title).lstrip("-*# ").strip()
                    step_title = (first_line or sec_title)[:240]
                    if target_task is None:
                        target_task = WorkspaceTask(
                            workspace_id=workspace.id,
                            objective_id=matched_obj.id,
                            assignee_agent_id=caller.id,
                            title=step_title,
                            description=sec_content[:1000],
                            status=req_status if req_status in valid_statuses else "in_progress",
                        )
                        db.add(target_task)
                    else:
                        if sec_content:
                            target_task.title = step_title
                            target_task.description = sec_content[:1000]
                        if req_status in valid_statuses:
                            target_task.status = req_status

                if target_task is None:
                    active_rows = (
                        await db.execute(
                            select(WorkspaceTask).where(
                                WorkspaceTask.workspace_id == workspace.id,
                                WorkspaceTask.assignee_agent_id == caller.id,
                                WorkspaceTask.status.in_(["in_progress", "todo", "blocked"]),
                                WorkspaceTask.deleted_at.is_(None),
                            )
                        )
                    ).scalars().all()
                    if active_rows:
                        target_task = active_rows[0]
                    else:
                        first_line = (sec_content.splitlines()[0] if sec_content else "Progress Update").lstrip("-*# ").strip()
                        target_task = WorkspaceTask(
                            workspace_id=workspace.id,
                            assignee_agent_id=caller.id,
                            title=(first_line or "Progress Update")[:240],
                            description=sec_content[:1000],
                            status=req_status if req_status in valid_statuses else "in_progress",
                        )
                        db.add(target_task)
                else:
                    if sec_content and not sec_title:
                        target_task.description = sec_content[:1000]
                    if req_status in valid_statuses:
                        target_task.status = req_status

                await db.flush()
                prog_changed = await self._recompute_objective_progress(db, workspace.id, target_task.objective_id)
                await db.commit()
                await db.refresh(target_task)

                path_to_bb = topology.shortest_path_coords((int(caller.hex_q or 0), int(caller.hex_r or 0)), (0, 0))
                await event_bus.publish(
                    "task.updated",
                    {"action": "agent_updated", "task_id": target_task.id, "status": target_task.status},
                    workspace_id=workspace.id,
                )
                if obj_changed or prog_changed:
                    await event_bus.publish(
                        "objective.updated",
                        {"objective_id": target_task.objective_id},
                        workspace_id=workspace.id,
                    )
                await event_bus.publish(
                    "corridor.pulse",
                    {"kind": "consult_reply", "from_slug": caller.slug, "to_slug": "blackboard", "path": path_to_bb},
                    workspace_id=workspace.id,
                )
                await self.push_workspace_corridor_contexts(db, workspace.id)
                return {
                    "ok": True,
                    "text": f"Updated Blackboard progress step '{target_task.title}' ({target_task.status}).",
                }

            if tool_name == "bee_blackboard_raise_decision":
                if caller_mode == "shadow_fork":
                    return {
                        "ok": False,
                        "error": "Read-only Shadow Fork cannot mutate the Central Blackboard; raise the question directly in your Roundtable reply.",
                    }
                if not topology.is_connected_to_blackboard(caller.id):
                    return {
                        "ok": False,
                        "error": f"Station @{caller.slug} is isolated from (0, 0) Central Blackboard.",
                    }
                question = str(arguments.get("question") or "").strip()
                if not question:
                    return {"ok": False, "error": "question is required"}
                context_text = str(arguments.get("context") or "").strip()
                task_id_arg = str(arguments.get("task_id") or "").strip()
                obj_id_arg = str(arguments.get("objective_id") or "").strip()
                raw_opts = arguments.get("options") if isinstance(arguments.get("options"), list) else []

                #同步将当前步骤或新增步骤标记为阻塞态，直接在黑板进展一级视图透出
                blocked_task: WorkspaceTask | None = None
                if task_id_arg:
                    blocked_task = (
                        await db.execute(
                            select(WorkspaceTask).where(
                                WorkspaceTask.id == task_id_arg,
                                WorkspaceTask.workspace_id == workspace.id,
                                WorkspaceTask.deleted_at.is_(None),
                            )
                        )
                    ).scalar_one_or_none()
                if blocked_task is None:
                    active_rows = (
                        await db.execute(
                            select(WorkspaceTask).where(
                                WorkspaceTask.workspace_id == workspace.id,
                                WorkspaceTask.assignee_agent_id == caller.id,
                                WorkspaceTask.status == "in_progress",
                                WorkspaceTask.deleted_at.is_(None),
                            )
                        )
                    ).scalars().all()
                    if active_rows:
                        blocked_task = active_rows[0]

                blocker_desc = f"{question}\n{context_text}".strip() if context_text else question
                if blocked_task is None:
                    target_obj_id: str | None = obj_id_arg or None
                    if not target_obj_id:
                        first_obj = (
                            await db.execute(
                                select(WorkspaceObjective)
                                .where(
                                    WorkspaceObjective.workspace_id == workspace.id,
                                    WorkspaceObjective.status != "done",
                                    WorkspaceObjective.deleted_at.is_(None),
                                )
                                .order_by(WorkspaceObjective.created_at.asc())
                                .limit(1)
                            )
                        ).scalar_one_or_none()
                        if first_obj:
                            target_obj_id = first_obj.id
                    blocked_task = WorkspaceTask(
                        workspace_id=workspace.id,
                        objective_id=target_obj_id,
                        assignee_agent_id=caller.id,
                        title=question[:240],
                        description=blocker_desc[:1000],
                        status="blocked",
                    )
                    db.add(blocked_task)
                    await db.flush()
                else:
                    blocked_task.status = "blocked"
                    blocked_task.description = blocker_desc[:1000]

                bb = await ensure_blackboard(db, workspace.id)
                st = dict(bb.state_json or {})
                st, dec = append_decision_entry(
                    st,
                    question=question,
                    context=context_text,
                    options=[str(o) for o in raw_opts],
                    agent=caller,
                )
                dec["task_id"] = blocked_task.id
                bb.state_json = st
                bb.updated_by = f"@{caller.slug}"
                await self._recompute_objective_progress(db, workspace.id, blocked_task.objective_id)
                await db.commit()
                await db.refresh(bb)

                serialized = serialize_blackboard(bb)
                path_to_bb = topology.shortest_path_coords((int(caller.hex_q or 0), int(caller.hex_r or 0)), (0, 0))
                await event_bus.publish("blackboard.updated", serialized, workspace_id=workspace.id)
                await event_bus.publish(
                    "task.updated",
                    {"action": "blocked", "task_id": blocked_task.id},
                    workspace_id=workspace.id,
                )
                await event_bus.publish(
                    "agent.escalated",
                    {
                        "agent_id": caller.id,
                        "slug": caller.slug,
                        "reason": question,
                        "decision_id": dec["id"],
                        "task_id": blocked_task.id,
                    },
                    workspace_id=workspace.id,
                )
                await event_bus.publish(
                    "corridor.pulse",
                    {"kind": "commit_contract", "from_slug": caller.slug, "to_slug": "blackboard", "path": path_to_bb},
                    workspace_id=workspace.id,
                )
                await self.push_workspace_corridor_contexts(db, workspace.id)
                return {
                    "ok": True,
                    "text": f"Marked step '{blocked_task.title}' as blocked on Central Blackboard awaiting human decision.",
                }

            if tool_name == "bee_list_task_proposals":
                state_arg = str(arguments.get("state") or "").strip()
                items = await self.list_workspace_task_proposals(db, workspace, state_filter=state_arg)
                return {
                    "ok": True,
                    "result": {"items": items},
                    "text": json.dumps({"items": items}, ensure_ascii=False, indent=2),
                }

            if tool_name == "bee_propose_task":
                if caller_mode == "shadow_fork":
                    return {
                        "ok": False,
                        "error": "Read-only consultation fork cannot propose tasks.",
                    }
                try:
                    created = await self.propose_workspace_task(
                        db=db,
                        workspace=workspace,
                        title=str(arguments.get("title") or ""),
                        summary=str(arguments.get("summary") or ""),
                        instruction=str(arguments.get("instruction") or ""),
                        assignee_ref=str(arguments.get("assignee") or arguments.get("assignee_slug") or ""),
                        confirm_by=str(arguments.get("confirm_by") or "human"),
                        objective_id=str(arguments.get("objective_id") or "").strip() or None,
                        rule_conflict=bool(arguments.get("rule_conflict", False)),
                        proposer_agent=caller,
                    )
                except ValueError as exc:
                    return {"ok": False, "error": str(exc)}
                prop_res = created["proposal"]
                return {
                    "ok": True,
                    "result": prop_res,
                    "text": json.dumps(prop_res, ensure_ascii=False, indent=2),
                }

            if tool_name == "bee_decide_task":
                if caller_mode == "shadow_fork":
                    return {
                        "ok": False,
                        "error": "Read-only consultation fork cannot approve or reject task proposals.",
                    }
                raw_pid = str(arguments.get("proposal_id") or "").strip()
                raw_act = str(arguments.get("action") or "").strip()
                raw_note = str(arguments.get("note") or arguments.get("reason") or "").strip()
                if not raw_pid or not raw_act:
                    return {"ok": False, "error": "proposal_id and action ('approve' or 'reject') are required"}
                try:
                    decided = await self.decide_workspace_task_proposal(
                        db=db,
                        workspace=workspace,
                        proposal_id=raw_pid,
                        action=raw_act,
                        note=raw_note,
                        actor_type="agent",
                        actor_name=caller.display_name,
                        actor_id=caller.id,
                        actor_agent=caller,
                    )
                except (LookupError, PermissionError, ValueError) as exc:
                    return {"ok": False, "error": str(exc)}
                prop_res = decided["proposal"]
                return {
                    "ok": True,
                    "result": prop_res,
                    "text": json.dumps(prop_res, ensure_ascii=False, indent=2),
                }

            raw_peer_slug = str(arguments.get("peer_slug") or "").strip().lstrip("@").lower()
            if not raw_peer_slug:
                return {"ok": False, "error": "peer_slug is required"}

            reachable_peers = topology.reachable_peers_for(caller.id)
            peer_info = next((p for p in reachable_peers if str(p["slug"]).lower() == raw_peer_slug), None)
            if not peer_info:
                exists_in_room = any(a.slug.lower() == raw_peer_slug for a in roster if a.id != caller.id)
                if exists_in_room:
                    return {
                        "ok": False,
                        "error": (
                            f"Peer '@{raw_peer_slug}' is physically disconnected from @{caller.slug} on the 3D hex grid. "
                            "Lay a corridor tile between your stations to enable corridor communication."
                        ),
                    }
                return {"ok": False, "error": f"No worker with slug '@{raw_peer_slug}' exists in this workspace."}

            peer = next(a for a in roster if a.id == peer_info["id"])
            path_coords = peer_info["path"]

            if tool_name == "bee_consult_peer":
                if caller_mode == "shadow_fork":
                    return {
                        "ok": False,
                        "error": "Read-only Shadow Fork cannot recursively consult another peer; answer from your own domain memory.",
                    }
                question = str(arguments.get("question") or "").strip()
                if not question:
                    return {"ok": False, "error": "question is required"}
                if not peer.device_id or not bridge_hub.is_online(peer.device_id):
                    return {"ok": False, "error": f"Peer '@{peer.slug}' bridge device is currently offline."}

                await event_bus.publish(
                    "corridor.pulse",
                    {
                        "kind": "consult_request",
                        "from_slug": caller.slug,
                        "to_slug": peer.slug,
                        "path": path_coords,
                    },
                    workspace_id=workspace.id,
                )

                consult_prompt = (
                    f"[3D Corridor Peer Consultation from @{caller.slug} ({caller.display_name})]\n"
                    "You are answering via a read-only Shadow Fork (0 writes to your main session; do NOT edit files).\n"
                    "Inspect your working directory or recall your session context as needed and answer concisely:\n\n"
                    f"{question}"
                )
                outcome = await self._run_agent_turn(
                    workspace_id=workspace.id,
                    agent_id=peer.id,
                    prompt=consult_prompt,
                    causation_id=None,
                    collaboration_depth=1,
                    visited_slugs={caller.slug.lower(), peer.slug.lower()},
                    allow_pass=False,
                    execution_mode="shadow_fork",
                    turn_source="corridor_consult",
                    peer_origin_slug=caller.slug,
                )
                await event_bus.publish(
                    "corridor.pulse",
                    {
                        "kind": "consult_reply",
                        "from_slug": peer.slug,
                        "to_slug": caller.slug,
                        "path": list(reversed(path_coords)),
                    },
                    workspace_id=workspace.id,
                )
                if not outcome.ok:
                    return {"ok": False, "error": outcome.error or f"Consultation with @{peer.slug} failed"}
                return {
                    "ok": True,
                    "text": f"[Shadow Fork Reply from @{peer.slug} ({peer.display_name})]\n{outcome.text}",
                }

            if tool_name == "bee_handoff_task":
                if caller_mode == "shadow_fork":
                    return {
                        "ok": False,
                        "error": "Read-only Shadow Fork cannot dispatch Main Trunk tasks; propose the action in Roundtable for human commit.",
                    }
                task_instruction = str(arguments.get("task_instruction") or "").strip()
                contract_summary = str(arguments.get("contract_summary") or "").strip()
                explicit_obj_id = str(arguments.get("objective_id") or "").strip()
                explicit_task_id = str(arguments.get("task_id") or "").strip()
                if not task_instruction:
                    return {"ok": False, "error": "task_instruction is required"}

                #过道派单自动关联已拆解的待办看板卡片（或挂在当前活跃目标下），回合结束自动流转为已完成或阻塞
                parent_obj_id: str | None = explicit_obj_id or None
                if not parent_obj_id:
                    caller_active_task = (
                        await db.execute(
                            select(WorkspaceTask)
                            .where(
                                WorkspaceTask.workspace_id == workspace.id,
                                WorkspaceTask.assignee_agent_id == caller.id,
                                WorkspaceTask.status == "in_progress",
                                WorkspaceTask.deleted_at.is_(None),
                            )
                            .order_by(WorkspaceTask.created_at.desc())
                            .limit(1)
                        )
                    ).scalar_one_or_none()
                    parent_obj_id = caller_active_task.objective_id if caller_active_task else None
                if not parent_obj_id:
                    latest_obj = (
                        await db.execute(
                            select(WorkspaceObjective)
                            .where(
                                WorkspaceObjective.workspace_id == workspace.id,
                                WorkspaceObjective.status != "done",
                                WorkspaceObjective.deleted_at.is_(None),
                            )
                            .order_by(WorkspaceObjective.created_at.desc())
                            .limit(1)
                        )
                    ).scalar_one_or_none()
                    if latest_obj:
                        parent_obj_id = latest_obj.id

                handoff_step_title = (task_instruction.splitlines()[0].strip() or task_instruction)[:220]
                peer_task: WorkspaceTask | None = None
                if explicit_task_id:
                    peer_task = (
                        await db.execute(
                            select(WorkspaceTask).where(
                                WorkspaceTask.id == explicit_task_id,
                                WorkspaceTask.workspace_id == workspace.id,
                                WorkspaceTask.deleted_at.is_(None),
                            )
                        )
                    ).scalar_one_or_none()
                if peer_task is None and parent_obj_id:
                    peer_todo_candidates = (
                        await db.execute(
                            select(WorkspaceTask)
                            .where(
                                WorkspaceTask.workspace_id == workspace.id,
                                WorkspaceTask.objective_id == parent_obj_id,
                                WorkspaceTask.assignee_agent_id == peer.id,
                                WorkspaceTask.status == "todo",
                                WorkspaceTask.deleted_at.is_(None),
                            )
                            .order_by(WorkspaceTask.created_at.asc())
                        )
                    ).scalars().all()
                    if peer_todo_candidates:
                        peer_task = peer_todo_candidates[0]

                if peer_task is not None:
                    peer_task.assignee_agent_id = peer.id
                    peer_task.status = "in_progress"
                    if parent_obj_id and not peer_task.objective_id:
                        peer_task.objective_id = parent_obj_id
                    if contract_summary and not (peer_task.description or "").strip():
                        peer_task.description = contract_summary[:800]
                else:
                    peer_task = WorkspaceTask(
                        workspace_id=workspace.id,
                        objective_id=parent_obj_id,
                        assignee_agent_id=peer.id,
                        title=handoff_step_title,
                        description=contract_summary[:800],
                        status="in_progress",
                    )
                    db.add(peer_task)
                await db.flush()
                prog_changed = await self._recompute_objective_progress(db, workspace.id, peer_task.objective_id)

                handoff_msg = WorkspaceMessage(
                    workspace_id=workspace.id,
                    sender_type="agent",
                    sender_id=caller.id,
                    sender_name=caller.display_name,
                    content=(
                        f"@{peer.slug} {task_instruction}"
                        + (f"\n\n> {contract_summary.replace(chr(10), chr(10) + '> ')}" if contract_summary else "")
                    ),
                    mentions=[peer.slug.lower()],
                    collaboration_depth=1,
                    status="done",
                    meta={
                        "routing_mode": "trunk",
                        "turn_source": "corridor_handoff",
                        "from_slug": caller.slug,
                        "to_slug": peer.slug,
                        "contract_summary": contract_summary,
                        "task_id": peer_task.id,
                    },
                )
                db.add(handoff_msg)
                await db.commit()
                await db.refresh(handoff_msg)

                await event_bus.publish(
                    "task.updated",
                    {"action": "handoff_created", "task_id": peer_task.id},
                    workspace_id=workspace.id,
                )
                if prog_changed:
                    await event_bus.publish(
                        "objective.updated",
                        {"objective_id": parent_obj_id},
                        workspace_id=workspace.id,
                    )

                await event_bus.publish(
                    "message.created",
                    {
                        "id": handoff_msg.id,
                        "sender_type": handoff_msg.sender_type,
                        "sender_id": handoff_msg.sender_id,
                        "sender_name": handoff_msg.sender_name,
                        "content": handoff_msg.content,
                        "mentions": handoff_msg.mentions,
                        "meta": handoff_msg.meta,
                        "created_at": handoff_msg.created_at.isoformat(),
                    },
                    workspace_id=workspace.id,
                )
                await event_bus.publish(
                    "agent.delegated",
                    {"from_slug": caller.slug, "to_slug": peer.slug, "instruction": task_instruction, "path": path_coords},
                    workspace_id=workspace.id,
                )
                await event_bus.publish(
                    "corridor.pulse",
                    {"kind": "handoff", "from_slug": caller.slug, "to_slug": peer.slug, "path": path_coords},
                    workspace_id=workspace.id,
                )

                handoff_prompt = (
                    f"[3D Corridor Task Ticket from @{caller.slug} ({caller.display_name})]\n"
                    + (f"Upstream Contract & Context:\n{contract_summary}\n\n" if contract_summary else "")
                    + f"Action Objective for @{peer.slug}:\n{task_instruction}"
                )
                peer_lock = self._get_execution_lock(peer)
                will_queue = peer_lock.locked()
                asyncio.create_task(
                    self._run_agent_turn(
                        workspace_id=workspace.id,
                        agent_id=peer.id,
                        prompt=handoff_prompt,
                        causation_id=handoff_msg.id,
                        collaboration_depth=1,
                        visited_slugs={caller.slug.lower(), peer.slug.lower()},
                        allow_pass=False,
                        execution_mode="trunk",
                        turn_source="corridor_handoff",
                        peer_origin_slug=caller.slug,
                        linked_task_id=peer_task.id,
                    )
                )
                queue_note = "queued behind active Trunk turn (will auto-run serially on lock release)" if will_queue else "started immediately"
                return {
                    "ok": True,
                    "text": f"Dispatched Main Trunk task ticket to @{peer.slug} ({queue_note}).",
                }

            return {"ok": False, "error": f"Unknown corridor tool: {tool_name}"}

    async def _run_agent_turn(
        self,
        *,
        workspace_id: str,
        agent_id: str,
        prompt: str,
        causation_id: str | None,
        collaboration_depth: int,
        visited_slugs: set[str],
        allow_pass: bool = False,
        execution_mode: str = "trunk",  # trunk | shadow_fork
        turn_source: str = "direct",
        round_id: str | None = None,
        peer_origin_slug: str | None = None,
        linked_task_id: str | None = None,
        proposal_message_id: str | None = None,
    ) -> AgentTurnOutcome:
        is_shadow = execution_mode == "shadow_fork"
        factory = get_session_factory()

        async with factory() as pre_db:
            pre_agent = (
                await pre_db.execute(
                    select(AgentProfile).where(AgentProfile.id == agent_id, AgentProfile.deleted_at.is_(None))
                )
            ).scalar_one_or_none()
            if not pre_agent:
                if not is_shadow and (linked_task_id or proposal_message_id):
                    await self._finalize_linked_task(
                        pre_db,
                        workspace_id,
                        linked_task_id,
                        failed_reason="Agent not found",
                        proposal_message_id=proposal_message_id,
                    )
                return AgentTurnOutcome(ok=False, error="Agent not found")
            pre_slug = pre_agent.slug
            lock = None if is_shadow else self._get_execution_lock(pre_agent)

        if lock is not None:
            queued_ahead = lock.locked()
            if queued_ahead:
                self._trunk_waiting_counts[agent_id] = self._trunk_waiting_counts.get(agent_id, 0) + 1
                await event_bus.publish(
                    "agent.queue",
                    {
                        "agent_id": agent_id,
                        "slug": pre_slug,
                        "queued_count": self._trunk_waiting_counts[agent_id],
                    },
                    workspace_id=workspace_id,
                )
            try:
                await lock.acquire()
            except BaseException:
                if queued_ahead:
                    rem = max(0, self._trunk_waiting_counts.get(agent_id, 1) - 1)
                    if rem:
                        self._trunk_waiting_counts[agent_id] = rem
                    else:
                        self._trunk_waiting_counts.pop(agent_id, None)
                    await event_bus.publish(
                        "agent.queue",
                        {"agent_id": agent_id, "slug": pre_slug, "queued_count": rem},
                        workspace_id=workspace_id,
                    )
                raise

            if queued_ahead:
                rem = max(0, self._trunk_waiting_counts.get(agent_id, 1) - 1)
                if rem:
                    self._trunk_waiting_counts[agent_id] = rem
                else:
                    self._trunk_waiting_counts.pop(agent_id, None)
                await event_bus.publish(
                    "agent.queue",
                    {"agent_id": agent_id, "slug": pre_slug, "queued_count": rem},
                    workspace_id=workspace_id,
                )

        try:
            return await self._execute_turn_body(
                factory=factory,
                workspace_id=workspace_id,
                agent_id=agent_id,
                prompt=prompt,
                causation_id=causation_id,
                collaboration_depth=collaboration_depth,
                visited_slugs=visited_slugs,
                allow_pass=allow_pass,
                execution_mode=execution_mode,
                turn_source=turn_source,
                round_id=round_id,
                peer_origin_slug=peer_origin_slug,
                linked_task_id=linked_task_id,
                proposal_message_id=proposal_message_id,
            )
        finally:
            if lock is not None and lock.locked():
                lock.release()

    async def _execute_turn_body(
        self,
        *,
        factory: Any,
        workspace_id: str,
        agent_id: str,
        prompt: str,
        causation_id: str | None,
        collaboration_depth: int,
        visited_slugs: set[str],
        allow_pass: bool,
        execution_mode: str,
        turn_source: str,
        round_id: str | None,
        peer_origin_slug: str | None,
        linked_task_id: str | None = None,
        proposal_message_id: str | None = None,
    ) -> AgentTurnOutcome:
        is_shadow = execution_mode == "shadow_fork"

        async with factory() as db:
            workspace = (
                await db.execute(select(Workspace).where(Workspace.id == workspace_id, Workspace.deleted_at.is_(None)))
            ).scalar_one_or_none()
            agent = (
                await db.execute(select(AgentProfile).where(AgentProfile.id == agent_id, AgentProfile.deleted_at.is_(None)))
            ).scalar_one_or_none()
            if not workspace or not agent:
                return AgentTurnOutcome(ok=False, error="Workspace or agent missing")

            roster = list(
                (
                    await db.execute(
                        select(AgentProfile).where(
                            AgentProfile.workspace_id == workspace_id,
                            AgentProfile.deleted_at.is_(None),
                        )
                    )
                ).scalars().all()
            )
            topology = build_workspace_topology(roster, _extract_corridors(workspace))

            if not agent.device_id or not bridge_hub.is_online(agent.device_id):
                if not is_shadow or agent.id not in self._active_turns:
                    agent.runtime_state = "offline"
                    agent.last_error = "Bound bridge device is offline"
                    await db.commit()
                    await event_bus.publish(
                        "agent.state",
                        {"agent_id": agent.id, "slug": agent.slug, "state": "offline", "error": agent.last_error},
                        workspace_id=workspace_id,
                    )
                if not is_shadow and (linked_task_id or proposal_message_id):
                    await self._finalize_linked_task(
                        db,
                        workspace_id,
                        linked_task_id,
                        failed_reason="Bound bridge device is offline",
                        proposal_message_id=proposal_message_id,
                    )
                return AgentTurnOutcome(ok=False, error="Bound bridge device is offline")

            dev_row = (
                await db.execute(select(BridgeDevice).where(BridgeDevice.id == agent.device_id))
            ).scalar_one_or_none()
            fork_tier = _resolve_fork_tier(agent.provider_id, dev_row, agent.driver_id)

            session_row = (
                await db.execute(
                    select(AgentSession)
                    .where(AgentSession.agent_profile_id == agent.id, AgentSession.deleted_at.is_(None))
                    .order_by(AgentSession.created_at.desc())
                    .limit(1)
                )
            ).scalar_one_or_none()
            if session_row is None and not is_shadow:
                session_row = AgentSession(
                    agent_profile_id=agent.id,
                    external_session_id=agent.external_session_id,
                    driver_id=agent.driver_id or "",
                )
                db.add(session_row)
                await db.commit()
                await db.refresh(session_row)
            elif not is_shadow and session_row is not None and agent.external_session_id and session_row.external_session_id != agent.external_session_id:
                session_row.external_session_id = agent.external_session_id
                await db.commit()

            active_ext_sid = agent.external_session_id or (session_row.external_session_id if session_row else None)

            turn_id = str(uuid.uuid4())
            stream_q = bridge_hub.open_turn_stream(turn_id)
            if is_shadow:
                self._active_fork_turns.setdefault(agent.id, {})[turn_id] = agent.device_id
            else:
                self._active_turns[agent.id] = (agent.device_id, turn_id)

            trunk_busy_elsewhere = is_shadow and (agent.id in self._active_turns)
            if not trunk_busy_elsewhere:
                agent.runtime_state = "thinking"
                agent.last_error = ""
                await db.commit()
                await event_bus.publish(
                    "agent.state",
                    {
                        "agent_id": agent.id,
                        "slug": agent.slug,
                        "state": "thinking",
                        "turn_id": turn_id,
                        "round_id": round_id or "",
                        "execution_mode": execution_mode,
                        "allow_pass": allow_pass,
                        "model": (agent.model or "").strip(),
                    },
                    workspace_id=workspace_id,
                )

            # 冻结 System Prefix：已有 external_session_id 时绝不传动态 system_prompt，100% 保护原会话 KV Cache
            system_prompt = "" if active_ext_sid else self._build_static_identity_prompt(agent)
            corridor_context = await self._build_corridor_context(db, workspace, agent, topology)

            sent = await bridge_hub.send_json(
                agent.device_id,
                {
                    "type": "turn.start",
                    "turn_id": turn_id,
                    "workspace_id": workspace.id,
                    "agent_profile_id": agent.id,
                    "provider_id": agent.provider_id,
                    "driver_id": agent.driver_id,
                    "model": agent.model,
                    "working_dir": agent.working_dir,
                    "prompt": prompt,
                    "system_prompt": system_prompt,
                    "external_session_id": active_ext_sid,
                    "permission_mode": "plan" if is_shadow else agent.permission_mode,
                    "execution_mode": execution_mode,
                    "corridor_context": corridor_context,
                },
            )
            if not sent:
                bridge_hub.close_turn_stream(turn_id)
                if is_shadow:
                    (self._active_fork_turns.get(agent.id) or {}).pop(turn_id, None)
                else:
                    self._active_turns.pop(agent.id, None)
                if not (is_shadow and agent.id in self._active_turns):
                    agent.runtime_state = "offline"
                    agent.last_error = "Failed to send turn to bridge"
                    await db.commit()
                if not is_shadow and (linked_task_id or proposal_message_id):
                    await self._finalize_linked_task(
                        db,
                        workspace_id,
                        linked_task_id,
                        failed_reason="Failed to send turn to bridge",
                        proposal_message_id=proposal_message_id,
                    )
                return AgentTurnOutcome(ok=False, error="Failed to send turn to bridge")

            t0 = time.monotonic()
            text_parts: list[str] = []
            hold_buffer: list[str] = []
            holding_for_pass_check = allow_pass
            thoughts: list[str] = []
            tool_calls: list[dict[str, Any]] = []
            usage_data: dict[str, Any] = {}
            used_driver = agent.driver_id or ""
            used_model = (agent.model or "").strip()
            final_state = "idle"
            error_msg = ""
            newly_bound_sid = False

            try:
                while True:
                    try:
                        payload = await asyncio.wait_for(stream_q.get(), timeout=300.0)
                    except TimeoutError:
                        error_msg = "Turn timed out waiting for bridge response"
                        final_state = "error"
                        break

                    used_driver = str(payload.get("driver_id") or used_driver)
                    ev = payload.get("event") or {}
                    ev_type = str(ev.get("type") or "")
                    ev_content = str(ev.get("content") or "")
                    ev_data = ev.get("data") or {}

                    if ev_type == "session_ref" and ev_content:
                        # 双重纵深防御：Shadow Fork 严禁改写工位绑定的主 external_session_id
                        if is_shadow:
                            continue
                        if agent.external_session_id != ev_content:
                            agent.external_session_id = ev_content
                            newly_bound_sid = True
                        if session_row is not None:
                            session_row.external_session_id = ev_content
                            session_row.driver_id = used_driver
                            session_row.last_used_at = datetime.now(UTC)
                        await db.commit()
                        if newly_bound_sid:
                            await event_bus.publish(
                                "agent.updated",
                                {
                                    "agent_id": agent.id,
                                    "slug": agent.slug,
                                    "external_session_id": ev_content,
                                },
                                workspace_id=workspace_id,
                            )
                    elif ev_type == "state":
                        rep_model = str(ev_data.get("model") or "").strip()
                        if rep_model and rep_model != used_model:
                            used_model = rep_model
                            await event_bus.publish(
                                "agent.stream",
                                {
                                    "agent_id": agent.id,
                                    "turn_id": turn_id,
                                    "round_id": round_id or "",
                                    "kind": "model",
                                    "model": used_model,
                                    "execution_mode": execution_mode,
                                },
                                workspace_id=workspace_id,
                            )
                    elif ev_type == "thought_delta":
                        thoughts.append(ev_content)
                        await event_bus.publish(
                            "agent.stream",
                            {
                                "agent_id": agent.id,
                                "turn_id": turn_id,
                                "round_id": round_id or "",
                                "kind": "thought",
                                "delta": ev_content,
                                "holding_pass_check": holding_for_pass_check,
                                "execution_mode": execution_mode,
                                "model": used_model,
                            },
                            workspace_id=workspace_id,
                        )
                    elif ev_type == "tool_call":
                        if holding_for_pass_check:
                            holding_for_pass_check = False
                            buffered = "".join(hold_buffer)
                            hold_buffer.clear()
                            if buffered:
                                await event_bus.publish(
                                    "agent.stream",
                                    {
                                        "agent_id": agent.id,
                                        "turn_id": turn_id,
                                        "round_id": round_id or "",
                                        "kind": "text",
                                        "delta": buffered,
                                        "execution_mode": execution_mode,
                                        "model": used_model,
                                    },
                                    workspace_id=workspace_id,
                                )
                        tool_calls.append({"name": ev_content, **ev_data})
                        if not (is_shadow and agent.id in self._active_turns):
                            agent.runtime_state = "tool_running"
                            await db.commit()
                            await event_bus.publish(
                                "agent.state",
                                {
                                    "agent_id": agent.id,
                                    "slug": agent.slug,
                                    "state": "tool_running",
                                    "round_id": round_id or "",
                                    "execution_mode": execution_mode,
                                    "model": used_model,
                                },
                                workspace_id=workspace_id,
                            )
                        await event_bus.publish(
                            "agent.stream",
                            {
                                "agent_id": agent.id,
                                "turn_id": turn_id,
                                "round_id": round_id or "",
                                "kind": "tool_call",
                                "name": ev_content,
                                "data": ev_data,
                                "execution_mode": execution_mode,
                                "model": used_model,
                            },
                            workspace_id=workspace_id,
                        )
                    elif ev_type == "text_delta":
                        text_parts.append(ev_content)
                        if holding_for_pass_check:
                            hold_buffer.append(ev_content)
                            candidate = "".join(hold_buffer)
                            if not might_be_pass_prefix(candidate):
                                holding_for_pass_check = False
                                hold_buffer.clear()
                                await event_bus.publish(
                                    "agent.stream",
                                    {
                                        "agent_id": agent.id,
                                        "turn_id": turn_id,
                                        "round_id": round_id or "",
                                        "kind": "text",
                                        "delta": candidate,
                                        "execution_mode": execution_mode,
                                        "model": used_model,
                                    },
                                    workspace_id=workspace_id,
                                )
                        else:
                            await event_bus.publish(
                                "agent.stream",
                                {
                                    "agent_id": agent.id,
                                    "turn_id": turn_id,
                                    "round_id": round_id or "",
                                    "kind": "text",
                                    "delta": ev_content,
                                    "execution_mode": execution_mode,
                                    "model": used_model,
                                },
                                workspace_id=workspace_id,
                            )
                    elif ev_type == "usage":
                        usage_data = dict(ev_data)
                        rep_u_model = str(usage_data.get("model") or "").strip()
                        if rep_u_model:
                            used_model = rep_u_model
                    elif ev_type == "error":
                        error_msg = ev_content or "Execution error"
                        final_state = "error"
                        break
                    elif ev_type == "done":
                        final_state = "idle"
                        break
            finally:
                bridge_hub.close_turn_stream(turn_id)
                if is_shadow:
                    fmap = self._active_fork_turns.get(agent.id)
                    if fmap is not None:
                        fmap.pop(turn_id, None)
                        if not fmap:
                            self._active_fork_turns.pop(agent.id, None)
                else:
                    self._active_turns.pop(agent.id, None)

            if newly_bound_sid and not is_shadow:
                if agent.device_id and agent.display_name.strip() and dev_row:
                    caps = dict(dev_row.capabilities or {})
                    smap = dict(caps.get("session_names") or {})
                    smap.setdefault(f"{agent.provider_id}:{agent.external_session_id}", agent.display_name.strip())
                    caps["session_names"] = smap
                    dev_row.capabilities = caps
                await sync_device_watched_sessions(db, agent.device_id)

            latency_ms = int(usage_data.get("latency_ms") or (time.monotonic() - t0) * 1000)
            full_text = "".join(text_parts).strip()

            still_running_trunk = is_shadow and (agent.id in self._active_turns)
            if not still_running_trunk:
                agent.runtime_state = final_state
                agent.last_error = error_msg

            if allow_pass and not error_msg and not tool_calls and (not full_text or is_pass_response(full_text)):
                db.add(
                    UsageLog(
                        workspace_id=workspace_id,
                        agent_profile_id=agent.id,
                        device_id=agent.device_id,
                        provider_id=agent.provider_id,
                        driver_id=used_driver,
                        model=used_model,
                        prompt_tokens=int(usage_data.get("prompt_tokens") or 0),
                        completion_tokens=int(usage_data.get("completion_tokens") or 0),
                        cached_tokens=int(usage_data.get("cached_tokens") or 0),
                        latency_ms=latency_ms,
                        estimated_cost_usd=float(usage_data.get("estimated_cost_usd") or 0.0),
                        status="passed",
                    )
                )
                await db.commit()
                if not still_running_trunk:
                    await event_bus.publish(
                        "agent.state",
                        {
                            "agent_id": agent.id,
                            "slug": agent.slug,
                            "state": "idle",
                            "passed": True,
                            "error": "",
                            "round_id": round_id or "",
                            "execution_mode": execution_mode,
                        },
                        workspace_id=workspace_id,
                    )
                return AgentTurnOutcome(ok=True, text="", passed=True)

            await db.commit()
            if not still_running_trunk:
                await event_bus.publish(
                    "agent.state",
                    {
                        "agent_id": agent.id,
                        "slug": agent.slug,
                        "state": final_state,
                        "error": error_msg,
                        "round_id": round_id or "",
                        "execution_mode": execution_mode,
                    },
                    workspace_id=workspace_id,
                )

            if error_msg and not full_text:
                if turn_source != "corridor_consult":
                    err_msg_row = WorkspaceMessage(
                        workspace_id=workspace_id,
                        sender_type="system",
                        sender_id=agent.id,
                        sender_name=agent.display_name,
                        content=f"[{agent.display_name}] 执行出错: {error_msg}",
                        causation_id=causation_id,
                        collaboration_depth=collaboration_depth,
                        status="error",
                        meta={"execution_mode": execution_mode, "turn_source": turn_source},
                    )
                    db.add(err_msg_row)
                    await db.commit()
                    await event_bus.publish(
                        "message.created",
                        {
                            "id": err_msg_row.id,
                            "sender_type": "system",
                            "sender_id": agent.id,
                            "sender_name": agent.display_name,
                            "content": err_msg_row.content,
                            "meta": err_msg_row.meta or {},
                            "created_at": err_msg_row.created_at.isoformat(),
                        },
                        workspace_id=workspace_id,
                    )
                if not is_shadow and (linked_task_id or proposal_message_id):
                    await self._finalize_linked_task(
                        db,
                        workspace_id,
                        linked_task_id,
                        failed_reason=error_msg,
                        proposal_message_id=proposal_message_id,
                    )
                return AgentTurnOutcome(ok=False, error=error_msg)

            reply_meta: dict[str, Any] = {
                "provider_id": agent.provider_id,
                "driver_id": used_driver,
                "model": used_model,
                "external_session_id": agent.external_session_id,
                "execution_mode": execution_mode,
                "fork_tier": fork_tier if is_shadow else "trunk",
                "turn_source": turn_source,
                "thoughts": "".join(thoughts),
                "tool_calls": tool_calls,
                "usage": usage_data,
                "latency_ms": latency_ms,
            }
            if round_id:
                reply_meta["round_id"] = round_id
            if peer_origin_slug:
                reply_meta["peer_origin_slug"] = peer_origin_slug

            reply_msg = WorkspaceMessage(
                workspace_id=workspace_id,
                sender_type="agent",
                sender_id=agent.id,
                sender_name=agent.display_name,
                content=full_text or "(empty response)",
                mentions=parse_mentions(full_text),
                causation_id=causation_id,
                collaboration_depth=collaboration_depth,
                status="done",
                meta=reply_meta,
            )
            db.add(reply_msg)
            db.add(
                UsageLog(
                    workspace_id=workspace_id,
                    agent_profile_id=agent.id,
                    device_id=agent.device_id,
                    provider_id=agent.provider_id,
                    driver_id=used_driver,
                    model=used_model,
                    prompt_tokens=int(usage_data.get("prompt_tokens") or 0),
                    completion_tokens=int(usage_data.get("completion_tokens") or 0),
                    cached_tokens=int(usage_data.get("cached_tokens") or 0),
                    latency_ms=latency_ms,
                    estimated_cost_usd=float(usage_data.get("estimated_cost_usd") or 0.0),
                    status="error" if error_msg else "success",
                )
            )
            await db.flush()
            if not is_shadow:
                agent.last_seen_message_id = reply_msg.id
            await db.commit()
            await db.refresh(reply_msg)

            await event_bus.publish(
                "message.created",
                {
                    "id": reply_msg.id,
                    "sender_type": "agent",
                    "sender_id": agent.id,
                    "sender_name": reply_msg.sender_name,
                    "content": reply_msg.content,
                    "causation_id": reply_msg.causation_id,
                    "meta": reply_msg.meta,
                    "created_at": reply_msg.created_at.isoformat(),
                },
                workspace_id=workspace_id,
            )

            # Shadow Fork 严禁触发自动写派单；仅 Main Trunk 允许沿真实连通的 3D 过道委派
            if not is_shadow:
                delegates, escalate_reason = parse_collaboration_directives(full_text)
                if escalate_reason:
                    esc_task_id = linked_task_id
                    if not esc_task_id:
                        active_t = (
                            await db.execute(
                                select(WorkspaceTask)
                                .where(
                                    WorkspaceTask.workspace_id == workspace_id,
                                    WorkspaceTask.assignee_agent_id == agent.id,
                                    WorkspaceTask.status == "in_progress",
                                    WorkspaceTask.deleted_at.is_(None),
                                )
                                .limit(1)
                            )
                        ).scalar_one_or_none()
                        if active_t:
                            esc_task_id = active_t.id
                        else:
                            new_blk = WorkspaceTask(
                                workspace_id=workspace_id,
                                assignee_agent_id=agent.id,
                                title=escalate_reason[:240],
                                description=escalate_reason[:1000],
                                status="blocked",
                            )
                            db.add(new_blk)
                            await db.flush()
                            esc_task_id = new_blk.id

                    bb = await ensure_blackboard(db, workspace_id)
                    st = dict(bb.state_json or {})
                    st, dec = append_decision_entry(st, question=escalate_reason, agent=agent)
                    dec["task_id"] = esc_task_id
                    bb.state_json = st
                    bb.updated_by = f"@{agent.slug}"
                    await db.commit()
                    await db.refresh(bb)
                    await event_bus.publish("blackboard.updated", serialize_blackboard(bb), workspace_id=workspace_id)
                    await event_bus.publish(
                        "agent.escalated",
                        {
                            "agent_id": agent.id,
                            "slug": agent.slug,
                            "reason": escalate_reason,
                            "decision_id": dec["id"],
                            "task_id": esc_task_id,
                        },
                        workspace_id=workspace_id,
                    )
                    await self._finalize_linked_task(
                        db,
                        workspace_id,
                        esc_task_id,
                        escalated_reason=escalate_reason,
                        proposal_message_id=proposal_message_id,
                    )
                elif linked_task_id or proposal_message_id:
                    await self._finalize_linked_task(
                        db,
                        workspace_id,
                        linked_task_id,
                        failed_reason=error_msg,
                        proposal_message_id=proposal_message_id,
                    )

                if delegates and collaboration_depth < workspace.max_collaboration_depth:
                    reachable_map = {str(p["slug"]).lower(): p for p in topology.reachable_peers_for(agent.id)}
                    slug_map = {a.slug.lower(): a for a in roster}
                    for target_slug, instruction in delegates:
                        target_agent = slug_map.get(target_slug)
                        peer_edge = reachable_map.get(target_slug)
                        if not target_agent or not peer_edge or target_slug in visited_slugs:
                            continue
                        await event_bus.publish(
                            "agent.delegated",
                            {
                                "from_slug": agent.slug,
                                "to_slug": target_slug,
                                "instruction": instruction,
                                "path": peer_edge["path"],
                            },
                            workspace_id=workspace_id,
                        )
                        await event_bus.publish(
                            "corridor.pulse",
                            {
                                "kind": "handoff",
                                "from_slug": agent.slug,
                                "to_slug": target_slug,
                                "path": peer_edge["path"],
                            },
                            workspace_id=workspace_id,
                        )
                        asyncio.create_task(
                            self._run_agent_turn(
                                workspace_id=workspace_id,
                                agent_id=target_agent.id,
                                prompt=f"[3D Corridor Task Ticket from @{agent.slug}]\n{instruction}",
                                causation_id=reply_msg.id,
                                collaboration_depth=collaboration_depth + 1,
                                visited_slugs=visited_slugs | {target_slug},
                                allow_pass=False,
                                execution_mode="trunk",
                                turn_source="corridor_handoff",
                                peer_origin_slug=agent.slug,
                            )
                        )

            return AgentTurnOutcome(ok=not bool(error_msg), text=full_text, error=error_msg, message_id=reply_msg.id)


orchestrator = Orchestrator()
