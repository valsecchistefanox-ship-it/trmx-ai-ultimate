"""Local, opt-in command plugins; no remote plugin code is fetched."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

from .config import ensure_home


PLUGIN_ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$")


def plugin_root() -> Path:
    root = ensure_home() / "plugins"
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    return root


def _manifest(path: Path) -> dict[str, Any]:
    try:
        data = json.loads((path / "plugin.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"Invalid plugin manifest in {path}.") from exc
    plugin_id = data.get("id")
    entrypoint = data.get("entrypoint")
    if not isinstance(plugin_id, str) or not PLUGIN_ID.fullmatch(plugin_id):
        raise ValueError("Plugin ID must contain lowercase letters, digits, and hyphens.")
    if not isinstance(entrypoint, str) or Path(entrypoint).is_absolute() or ".." in Path(entrypoint).parts:
        raise ValueError("Plugin entrypoint must be a relative path inside the plugin directory.")
    target = (path / entrypoint).resolve(strict=True)
    if path.resolve() not in target.parents or not target.is_file():
        raise ValueError("Plugin entrypoint escapes its plugin directory.")
    return {**data, "id": plugin_id, "entrypoint": entrypoint}


def install_local_plugin(source: Path) -> Path:
    source = source.expanduser().resolve(strict=True)
    manifest = _manifest(source)
    entries = list(source.rglob("*"))
    if any(item.is_symlink() for item in entries):
        raise ValueError("Plugins containing symlinks are refused.")
    if len(entries) > 500 or sum(item.stat().st_size for item in entries if item.is_file()) > 10_000_000:
        raise ValueError("Plugin exceeds the file-count or 10 MB size limit.")
    destination = plugin_root() / manifest["id"]
    if destination.exists():
        raise FileExistsError(f"Plugin already installed: {manifest['id']}")
    shutil.copytree(source, destination, symlinks=False)
    return destination


def list_plugins() -> list[dict[str, Any]]:
    found = []
    for path in sorted(plugin_root().iterdir()):
        if not path.is_dir() or not (path / "plugin.json").is_file():
            continue
        try:
            item = _manifest(path)
        except ValueError as exc:
            found.append({"id": path.name, "error": str(exc)})
        else:
            found.append({key: item[key] for key in ("id", "name", "version", "description", "entrypoint") if key in item})
    return found


def run_plugin(plugin_id: str, args: list[str], cwd: Path, *, approved: bool = False, timeout: int = 120) -> str:
    if not approved:
        raise PermissionError("Plugins execute local code; pass --approve to run one.")
    if not PLUGIN_ID.fullmatch(plugin_id):
        raise ValueError("Invalid plugin ID.")
    root = plugin_root() / plugin_id
    manifest = _manifest(root)
    executable = (root / manifest["entrypoint"]).resolve(strict=True)
    if executable.suffix == ".py":
        command = [sys.executable, str(executable), *args]
    else:
        if not os.access(executable, os.X_OK):
            raise PermissionError("Plugin entrypoint is not executable.")
        command = [str(executable), *args]
    safe_env = {
        "PATH": os.environ.get("PATH", ""),
        "HOME": os.environ.get("HOME", ""),
        "LANG": os.environ.get("LANG", "C.UTF-8"),
    }
    result = subprocess.run(
        command,
        cwd=cwd.expanduser().resolve(strict=True),
        env=safe_env,
        capture_output=True,
        text=True,
        timeout=max(1, min(timeout, 3600)),
        check=False,
    )
    output = result.stdout + result.stderr
    return f"exit={result.returncode}\n{output[:64_000]}"
