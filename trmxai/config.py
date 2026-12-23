"""Configuration and private local state."""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Any


DEFAULTS: dict[str, Any] = {
    "mode": "free-first",
    "safe_mode": True,
    "models": [],
    "providers": [],
    "tasks": [],
    "projects": [],
    "budget": {"daily": 0.0, "monthly": 0.0, "unknown_calls_daily": 0},
    "usage": [],
    "reservations": [],
    "schedules": [],
    "plugins": [],
}


def home_dir() -> Path:
    return Path(os.environ.get("TRMXAI_HOME", Path.home() / ".local/share/trmxai")).expanduser()


def config_path() -> Path:
    return home_dir() / "config.json"


def ensure_home() -> Path:
    path = home_dir()
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    path.chmod(0o700)
    return path


def load_config() -> dict[str, Any]:
    path = config_path()
    if not path.exists():
        return json.loads(json.dumps(DEFAULTS))
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"Cannot read configuration {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise RuntimeError(f"Configuration must be a JSON object: {path}")
    merged = {**json.loads(json.dumps(DEFAULTS)), **data}
    if isinstance(data.get("budget"), dict):
        merged["budget"] = {**DEFAULTS["budget"], **data["budget"]}
    return merged


def save_config(data: dict[str, Any]) -> Path:
    directory = ensure_home()
    path = config_path()
    fd, temporary = tempfile.mkstemp(prefix=".config-", dir=directory)
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(data, stream, indent=2, sort_keys=True)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        path.chmod(0o600)
    except BaseException:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass
        raise
    return path


def append_log(message: str) -> Path:
    directory = ensure_home()
    path = directory / "trmxai.log"
    with path.open("a", encoding="utf-8") as stream:
        stream.write(message.replace("\n", " ") + "\n")
    path.chmod(0o600)
    return path
