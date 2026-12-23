"""Local SQLite full-text project index; source content never leaves the device."""

from __future__ import annotations

import hashlib
import re
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from .config import ensure_home
from .projects import IGNORED


TEXT_SUFFIXES = {
    ".c", ".cfg", ".css", ".csv", ".go", ".h", ".html", ".java", ".js", ".json",
    ".jsx", ".kt", ".md", ".mjs", ".py", ".rb", ".rs", ".sh", ".sql", ".toml",
    ".ts", ".tsx", ".txt", ".xml", ".yaml", ".yml",
}
SECRET_NAMES = re.compile(r"(?i)(?:^\.env(?:\..*)?$|secret|credential|private.?key|id_rsa|\.pem$|\.key$)")
SECRET_CONTENT = re.compile(
    r"(?i)-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----|"
    r"\b(?:api[_-]?key|secret|password|token)\s*[:=]\s*['\"][^'\"]{8,}['\"]"
)


def _db_path() -> Path:
    return ensure_home() / "project-memory.sqlite3"


@contextmanager
def _connect():
    connection = sqlite3.connect(_db_path())
    try:
        connection.execute(
            "CREATE VIRTUAL TABLE IF NOT EXISTS chunks USING fts5(project, path, digest UNINDEXED, content)"
        )
        _db_path().chmod(0o600)
        with connection:
            yield connection
    finally:
        connection.close()


def _eligible(path: Path, root: Path) -> bool:
    relative = path.relative_to(root)
    if any(part in IGNORED for part in relative.parts):
        return False
    if SECRET_NAMES.search(path.name) or path.suffix.lower() not in TEXT_SUFFIXES:
        return False
    try:
        if path.stat().st_size > 1_000_000:
            return False
        data = path.read_bytes()
    except OSError:
        return False
    if b"\0" in data:
        return False
    return not SECRET_CONTENT.search(data.decode("utf-8", errors="ignore"))


def index_project(path: Path, *, max_files: int = 20_000) -> dict[str, Any]:
    root = path.expanduser().resolve(strict=True)
    if not root.is_dir():
        raise NotADirectoryError(root)
    indexed = 0
    skipped = 0
    chunk_count = 0
    with _connect() as connection:
        connection.execute("DELETE FROM chunks WHERE project = ?", (str(root),))
        for item in root.rglob("*"):
            if item.is_symlink():
                skipped += 1
                continue
            if not item.is_file():
                continue
            if not _eligible(item, root):
                skipped += 1
                continue
            if indexed >= max_files:
                break
            try:
                content = item.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError):
                skipped += 1
                continue
            digest = hashlib.sha256(content.encode()).hexdigest()
            normalized = content.replace("\r\n", "\n")
            chunks = [normalized[start : start + 2400] for start in range(0, len(normalized), 2000)]
            for chunk in chunks:
                if chunk.strip():
                    connection.execute(
                        "INSERT INTO chunks(project,path,digest,content) VALUES (?,?,?,?)",
                        (str(root), str(item.relative_to(root)), digest, chunk),
                    )
                    chunk_count += 1
            indexed += 1
    return {"project": str(root), "files_indexed": indexed, "chunks_indexed": chunk_count, "files_skipped": skipped}


def search_project(path: Path, query: str, *, limit: int = 8) -> list[dict[str, Any]]:
    root = path.expanduser().resolve(strict=True)
    terms = re.findall(r"[\w.-]+", query, flags=re.UNICODE)
    if not terms:
        return []
    expression = " AND ".join('"' + term.replace('"', '""') + '"' for term in terms[:20])
    with _connect() as connection:
        rows = connection.execute(
            "SELECT path, content, bm25(chunks) AS rank FROM chunks "
            "WHERE project = ? AND chunks MATCH ? ORDER BY rank LIMIT ?",
            (str(root), expression, max(1, min(limit, 50))),
        ).fetchall()
    return [
        {"path": row[0], "excerpt": row[1][:1200], "rank": row[2]}
        for row in rows
    ]


def forget_project(path: Path) -> bool:
    root = path.expanduser().resolve(strict=True)
    with _connect() as connection:
        cursor = connection.execute("DELETE FROM chunks WHERE project = ?", (str(root),))
    return cursor.rowcount > 0
