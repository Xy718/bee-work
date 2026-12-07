from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime

from croniter import croniter
from sqlalchemy import select

from app.core.database import get_session_factory
from app.models.collaboration import WorkspaceSchedule
from app.models.workspace import Workspace
from app.services.orchestrator import orchestrator

logger = logging.getLogger(__name__)


def compute_next_run(cron_expr: str, base: datetime | None = None) -> datetime:
    now = base or datetime.now(UTC)
    return croniter(cron_expr, now).get_next(datetime)


async def run_due_schedules_once() -> int:
    factory = get_session_factory()
    now = datetime.now(UTC)
    fired = 0
    async with factory() as db:
        due_rows = (
            await db.execute(
                select(WorkspaceSchedule).where(
                    WorkspaceSchedule.enabled.is_(True),
                    WorkspaceSchedule.deleted_at.is_(None),
                    WorkspaceSchedule.next_run_at.is_not(None),
                    WorkspaceSchedule.next_run_at <= now,
                )
            )
        ).scalars().all()

        for sched in due_rows:
            ws = (
                await db.execute(
                    select(Workspace).where(Workspace.id == sched.workspace_id, Workspace.deleted_at.is_(None))
                )
            ).scalar_one_or_none()
            sched.last_run_at = now
            try:
                sched.next_run_at = compute_next_run(sched.cron_expr, now)
            except Exception:
                sched.enabled = False
            await db.commit()

            if ws:
                target_ids = [sched.target_agent_id] if sched.target_agent_id else None
                await orchestrator.handle_user_chat(
                    db=db,
                    workspace=ws,
                    sender_name=f"Schedule: {sched.name}",
                    sender_type="cron",
                    content=sched.prompt,
                    force_target_ids=target_ids,
                )
                fired += 1
    return fired


async def schedule_runner_loop(stop_event: asyncio.Event) -> None:
    while not stop_event.is_set():
        try:
            await run_due_schedules_once()
        except Exception as exc:
            logger.warning("Schedule runner tick failed: %s", exc)
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=30.0)
        except TimeoutError:
            pass
