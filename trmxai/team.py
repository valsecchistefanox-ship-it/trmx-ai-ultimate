"""Persistent workflow records without pretending to execute unavailable agents."""

from __future__ import annotations

import json
import time
import uuid
from typing import Any

from .config import load_config, save_config


ROLES = ("ARCHITECT", "DEVELOPER", "REVIEWER", "TESTER", "SECURITY", "DEBUGGER", "DOCUMENTATION", "OPTIMIZER")


def create_task(description: str, roles: list[str]) -> dict[str, Any]:
    clean_roles = [role.upper() for role in roles]
    invalid = [role for role in clean_roles if role not in ROLES]
    if invalid:
        raise ValueError(f"Unsupported role(s): {', '.join(invalid)}")
    if not description.strip():
        raise ValueError("Task description cannot be empty.")
    record = {
        "id": uuid.uuid4().hex,
        "description": description.strip(),
        "roles": clean_roles,
        "status": "planned",
        "created_at": time.time(),
        "evidence": [],
    }
    config = load_config()
    config["tasks"].append(record)
    save_config(config)
    return record


def list_tasks() -> list[dict[str, Any]]:
    return load_config()["tasks"]


def complete_task(task_id: str, evidence: str) -> dict[str, Any]:
    if not evidence.strip():
        raise ValueError("Completion requires verifiable evidence.")
    config = load_config()
    for task in config["tasks"]:
        if task["id"] == task_id:
            task["evidence"].append({"at": time.time(), "result": evidence.strip()})
            task["status"] = "completed"
            save_config(config)
            return task
    raise LookupError(f"Task not found: {task_id}")
