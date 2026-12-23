"""Deterministic model selection; never initiates paid requests."""

from __future__ import annotations

from typing import Any


MODES = ("free-first", "best-quality", "premium-on-demand", "local-only", "manual")


def route(task: str, models: list[dict[str, Any]], mode: str = "free-first", *, allow_paid: bool = False) -> dict[str, Any]:
    if mode not in MODES:
        raise ValueError(f"Unsupported router mode: {mode}")
    if mode == "manual":
        raise ValueError("Manual mode requires an explicit model selection.")
    candidates = []
    for model in models:
        if not model.get("enabled", model.get("available", False)):
            continue
        access = model.get("access", "unknown")
        if access not in {"free", "local", "premium"}:
            continue
        if mode == "local-only" and access != "local":
            continue
        if mode == "free-first" and access not in {"free", "local"}:
            continue
        if access == "premium" and not allow_paid:
            continue
        capabilities = set(model.get("capabilities", []))
        task_score = 3 if task.lower() in capabilities else 0
        score = task_score + int(model.get("quality", 0)) + int(model.get("context", 0)) // 10000
        if mode == "free-first":
            score += 100 if access in {"free", "local"} else 0
        candidates.append((score, model))
    if not candidates:
        raise LookupError("No available model matches this mode; no paid fallback was attempted.")
    return max(candidates, key=lambda row: row[0])[1]
