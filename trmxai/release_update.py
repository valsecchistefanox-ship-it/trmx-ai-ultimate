"""Verified-by-tests updates from the project's official GitHub releases."""

from __future__ import annotations

import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import tomllib
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path, PurePosixPath
from typing import Any

from . import __version__
from .installer import update_release


API_URL = "https://api.github.com/repos/valsecchistefanox-ship-it/trmx-ai-ultimate/releases/latest"
ALLOWED_HOSTS = {"api.github.com", "codeload.github.com", "github.com"}
MAX_ARCHIVE_BYTES = 50_000_000
MAX_FILES = 20_000
MAX_UNPACKED_BYTES = 100_000_000


class _GitHubRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        parsed = urllib.parse.urlsplit(newurl)
        if parsed.scheme != "https" or parsed.hostname not in ALLOWED_HOSTS:
            raise urllib.error.HTTPError(newurl, code, "Untrusted release redirect refused", headers, fp)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _request_bytes(url: str, accept: str, *, limit: int) -> tuple[bytes, str]:
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme != "https" or parsed.hostname not in ALLOWED_HOSTS:
        raise ValueError("Release URL is not on the official GitHub host allowlist.")
    request = urllib.request.Request(
        url,
        headers={"Accept": accept, "User-Agent": "TRMX-AI-Ultimate"},
    )
    opener = urllib.request.build_opener(_GitHubRedirectHandler())
    try:
        with opener.open(request, timeout=30) as response:
            final_url = response.geturl()
            if urllib.parse.urlsplit(final_url).hostname not in ALLOWED_HOSTS:
                raise RuntimeError("Release download redirected to an untrusted host.")
            content = response.read(limit + 1)
    except (OSError, urllib.error.URLError, TimeoutError) as exc:
        raise RuntimeError(f"GitHub release request failed ({exc.__class__.__name__}).") from None
    if len(content) > limit:
        raise RuntimeError("GitHub release response exceeded the configured size limit.")
    return content, final_url


def _version_tuple(value: str) -> tuple[int, int, int]:
    match = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", value)
    if not match:
        raise ValueError(f"Unsupported release version or tag: {value}")
    return tuple(int(part) for part in match.groups())


def _extract_archive(archive: bytes, destination: Path) -> Path:
    try:
        bundle = tarfile.open(fileobj=io.BytesIO(archive), mode="r:gz")
    except (tarfile.TarError, OSError) as exc:
        raise RuntimeError("GitHub release archive is invalid.") from exc
    with bundle:
        members = bundle.getmembers()
        if len(members) > MAX_FILES:
            raise RuntimeError("GitHub release contains too many files.")
        roots: set[str] = set()
        total_size = 0
        extracted = 0
        for member in members:
            name = PurePosixPath(member.name)
            if name.is_absolute() or ".." in name.parts or not name.parts:
                raise RuntimeError("GitHub release contains an unsafe archive path.")
            roots.add(name.parts[0])
            if len(name.parts) == 1:
                if not member.isdir():
                    raise RuntimeError("GitHub release archive root is invalid.")
                continue
            relative = Path(*name.parts[1:])
            target = destination / relative
            if member.isdir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            if not member.isfile():
                raise RuntimeError("GitHub release contains a link or unsupported file type.")
            total_size += member.size
            if member.size < 0 or member.size > MAX_UNPACKED_BYTES or total_size > MAX_UNPACKED_BYTES:
                raise RuntimeError("GitHub release archive exceeds the unpacked size limit.")
            target.parent.mkdir(parents=True, exist_ok=True)
            source = bundle.extractfile(member)
            if source is None:
                raise RuntimeError("GitHub release contains an unreadable file.")
            with source, target.open("wb") as output:
                shutil.copyfileobj(source, output, length=1024 * 1024)
            target.chmod(0o755 if member.mode & 0o111 else 0o644)
            extracted += 1
        if len(roots) != 1 or extracted == 0:
            raise RuntimeError("GitHub release archive has an unexpected layout.")
    return destination


def _validate_source(source: Path, tag: str | None = None) -> str:
    required = (
        source / "pyproject.toml",
        source / "trmxai" / "cli.py",
        source / "tests" / "test_trmxai.py",
    )
    if not all(path.is_file() for path in required):
        raise RuntimeError("GitHub release is missing required project or test files.")
    metadata = tomllib.loads((source / "pyproject.toml").read_text(encoding="utf-8"))
    version = metadata.get("project", {}).get("version")
    package_version = re.search(
        r"""__version__\s*=\s*["']([^"']+)["']""",
        (source / "trmxai" / "__init__.py").read_text(encoding="utf-8"),
    )
    if not isinstance(version, str) or not package_version or package_version.group(1) != version:
        raise RuntimeError("Release package metadata and Python version do not match.")
    if tag is not None and _version_tuple(version) != _version_tuple(tag):
        raise RuntimeError("GitHub release tag and package version do not match.")
    if not (source / "install-termux.sh").is_file():
        raise RuntimeError("Release is missing the Termux installer.")
    return version


def _run_release_tests(source: Path, home: Path) -> None:
    env = {
        "PATH": os.environ.get("PATH", ""),
        "HOME": str(home),
        "PYTHONPATH": str(source),
        "TRMXAI_HOME": str(home / ".trmxai-test-state"),
    }
    commands = (
        [sys.executable, "-m", "compileall", "-q", "trmxai", "tests"],
        [sys.executable, "-m", "unittest", "discover", "-s", "tests", "-v"],
    )
    for command in commands:
        try:
            result = subprocess.run(
                command,
                cwd=source,
                env=env,
                capture_output=True,
                text=True,
                timeout=300,
                check=False,
            )
        except subprocess.TimeoutExpired:
            raise RuntimeError("Downloaded release tests timed out; update was not applied.") from None
        if result.returncode:
            details = (result.stdout + result.stderr)[-4000:]
            raise RuntimeError(f"Downloaded release tests failed; update was not applied.\n{details}")


def _native_termux_install(source: Path, target: Path) -> tuple[bool, Path | None]:
    prefix = os.environ.get("PREFIX", "")
    install_root = os.environ.get("TRMXAI_INSTALL_ROOT", "")
    try:
        proot = "proot" in Path("/proc/version").read_text(encoding="utf-8", errors="ignore").lower()
    except OSError:
        proot = False
    expected_prefix = re.fullmatch(r"/data/(?:data|user/0)/[^/]+/files/usr", os.path.realpath(prefix))
    if not (
        sys.platform == "android"
        and expected_prefix
        and not proot
        and install_root
        and Path(install_root).resolve() == target.resolve()
        and (Path(prefix) / "bin" / "termux-info").is_file()
    ):
        return False, None
    env = {
        "PATH": os.environ.get("PATH", ""),
        "HOME": os.environ.get("HOME", ""),
        "PREFIX": prefix,
    }
    try:
        result = subprocess.run(
            ["sh", str(source / "install-termux.sh")],
            cwd=source,
            env=env,
            capture_output=True,
            text=True,
            timeout=300,
            check=False,
        )
    except subprocess.TimeoutExpired:
        raise RuntimeError("Termux installer timed out; current installation was not replaced.") from None
    if result.returncode:
        details = (result.stdout + result.stderr)[-3000:]
        raise RuntimeError(f"Termux release installation failed; current version was preserved.\n{details}")
    backup_prefix = "Previous installation retained at "
    backup = next(
        (Path(line[len(backup_prefix):]) for line in result.stdout.splitlines() if line.startswith(backup_prefix)),
        None,
    )
    return True, backup


def update_from_source(source: Path, target: Path) -> tuple[Path, Path | None]:
    source = source.expanduser().resolve(strict=True)
    target = target.expanduser().absolute()
    if target.is_symlink() or not target.is_dir():
        raise ValueError(f"Update target must be an existing, real installation directory: {target}")
    if (target / ".git").exists():
        raise ValueError(f"Refusing to update a source checkout: {target}")
    try:
        version = _validate_source(source)
    except (OSError, RuntimeError, tomllib.TOMLDecodeError) as exc:
        raise ValueError(f"Not a validated TRMX release source: {exc}") from exc
    if _version_tuple(version) <= _version_tuple(__version__):
        raise ValueError("Update source must be a newer stable release.")
    with tempfile.TemporaryDirectory(prefix=".trmxai-update-check-", dir=target.parent) as temp:
        _run_release_tests(source, Path(temp))
    is_termux, termux_backup = _native_termux_install(source, target)
    if is_termux:
        return target, termux_backup
    installed, backup = update_release(source, target)
    return installed, backup


def update_from_github(target: Path) -> tuple[Path, Path | None, str] | None:
    target = target.expanduser().absolute()
    if target.is_symlink() or not target.is_dir():
        raise ValueError(f"Update target must be an existing, real installation directory: {target}")
    if (target / ".git").exists():
        raise ValueError(f"Refusing to update a source checkout: {target}")

    raw, _ = _request_bytes(API_URL, "application/vnd.github+json", limit=1_000_000)
    try:
        release: dict[str, Any] = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise RuntimeError("GitHub returned invalid release metadata.") from None
    tag = release.get("tag_name")
    archive_url = release.get("tarball_url")
    if release.get("draft") or release.get("prerelease") or not isinstance(tag, str):
        raise RuntimeError("GitHub did not return a stable release.")
    if not isinstance(archive_url, str):
        raise RuntimeError("GitHub release has no source archive.")
    newest = _version_tuple(tag)
    current = _version_tuple(__version__)
    if newest == current:
        return None
    if newest < current:
        raise RuntimeError("The published release is older than this installation.")

    archive, _ = _request_bytes(archive_url, "application/vnd.github+json", limit=MAX_ARCHIVE_BYTES)
    with tempfile.TemporaryDirectory(prefix=".trmxai-update-", dir=target.parent) as temp:
        temporary = Path(temp)
        source = _extract_archive(archive, temporary / "source")
        _validate_source(source, tag)
        installed, backup = update_from_source(source, target)
    return installed, backup, tag
