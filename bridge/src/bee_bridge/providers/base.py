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
    skill_dir_rel: str  # 项目内相对技能路径，如 ".claude/skills" 或 ".agents/skills"
    global_skill_dirs: list[str] = field(default_factory=list)  # 宿主全局技能目录列表
    resume_cmd_template: str = ""
    cli_label: str = ""
    cli_install_cmd: str = ""
    cli_auth_cmd: str = ""
    session_adapter: SessionStoreAdapter | None = None
    drivers: list[AgentDriver] = field(default_factory=list)
