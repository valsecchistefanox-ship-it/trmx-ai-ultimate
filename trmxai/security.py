"""Offline, best-effort checks; findings require human review."""

from __future__ import annotations

import json
import os
import re
import stat
import subprocess
import tomllib
from pathlib import Path
from typing import Any

from .projects import IGNORED, git_diff


SECRET_PATTERNS = (
    ("private-key", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----")),
    ("credential-assignment", re.compile(r"(?i)\b(?:api[_-]?key|secret|password|token)\s*[:=]\s*['\"][^'\"]{8,}['\"]")),
)
DANGEROUS_PATTERNS = (
    ("destructive-shell", re.compile(r"\brm\s+-[^\n]*r[^\n]*f\b")),
    ("privileged-shell", re.compile(r"\bsudo\s+")),
    ("remote-pipe-to-shell", re.compile(r"\b(?:curl|wget)\b[^\n|]*\|\s*(?:sh|bash)\b")),
)


def scan_project(path: Path) -> list[dict[str, str]]:
    root = path.expanduser().resolve(strict=True)
    findings: list[dict[str, str]] = []
    checked = 0
    for item in root.rglob("*"):
        relative = item.relative_to(root)
        if item.is_symlink() or any(part in IGNORED for part in relative.parts) or not item.is_file():
            continue
        checked += 1
        if checked > 20_000:
            findings.append({"severity": "info", "kind": "scan-truncated", "path": str(relative)})
            break
        try:
            if item.stat().st_mode & stat.S_IWOTH:
                findings.append({"severity": "medium", "kind": "world-writable", "path": str(relative)})
            if item.stat().st_size > 1_000_000:
                continue
            text = item.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            findings.append({"severity": "info", "kind": "unreadable-file", "path": str(relative)})
            continue
        for line_number, line in enumerate(text.splitlines(), start=1):
            for kind, pattern in SECRET_PATTERNS:
                if pattern.search(line):
                    findings.append({"severity": "high", "kind": kind, "path": f"{relative}:{line_number}"})
    try:
        diff = git_diff(root)
        for line_number, line in enumerate(diff.splitlines(), start=1):
            if not line.startswith("+") or line.startswith("+++"):
                continue
            for kind, pattern in DANGEROUS_PATTERNS:
                if pattern.search(line):
                    findings.append({"severity": "review", "kind": kind, "path": f"git-diff:{line_number}"})
    except (RuntimeError, OSError):
        findings.append({"severity": "info", "kind": "git-diff-unavailable", "path": str(root)})
    return findings


def review_diff(path: Path) -> dict[str, object]:
    diff = git_diff(path)
    findings = []
    for line_number, line in enumerate(diff.splitlines(), start=1):
        if line.startswith("+") and not line.startswith("+++"):
            for kind, pattern in (*SECRET_PATTERNS, *DANGEROUS_PATTERNS):
                if pattern.search(line):
                    findings.append({"kind": kind, "line": line_number})
    return {"changed": bool(diff), "lines": len(diff.splitlines()), "findings": findings, "diff": diff}


def dependency_inventory(path: Path) -> dict[str, Any]:
    root = path.expanduser().resolve(strict=True)
    if not root.is_dir():
        raise NotADirectoryError(root)
    files = []
    package_count = 0
    package_json = root / "package.json"
    if package_json.is_file():
        data = json.loads(package_json.read_text(encoding="utf-8"))
        package_count += len(data.get("dependencies", {})) + len(data.get("devDependencies", {}))
        files.append("package.json")
    pyproject = root / "pyproject.toml"
    if pyproject.is_file():
        data = tomllib.loads(pyproject.read_text(encoding="utf-8"))
        package_count += len(data.get("project", {}).get("dependencies", []))
        files.append("pyproject.toml")
    requirements = root / "requirements.txt"
    if requirements.is_file():
        package_count += sum(
            1 for line in requirements.read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.lstrip().startswith("#")
        )
        files.append("requirements.txt")
    lockfiles = [
        name for name in (
            "package-lock.json", "npm-shrinkwrap.json", "bun.lock", "bun.lockb",
            "pnpm-lock.yaml", "yarn.lock", "uv.lock", "poetry.lock",
        )
        if (root / name).is_file()
    ]
    return {
        "manifests": files,
        "lockfiles": lockfiles,
        "declared_dependency_entries": package_count,
        "vulnerability_audit": "not run; network audit requires explicit consent",
    }


def run_npm_audit(path: Path, *, network_confirmed: bool = False, timeout: int = 120) -> dict[str, Any]:
    if not network_confirmed:
        raise PermissionError("npm audit sends dependency metadata to the registry; pass --confirm-network.")
    root = path.expanduser().resolve(strict=True)
    if not (root / "package.json").is_file():
        raise ValueError("No package.json found for npm audit.")
    if not any((root / name).is_file() for name in ("package-lock.json", "npm-shrinkwrap.json")):
        raise ValueError("npm audit requires package-lock.json or npm-shrinkwrap.json; none was found.")
    try:
        result = subprocess.run(
            ["npm", "audit", "--json", "--no-fund", "--no-progress"],
            cwd=root,
            capture_output=True,
            text=True,
            timeout=max(1, min(timeout, 600)),
            check=False,
            env={"PATH": os.environ.get("PATH", ""), "HOME": os.environ.get("HOME", "")},
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise RuntimeError(f"npm audit failed: {exc.__class__.__name__}") from exc
    try:
        data = json.loads(result.stdout)
    except json.JSONDecodeError:
        raise RuntimeError("npm audit returned non-JSON output; output was suppressed.") from None
    metadata = data.get("metadata", {}).get("vulnerabilities", {})
    return {
        "return_code": result.returncode,
        "vulnerabilities": metadata,
        "packages_scanned": data.get("metadata", {}).get("dependencies", {}).get("total"),
    }
