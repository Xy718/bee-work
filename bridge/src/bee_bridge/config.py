from __future__ import annotations

import glob
import json
import os
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

DEFAULT_CONFIG_DIR = Path.home() / ".bee-work"
DEFAULT_CONFIG_PATH = DEFAULT_CONFIG_DIR / "bridge.json"


class CustomProviderConfig(BaseModel):
    provider_id: str
    display_name: str
    driver_kind: str = "cli_stream"  # cli_stream | local_rpc
    command: str = ""
    args: list[str] = Field(default_factory=list)
    endpoint: str = ""
    skill_dir_rel: str = ".agents/skills"
    global_skill_dirs: list[str] = Field(default_factory=list)
    cli_label: str = ""
    cli_install_cmd: str = ""
    models: list[str] = Field(default_factory=list)


class BridgeConfig(BaseModel):
    server_url: str = "http://127.0.0.1:4510"
    connect_host: str | None = None
    device_name: str = ""
    token: str = ""
    allowed_roots: list[str] = Field(default_factory=lambda: [str(Path.home() / "workspace")])
    extra_skill_dirs: list[str] = Field(default_factory=list)
    extra_paths: list[str] = Field(default_factory=list)
    extra_env: dict[str, str] = Field(default_factory=dict)
    local_status_port: int = 4519
    rpc_endpoints: dict[str, str] = Field(default_factory=dict)
    custom_providers: list[CustomProviderConfig] = Field(default_factory=list)
    session_share_mode: str = "all"  # "all" (分享授权目录下全部，排除 hidden) | "allowlist" (仅分享 shared 列表)
    shared_session_ids: list[str] = Field(default_factory=list)
    hidden_session_ids: list[str] = Field(default_factory=list)
    skill_share_mode: str = "all"  # "all" (默认分享本机扫描到的技能，排除 hidden) | "allowlist" (仅分享 shared 列表)
    shared_skill_ids: list[str] = Field(default_factory=list)
    hidden_skill_ids: list[str] = Field(default_factory=list)
    heartbeat_interval_s: int = 15
    max_file_bytes: int = 512_000

    def is_session_shared(self, provider_id: str, external_session_id: str) -> bool:
        sid = (external_session_id or "").strip()
        if not sid:
            return False
        scoped = f"{provider_id}:{sid}"
        if self.session_share_mode == "allowlist":
            return scoped in self.shared_session_ids or sid in self.shared_session_ids
        return scoped not in self.hidden_session_ids and sid not in self.hidden_session_ids

    def set_session_shared(self, provider_id: str, external_session_id: str, shared: bool) -> None:
        sid = (external_session_id or "").strip()
        if not sid:
            return
        scoped = f"{provider_id}:{sid}"
        if self.session_share_mode == "allowlist":
            if shared:
                if scoped not in self.shared_session_ids and sid not in self.shared_session_ids:
                    self.shared_session_ids.append(scoped)
            else:
                self.shared_session_ids = [x for x in self.shared_session_ids if x not in (scoped, sid)]
        else:
            if shared:
                self.hidden_session_ids = [x for x in self.hidden_session_ids if x not in (scoped, sid)]
            else:
                if scoped not in self.hidden_session_ids and sid not in self.hidden_session_ids:
                    self.hidden_session_ids.append(scoped)

    def is_skill_shared(self, slug: str) -> bool:
        key = (slug or "").strip()
        if not key:
            return False
        if self.skill_share_mode == "allowlist":
            return key in self.shared_skill_ids
        return key not in self.hidden_skill_ids

    def set_skill_shared(self, slug: str, shared: bool) -> None:
        key = (slug or "").strip()
        if not key:
            return
        if self.skill_share_mode == "allowlist":
            if shared:
                if key not in self.shared_skill_ids:
                    self.shared_skill_ids.append(key)
            else:
                self.shared_skill_ids = [x for x in self.shared_skill_ids if x != key]
        else:
            if shared:
                self.hidden_skill_ids = [x for x in self.hidden_skill_ids if x != key]
            else:
                if key not in self.hidden_skill_ids:
                    self.hidden_skill_ids.append(key)


def load_config(path: Path = DEFAULT_CONFIG_PATH) -> BridgeConfig:
    if not path.exists():
        return BridgeConfig()
    raw = json.loads(path.read_text(encoding="utf-8"))
    return BridgeConfig.model_validate(raw)


def save_config(cfg: BridgeConfig, path: Path = DEFAULT_CONFIG_PATH) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(cfg.model_dump_json(indent=2) + "\n", encoding="utf-8")
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
    return path


def build_enhanced_env(
    extra_paths: list[str] | None = None,
    extra_env: dict[str, str] | None = None,
) -> dict[str, str]:
    """为 launchd / 非交互后台进程构建完整 PATH 与环境，并清理嵌套 CLI 冲突变量。"""
    env = os.environ.copy()
    env.pop("CLAUDECODE", None)
    if extra_env:
        for k, v in extra_env.items():
            env[str(k)] = str(v)

    home = str(Path.home())
    candidates: list[str] = [
        *(extra_paths or []),
        f"{home}/.local/bin",
        "/opt/homebrew/bin",
        "/usr/local/bin",
        "/usr/bin",
        "/bin",
    ]
    for pattern in (
        f"{home}/.nvm/versions/node/*/bin",
        f"{home}/.local/share/claude/versions",
    ):
        candidates.extend(sorted(glob.glob(pattern), reverse=True))

    existing = [p for p in env.get("PATH", "").split(":") if p]
    merged: list[str] = []
    seen: set[str] = set()
    for p in [*candidates, *existing]:
        if p and p not in seen and Path(p).exists():
            seen.add(p)
            merged.append(p)
    env["PATH"] = ":".join(merged)
    return env


def resolve_executable(name: str, extra_paths: list[str] | None = None) -> str | None:
    import shutil

    env = build_enhanced_env(extra_paths)
    found = shutil.which(name, path=env["PATH"])
    if found:
        return found
    if name == "claude":
        versions_dir = Path.home() / ".local/share/claude/versions"
        if versions_dir.exists():
            binaries = sorted([p for p in versions_dir.iterdir() if p.is_file()], reverse=True)
            if binaries:
                return str(binaries[0])
    return None


def mask_token(token: str) -> str:
    if len(token) <= 10:
        return "***"
    return f"{token[:6]}...{token[-4:]}"


def serialize_config_summary(cfg: BridgeConfig) -> dict[str, Any]:
    return {
        "server_url": cfg.server_url,
        "connect_host": cfg.connect_host,
        "device_name": cfg.device_name,
        "token_masked": mask_token(cfg.token) if cfg.token else "",
        "allowed_roots": cfg.allowed_roots,
        "extra_skill_dirs": cfg.extra_skill_dirs,
        "local_status_port": cfg.local_status_port,
        "session_share_mode": cfg.session_share_mode,
        "skill_share_mode": cfg.skill_share_mode,
    }
