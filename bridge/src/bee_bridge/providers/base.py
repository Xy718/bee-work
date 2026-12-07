from __future__ import annotations

from dataclasses import dataclass, field

from bee_bridge.drivers.base import AgentDriver


@dataclass
class ProviderProfile:
    provider_id: str
    display_name: str
    description: str
    skill_dir_rel: str  # 例如 ".claude/skills" 或 ".agents/skills"
    drivers: list[AgentDriver] = field(default_factory=list)
