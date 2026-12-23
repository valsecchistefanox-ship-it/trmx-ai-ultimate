"""Cost estimates, explicit paid-call gates and persistent usage accounting."""

from __future__ import annotations

import datetime as dt
import fcntl
import math
import uuid
from contextlib import contextmanager
from decimal import Decimal, InvalidOperation
from typing import Any

from .config import ensure_home, load_config, save_config


def estimate_tokens(text: str) -> int:
    return max(1, (len(text.encode("utf-8")) + 3) // 4)


def estimate_cost(
    input_tokens: int,
    output_tokens: int,
    input_price_per_million: float | None,
    output_price_per_million: float | None,
) -> Decimal | None:
    if input_price_per_million is None or output_price_per_million is None:
        return None
    try:
        input_price = Decimal(str(input_price_per_million))
        output_price = Decimal(str(output_price_per_million))
    except InvalidOperation as exc:
        raise ValueError("Model prices must be valid decimal numbers.") from exc
    if not input_price.is_finite() or not output_price.is_finite():
        raise ValueError("Model prices must be finite numbers.")
    if input_price < 0 or output_price < 0:
        raise ValueError("Model prices cannot be negative.")
    return (
        Decimal(input_tokens) * input_price + Decimal(output_tokens) * output_price
    ) / Decimal(1_000_000)


def _period_usage(entries: list[dict[str, Any]], today: dt.date) -> tuple[Decimal, Decimal, int]:
    daily = Decimal(0)
    monthly = Decimal(0)
    unknown_calls = 0
    for entry in entries:
        try:
            day = dt.date.fromisoformat(entry["date"])
        except (KeyError, ValueError):
            continue
        if day == today and entry.get("cost") is None:
            unknown_calls += 1
        if entry.get("cost") is None:
            continue
        cost = Decimal(str(entry["cost"]))
        if day == today:
            daily += cost
        if (day.year, day.month) == (today.year, today.month):
            monthly += cost
    return daily, monthly, unknown_calls


def _authorize_config(
    config: dict[str, Any],
    model: dict[str, Any],
    input_tokens: int,
    *,
    paid_confirmed: bool,
    unknown_cost_confirmed: bool,
) -> Decimal | None:
    access = model.get("access", "unknown")
    if access == "premium" and not paid_confirmed:
        raise PermissionError("Paid model call blocked; pass --confirm-paid for this request.")
    cost = estimate_cost(
        input_tokens,
        512,
        model.get("input_price_per_million"),
        model.get("output_price_per_million"),
    )
    budget = config["budget"]
    today = dt.datetime.now(dt.timezone.utc).date()
    pending = [
        {"date": item["date"], "cost": item.get("cost")}
        for item in config.get("reservations", [])
    ]
    daily, monthly, unknown_calls = _period_usage(config.get("usage", []) + pending, today)
    if cost is None and access == "premium":
        if not unknown_cost_confirmed:
            raise PermissionError("Model price is unknown; pass --confirm-unknown-cost after verifying the provider's price.")
        if int(budget.get("unknown_calls_daily", 0)) <= unknown_calls:
            raise PermissionError("Unknown-price request limit reached; set budget unknown-calls-daily explicitly.")
        return None
    cost = cost or Decimal(0)
    daily_cap = Decimal(str(budget.get("daily", 0)))
    monthly_cap = Decimal(str(budget.get("monthly", 0)))
    if access == "premium" and (daily + cost > daily_cap or monthly + cost > monthly_cap):
        raise PermissionError("Request exceeds a configured spending budget; no network request was made.")
    return cost


def authorize_call(
    model: dict[str, Any],
    input_tokens: int,
    *,
    paid_confirmed: bool,
    unknown_cost_confirmed: bool,
) -> Decimal | None:
    return _authorize_config(
        load_config(),
        model,
        input_tokens,
        paid_confirmed=paid_confirmed,
        unknown_cost_confirmed=unknown_cost_confirmed,
    )


@contextmanager
def _budget_lock():
    lock_path = ensure_home() / "budget.lock"
    with lock_path.open("a", encoding="utf-8") as lock:
        lock_path.chmod(0o600)
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(lock.fileno(), fcntl.LOCK_UN)


def _prune_stale_reservations(config: dict[str, Any]) -> None:
    now = dt.datetime.now(dt.timezone.utc)
    active = []
    for reservation in config.get("reservations", []):
        created = dt.datetime.fromisoformat(reservation["timestamp"])
        if (now - created).total_seconds() <= 86_400:
            active.append(reservation)
            continue
        config.setdefault("usage", []).append({
            "date": reservation["date"],
            "timestamp": now.isoformat(),
            "provider": reservation.get("provider"),
            "model": reservation.get("model"),
            "access": reservation.get("access"),
            "input_tokens": reservation.get("input_tokens", 0),
            "output_tokens": 0,
            "cost": None,
            "status": "stale-reservation",
        })
    config["reservations"] = active
    config["usage"] = config.get("usage", [])[-10_000:]


def reserve_call(
    model: dict[str, Any],
    input_tokens: int,
    *,
    paid_confirmed: bool,
    unknown_cost_confirmed: bool,
) -> dict[str, Any]:
    with _budget_lock():
        config = load_config()
        _prune_stale_reservations(config)
        cost = _authorize_config(
            config,
            model,
            input_tokens,
            paid_confirmed=paid_confirmed,
            unknown_cost_confirmed=unknown_cost_confirmed,
        )
        now = dt.datetime.now(dt.timezone.utc)
        reservation = {
            "id": uuid.uuid4().hex,
            "timestamp": now.isoformat(),
            "date": now.date().isoformat(),
            "provider": model.get("provider"),
            "model": model.get("id"),
            "access": model.get("access", "unknown"),
            "input_tokens": max(0, input_tokens),
            "cost": str(cost) if cost is not None else None,
        }
        config.setdefault("reservations", []).append(reservation)
        save_config(config)
        return reservation


def _usage_entry(
    model: dict[str, Any],
    input_tokens: int,
    output_tokens: int,
    cost: Decimal | None,
    *,
    status: str = "completed",
) -> dict[str, Any]:
    now = dt.datetime.now(dt.timezone.utc)
    return {
        "date": now.date().isoformat(),
        "timestamp": now.isoformat(),
        "provider": model.get("provider"),
        "model": model.get("id"),
        "access": model.get("access", "unknown"),
        "input_tokens": max(0, input_tokens),
        "output_tokens": max(0, output_tokens),
        "cost": str(cost) if cost is not None else None,
        "status": status,
    }


def finish_call(
    reservation_id: str,
    model: dict[str, Any],
    input_tokens: int,
    output_tokens: int,
    *,
    failed: bool = False,
) -> dict[str, Any]:
    with _budget_lock():
        config = load_config()
        reservations = config.get("reservations", [])
        found = next((item for item in reservations if item["id"] == reservation_id), None)
        if found is None:
            raise LookupError("Budget reservation was not found.")
        config["reservations"] = [item for item in reservations if item["id"] != reservation_id]
        cost = None if failed else estimate_cost(
            input_tokens,
            output_tokens,
            model.get("input_price_per_million"),
            model.get("output_price_per_million"),
        )
        if cost is None and model.get("access") != "premium":
            cost = Decimal(0)
        entry = _usage_entry(
            model,
            input_tokens,
            output_tokens,
            cost,
            status="failed-unknown-cost" if failed else "completed",
        )
        config.setdefault("usage", []).append(entry)
        config["usage"] = config["usage"][-10_000:]
        save_config(config)
        return entry


def cancel_reservation(reservation_id: str) -> bool:
    with _budget_lock():
        config = load_config()
        reservations = config.get("reservations", [])
        remaining = [item for item in reservations if item.get("id") != reservation_id]
        changed = len(remaining) != len(reservations)
        if changed:
            config["reservations"] = remaining
            save_config(config)
        return changed


def record_usage(
    model: dict[str, Any],
    input_tokens: int,
    output_tokens: int,
    cost: Decimal | None,
) -> dict[str, Any]:
    with _budget_lock():
        config = load_config()
        entry = _usage_entry(model, input_tokens, output_tokens, cost)
        usage = config.setdefault("usage", [])
        usage.append(entry)
        config["usage"] = usage[-10_000:]
        save_config(config)
    return entry


def usage_report() -> dict[str, Any]:
    config = load_config()
    today = dt.datetime.now(dt.timezone.utc).date()
    daily, monthly, unknown_calls = _period_usage(config.get("usage", []), today)
    budget = config["budget"]
    return {
        "currency": "USD",
        "daily_spend": str(daily),
        "monthly_spend": str(monthly),
        "unknown_cost_calls_today": unknown_calls,
        "daily_limit": budget.get("daily", 0),
        "monthly_limit": budget.get("monthly", 0),
        "unknown_calls_daily_limit": budget.get("unknown_calls_daily", 0),
        "entries": len(config.get("usage", [])),
        "pending_requests": len(config.get("reservations", [])),
    }


def set_limits(daily: float, monthly: float, unknown_calls_daily: int = 0) -> None:
    if not math.isfinite(daily) or not math.isfinite(monthly) or daily < 0 or monthly < 0 or unknown_calls_daily < 0:
        raise ValueError("Budget limits must be finite and non-negative.")
    with _budget_lock():
        config = load_config()
        config["budget"] = {
            "daily": daily,
            "monthly": monthly,
            "unknown_calls_daily": unknown_calls_daily,
        }
        save_config(config)
