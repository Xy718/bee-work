from __future__ import annotations

from typing import Any

from bee_bridge.config import BridgeConfig
from bee_bridge.security import validate_path_in_roots


def list_directory(config: BridgeConfig, raw_path: str) -> dict[str, Any]:
    target = validate_path_in_roots(raw_path, config.allowed_roots)
    if not target.exists():
        raise FileNotFoundError(f"Directory does not exist: {target}")
    if not target.is_dir():
        raise NotADirectoryError(f"Not a directory: {target}")

    entries: list[dict[str, Any]] = []
    for item in sorted(target.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower())):
        if item.name.startswith(".git"):
            continue
        stat = item.stat()
        entries.append(
            {
                "name": item.name,
                "path": str(item),
                "is_dir": item.is_dir(),
                "size": 0 if item.is_dir() else stat.st_size,
            }
        )
    return {"path": str(target), "entries": entries[:500]}


def make_directory(config: BridgeConfig, raw_path: str) -> dict[str, Any]:
    target = validate_path_in_roots(raw_path, config.allowed_roots)
    if target.exists() and not target.is_dir():
        raise NotADirectoryError(f"Path exists and is not a directory: {target}")
    target.mkdir(parents=True, exist_ok=True)
    return {"path": str(target)}


def read_text_file(config: BridgeConfig, raw_path: str) -> dict[str, Any]:
    target = validate_path_in_roots(raw_path, config.allowed_roots)
    if not target.exists() or not target.is_file():
        raise FileNotFoundError(f"File does not exist: {target}")
    size = target.stat().st_size
    if size > config.max_file_bytes:
        raw = target.read_bytes()[: config.max_file_bytes]
        text = raw.decode("utf-8", errors="replace")
        truncated = True
    else:
        text = target.read_text(encoding="utf-8", errors="replace")
        truncated = False
    return {
        "path": str(target),
        "size": size,
        "truncated": truncated,
        "content": text,
    }
