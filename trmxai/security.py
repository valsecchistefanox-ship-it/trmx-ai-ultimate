"""Offline, best-effort checks; findings require human review."""

from __future__ import annotations

import re
import stat
from pathlib import Path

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
    for item in root.rglob("*"):
        relative = item.relative_to(root)
        if any(part in IGNORED for part in relative.parts) or not item.is_file():
            continue
        try:
            if item.stat().st_mode & stat.S_IWOTH:
                findings.append({"severity": "medium", "kind": "world-writable", "path": str(relative)})
            if item.stat().st_size > 1_000_000:
                continue
            text = item.read_text(encoding="utf-8", errors="ignore")
        except OSError:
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
        pass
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
