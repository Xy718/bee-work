from __future__ import annotations

import base64
import re
import secrets
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from bee_bridge.config import BridgeConfig
from bee_bridge.security import validate_path_in_roots

MAX_ATTACHMENT_BYTES = 10 * 1024 * 1024
MAX_DIFF_CHARS = 160_000


def _decode_utf8_prefix(sample: bytes) -> str | None:
    for trim in range(4):
        chunk = sample[: len(sample) - trim] if trim else sample
        try:
            return chunk.decode("utf-8")
        except UnicodeDecodeError:
            continue
    return None


def is_probably_binary(raw: bytes) -> bool:
    if not raw:
        return False
    sample = raw[:8192]
    if b"\x00" in sample:
        return True
    decoded = _decode_utf8_prefix(sample)
    if decoded is None:
        return True
    ctrl_count = sum(1 for ch in decoded if ord(ch) < 32 and ch not in ("\n", "\r", "\t", "\f", "\b"))
    return len(decoded) > 0 and (ctrl_count / len(decoded)) > 0.15


def list_directory(config: BridgeConfig, raw_path: str) -> dict[str, Any]:
    target = validate_path_in_roots(raw_path, config.allowed_roots)
    if not target.exists():
        raise FileNotFoundError(f"Directory does not exist: {target}")
    if not target.is_dir():
        raise NotADirectoryError(f"Not a directory: {target}")

    entries: list[dict[str, Any]] = []
    for item in sorted(target.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower())):
        if item.name.startswith(".git") or item.name == ".bee":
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
    with target.open("rb") as fh:
        raw = fh.read(config.max_file_bytes)
    truncated = size > config.max_file_bytes

    if is_probably_binary(raw):
        return {
            "path": str(target),
            "size": size,
            "truncated": False,
            "is_binary": True,
            "content": "",
        }

    text = _decode_utf8_prefix(raw) if truncated else raw.decode("utf-8", errors="replace")
    return {
        "path": str(target),
        "size": size,
        "truncated": truncated,
        "is_binary": False,
        "content": text if text is not None else raw.decode("utf-8", errors="replace"),
    }


def write_attachment(
    config: BridgeConfig,
    raw_working_dir: str,
    filename: str,
    content_base64: str,
) -> dict[str, Any]:
    work_dir = validate_path_in_roots(raw_working_dir, config.allowed_roots)
    work_dir.mkdir(parents=True, exist_ok=True)

    b64_payload = (content_base64 or "").strip()
    if "," in b64_payload and b64_payload.lower().startswith("data:"):
        b64_payload = b64_payload.split(",", 1)[1]

    raw_bytes = base64.b64decode(b64_payload)
    if not raw_bytes:
        raise ValueError("Attachment content is empty")
    if len(raw_bytes) > MAX_ATTACHMENT_BYTES:
        raise ValueError("Attachment exceeds 10MB limit")

    base_name = Path(filename or "clipboard.png").name
    safe_name = re.sub(r"[^A-Za-z0-9._-]+", "-", base_name).strip("-.") or "clipboard.png"
    if "." not in safe_name:
        safe_name = f"{safe_name}.png"
    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    short_id = secrets.token_hex(2)
    final_name = f"{stamp}-{short_id}-{safe_name}"

    attach_dir = work_dir / ".bee-attachments"
    attach_dir.mkdir(parents=True, exist_ok=True)
    dest = validate_path_in_roots(str(attach_dir / final_name), config.allowed_roots)
    dest.write_bytes(raw_bytes)

    return {
        "path": str(dest),
        "rel_path": f".bee-attachments/{final_name}",
        "name": final_name,
        "size": len(raw_bytes),
    }


def _parse_git_branch_header(header_line: str) -> str:
    body = header_line[3:].strip() if header_line.startswith("## ") else header_line.strip()
    for prefix in ("No commits yet on ", "Initial commit on "):
        if body.startswith(prefix):
            return body[len(prefix) :].strip()
    if "..." in body:
        return body.split("...", 1)[0].strip()
    return body.split(" ", 1)[0].strip()


def _normalize_git_xy(xy: str) -> str:
    if "?" in xy:
        return "U"
    if "A" in xy:
        return "A"
    if "D" in xy:
        return "D"
    if "R" in xy:
        return "R"
    return "M"


def git_status(config: BridgeConfig, raw_path: str) -> dict[str, Any]:
    target = validate_path_in_roots(raw_path, config.allowed_roots)
    if not target.exists() or not target.is_dir():
        return {"is_git": False, "branch": "", "repo_root": "", "changed_count": 0, "files": []}

    top = subprocess.run(
        ["git", "-C", str(target), "rev-parse", "--show-toplevel"],
        capture_output=True,
        text=True,
        timeout=5,
    )
    if top.returncode != 0:
        return {"is_git": False, "branch": "", "repo_root": "", "changed_count": 0, "files": []}

    repo_root = top.stdout.strip()
    st = subprocess.run(
        ["git", "-C", str(target), "-c", "core.quotepath=false", "status", "--porcelain=v1", "-b", "-uall"],
        capture_output=True,
        text=True,
        timeout=6,
    )
    if st.returncode != 0:
        return {"is_git": False, "branch": "", "repo_root": repo_root, "changed_count": 0, "files": []}

    branch = ""
    files: list[dict[str, str]] = []
    for line in st.stdout.splitlines():
        if line.startswith("## "):
            branch = _parse_git_branch_header(line)
            continue
        if len(line) < 4:
            continue
        xy = line[:2]
        rel_path = line[3:].strip()
        if " -> " in rel_path and ("R" in xy or "C" in xy):
            rel_path = rel_path.split(" -> ", 1)[1].strip()
        if (
            rel_path.endswith(".DS_Store")
            or rel_path == ".bee"
            or rel_path.startswith(".bee/")
            or rel_path.startswith(".bee-attachments/")
        ):
            continue
        files.append({"status": _normalize_git_xy(xy), "path": rel_path})

    return {
        "is_git": True,
        "branch": branch or "HEAD",
        "repo_root": repo_root,
        "changed_count": len(files),
        "files": files[:300],
    }


def _format_untracked_file_diff(repo_root: Path, rel_path: str) -> str:
    full = (repo_root / rel_path).resolve()
    if not full.exists() or not full.is_file():
        return ""
    with full.open("rb") as fh:
        raw = fh.read(48_000)
    if is_probably_binary(raw):
        return f"diff --git a/{rel_path} b/{rel_path}\nnew file mode 100644\nBinary file b/{rel_path} added\n"
    text = raw.decode("utf-8", errors="replace")
    lines = text.splitlines()
    plus_lines = "\n".join(f"+{ln}" for ln in lines[:400])
    suffix = "\n+... (truncated)" if len(lines) > 400 else ""
    count = min(len(lines), 400)
    return (
        f"diff --git a/{rel_path} b/{rel_path}\n"
        f"new file mode 100644\n"
        f"--- /dev/null\n"
        f"+++ b/{rel_path}\n"
        f"@@ -0,0 +1,{count} @@\n"
        f"{plus_lines}{suffix}\n"
    )


def git_diff(config: BridgeConfig, raw_path: str, file_path: str = "") -> dict[str, Any]:
    target = validate_path_in_roots(raw_path, config.allowed_roots)
    if not target.exists() or not target.is_dir():
        return {"is_git": False, "diff": "", "truncated": False}

    top = subprocess.run(
        ["git", "-C", str(target), "rev-parse", "--show-toplevel"],
        capture_output=True,
        text=True,
        timeout=5,
    )
    if top.returncode != 0:
        return {"is_git": False, "diff": "", "truncated": False}

    repo_root = Path(top.stdout.strip()).resolve()
    clean_file = (file_path or "").strip()
    path_args: list[str] = []
    if clean_file:
        validate_path_in_roots(str(repo_root / clean_file), config.allowed_roots)
        path_args = ["--", clean_file]

    has_head = (
        subprocess.run(
            ["git", "-C", str(repo_root), "rev-parse", "--verify", "HEAD"],
            capture_output=True,
            text=True,
            timeout=4,
        ).returncode
        == 0
    )

    chunks: list[str] = []
    if has_head:
        res = subprocess.run(
            ["git", "-C", str(repo_root), "-c", "core.quotepath=false", "diff", "HEAD", *path_args],
            capture_output=True,
            text=True,
            timeout=8,
        )
        if res.stdout.strip():
            chunks.append(res.stdout)
    else:
        for extra in (["--cached"], []):
            res = subprocess.run(
                ["git", "-C", str(repo_root), "-c", "core.quotepath=false", "diff", *extra, *path_args],
                capture_output=True,
                text=True,
                timeout=8,
            )
            if res.stdout.strip():
                chunks.append(res.stdout)

    untracked_res = subprocess.run(
        [
            "git",
            "-C",
            str(repo_root),
            "-c",
            "core.quotepath=false",
            "ls-files",
            "--others",
            "--exclude-standard",
            *path_args,
        ],
        capture_output=True,
        text=True,
        timeout=5,
    )
    if untracked_res.returncode == 0 and untracked_res.stdout.strip():
        for rel in untracked_res.stdout.splitlines()[:15]:
            rel_clean = rel.strip()
            if (
                not rel_clean
                or rel_clean.endswith(".DS_Store")
                or rel_clean == ".bee"
                or rel_clean.startswith(".bee/")
                or rel_clean.startswith(".bee-attachments/")
            ):
                continue
            try:
                validate_path_in_roots(str(repo_root / rel_clean), config.allowed_roots)
            except Exception:
                continue
            block = _format_untracked_file_diff(repo_root, rel_clean)
            if block:
                chunks.append(block)

    combined = "\n".join(c.rstrip("\n") for c in chunks if c.strip())
    truncated = len(combined) > MAX_DIFF_CHARS
    return {
        "is_git": True,
        "diff": combined[:MAX_DIFF_CHARS] if truncated else combined,
        "truncated": truncated,
    }
