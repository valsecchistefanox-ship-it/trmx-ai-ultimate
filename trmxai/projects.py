"""Local project inspection and non-overwriting backup/restore."""

from __future__ import annotations

import json
import shutil
import subprocess
import time
from pathlib import Path

from .config import ensure_home


IGNORED = {".git", "node_modules", ".venv", "__pycache__", ".cache", "dist", "build"}


def inspect_project(path: Path) -> dict[str, object]:
    root = path.expanduser().resolve(strict=True)
    if not root.is_dir():
        raise NotADirectoryError(root)
    files = []
    for item in root.rglob("*"):
        if any(part in IGNORED for part in item.relative_to(root).parts):
            continue
        if item.is_file():
            files.append(str(item.relative_to(root)))
    indicators = {
        "python": any(name in files for name in ("pyproject.toml", "requirements.txt", "setup.py")),
        "node": any(name in files for name in ("package.json", "bun.lock", "package-lock.json")),
        "rust": "Cargo.toml" in files,
        "go": "go.mod" in files,
    }
    git_status = None
    if (root / ".git").exists():
        result = subprocess.run(
            ["git", "-C", str(root), "status", "--short", "--branch"],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        git_status = result.stdout.strip() if result.returncode == 0 else "git status failed"
    return {"path": str(root), "file_count": len(files), "files": files[:200], "framework_indicators": indicators, "git_status": git_status}


def create_backup(source: Path) -> Path:
    root = source.expanduser().resolve(strict=True)
    if not root.is_dir():
        raise NotADirectoryError(root)
    backup_root = ensure_home() / "backups"
    backup_root.mkdir(mode=0o700, parents=True, exist_ok=True)
    destination = backup_root / f"{root.name}-{int(time.time())}-{time.time_ns() % 1_000_000:06d}"
    shutil.copytree(root, destination, symlinks=True, ignore=shutil.ignore_patterns(*IGNORED))
    manifest = {"source": str(root), "created_at": time.time(), "method": "copytree", "excluded": sorted(IGNORED)}
    (destination / ".trmxai-backup.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return destination


def restore_backup(backup: Path, destination: Path) -> Path:
    source = backup.expanduser().resolve(strict=True)
    target = destination.expanduser().absolute()
    manifest = source / ".trmxai-backup.json"
    if not source.is_dir() or not manifest.is_file():
        raise ValueError("Backup is missing its TRMX manifest.")
    try:
        metadata = json.loads(manifest.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError("Backup manifest is invalid.") from exc
    if metadata.get("method") != "copytree":
        raise ValueError("Unsupported backup format.")
    if target.exists():
        raise FileExistsError(f"Restore destination already exists; refusing to overwrite: {target}")
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(source, target, symlinks=True, ignore=shutil.ignore_patterns(".trmxai-backup.json"))
    return target


def git_diff(path: Path) -> str:
    root = path.expanduser().resolve(strict=True)
    result = subprocess.run(
        ["git", "-C", str(root), "diff", "--no-ext-diff", "--"],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    if result.returncode:
        raise RuntimeError(result.stderr.strip() or "git diff failed")
    return result.stdout
