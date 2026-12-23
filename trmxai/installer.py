"""Non-destructive local installer for a validated source tree."""

from __future__ import annotations

import os
import shutil
import tempfile
import time
from pathlib import Path


def _validate_source(source: Path) -> Path:
    source = source.expanduser().resolve(strict=True)
    if not (source / "trmxai" / "cli.py").is_file() or not (source / "pyproject.toml").is_file():
        raise ValueError(f"Not a TRMX release source: {source}")
    return source


def _stage_release(source: Path, parent: Path) -> Path:
    stage = Path(tempfile.mkdtemp(prefix=".trmxai-stage-", dir=parent))
    try:
        shutil.copytree(
            source / "trmxai",
            stage / "trmxai",
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
        )
        shutil.copy2(source / "pyproject.toml", stage / "pyproject.toml")
        readme = source / "README.md"
        if readme.exists():
            shutil.copy2(readme, stage / "README.md")
        termux_launcher = source / "termux" / "aihub"
        if termux_launcher.exists():
            termux_dir = stage / "termux"
            termux_dir.mkdir()
            shutil.copy2(termux_launcher, termux_dir / "aihub")
            (termux_dir / "aihub").chmod(0o755)
        bin_dir = stage / "bin"
        bin_dir.mkdir(mode=0o755)
        launcher = bin_dir / "trmxai"
        launcher.write_text(
            "#!/bin/sh\n"
            "SCRIPT=$(readlink -f -- \"$0\")\n"
            "BASE=$(CDPATH= cd -- \"$(dirname -- \"$SCRIPT\")/..\" && pwd)\n"
            "PYTHONPATH=\"$BASE${PYTHONPATH:+:$PYTHONPATH}\" exec python3 -m trmxai.cli \"$@\"\n",
            encoding="utf-8",
        )
        launcher.chmod(0o755)
        for alias in ("aihub", "ai", "trmx"):
            (bin_dir / alias).symlink_to("trmxai")
    except BaseException:
        shutil.rmtree(stage, ignore_errors=True)
        raise
    return stage


def install_release(source: Path, target: Path) -> Path:
    source = _validate_source(source)
    target = target.expanduser().absolute()
    if target.exists() or target.is_symlink():
        raise FileExistsError(f"Refusing to overwrite an existing installation: {target}")
    parent = target.parent
    parent.mkdir(parents=True, exist_ok=True)
    stage = _stage_release(source, parent)
    try:
        os.replace(stage, target)
    except BaseException:
        shutil.rmtree(stage, ignore_errors=True)
        raise
    return target


def update_release(source: Path, target: Path) -> tuple[Path, Path]:
    source = _validate_source(source)
    target = target.expanduser().resolve(strict=True)
    if not target.is_dir() or not (target / "trmxai" / "cli.py").is_file():
        raise ValueError(f"Not an installed TRMX release: {target}")
    backup = target.with_name(f"{target.name}.backup-{time.strftime('%Y%m%d%H%M%S')}-{time.time_ns() % 1_000_000:06d}")
    if backup.exists() or backup.is_symlink():
        raise FileExistsError(f"Update backup already exists: {backup}")
    stage = _stage_release(source, target.parent)
    os.replace(target, backup)
    try:
        os.replace(stage, target)
    except BaseException:
        os.replace(backup, target)
        shutil.rmtree(stage, ignore_errors=True)
        raise
    return target, backup
