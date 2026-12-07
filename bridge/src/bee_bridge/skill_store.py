from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from bee_bridge.config import BridgeConfig
from bee_bridge.providers.registry import ProviderRegistry

IGNORED_WALK_DIRS = {".git", "node_modules", ".venv", "venv", "__pycache__", "dist", "build"}


def parse_skill_frontmatter(raw_md: str) -> tuple[dict[str, str], str]:
    """解析 SKILL.md 顶部的简易 YAML Frontmatter（name / description / category）及正文。"""
    text = raw_md or ""
    if not text.startswith("---"):
        return {}, text

    lines = text.splitlines()
    end_idx = -1
    for i in range(1, min(len(lines), 80)):
        if lines[i].strip() == "---":
            end_idx = i
            break
    if end_idx < 0:
        return {}, text

    meta: dict[str, str] = {}
    current_key = ""
    multiline_parts: list[str] = []

    def _flush_multiline() -> None:
        nonlocal current_key, multiline_parts
        if current_key and multiline_parts:
            meta[current_key] = " ".join(multiline_parts).strip()
        current_key = ""
        multiline_parts = []

    for line in lines[1:end_idx]:
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if current_key and (line.startswith("  ") or line.startswith("\t")):
            multiline_parts.append(line.strip())
            continue
        _flush_multiline()
        if ":" not in line:
            continue
        k, v = line.split(":", 1)
        key = k.strip().lower()
        val = v.strip()
        if val in ("|", ">", "|-", ">-"):
            current_key = key
            multiline_parts = []
        else:
            if len(val) >= 2 and ((val[0] == '"' and val[-1] == '"') or (val[0] == "'" and val[-1] == "'")):
                val = val[1:-1]
            meta[key] = val

    _flush_multiline()
    body = "\n".join(lines[end_idx + 1 :]).lstrip("\n")
    return meta, body


@dataclass
class DiscoveredLocalSkill:
    slug: str
    name: str
    description: str
    scopes: list[str] = field(default_factory=list)  # 例如 ["claude", "codex"] 或 ["workspace"]
    location_scope: str = "global"  # "global" | "workspace"
    skill_dir: str = ""
    content_md: str = ""
    files: list[str] = field(default_factory=list)
    scripts: dict[str, str] = field(default_factory=dict)
    updated_at: str = ""

    def to_dict(self, *, include_content: bool = True) -> dict[str, Any]:
        data: dict[str, Any] = {
            "slug": self.slug,
            "name": self.name,
            "description": self.description,
            "scopes": self.scopes,
            "location_scope": self.location_scope,
            "skill_dir": self.skill_dir,
            "files": self.files,
            "updated_at": self.updated_at,
        }
        if include_content:
            data["content_md"] = self.content_md
            data["scripts"] = self.scripts
        return data


def _walk_skill_files(base_root: Path, max_depth: int = 4) -> list[Path]:
    """支持符号链接目录遍历的受控深度 SKILL.md 扫描器（带 inode 防环保护）。"""
    if not base_root.exists():
        return []

    found: list[Path] = []
    visited_inodes: set[tuple[int, int]] = set()
    root_str = str(base_root)

    for dirpath, dirnames, filenames in os.walk(root_str, followlinks=True):
        try:
            st = os.stat(dirpath)
            inode_key = (st.st_dev, st.st_ino)
            if inode_key in visited_inodes:
                dirnames[:] = []
                continue
            visited_inodes.add(inode_key)
        except OSError:
            dirnames[:] = []
            continue

        rel = os.path.relpath(dirpath, root_str)
        depth = 0 if rel == "." else len(Path(rel).parts)
        if depth >= max_depth:
            dirnames[:] = []
        else:
            dirnames[:] = [d for d in dirnames if d not in IGNORED_WALK_DIRS]

        for fn in filenames:
            if fn == "SKILL.md":
                found.append(Path(dirpath) / fn)

    return found


def _collect_companion_files(skill_dir: Path) -> tuple[list[str], dict[str, str]]:
    files: list[str] = []
    scripts: dict[str, str] = {}
    for sub_name in ("scripts", "references", "assets"):
        sub = skill_dir / sub_name
        if not sub.exists() or not sub.is_dir():
            continue
        for item in sorted(sub.rglob("*")):
            if not item.is_file():
                continue
            rel = str(item.relative_to(skill_dir))
            if len(files) < 24:
                files.append(rel)
            if sub_name == "scripts" and item.parent == sub and len(scripts) < 8:
                try:
                    if item.stat().st_size <= 64_000:
                        scripts[item.name] = item.read_text(encoding="utf-8")
                except (OSError, UnicodeDecodeError):
                    pass
    return files, scripts


def discover_local_skills(
    config: BridgeConfig,
    registry: ProviderRegistry,
    *,
    shared_only: bool = True,
    include_content: bool = True,
) -> list[DiscoveredLocalSkill]:
    """根据各 Provider 声明的技能目录、配置扩展目录及白名单项目目录扫描本机全部 SKILL.md。"""
    scan_targets: list[tuple[Path, str, str]] = []  # (dir_path, scope_tag, location_scope)

    for prov in registry.list_providers():
        for raw_global in prov.global_skill_dirs:
            p = Path(raw_global).expanduser()
            scan_targets.append((p, prov.provider_id, "global"))

    for extra_raw in config.extra_skill_dirs:
        p = Path(extra_raw).expanduser()
        scan_targets.append((p, "custom", "global"))

    # 扫描白名单工作目录下的项目级技能文件夹
    rel_skill_dirs = {prov.skill_dir_rel for prov in registry.list_providers() if prov.skill_dir_rel}
    rel_skill_dirs.update({".claude/skills", ".agents/skills", ".codex/skills"})

    for root_raw in config.allowed_roots:
        root_path = Path(root_raw).expanduser()
        if not root_path.exists() or not root_path.is_dir():
            continue
        for rel in sorted(rel_skill_dirs):
            scan_targets.append((root_path / rel, "workspace", "workspace"))
        # 兼容一层子项目目录 (例如 ~/workspace/<repo>/.claude/skills)
        try:
            for child in sorted(root_path.iterdir()):
                if child.is_dir() and not child.name.startswith(".") and child.name not in IGNORED_WALK_DIRS:
                    for rel in sorted(rel_skill_dirs):
                        cand = child / rel
                        if cand.exists():
                            scan_targets.append((cand, "workspace", "workspace"))
        except OSError:
            pass

    by_slug: dict[str, DiscoveredLocalSkill] = {}

    for target_dir, scope_tag, loc_scope in scan_targets:
        for skill_md in _walk_skill_files(target_dir, max_depth=4):
            skill_folder = skill_md.parent
            slug = skill_folder.name.strip()
            if not slug or slug.startswith("."):
                continue

            if slug in by_slug:
                existing = by_slug[slug]
                if scope_tag not in existing.scopes:
                    existing.scopes.append(scope_tag)
                continue

            if shared_only and not config.is_skill_shared(slug):
                continue

            try:
                st = skill_md.stat()
                raw_text = skill_md.read_text(encoding="utf-8", errors="ignore")[: config.max_file_bytes]
            except OSError:
                continue

            fm, body = parse_skill_frontmatter(raw_text)
            display_name = (fm.get("name") or slug).strip()
            desc = (fm.get("description") or "").strip()
            if not desc and body:
                for line in body.splitlines():
                    cleaned = line.strip().lstrip("#").strip()
                    if cleaned:
                        desc = cleaned[:140]
                        break

            files, scripts = _collect_companion_files(skill_folder)
            mtime_iso = datetime.fromtimestamp(st.st_mtime, tz=UTC).isoformat()

            by_slug[slug] = DiscoveredLocalSkill(
                slug=slug,
                name=display_name,
                description=desc,
                scopes=[scope_tag],
                location_scope=loc_scope,
                skill_dir=str(skill_folder),
                content_md=raw_text if include_content else "",
                files=files,
                scripts=scripts if include_content else {},
                updated_at=mtime_iso,
            )

    items = list(by_slug.values())
    items.sort(key=lambda s: s.slug.lower())
    return items
