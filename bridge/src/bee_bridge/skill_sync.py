from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

from bee_bridge.config import BridgeConfig
from bee_bridge.providers.registry import ProviderRegistry
from bee_bridge.security import validate_path_in_roots


def sync_skills_to_working_dir(
    *,
    config: BridgeConfig,
    registry: ProviderRegistry,
    provider_id: str,
    working_dir: str,
    skills: list[dict[str, Any]],
    remove_slugs: list[str] | None = None,
) -> dict[str, Any]:
    root = validate_path_in_roots(working_dir, config.allowed_roots)
    provider = registry.get_provider(provider_id)
    rel_dir = provider.skill_dir_rel if provider else ".agents/skills"
    skills_base = (root / rel_dir).resolve()
    validate_path_in_roots(str(skills_base), config.allowed_roots)
    skills_base.mkdir(parents=True, exist_ok=True)

    synced: list[dict[str, str]] = []
    for item in skills:
        slug = str(item.get("slug") or "").strip()
        content_md = str(item.get("content_md") or "")
        if not slug or "/" in slug or "\\" in slug or ".." in slug:
            continue
        target_dir = (skills_base / slug).resolve()
        if not target_dir.is_relative_to(skills_base):
            continue
        target_dir.mkdir(parents=True, exist_ok=True)
        skill_file = target_dir / "SKILL.md"
        skill_file.write_text(content_md, encoding="utf-8")

        scripts = item.get("scripts") or {}
        if isinstance(scripts, dict) and scripts:
            scripts_dir = target_dir / "scripts"
            scripts_dir.mkdir(parents=True, exist_ok=True)
            for script_name, script_body in scripts.items():
                safe_name = Path(str(script_name)).name
                if safe_name:
                    (scripts_dir / safe_name).write_text(str(script_body), encoding="utf-8")

        synced.append({"slug": slug, "path": str(skill_file)})

    removed: list[str] = []
    for slug in remove_slugs or []:
        if not slug or "/" in slug or "\\" in slug or ".." in slug:
            continue
        target_dir = (skills_base / slug).resolve()
        if target_dir.exists() and target_dir.is_relative_to(skills_base):
            shutil.rmtree(target_dir)
            removed.append(slug)

    return {
        "skills_base": str(skills_base),
        "synced": synced,
        "removed": removed,
    }
