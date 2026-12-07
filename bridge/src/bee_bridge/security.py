from __future__ import annotations

from pathlib import Path


class PathAccessError(PermissionError):
    pass


def validate_path_in_roots(raw_path: str, allowed_roots: list[str]) -> Path:
    if not raw_path or not raw_path.strip():
        raise PathAccessError("Path cannot be empty")
    if not allowed_roots:
        raise PathAccessError("No allowed_roots configured on this bridge device")

    target = Path(raw_path).expanduser().resolve()
    for root_str in allowed_roots:
        root = Path(root_str).expanduser().resolve()
        if target == root or target.is_relative_to(root):
            return target
    raise PathAccessError(f"Path '{target}' is outside configured allowed_roots")
