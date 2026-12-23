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
        for name in ("README.md", "INSTALL.md", "CHANGELOG.md", "install-termux.sh"):
            document = source / name
            if document.is_file():
                shutil.copy2(document, stage / name)
        for name in ("tests", "docs"):
            directory = source / name
            if directory.is_dir():
                shutil.copytree(
                    directory,
                    stage / name,
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
                )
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
            "SCRIPT=$0\n"
            "while [ -L \"$SCRIPT\" ]; do\n"
            "  SCRIPT_DIR=$(CDPATH= cd -- \"$(dirname -- \"$SCRIPT\")\" && pwd)\n"
            "  LINK=$(readlink \"$SCRIPT\")\n"
            "  case \"$LINK\" in /*) SCRIPT=$LINK ;; *) SCRIPT=$SCRIPT_DIR/$LINK ;; esac\n"
            "done\n"
            "BASE=$(CDPATH= cd -- \"$(dirname -- \"$SCRIPT\")/..\" && pwd)\n"
            "PYTHONPATH=\"$BASE${PYTHONPATH:+:$PYTHONPATH}\" exec python3 -P -m trmxai.cli \"$@\"\n",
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
    target = target.expanduser().absolute()
    if target.is_symlink():
        raise ValueError(f"Refusing to update through a symlink: {target}")
    target = target.resolve(strict=True)
    if not target.is_dir() or not (target / "trmxai" / "cli.py").is_file():
        raise ValueError(f"Not an installed TRMX release: {target}")
    if (target / ".git").exists():
        raise ValueError(f"Refusing to replace a source checkout: {target}")
    backup = target.with_name(f"{target.name}.backup-{time.strftime('%Y%m%d%H%M%S')}-{time.time_ns() % 1_000_000:06d}")
    if backup.exists() or backup.is_symlink():
        raise FileExistsError(f"Update backup already exists: {backup}")
    stage = _stage_release(source, target.parent)
    try:
        os.replace(target, backup)
        os.replace(stage, target)
    except BaseException:
        if backup.exists() and not target.exists():
            os.replace(backup, target)
        shutil.rmtree(stage, ignore_errors=True)
        raise
    return target, backup


def rollback_release(target: Path) -> tuple[Path, Path | None]:
    target = target.expanduser().absolute()
    if target.is_symlink():
        raise ValueError(f"Refusing to roll back through a symlink: {target}")
    if target.exists() and (not target.is_dir() or not (target / "trmxai" / "cli.py").is_file()):
        raise ValueError(f"Not an installed TRMX release: {target}")
    candidates = [
        item
        for pattern in (f"{target.name}.backup-*", f"{target.name}.uninstalled-*")
        for item in target.parent.glob(pattern)
        if not item.is_symlink() and item.is_dir() and (item / "trmxai" / "cli.py").is_file()
    ]
    if not candidates:
        raise FileNotFoundError(f"No valid rollback backup exists for {target}.")
    previous = max(candidates, key=lambda item: item.stat().st_mtime_ns)
    if not target.exists():
        os.replace(previous, target)
        return target, None
    current = target.with_name(
        f"{target.name}.backup-{time.strftime('%Y%m%d%H%M%S')}-{time.time_ns() % 1_000_000:06d}-rollback"
    )
    if current.exists() or current.is_symlink():
        raise FileExistsError(f"Rollback destination already exists: {current}")
    os.replace(target, current)
    try:
        os.replace(previous, target)
    except BaseException:
        os.replace(current, target)
        raise
    return target, current


def uninstall_release(target: Path, *, confirmed: bool = False) -> Path:
    if not confirmed:
        raise PermissionError("Uninstall moves the installation and removes its owned launchers; pass --confirm.")
    target = target.expanduser().absolute()
    if target.is_symlink():
        raise ValueError(f"Refusing to uninstall through a symlink: {target}")
    target = target.resolve(strict=True)
    if not target.is_dir() or not (target / "trmxai" / "cli.py").is_file():
        raise ValueError(f"Not an installed TRMX release: {target}")
    quarantine = target.with_name(
        f"{target.name}.uninstalled-{time.strftime('%Y%m%d%H%M%S')}-{time.time_ns() % 1_000_000:06d}"
    )
    if quarantine.exists() or quarantine.is_symlink():
        raise FileExistsError(f"Uninstall archive already exists: {quarantine}")
    owned_links: list[Path] = []
    if target == Path("/root/trmx-ai-ultimate"):
        expected = target / "bin" / "trmxai"
        for name in ("trmxai", "ai", "trmx"):
            link = Path("/usr/local/bin") / name
            if link.is_symlink() and link.resolve(strict=False) == expected:
                owned_links.append(link)
    prefix = os.environ.get("PREFIX")
    install_root = os.environ.get("TRMXAI_INSTALL_ROOT")
    if prefix and install_root and Path(install_root).resolve(strict=False) == target:
        link = Path(prefix) / "bin" / "trmxai"
        if link.is_symlink() and link.resolve(strict=False) == target / "bin" / "trmxai":
            owned_links.append(link)
    termux_launcher = Path("/data/data/com.termux/files/usr/bin/aihub")
    expected_termux = (
        "#!/data/data/com.termux/files/usr/bin/sh\n"
        "set -eu\n"
        f"exec /data/data/com.termux/files/usr/bin/proot-distro login ubuntu -- {target}/bin/aihub \"$@\"\n"
    )
    remove_termux = (
        target == Path("/root/trmx-ai-ultimate")
        and termux_launcher.is_file()
        and termux_launcher.read_text(encoding="utf-8") == expected_termux
    )
    os.replace(target, quarantine)
    removed_links: list[Path] = []
    try:
        for link in owned_links:
            link.unlink()
            removed_links.append(link)
        if remove_termux:
            termux_launcher.unlink()
    except OSError:
        os.replace(quarantine, target)
        for link in removed_links:
            link.symlink_to(target / "bin" / "trmxai")
        raise
    return quarantine
