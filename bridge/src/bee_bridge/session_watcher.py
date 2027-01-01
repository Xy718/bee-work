from __future__ import annotations

import asyncio
import hashlib
import logging
import time
from collections import deque
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from bee_bridge.config import BridgeConfig
from bee_bridge.providers.registry import ProviderRegistry

logger = logging.getLogger(__name__)

MANAGED_COOLDOWN_SECONDS = 3.0


def normalize_fingerprint(text: str) -> str:
    compact = " ".join((text or "").strip().split())
    if not compact:
        return ""
    return hashlib.sha1(compact.encode("utf-8", errors="ignore")).hexdigest()


@dataclass
class WatchedSessionBinding:
    agent_profile_id: str
    workspace_id: str
    slug: str
    display_name: str
    provider_id: str
    external_session_id: str
    working_dir: str
    watch_file: Path | None = None
    byte_offset: int = 0
    initialized_watermark: bool = False
    partial_line: str = ""
    seen_record_ids: set[str] = field(default_factory=set)


@dataclass
class ManagedSessionGuard:
    active_count: int = 0
    cooldown_until: float = 0.0
    fingerprints: deque[str] = field(default_factory=lambda: deque(maxlen=24))


class SessionWatchManager:
    """按挂载的原生 Session 追踪末尾水位线，将外部终端新增对话实时上报，并抑制蜂巢自身 Turn 回显。"""

    def __init__(
        self,
        config: BridgeConfig,
        registry: ProviderRegistry,
        on_external_turn: Callable[[dict[str, Any]], Awaitable[None]],
        poll_interval_s: float = 1.2,
    ) -> None:
        self._config = config
        self._registry = registry
        self._on_external_turn = on_external_turn
        self._poll_interval_s = poll_interval_s
        self._bindings: dict[str, WatchedSessionBinding] = {}  # key: agent_profile_id
        self._guards: dict[tuple[str, str], ManagedSessionGuard] = {}  # key: (provider_id, external_session_id)
        self._task: asyncio.Task[None] | None = None
        self._stop = asyncio.Event()

    def _get_guard(self, provider_id: str, external_session_id: str) -> ManagedSessionGuard:
        key = (provider_id, external_session_id)
        if key not in self._guards:
            self._guards[key] = ManagedSessionGuard()
        return self._guards[key]

    def begin_managed_turn(self, provider_id: str, external_session_id: str | None, prompt: str) -> None:
        if not external_session_id:
            return
        guard = self._get_guard(provider_id, external_session_id)
        guard.active_count += 1
        fp = normalize_fingerprint(prompt)
        if fp:
            guard.fingerprints.append(fp)

    def bind_managed_session_ref(self, provider_id: str, external_session_id: str, prompt: str) -> None:
        """当新开 Session 在流中首次返回 session_ref 时，立刻挂上托管锁防止回显。"""
        guard = self._get_guard(provider_id, external_session_id)
        if guard.active_count == 0:
            guard.active_count = 1
        fp = normalize_fingerprint(prompt)
        if fp:
            guard.fingerprints.append(fp)

    def end_managed_turn(self, provider_id: str, external_session_id: str | None, reply_text: str) -> None:
        if not external_session_id:
            return
        guard = self._get_guard(provider_id, external_session_id)
        guard.active_count = max(0, guard.active_count - 1)
        guard.cooldown_until = time.monotonic() + MANAGED_COOLDOWN_SECONDS
        fp = normalize_fingerprint(reply_text)
        if fp:
            guard.fingerprints.append(fp)

    def _is_suppressed(self, provider_id: str, external_session_id: str, content: str) -> bool:
        guard = self._guards.get((provider_id, external_session_id))
        if not guard:
            return False
        if guard.active_count > 0 or time.monotonic() < guard.cooldown_until:
            return True
        fp = normalize_fingerprint(content)
        if fp and fp in guard.fingerprints:
            return True
        # 检查包裹了 [Room Updates ...] 前缀的托管 prompt：若末尾包含外部文本或完全吻合也跳过
        return False

    def sync_bindings(self, raw_bindings: list[dict[str, Any]]) -> None:
        next_map: dict[str, WatchedSessionBinding] = {}
        for item in raw_bindings:
            aid = str(item.get("agent_profile_id") or "")
            sid = str(item.get("external_session_id") or "").strip()
            provider_id = str(item.get("provider_id") or "")
            if not aid or not sid or not provider_id:
                continue

            existing = self._bindings.get(aid)
            if (
                existing
                and existing.external_session_id == sid
                and existing.provider_id == provider_id
            ):
                existing.slug = str(item.get("slug") or existing.slug)
                existing.display_name = str(item.get("display_name") or existing.display_name)
                existing.working_dir = str(item.get("working_dir") or existing.working_dir)
                next_map[aid] = existing
                continue

            b = WatchedSessionBinding(
                agent_profile_id=aid,
                workspace_id=str(item.get("workspace_id") or ""),
                slug=str(item.get("slug") or ""),
                display_name=str(item.get("display_name") or ""),
                provider_id=provider_id,
                external_session_id=sid,
                working_dir=str(item.get("working_dir") or ""),
            )
            self._init_watermark_if_available(b)
            next_map[aid] = b

        self._bindings = next_map

    def _init_watermark_if_available(self, binding: WatchedSessionBinding) -> None:
        provider = self._registry.get_provider(binding.provider_id)
        adapter = provider.session_adapter if provider else None
        if not adapter or not adapter.supports_watch:
            return

        watch_file = adapter.resolve_watch_file(
            binding.external_session_id,
            self._config.allowed_roots,
            binding.working_dir,
        )
        if watch_file and watch_file.exists():
            binding.watch_file = watch_file
            try:
                # 挂载时刻定位到当前 EOF，不导入挂载前的历史旧消息
                binding.byte_offset = watch_file.stat().st_size
                binding.initialized_watermark = True
            except OSError:
                pass

    async def poll_once(self) -> None:
        for binding in list(self._bindings.values()):
            provider = self._registry.get_provider(binding.provider_id)
            adapter = provider.session_adapter if provider else None
            if not adapter or not adapter.supports_watch:
                continue

            if binding.watch_file is None or not binding.watch_file.exists():
                self._init_watermark_if_available(binding)
                continue

            try:
                stat = binding.watch_file.stat()
            except OSError:
                continue

            if stat.st_size < binding.byte_offset:
                # 文件被截断重写，重置游标
                binding.byte_offset = 0
                binding.partial_line = ""

            if stat.st_size == binding.byte_offset:
                continue

            try:
                with binding.watch_file.open("rb") as fp:
                    fp.seek(binding.byte_offset)
                    chunk_bytes = fp.read(stat.st_size - binding.byte_offset)
                    binding.byte_offset += len(chunk_bytes)
            except OSError:
                continue

            chunk_text = binding.partial_line + chunk_bytes.decode("utf-8", errors="ignore")
            if chunk_text.endswith("\n"):
                lines = chunk_text.splitlines()
                binding.partial_line = ""
            else:
                split_lines = chunk_text.splitlines()
                if not split_lines:
                    continue
                binding.partial_line = split_lines[-1]
                lines = split_lines[:-1]

            if not lines:
                continue

            records = adapter.parse_incremental_lines(lines, binding.seen_record_ids)
            for rec in records:
                if self._is_suppressed(binding.provider_id, binding.external_session_id, rec.content):
                    continue
                await self._on_external_turn(
                    {
                        "type": "session.external_turn",
                        "workspace_id": binding.workspace_id,
                        "agent_profile_id": binding.agent_profile_id,
                        "provider_id": binding.provider_id,
                        "external_session_id": binding.external_session_id,
                        "record_id": rec.record_id,
                        "role": rec.role,
                        "content": rec.content,
                        "timestamp": rec.timestamp,
                        "model": rec.model,
                    }
                )

    async def _run_loop(self) -> None:
        while not self._stop.is_set():
            try:
                await self.poll_once()
            except Exception as exc:
                logger.debug("Session watcher poll error: %s", exc)
            await asyncio.sleep(self._poll_interval_s)

    def start(self) -> None:
        if self._task is None or self._task.done():
            self._stop.clear()
            self._task = asyncio.create_task(self._run_loop())

    async def stop(self) -> None:
        self._stop.set()
        if self._task and not self._task.done():
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
        self._task = None
