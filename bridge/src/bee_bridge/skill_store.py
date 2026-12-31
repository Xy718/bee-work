from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from bee_bridge.config import BridgeConfig
from bee_bridge.providers.registry import ProviderRegistry
from bee_bridge.security import PathAccessError, validate_path_in_roots

IGNORED_WALK_DIRS = {".git", "node_modules", ".venv", "venv", "__pycache__", "dist", "build"}

SKILL_INVOCATION_RE = re.compile(r"(?<![A-Za-z0-9_./-])[/\$]([a-z0-9][a-z0-9_-]{1,63})(?![A-Za-z0-9_-])")

BEE_OBJECTIVE_SKILL_MD = """---
name: 目标下达
description: 在中央黑板立项创建办公室目标、拆解多岗位看板事项，并通过 3D 过道分派推进或挂起规则冲突。当用户在黑板群聊下达新目标、调用 /bee-objective 或 $bee-objective 时触发。
---

# 目标下达（bee-objective）

当用户在黑板群聊中向你下达办公室级目标时，严格按以下规程执行：

1. **读取办公室规则与过道拓扑**：
   - 先读取当前工作目录下的 `.bee/corridor-context.json`（或调用 `bee_corridor_neighbors`），核实当前生效的 `office_rules`、过道连通的 `reachable_peers` 与现有 `objectives`。
2. **在中央黑板正式立项并拆解看板事项**：
   - 调用 `bee_blackboard_create_objective`，传入简洁清晰的目标 `title`、`description`，以及拆解后的 `steps` 看板卡片列表。
   - 每个步骤指定对应岗位的 `assignee_slug`：由你本人当前立即执行的步骤设为 `in_progress`，需移交连通队友的步骤先设为 `todo`。
3. **核对办公室规则与红线阻塞**：
   - 逐条对照 `office_rules`。若目标或子步骤触犯规则（尤其是标记了 `[冲突须挂起阻塞请示]` 的红线，如特批条件、底线约束或豁免请求），立即调用 `bee_blackboard_raise_decision`（传入 `objective_id` 与对应 `task_id`）将卡片挂入「阻塞」泳道等待人类拍板，禁止擅自越权放行。
4. **执行本职与跨过道正式交接**：
   - 在本工作目录内完成你的本职步骤；需要向连通队友只读确认事实时调用 `bee_consult_peer`；需要将下游看板事项交由连通队友落地时调用 `bee_handoff_task`（传入 `peer_slug`、`objective_id`、`task_id`、`contract_summary` 与 `task_instruction`）。
5. **收敛看板状态并简洁汇报**：
   - 本岗位步骤完成后调用 `bee_blackboard_update` 将对应 `task_id` 更新为 `done`，并在群聊回复简洁结论（已立项的目标、各工位事项进展及待裁决阻塞项）。
"""

BUILTIN_SKILLS: dict[str, str] = {
    "bee-objective": BEE_OBJECTIVE_SKILL_MD,
}


def ensure_builtin_skills_installed(home_dir: Path | None = None) -> list[Path]:
    """将内置协同技能安装到本机全局技能目录，使各 CLI 原生可发现且不污染业务 Git 仓库。"""
    base_home = home_dir or Path.home()
    target_roots = [
        base_home / ".agents" / "skills",
        base_home / ".claude" / "skills",
    ]
    written: list[Path] = []
    for root in target_roots:
        for slug, md_body in BUILTIN_SKILLS.items():
            skill_file = root / slug / "SKILL.md"
            try:
                skill_file.parent.mkdir(parents=True, exist_ok=True)
                existing = skill_file.read_text(encoding="utf-8") if skill_file.exists() else None
                if existing != md_body:
                    skill_file.write_text(md_body, encoding="utf-8")
                written.append(skill_file)
            except OSError:
                continue
    return written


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
    location_scope: str = "global"  # "global" | "workspace" | "builtin"
    skill_dir: str = ""
    content_md: str = ""
    files: list[str] = field(default_factory=list)
    scripts: dict[str, str] = field(default_factory=dict)
    updated_at: str = ""
    is_builtin: bool = False
    is_worker_local: bool = False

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
            "is_builtin": self.is_builtin,
            "is_worker_local": self.is_worker_local,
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
    provider_id: str = "",
    working_dir: str = "",
    include_builtins: bool = False,
) -> list[DiscoveredLocalSkill]:
    """扫描本机或指定工位（provider_id + working_dir）可用的 SKILL.md 技能列表。"""
    scan_targets: list[tuple[Path, str, str, bool]] = []  # (dir_path, scope_tag, location_scope, is_worker_local)

    rel_skill_dirs = {prov.skill_dir_rel for prov in registry.list_providers() if prov.skill_dir_rel}
    rel_skill_dirs.update({".claude/skills", ".agents/skills", ".codex/skills"})

    clean_provider = (provider_id or "").strip()
    validated_work_dir: Path | None = None
    if working_dir and working_dir.strip():
        try:
            validated_work_dir = validate_path_in_roots(working_dir.strip(), config.allowed_roots)
        except PathAccessError:
            validated_work_dir = None

    # 1. 若指定了具体工位目录，优先深度扫描该工蜂自己工作目录下的专属技能（支持多层嵌套目录）
    if validated_work_dir and validated_work_dir.exists() and validated_work_dir.is_dir():
        for rel in sorted(rel_skill_dirs):
            scan_targets.append((validated_work_dir / rel, "workspace", "workspace", True))

    # 2. 各 Provider 声明的全局技能目录与自定义扩展目录
    for prov in registry.list_providers():
        for raw_global in prov.global_skill_dirs:
            p = Path(raw_global).expanduser()
            scan_targets.append((p, prov.provider_id, "global", False))

    for extra_raw in config.extra_skill_dirs:
        p = Path(extra_raw).expanduser()
        scan_targets.append((p, "custom", "global", False))

    # 3. 未指定单工位目录时（全局技能页聚合），扫描白名单根目录及一层子项目的技能文件夹
    if validated_work_dir is None:
        for root_raw in config.allowed_roots:
            root_path = Path(root_raw).expanduser()
            if not root_path.exists() or not root_path.is_dir():
                continue
            for rel in sorted(rel_skill_dirs):
                scan_targets.append((root_path / rel, "workspace", "workspace", False))
            try:
                for child in sorted(root_path.iterdir()):
                    if child.is_dir() and not child.name.startswith(".") and child.name not in IGNORED_WALK_DIRS:
                        for rel in sorted(rel_skill_dirs):
                            cand = child / rel
                            if cand.exists():
                                scan_targets.append((cand, "workspace", "workspace", False))
            except OSError:
                pass

    by_slug: dict[str, DiscoveredLocalSkill] = {}

    for target_dir, scope_tag, loc_scope, worker_local in scan_targets:
        for skill_md in _walk_skill_files(target_dir, max_depth=4):
            skill_folder = skill_md.parent
            slug = skill_folder.name.strip()
            if not slug or slug.startswith("."):
                continue

            is_builtin_slug = slug in BUILTIN_SKILLS
            if slug in by_slug:
                existing = by_slug[slug]
                if scope_tag not in existing.scopes:
                    existing.scopes.append(scope_tag)
                if worker_local:
                    existing.is_worker_local = True
                    existing.location_scope = "workspace"
                continue

            if shared_only and not is_builtin_slug and not config.is_skill_shared(slug):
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

            scopes = [scope_tag]
            if is_builtin_slug:
                for b_scope in ("builtin", "claude", "codex", "antigravity"):
                    if b_scope not in scopes:
                        scopes.append(b_scope)

            by_slug[slug] = DiscoveredLocalSkill(
                slug=slug,
                name=display_name,
                description=desc,
                scopes=scopes,
                location_scope="builtin" if is_builtin_slug and not worker_local else loc_scope,
                skill_dir=str(skill_folder),
                content_md=raw_text if include_content else "",
                files=files,
                scripts=scripts if include_content else {},
                updated_at=mtime_iso,
                is_builtin=is_builtin_slug,
                is_worker_local=worker_local,
            )

    # 4. 兜底注入内置协同技能（工位级查询或显式开启时保证即使家目录未落盘也可直接调用）
    if include_builtins or bool(clean_provider):
        for b_slug, b_md in BUILTIN_SKILLS.items():
            if b_slug in by_slug:
                continue
            if shared_only and b_slug in config.hidden_skill_ids:
                continue
            fm, body = parse_skill_frontmatter(b_md)
            by_slug[b_slug] = DiscoveredLocalSkill(
                slug=b_slug,
                name=(fm.get("name") or b_slug).strip(),
                description=(fm.get("description") or body.splitlines()[0] if body else "").strip(),
                scopes=["builtin", "claude", "codex", "antigravity"],
                location_scope="builtin",
                skill_dir="",
                content_md=b_md if include_content else "",
                files=[],
                scripts={},
                updated_at="",
                is_builtin=True,
                is_worker_local=False,
            )

    items = list(by_slug.values())
    if clean_provider:
        items = [
            s
            for s in items
            if s.is_builtin
            or s.is_worker_local
            or clean_provider in s.scopes
            or "custom" in s.scopes
        ]
        items.sort(key=lambda s: (0 if s.is_builtin else 1 if s.is_worker_local else 2, s.slug.lower()))
    else:
        items.sort(key=lambda s: (0 if s.is_builtin else 1, s.slug.lower()))
    return items


def augment_prompt_with_invoked_skills(
    prompt: str,
    skills: list[DiscoveredLocalSkill],
) -> str:
    """当用户在非交互对话中显式输入 /skill 或 $skill 时，附带精确的技能执行指引并规避首字符斜杠冲突。"""
    if not prompt or ("/" not in prompt and "$" not in prompt):
        return prompt

    by_slug = {s.slug.lower(): s for s in skills}
    invoked: list[DiscoveredLocalSkill] = []
    seen: set[str] = set()
    for match in SKILL_INVOCATION_RE.finditer(prompt):
        cand = match.group(1).lower()
        if cand in by_slug and cand not in seen:
            seen.add(cand)
            invoked.append(by_slug[cand])

    if not invoked:
        return prompt

    blocks: list[str] = []
    for sk in invoked[:3]:
        skill_md_path = str(Path(sk.skill_dir) / "SKILL.md") if sk.skill_dir else ""
        if sk.is_builtin and sk.content_md:
            _, body = parse_skill_frontmatter(sk.content_md)
            blocks.append(f"[Invoked Skill: {sk.slug} ({sk.name})]\n{body.strip()}")
        elif skill_md_path and Path(skill_md_path).exists():
            blocks.append(
                f"[Invoked Skill: {sk.slug} ({sk.name})]\n"
                f"Read and follow the skill instructions at `{skill_md_path}` before executing the request."
            )
        elif sk.content_md:
            _, body = parse_skill_frontmatter(sk.content_md)
            blocks.append(f"[Invoked Skill: {sk.slug} ({sk.name})]\n{body.strip()[:2800]}")

    if not blocks:
        return prompt

    # 避免非交互 CLI (-p) 将句首 /skill 误判为终端内置斜杠命令
    cleaned_user_prompt = prompt.lstrip()
    if cleaned_user_prompt.startswith("/"):
        first_slug = cleaned_user_prompt[1:].split(None, 1)[0].lower()
        if first_slug in seen:
            cleaned_user_prompt = f"${cleaned_user_prompt[1:]}"

    return "\n\n".join(blocks) + f"\n\n[User Request]\n{cleaned_user_prompt}"
