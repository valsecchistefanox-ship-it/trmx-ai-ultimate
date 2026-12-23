"""Persistent local reminders; due entries are listed, never auto-executed."""

from __future__ import annotations

import datetime as dt
import uuid
from typing import Any

from .config import load_config, save_config


def add_schedule(due: str, description: str) -> dict[str, Any]:
    try:
        due_at = dt.datetime.fromisoformat(due)
    except ValueError as exc:
        raise ValueError("Due time must be ISO-8601, for example 2026-12-24T09:00:00+01:00.") from exc
    if due_at.tzinfo is None:
        raise ValueError("Due time must include a timezone offset.")
    if not description.strip():
        raise ValueError("Reminder description cannot be empty.")
    record = {
        "id": uuid.uuid4().hex,
        "due": due_at.astimezone(dt.timezone.utc).isoformat(),
        "description": description.strip(),
        "status": "pending",
    }
    config = load_config()
    config["schedules"].append(record)
    save_config(config)
    return record


def list_schedules(*, due_only: bool = False) -> list[dict[str, Any]]:
    now = dt.datetime.now(dt.timezone.utc)
    records = load_config()["schedules"]
    if due_only:
        return [
            item
            for item in records
            if item.get("status") == "pending" and dt.datetime.fromisoformat(item["due"]) <= now
        ]
    return records


def remove_schedule(schedule_id: str) -> bool:
    config = load_config()
    remaining = [item for item in config["schedules"] if item.get("id") != schedule_id]
    removed = len(remaining) != len(config["schedules"])
    if removed:
        config["schedules"] = remaining
        save_config(config)
    return removed
