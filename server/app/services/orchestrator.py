from __future__ import annotations

import asyncio
import logging
import re
import time
import uuid
from collections import deque
from datetime import UTC, datetime
from pathlib import PurePosixPath
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.bridge_hub.hub import bridge_hub
from app.core.database import get_session_factory
from app.core.events import event_bus
from app.models.agent import AgentProfile, AgentSession
from app.models.collaboration import Blackboard, WorkspaceMessage, WorkspaceTask
from app.models.device import BridgeDevice
from app.models.usage import UsageLog
from app.models.workspace import Workspace
from app.services.session_watch_service import sync_device_watched_sessions

logger = logging.getLogger(__name__)

MENTION_RE = re.compile(r"@([a-zA-Z0-9_-]+)")
DELEGATE_RE = re.compile(r"(?im)^\s*delegate:([a-zA-Z0-9_-]+)\s*(.*)$")
ESCALATE_RE = re.compile(r"(?im)^\s*escalate:human\s*(.*)$")
PASS_TOKENS = {"[pass]", "pass", "[no_reply]", "[skip]"}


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


class Orchestrator:
    def __init__(self) -> None:
        self._exec_locks: dict[str, asyncio.Lock] = {}
        self._active_turns: dict[str, tuple[str, str]] = {}  # agent_id -> (device_id, turn_id)
        self._seen_external_records: deque[str] = deque(maxlen=512)

    def _get_execution_lock(self, agent: AgentProfile) -> asyncio.Lock:
        if agent.device_id and agent.external_session_id:
            key = f"session:{agent.device_id}:{agent.provider_id}:{agent.external_session_id}"
        else:
            key = f"agent:{agent.id}"
        if key not in self._exec_locks:
            self._exec_locks[key] = asyncio.Lock()
        return self._exec_locks[key]

    async def cancel_agent_turn(self, agent_id: str) -> bool:
        pair = self._active_turns.get(agent_id)
        if not pair:
            return False
        device_id, turn_id = pair
        return await bridge_hub.send_json(device_id, {"type": "turn.cancel", "turn_id": turn_id})

    async def _select_relevant_targets(
        self,
        db: AsyncSession,
        workspace_id: str,
        content: str,
        agents: list[AgentProfile],
    ) -> tuple[list[AgentProfile], bool]:
        """未指定 @呼号 时，筛选沾边的在线 Session，并允许各 Session 自主决定回复或 [PASS]。"""
        online = [a for a in agents if a.device_id and bridge_hub.is_online(a.device_id)]
        if not online:
            coordinators = [a for a in agents if a.is_coordinator]
            return (coordinators if coordinators else [agents[0]]), False

        if len(online) == 1:
            return online, False

        if len(online) <= 4:
            return online, True

        # 工位数 > 4 时按目录名/呼号/标题命中 + 近期参与度 + 待办任务打分筛选沾边候选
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

        scored: list[tuple[int, AgentProfile]] = []
        for seat in online:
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
            if seat.is_coordinator:
                score += 1
            if score > 0:
                scored.append((score, seat))

        if not scored:
            return online[:5], True

        scored.sort(key=lambda pair: pair[0], reverse=True)
        return [seat for _, seat in scored[:5]], True

    async def _build_system_prompt(
        self,
        db: AsyncSession,
        workspace: Workspace,
        agent: AgentProfile,
        roster: list[AgentProfile],
        allow_pass: bool = False,
    ) -> str:
        parts: list[str] = []
        if agent.system_prompt and agent.system_prompt.strip():
            parts.append(agent.system_prompt.strip())

        bb = (
            await db.execute(
                select(Blackboard)
                .where(Blackboard.workspace_id == workspace.id, Blackboard.deleted_at.is_(None))
                .limit(1)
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

        peers = [
            f"@{a.slug} ({a.display_name}, dir={a.working_dir or '-'})"
            for a in roster
            if a.id != agent.id
        ]
        if peers:
            parts.append(
                "[Shared Room Protocol]\n"
                f"Your handle: @{agent.slug}\n"
                f"Other mounted sessions in this room: {', '.join(peers)}\n"
                "To delegate a follow-up action to another session, put `delegate:<slug> <task>` on its own line.\n"
                "To escalate to the human operator, put `escalate:human <reason>` on its own line."
            )

        if allow_pass:
            parts.append(
                "[Group Chat Self-Selection Rule]\n"
                "This room message did not explicitly @mention a single session. "
                "Decide whether it is relevant to your session context, working directory, or domain. "
                "If it is NOT relevant to you or needs no action/input from you, output ONLY `[PASS]` and nothing else."
            )
        return "\n\n".join(parts)

    async def _build_incremental_prompt(
        self,
        db: AsyncSession,
        workspace_id: str,
        agent: AgentProfile,
        current_prompt: str,
        causation_id: str,
    ) -> tuple[str, str | None]:
        """拼接自该 Session 上次交互以来房间群聊中的增量上下文，并返回最新消息游标。"""
        recent_rows = (
            await db.execute(
                select(WorkspaceMessage)
                .where(WorkspaceMessage.workspace_id == workspace_id, WorkspaceMessage.deleted_at.is_(None))
                .order_by(WorkspaceMessage.created_at.desc())
                .limit(16)
            )
        ).scalars().all()

        if not recent_rows:
            return current_prompt, None

        latest_id = recent_rows[0].id
        chronological = list(reversed(recent_rows))

        start_idx = 0
        if agent.last_seen_message_id:
            for idx, m in enumerate(chronological):
                if m.id == agent.last_seen_message_id:
                    start_idx = idx + 1
                    break

        unseen_lines: list[str] = []
        for m in chronological[start_idx:]:
            if m.id == causation_id:
                continue
            if m.sender_id == agent.id:
                continue
            snippet = (m.content or "").strip()
            if not snippet:
                continue
            if len(snippet) > 600:
                snippet = snippet[:600] + "…"
            unseen_lines.append(f"[{m.sender_name}]: {snippet}")

        if not unseen_lines:
            return current_prompt, latest_id

        context_block = "\n".join(unseen_lines[-8:])
        merged = (
            f"[Room Updates Since Your Last Turn]\n{context_block}\n\n"
            f"[Current Room Message]\n{current_prompt}"
        )
        return merged, latest_id

    async def handle_external_session_turn(self, device_id: str, payload: dict[str, Any]) -> None:
        """处理 Bridge 监听到的本机终端直接对话，实时投射进房间群聊流（仅显式 @其他工位 时跨端唤醒队友）。"""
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
                "terminal_role": role,
                "agent_slug": agent.slug,
                "provider_id": agent.provider_id,
                "external_session_id": ext_sid,
                "external_record_id": record_id,
            }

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

            # 终端同步消息默认仅做展示与上下文同步；仅当用户在终端输入中显式 @了房间其他工位呼号时才跨端唤醒队友
            if is_human and mentions:
                other_mentions = {m for m in mentions if m != agent.slug.lower()}
                if other_mentions:
                    peers = (
                        await db.execute(
                            select(AgentProfile).where(
                                AgentProfile.workspace_id == workspace.id,
                                AgentProfile.deleted_at.is_(None),
                            )
                        )
                    ).scalars().all()
                    for peer in peers:
                        if peer.id != agent.id and peer.slug.lower() in other_mentions:
                            asyncio.create_task(
                                self._run_agent_turn(
                                    workspace_id=workspace.id,
                                    agent_id=peer.id,
                                    prompt=content,
                                    causation_id=msg.id,
                                    collaboration_depth=0,
                                    visited_slugs={agent.slug.lower(), peer.slug.lower()},
                                    allow_pass=False,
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
                "meta": msg.meta or {},
                "created_at": msg.created_at.isoformat(),
            },
            workspace_id=workspace.id,
        )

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
            return msg

        allow_pass = False
        lower_content = (content or "").lower()
        name_matched = [
            a
            for a in agents
            if a.display_name.strip() and f"@{a.display_name.strip().lower()}" in lower_content
        ]
        if force_target_ids is not None:
            targets = [a for a in agents if a.id in set(force_target_ids)]
        elif mentions or name_matched:
            mention_set = set(mentions)
            matched_ids = {a.id for a in name_matched}
            targets = [a for a in agents if a.slug.lower() in mention_set or a.id in matched_ids]
        else:
            targets, allow_pass = await self._select_relevant_targets(db, workspace.id, content, agents)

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
                    allow_pass=allow_pass,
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
        allow_pass: bool = False,
    ) -> None:
        factory = get_session_factory()
        async with factory() as pre_db:
            pre_agent = (
                await pre_db.execute(
                    select(AgentProfile).where(AgentProfile.id == agent_id, AgentProfile.deleted_at.is_(None))
                )
            ).scalar_one_or_none()
            if not pre_agent:
                return
            lock = self._get_execution_lock(pre_agent)

        async with lock:
            async with factory() as db:
                workspace = (
                    await db.execute(select(Workspace).where(Workspace.id == workspace_id, Workspace.deleted_at.is_(None)))
                ).scalar_one_or_none()
                agent = (
                    await db.execute(select(AgentProfile).where(AgentProfile.id == agent_id, AgentProfile.deleted_at.is_(None)))
                ).scalar_one_or_none()
                if not workspace or not agent:
                    return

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
                    session_row = AgentSession(
                        agent_profile_id=agent.id,
                        external_session_id=agent.external_session_id,
                        driver_id=agent.driver_id or "",
                    )
                    db.add(session_row)
                    await db.commit()
                    await db.refresh(session_row)
                elif agent.external_session_id and session_row.external_session_id != agent.external_session_id:
                    session_row.external_session_id = agent.external_session_id
                    await db.commit()

                active_ext_sid = agent.external_session_id or session_row.external_session_id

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

                system_prompt = await self._build_system_prompt(db, workspace, agent, roster, allow_pass=allow_pass)
                effective_prompt, seen_cursor_id = await self._build_incremental_prompt(
                    db, workspace_id, agent, prompt, causation_id
                )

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
                        "prompt": effective_prompt,
                        "system_prompt": system_prompt,
                        "external_session_id": active_ext_sid,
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
                hold_buffer: list[str] = []
                holding_for_pass_check = allow_pass
                thoughts: list[str] = []
                tool_calls: list[dict[str, Any]] = []
                usage_data: dict[str, Any] = {}
                used_driver = agent.driver_id or ""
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
                            if agent.external_session_id != ev_content:
                                agent.external_session_id = ev_content
                                newly_bound_sid = True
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
                        elif ev_type == "thought_delta":
                            thoughts.append(ev_content)
                            if not holding_for_pass_check:
                                await event_bus.publish(
                                    "agent.stream",
                                    {"agent_id": agent.id, "turn_id": turn_id, "kind": "thought", "delta": ev_content},
                                    workspace_id=workspace_id,
                                )
                        elif ev_type == "tool_call":
                            # 一旦发起了工具调用，显然不是 [PASS]，立即释放缓冲
                            if holding_for_pass_check:
                                holding_for_pass_check = False
                                buffered = "".join(hold_buffer)
                                hold_buffer.clear()
                                if buffered:
                                    await event_bus.publish(
                                        "agent.stream",
                                        {"agent_id": agent.id, "turn_id": turn_id, "kind": "text", "delta": buffered},
                                        workspace_id=workspace_id,
                                    )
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
                            if holding_for_pass_check:
                                hold_buffer.append(ev_content)
                                candidate = "".join(hold_buffer)
                                if not might_be_pass_prefix(candidate):
                                    holding_for_pass_check = False
                                    hold_buffer.clear()
                                    if thoughts:
                                        await event_bus.publish(
                                            "agent.stream",
                                            {
                                                "agent_id": agent.id,
                                                "turn_id": turn_id,
                                                "kind": "thought",
                                                "delta": "".join(thoughts),
                                            },
                                            workspace_id=workspace_id,
                                        )
                                    await event_bus.publish(
                                        "agent.stream",
                                        {"agent_id": agent.id, "turn_id": turn_id, "kind": "text", "delta": candidate},
                                        workspace_id=workspace_id,
                                    )
                            else:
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

                if newly_bound_sid:
                    if agent.device_id and agent.display_name.strip():
                        dev_row = (
                            await db.execute(select(BridgeDevice).where(BridgeDevice.id == agent.device_id))
                        ).scalar_one_or_none()
                        if dev_row:
                            caps = dict(dev_row.capabilities or {})
                            smap = dict(caps.get("session_names") or {})
                            smap.setdefault(f"{agent.provider_id}:{newly_bound_sid}", agent.display_name.strip())
                            caps["session_names"] = smap
                            dev_row.capabilities = caps
                    await sync_device_watched_sessions(db, agent.device_id)

                latency_ms = int(usage_data.get("latency_ms") or (time.monotonic() - t0) * 1000)
                full_text = "".join(text_parts).strip()

                agent.runtime_state = final_state
                agent.last_error = error_msg
                if seen_cursor_id and not error_msg:
                    agent.last_seen_message_id = seen_cursor_id

                # 若沾边唤醒后 Session 自主判定 [PASS]，静默结束不刷任何废话气泡
                if allow_pass and not error_msg and not tool_calls and (not full_text or is_pass_response(full_text)):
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
                            status="passed",
                        )
                    )
                    await db.commit()
                    await event_bus.publish(
                        "agent.state",
                        {"agent_id": agent.id, "slug": agent.slug, "state": "idle", "passed": True, "error": ""},
                        workspace_id=workspace_id,
                    )
                    return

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
                            "meta": err_msg_row.meta or {},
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
                        "external_session_id": agent.external_session_id,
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
                await db.flush()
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
                                allow_pass=False,
                            )
                        )


orchestrator = Orchestrator()
