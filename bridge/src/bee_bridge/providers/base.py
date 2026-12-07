from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from bee_bridge.drivers.base import AgentDriver

if TYPE_CHECKING:
    from bee_bridge.session_store import SessionStoreAdapter


@dataclass
class ProviderProfile:
    provider_id: str
    display_name: str
    description: str
    skill_dir_rel: str  # 例如 ".claude/skills" 或 ".agents/skills"
    resume_cmd_template: str = ""  # 例如 "claude --resume {session_id}"
    session_adapter: SessionStoreAdapter | None = None
    drivers: list[AgentDriver] = field(default_factory=list)
