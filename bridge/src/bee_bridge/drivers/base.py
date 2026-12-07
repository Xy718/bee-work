from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any, Protocol


@dataclass
class CapabilityDescriptor:
    supports_streaming: bool = True
    supports_session_resume: bool = False
    supports_session_discovery: bool = False
    supports_session_watch: bool = False
    supports_cancel: bool = True
    supports_thoughts: bool = False
    supports_tool_calls: bool = False
    supports_skill_sync: bool = True
    supports_usage_metrics: bool = False

    def to_dict(self) -> dict[str, bool]:
        return {
            "supports_streaming": self.supports_streaming,
            "supports_session_resume": self.supports_session_resume,
            "supports_session_discovery": self.supports_session_discovery,
            "supports_session_watch": self.supports_session_watch,
            "supports_cancel": self.supports_cancel,
            "supports_thoughts": self.supports_thoughts,
            "supports_tool_calls": self.supports_tool_calls,
            "supports_skill_sync": self.supports_skill_sync,
            "supports_usage_metrics": self.supports_usage_metrics,
        }


@dataclass
class DriverProbeResult:
    driver_id: str
    driver_kind: str  # cli_stream | local_rpc | sdk_host | external_worker
    available: bool
    status: str  # ready | installed_no_rpc | not_installed | unauthenticated | error
    version: str = ""
    detail: str = ""
    models: list[str] = field(default_factory=list)
    capabilities: CapabilityDescriptor = field(default_factory=CapabilityDescriptor)

    def to_dict(self) -> dict[str, Any]:
        return {
            "driver_id": self.driver_id,
            "driver_kind": self.driver_kind,
            "available": self.available,
            "status": self.status,
            "version": self.version,
            "detail": self.detail,
            "models": self.models,
            "capabilities": self.capabilities.to_dict(),
        }


@dataclass
class TurnRequest:
    turn_id: str
    agent_profile_id: str
    provider_id: str
    driver_id: str | None
    model: str
    working_dir: str
    prompt: str
    system_prompt: str = ""
    external_session_id: str | None = None
    permission_mode: str = "default"
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass
class TurnStreamEvent:
    type: str  # state | thought_delta | tool_call | text_delta | session_ref | usage | done | error
    content: str = ""
    data: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {"type": self.type, "content": self.content, "data": self.data}


class AgentDriver(Protocol):
    driver_id: str
    driver_kind: str

    async def probe(self) -> DriverProbeResult: ...

    async def run_turn(
        self,
        request: TurnRequest,
        cancel_event: asyncio.Event,
    ) -> AsyncIterator[TurnStreamEvent]: ...
