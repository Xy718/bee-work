from __future__ import annotations

import asyncio
import logging
import re
import time
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.bridge_hub.hub import bridge_hub
from app.core.database import get_session_factory
from app.core.events import event_bus
from app.models.agent import AgentProfile, AgentSession
from app.models.collaboration import Blackboard, WorkspaceMessage, WorkspaceTask
from app.models.usage import UsageLog
from app.models.workspace import Workspace

logger = logging.getLogger(__name__)

MENTION_RE = re.compile(r"@([a-zA-Z0-9_-]+)")
DELEGATE_RE = re.compile(r"(?im)^\s*delegate:([a-zA-Z0-9_-]+)\s*(.*)$")
ESCALATE_RE = re.compile(r"(?im)^\s*escalate:human\s*(.*)$")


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


class Orchestrator:
    def __init__(self) -> None:
        self._agent_locks: dict[str, asyncio.Lock] = {}
        self._active_turns: dict[str, tuple[str, str]] = {}  # agent_id -> (device_id, turn_id)

    def _get_lock(self, agent_id: str) -> asyncio.Lock:
        if agent_id not in self._agent_locks:
            self._agent_locks[agent_id] = asyncio.Lock()
        return self._agent_locks[agent_id]

    async def cancel_agent_turn(self, agent_id: str) -> bool:
        pair = self._active_turns.get(agent_id)
        if not pair:
            return False
        device_id, turn_id = pair
        return await bridge_hub.send_json(device_id, {"type": "turn.cancel", "turn_id": turn_id})

    async def _build_system_prompt(self, db: AsyncSession, workspace: Workspace, agent: AgentProfile, roster: list[AgentProfile]) -> str:
        parts: list[str] = []
        if agent.system_prompt:
            parts.append(agent.system_prompt.strip())

        bb = (
            await db.execute(
                select(Blackboard).where(Blackboard.workspace_id == workspace.id, Blackboard.deleted_at.is_(None)).limit(1)
            )
        ).scalar_one_or_none()
        if bb and bb.content.strip():
            parts.append(f"[Workspace Blackboard]\n{bb.content.strip()[:3000]}")

        tasks = (
            await db.execute(
                select(WorkspaceTask).where(
                    WorkspaceTask.workspace_id == workspace.id,
                    WorkspaceTask.assignee_agent_id == agent.id,
                    WorkspaceTask.status.in_(["todo", "in_progress", "review"]),
                    WorkspaceTask.deleted_at.is_(None),
                )
            )
        ).scalars().all()
        if tasks:
            task_lines = "\n".join(f"- [{t.status}] {t.title}: {t.description[:200]}" for t in tasks)
            parts.append(f"[Assigned Tasks]\n{task_lines}")

        peers = [f"@{a.slug} ({a.display_name} - {a.role_title})" for a in roster if a.id != agent.id]
        if peers:
            parts.append(
                "[Team Collaboration Protocol]\n"
                f"Teammates: {', '.join(peers)}\n"
                "To delegate work to a teammate, put `delegate:<slug> <task>` on its own line.\n"
                "To escalate to the human operator, put `escalate:human <reason>` on its own line."
            )
        return "\n\n".join(parts)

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
    ) -> WorkspaceMessage:
        mentions = parse_mentions(content)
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
                "created_at": msg.created_at.isoformat(),
            },
            workspace_id=workspace.id,
        )

        agents = (
            await db.execute(
                select(AgentProfile).where(
                    AgentProfile.workspace_id == workspace.id,
                    AgentProfile.deleted_at.is_(None),
                )
            )
        ).scalars().all()
        if not agents:
            return msg

        if force_target_ids is not None:
            targets = [a for a in agents if a.id in set(force_target_ids)]
        elif mentions:
            mention_set = set(mentions)
            targets = [a for a in agents if a.slug.lower() in mention_set]
        else:
            coordinators = [a for a in agents if a.is_coordinator]
            targets = coordinators if coordinators else [agents[0]]

        visited = set(visited_slugs or set())
        for target in targets:
            if target.slug.lower() in visited:
                continue
            asyncio.create_task(
                self._run_agent_turn(
                    workspace_id=workspace.id,
                    agent_id=target.id,
                    prompt=content,
                    causation_id=msg.id,
                    collaboration_depth=collaboration_depth,
                    visited_slugs=visited | {target.slug.lower()},
                )
            )
        return msg

    async def _run_agent_turn(
        self,
        *,
        workspace_id: str,
        agent_id: str,
        prompt: str,
        causation_id: str,
        collaboration_depth: int,
        visited_slugs: set[str],
    ) -> None:
        lock = self._get_lock(agent_id)
        async with lock:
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

                roster = (
                    await db.execute(
                        select(AgentProfile).where(
                            AgentProfile.workspace_id == workspace_id,
                            AgentProfile.deleted_at.is_(None),
                        )
                    )
                ).scalars().all()

                if not agent.device_id or not bridge_hub.is_online(agent.device_id):
                    agent.runtime_state = "offline"
                    agent.last_error = "Bound bridge device is offline"
                    await db.commit()
                    await event_bus.publish(
                        "agent.state",
                        {"agent_id": agent.id, "slug": agent.slug, "state": "offline", "error": agent.last_error},
                        workspace_id=workspace_id,
                    )
                    return

                session_row = (
                    await db.execute(
                        select(AgentSession)
                        .where(AgentSession.agent_profile_id == agent.id, AgentSession.deleted_at.is_(None))
                        .order_by(AgentSession.created_at.desc())
                        .limit(1)
                    )
                ).scalar_one_or_none()
                if session_row is None:
                    session_row = AgentSession(agent_profile_id=agent.id, driver_id=agent.driver_id or "")
                    db.add(session_row)
                    await db.commit()
                    await db.refresh(session_row)

                turn_id = str(uuid.uuid4())
                stream_q = bridge_hub.open_turn_stream(turn_id)
                self._active_turns[agent.id] = (agent.device_id, turn_id)

                agent.runtime_state = "thinking"
                agent.last_error = ""
                await db.commit()
                await event_bus.publish(
                    "agent.state",
                    {"agent_id": agent.id, "slug": agent.slug, "state": "thinking", "turn_id": turn_id},
                    workspace_id=workspace_id,
                )

                system_prompt = await self._build_system_prompt(db, workspace, agent, list(roster))
                sent = await bridge_hub.send_json(
                    agent.device_id,
                    {
                        "type": "turn.start",
                        "turn_id": turn_id,
                        "agent_profile_id": agent.id,
                        "provider_id": agent.provider_id,
                        "driver_id": agent.driver_id,
                        "model": agent.model,
                        "working_dir": agent.working_dir,
                        "prompt": prompt,
                        "system_prompt": system_prompt,
                        "external_session_id": session_row.external_session_id,
                        "permission_mode": agent.permission_mode,
                    },
                )
                if not sent:
                    bridge_hub.close_turn_stream(turn_id)
                    self._active_turns.pop(agent.id, None)
                    agent.runtime_state = "offline"
                    agent.last_error = "Failed to send turn to bridge"
                    await db.commit()
                    return

                t0 = time.monotonic()
                text_parts: list[str] = []
                thoughts: list[str] = []
                tool_calls: list[dict[str, Any]] = []
                usage_data: dict[str, Any] = {}
                used_driver = agent.driver_id or ""
                final_state = "idle"
                error_msg = ""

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
                            session_row.external_session_id = ev_content
                            session_row.driver_id = used_driver
                            session_row.last_used_at = datetime.now(UTC)
                            await db.commit()
                        elif ev_type == "thought_delta":
                            thoughts.append(ev_content)
                            await event_bus.publish(
                                "agent.stream",
                                {"agent_id": agent.id, "turn_id": turn_id, "kind": "thought", "delta": ev_content},
                                workspace_id=workspace_id,
                            )
                        elif ev_type == "tool_call":
                            tool_calls.append({"name": ev_content, **ev_data})
                            agent.runtime_state = "tool_running"
                            await db.commit()
                            await event_bus.publish(
                                "agent.state",
                                {"agent_id": agent.id, "slug": agent.slug, "state": "tool_running"},
                                workspace_id=workspace_id,
                            )
                            await event_bus.publish(
                                "agent.stream",
                                {"agent_id": agent.id, "turn_id": turn_id, "kind": "tool_call", "name": ev_content, "data": ev_data},
                                workspace_id=workspace_id,
                            )
                        elif ev_type == "text_delta":
                            text_parts.append(ev_content)
                            await event_bus.publish(
                                "agent.stream",
                                {"agent_id": agent.id, "turn_id": turn_id, "kind": "text", "delta": ev_content},
                                workspace_id=workspace_id,
                            )
                        elif ev_type == "usage":
                            usage_data = dict(ev_data)
                        elif ev_type == "error":
                            error_msg = ev_content or "Execution error"
                            final_state = "error"
                            break
                        elif ev_type == "done":
                            final_state = "idle"
                            break
                finally:
                    bridge_hub.close_turn_stream(turn_id)
                    self._active_turns.pop(agent.id, None)

                latency_ms = int(usage_data.get("latency_ms") or (time.monotonic() - t0) * 1000)
                full_text = "".join(text_parts).strip()

                agent.runtime_state = final_state
                agent.last_error = error_msg
                await db.commit()
                await event_bus.publish(
                    "agent.state",
                    {"agent_id": agent.id, "slug": agent.slug, "state": final_state, "error": error_msg},
                    workspace_id=workspace_id,
                )

                if error_msg and not full_text:
                    err_msg_row = WorkspaceMessage(
                        workspace_id=workspace_id,
                        sender_type="system",
                        sender_id=agent.id,
                        sender_name=agent.display_name,
                        content=f"[{agent.display_name}] 执行出错: {error_msg}",
                        causation_id=causation_id,
                        collaboration_depth=collaboration_depth,
                        status="error",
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
                            "created_at": err_msg_row.created_at.isoformat(),
                        },
                        workspace_id=workspace_id,
                    )
                    return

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
                    meta={
                        "provider_id": agent.provider_id,
                        "driver_id": used_driver,
                        "thoughts": "".join(thoughts),
                        "tool_calls": tool_calls,
                        "usage": usage_data,
                        "latency_ms": latency_ms,
                    },
                )
                db.add(reply_msg)
                db.add(
                    UsageLog(
                        workspace_id=workspace_id,
                        agent_profile_id=agent.id,
                        device_id=agent.device_id,
                        provider_id=agent.provider_id,
                        driver_id=used_driver,
                        model=agent.model,
                        prompt_tokens=int(usage_data.get("prompt_tokens") or 0),
                        completion_tokens=int(usage_data.get("completion_tokens") or 0),
                        cached_tokens=int(usage_data.get("cached_tokens") or 0),
                        latency_ms=latency_ms,
                        estimated_cost_usd=float(usage_data.get("estimated_cost_usd") or 0.0),
                        status="error" if error_msg else "success",
                    )
                )
                await db.commit()
                await db.refresh(reply_msg)

                await event_bus.publish(
                    "message.created",
                    {
                        "id": reply_msg.id,
                        "sender_type": "agent",
                        "sender_id": agent.id,
                        "sender_name": agent.display_name,
                        "content": reply_msg.content,
                        "meta": reply_msg.meta,
                        "created_at": reply_msg.created_at.isoformat(),
                    },
                    workspace_id=workspace_id,
                )

                delegates, escalate_reason = parse_collaboration_directives(full_text)
                if escalate_reason:
                    await event_bus.publish(
                        "agent.escalated",
                        {"agent_id": agent.id, "slug": agent.slug, "reason": escalate_reason},
                        workspace_id=workspace_id,
                    )

                if delegates and collaboration_depth < workspace.max_collaboration_depth:
                    slug_map = {a.slug.lower(): a for a in roster}
                    for target_slug, instruction in delegates:
                        target_agent = slug_map.get(target_slug)
                        if not target_agent or target_slug in visited_slugs:
                            continue
                        await event_bus.publish(
                            "agent.delegated",
                            {"from_slug": agent.slug, "to_slug": target_slug, "instruction": instruction},
                            workspace_id=workspace_id,
                        )
                        asyncio.create_task(
                            self._run_agent_turn(
                                workspace_id=workspace_id,
                                agent_id=target_agent.id,
                                prompt=f"[Delegated from @{agent.slug}]\n{instruction}",
                                causation_id=reply_msg.id,
                                collaboration_depth=collaboration_depth + 1,
                                visited_slugs=visited_slugs | {target_slug},
                            )
                        )


orchestrator = Orchestrator()
