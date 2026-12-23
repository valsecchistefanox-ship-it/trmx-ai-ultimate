"""Command-line entry point."""

from __future__ import annotations

import argparse
import getpass
import json
import math
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

from . import __version__
from . import agents, budget, config, memory, orchestrator, plugins, projects, providers, release_update, router, scheduler, security, team
from .installer import install_release, rollback_release, uninstall_release


TERMUX_PREFIX_PATTERN = re.compile(r"^/data/(?:data|user/0)/[^/]+/files/usr$")


MODELS: list[dict[str, Any]] = [
    {"id": "ollama-configured", "name": "User-configured Ollama model", "provider": "ollama", "access": "local", "available": False, "capabilities": ["coding"], "quality": 0, "context": 0},
]


def _json(data: Any) -> None:
    print(json.dumps(data, indent=2, ensure_ascii=False))


def detect_environment(
    *,
    prefix: str | None = None,
    proot: bool | None = None,
    termux_info_available: bool | None = None,
    android: bool | None = None,
    machine: str | None = None,
) -> dict[str, Any]:
    prefix = os.environ.get("PREFIX", "") if prefix is None else prefix
    machine = platform.machine() if machine is None else machine
    if proot is None:
        try:
            proot = "proot" in Path("/proc/version").read_text(encoding="utf-8", errors="ignore").lower()
        except OSError:
            proot = False
    if termux_info_available is None:
        termux_info_available = bool(shutil.which("termux-info")) or (
            bool(prefix) and (Path(prefix) / "bin" / "termux-info").is_file()
        )
    if android is None:
        android = sys.platform == "android" or "ANDROID_ROOT" in os.environ
    resolved_prefix = os.path.realpath(prefix) if prefix else ""
    native_termux = bool(
        android
        and not proot
        and machine in {"aarch64", "arm64"}
        and TERMUX_PREFIX_PATTERN.fullmatch(resolved_prefix)
        and termux_info_available
    )
    environment = (
        "termux-native"
        if native_termux
        else "android-proot"
        if android and proot
        else "android"
        if android
        else "linux-proot"
        if proot
        else "linux"
    )
    return {
        "environment": environment,
        "android": bool(android),
        "proot": bool(proot),
        "termux_native": native_termux,
        "termux_info_available": bool(termux_info_available),
        "termux_prefix": resolved_prefix or None,
        "architecture": machine,
    }


def _doctor() -> dict[str, Any]:
    installed = agents.detect_agents()
    settings = config.load_config()
    runtime = detect_environment()
    return {
        "version": __version__,
        "platform": platform.platform(),
        "architecture": platform.machine(),
        "python": platform.python_version(),
        **runtime,
        "proot_indicators": runtime["proot"],
        "termux_filesystem_accessible": Path("/data/data/com.termux/files/usr").exists(),
        "dependencies": {
            "python": True,
            "git": shutil.which("git") is not None,
            "node": shutil.which("node") is not None,
            "npm": shutil.which("npm") is not None,
            "bun": shutil.which("bun") is not None,
        },
        "agents": [item for item in installed if item["installed"]],
        "configured_models": len(settings["models"]),
        "configured_provider_keys": [item["id"] for item in providers.list_providers() if providers.has_key(item["id"])],
        "provider_connections": "not tested",
        "paid_api_calls": "none by diagnostics",
        "usage": budget.usage_report(),
        "state_directory": str(config.home_dir()),
    }


def _run_test_suite() -> int:
    project = Path(__file__).resolve().parents[1]
    tests = project / "tests"
    if not (tests / "test_trmxai.py").is_file():
        raise FileNotFoundError("Bundled tests are unavailable in this installation.")
    with tempfile.TemporaryDirectory(prefix="trmxai-tests-") as directory:
        home = Path(directory)
        env = {
            "PATH": os.environ.get("PATH", ""),
            "HOME": str(home),
            "PYTHONPATH": str(project),
            "TRMXAI_HOME": str(home / "state"),
        }
        result = subprocess.run(
            [sys.executable, "-m", "unittest", "discover", "-s", str(tests), "-v"],
            cwd=project,
            env=env,
            check=False,
        )
    return result.returncode


def _default_install_target() -> str:
    return os.environ.get("TRMXAI_INSTALL_ROOT", "/root/trmx-ai-ultimate")


def _menu() -> int:
    options = [
        ("AI AGENTS", lambda: _json(agents.detect_agents())),
        ("API / PROVIDERS", lambda: _json(providers.list_providers())),
        ("MODEL CATALOG", lambda: _json(config.load_config()["models"])),
        ("AUTO AI ROUTER", lambda: _json({"modes": router.MODES, "note": "No network requests are made by routing."})),
        ("MULTI-AGENT TEAM", lambda: _json(team.list_tasks())),
        ("PROJECT MANAGER", lambda: print("Use: trmxai project <path>")),
        ("PROJECT INTELLIGENCE", lambda: print("Use: trmxai memory index|search|forget <project> ...")),
        ("CODE REVIEW", lambda: print("Use: trmxai review <path>")),
        ("SECURITY CENTER", lambda: print("Use: trmxai security <path>")),
        ("BACKUP & RESTORE", lambda: print("Use: trmxai backup <path> | trmxai restore <backup> <destination>")),
        ("BUDGET & USAGE", lambda: _json(budget.usage_report())),
        ("SCHEDULER", lambda: _json(scheduler.list_schedules(due_only=True))),
        ("PLUGINS", lambda: _json(plugins.list_plugins())),
        ("UPDATE / ROLLBACK", lambda: print("Use: trmxai update [--source <local-release>], rollback, or uninstall --confirm")),
        ("DIAGNOSTICS", lambda: _json(_doctor())),
        ("LOGS", lambda: print((config.home_dir() / "trmxai.log").read_text(encoding="utf-8") if (config.home_dir() / "trmxai.log").exists() else "No logs.")),
        ("EXIT", lambda: None),
    ]
    while True:
        print("\nTRMX AI ULTIMATE")
        for number, (label, _) in enumerate(options, 1):
            print(f"{number:2}. {label}")
        try:
            choice = input("Select: ").strip()
        except EOFError:
            return 0
        if choice.lower() in {"q", "quit", "exit"} or choice == str(len(options)):
            return 0
        if choice.isdigit() and 1 <= int(choice) < len(options):
            options[int(choice) - 1][1]()
        else:
            print("Invalid selection.")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="trmxai", description="Local-first AI command center")
    parser.add_argument("--version", action="version", version=__version__)
    subs = parser.add_subparsers(dest="command")
    subs.add_parser("menu")
    agents_parser = subs.add_parser("agents")
    agents_parser.add_argument("action", choices=("list", "run"), nargs="?", default="list")
    agents_parser.add_argument("name", nargs="?")
    agents_parser.add_argument("prompt", nargs="*")
    agents_parser.add_argument("--cwd", default=".")
    agents_parser.add_argument("--confirm-external", action="store_true")
    agents_parser.add_argument("--confirm-paid", action="store_true")
    agents_parser.add_argument("--confirm-unknown-cost", action="store_true")
    agents_parser.add_argument("--timeout", type=int, default=300)
    subs.add_parser("doctor")
    models_parser = subs.add_parser("models")
    models_parser.add_argument("action", choices=("list", "add", "remove", "discover"), nargs="?", default="list")
    models_parser.add_argument("model_id", nargs="?")
    models_parser.add_argument("provider_id", nargs="?")
    models_parser.add_argument("access", choices=("free", "premium", "local"), nargs="?")
    models_parser.add_argument("name", nargs="?")
    models_parser.add_argument("--capability", action="append", default=[])
    models_parser.add_argument("--quality", type=int, default=0)
    models_parser.add_argument("--context", type=int, default=0)
    models_parser.add_argument("--api-model")
    models_parser.add_argument("--input-price-per-million", type=float)
    models_parser.add_argument("--output-price-per-million", type=float)
    models_parser.add_argument("--confirm-network", action="store_true")
    providers_parser = subs.add_parser("providers")
    providers_parser.add_argument("action", choices=("list", "set-endpoint"), nargs="?", default="list")
    providers_parser.add_argument("provider", nargs="?")
    providers_parser.add_argument("endpoint", nargs="?")
    subs.add_parser("free")
    subs.add_parser("premium")
    router_parser = subs.add_parser("router")
    router_parser.add_argument("task", nargs="?", default="coding")
    router_parser.add_argument("--mode", choices=router.MODES)
    router_parser.add_argument("--allow-paid", action="store_true")
    api = subs.add_parser("api")
    api.add_argument("action", choices=("list", "add", "remove", "test", "discover", "chat"))
    api.add_argument("subject", nargs="?")
    api.add_argument("value", nargs="*")
    api.add_argument("--confirm-network", action="store_true")
    api.add_argument("--confirm-data", action="store_true")
    api.add_argument("--confirm-paid", action="store_true")
    api.add_argument("--confirm-unknown-cost", action="store_true")
    team_parser = subs.add_parser("team")
    team_parser.add_argument("action", choices=("create", "list", "complete", "run"))
    team_parser.add_argument("value", nargs="*")
    team_parser.add_argument("--agent", action="append", default=[])
    team_parser.add_argument("--cwd", default=".")
    team_parser.add_argument("--confirm-external", action="store_true")
    team_parser.add_argument("--confirm-paid", action="store_true")
    team_parser.add_argument("--confirm-unknown-cost", action="store_true")
    team_parser.add_argument("--timeout", type=int, default=300)
    project = subs.add_parser("project")
    project.add_argument("path", nargs="?", default=".")
    review = subs.add_parser("review")
    review.add_argument("path", nargs="?", default=".")
    sec = subs.add_parser("security")
    sec.add_argument("path", nargs="?", default=".")
    sec.add_argument("--dependency-audit", action="store_true")
    sec.add_argument("--confirm-network", action="store_true")
    backup = subs.add_parser("backup")
    backup.add_argument("path", nargs="?", default=".")
    restore = subs.add_parser("restore")
    restore.add_argument("backup")
    restore.add_argument("destination")
    cfg = subs.add_parser("config")
    cfg.add_argument("action", choices=("show", "set-mode", "set-safe-mode"))
    cfg.add_argument("value", nargs="?")
    logs = subs.add_parser("logs")
    install = subs.add_parser("install")
    install.add_argument("--target")
    update = subs.add_parser("update")
    update.add_argument("--source")
    update.add_argument("--target", default=_default_install_target())
    rollback = subs.add_parser("rollback")
    rollback.add_argument("--target", default=_default_install_target())
    uninstall = subs.add_parser("uninstall")
    uninstall.add_argument("--target", default=_default_install_target())
    uninstall.add_argument("--confirm", action="store_true")
    budget_parser = subs.add_parser("budget")
    budget_parser.add_argument("action", choices=("show", "set"), nargs="?", default="show")
    budget_parser.add_argument("--daily", type=float)
    budget_parser.add_argument("--monthly", type=float)
    budget_parser.add_argument("--unknown-calls-daily", type=int)
    subs.add_parser("usage")
    memory_parser = subs.add_parser("memory")
    memory_parser.add_argument("action", choices=("index", "search", "forget"))
    memory_parser.add_argument("path")
    memory_parser.add_argument("query", nargs="*")
    schedule_parser = subs.add_parser("schedule")
    schedule_parser.add_argument("action", choices=("add", "list", "due", "remove"))
    schedule_parser.add_argument("value", nargs="*")
    plugin_parser = subs.add_parser("plugins")
    plugin_parser.add_argument("action", choices=("list", "install", "run"))
    plugin_parser.add_argument("value", nargs="*")
    plugin_parser.add_argument("--cwd", default=".")
    plugin_parser.add_argument("--approve", action="store_true")
    plugin_parser.add_argument("--timeout", type=int, default=120)
    for alias in ("aihub", "ai", "trmx"):
        subs.add_parser(alias)
    subs.add_parser("test", help="Run the bundled offline test suite")
    return parser


def _handle(args: argparse.Namespace) -> int:
    command = args.command
    if command in (None, "menu", "aihub", "ai", "trmx"):
        return _menu()
    if command == "agents":
        if args.action == "list":
            _json(agents.detect_agents())
        else:
            if not args.name or not args.prompt:
                raise ValueError("Usage: trmxai agents run <agy|copilot|gemini> <prompt> --confirm-external --confirm-paid")
            result = agents.run_plan(
                args.name,
                " ".join(args.prompt),
                Path(args.cwd),
                external_confirmed=args.confirm_external,
                paid_confirmed=args.confirm_paid,
                unknown_cost_confirmed=args.confirm_unknown_cost,
                timeout=args.timeout,
            )
            print(result["output"])
            if result["exit_code"]:
                return int(result["exit_code"])
    elif command == "doctor":
        result = _doctor()
        _json(result)
        return 0
    elif command == "test":
        return _run_test_suite()
    elif command == "models":
        settings = config.load_config()
        configured = settings["models"]
        if args.action == "list":
            _json(configured)
        elif args.action == "add":
            if not all((args.model_id, args.provider_id, args.access, args.name)):
                raise ValueError("Usage: trmxai models add <id> <provider-id> <free|premium|local> <name>")
            if not any(item["id"] == args.provider_id for item in providers.list_providers()):
                raise ValueError(f"Unknown provider: {args.provider_id}")
            if any(item.get("id") == args.model_id for item in configured):
                raise ValueError(f"Model already exists: {args.model_id}")
            if args.quality < 0 or args.context < 0:
                raise ValueError("Quality and context must be non-negative.")
            if (args.input_price_per_million is None) != (args.output_price_per_million is None):
                raise ValueError("Provide both input and output prices, or neither.")
            if any(
                price is not None and (not math.isfinite(price) or price < 0)
                for price in (args.input_price_per_million, args.output_price_per_million)
            ):
                raise ValueError("Model prices must be finite and non-negative.")
            model = {
                "id": args.model_id,
                "name": args.name,
                "provider": args.provider_id,
                "access": args.access,
                "enabled": True,
                "capabilities": sorted(set(args.capability)),
                "quality": args.quality,
                "context": args.context,
                "api_model": args.api_model or args.model_id,
                "input_price_per_million": args.input_price_per_million,
                "output_price_per_million": args.output_price_per_million,
            }
            configured.append(model)
            settings["models"] = configured
            config.save_config(settings)
            _json(model)
        elif args.action == "remove":
            if not args.model_id:
                raise ValueError("Provide a model ID to remove.")
            updated = [item for item in configured if item.get("id") != args.model_id]
            if len(updated) == len(configured):
                raise LookupError(f"Model not found: {args.model_id}")
            settings["models"] = updated
            config.save_config(settings)
            print(f"Removed {args.model_id}")
        else:
            if not args.model_id:
                raise ValueError("Provide a provider ID to discover models.")
            if not args.confirm_network:
                raise PermissionError("Model discovery makes a network request; pass --confirm-network.")
            _json(providers.discover_models(args.model_id))
    elif command == "providers":
        if args.action == "list":
            _json(providers.list_providers())
        else:
            if not args.provider or not args.endpoint:
                raise ValueError("Usage: trmxai providers set-endpoint <provider-id> <https-url>")
            providers.set_endpoint(args.provider, args.endpoint)
            print(f"Endpoint set for {args.provider}; it has not been tested.")
    elif command in ("free", "premium"):
        settings = config.load_config()
        settings["mode"] = "free-first" if command == "free" else "premium-on-demand"
        config.save_config(settings)
        print(f"Mode set to {settings['mode']}; paid calls still require explicit user consent.")
    elif command == "router":
        current = config.load_config()
        selected_mode = args.mode or current["mode"]
        _json(router.route(args.task, current["models"] or MODELS, selected_mode, allow_paid=args.allow_paid))
    elif command == "api":
        if args.action == "list":
            _json([{"id": item["id"], "name": item["name"], "configured": providers.has_key(item["id"])} for item in providers.list_providers()])
        elif args.action == "add":
            if not args.subject:
                raise ValueError("Provider ID is required.")
            secret = getpass.getpass("API key (input hidden): ")
            providers.store_key(args.subject, secret)
            print(f"Credential stored encrypted for {args.subject}; value was not displayed.")
        elif args.action == "remove":
            if not args.subject:
                raise ValueError("Provider ID is required.")
            print("Credential removed." if providers.remove_key(args.subject) else "No credential stored.")
        elif args.action in {"test", "discover"}:
            if not args.subject or not args.confirm_network:
                raise PermissionError("Provider test/model discovery requires a provider and --confirm-network.")
            if args.action == "test":
                _json(providers.test_connection(args.subject))
            else:
                _json(providers.discover_models(args.subject))
        else:
            if not args.subject or not args.value or not args.confirm_network or not args.confirm_data:
                raise PermissionError("API chat requires model ID, prompt, --confirm-network and --confirm-data.")
            settings = config.load_config()
            model = next((item for item in settings["models"] if item.get("id") == args.subject), None)
            if model is None or not model.get("enabled", False):
                raise LookupError(f"Enabled model profile not found: {args.subject}")
            prompt = " ".join(args.value)
            input_tokens = budget.estimate_tokens(prompt)
            reservation = budget.reserve_call(
                model,
                input_tokens,
                paid_confirmed=args.confirm_paid,
                unknown_cost_confirmed=args.confirm_unknown_cost,
            )
            try:
                response = providers.chat(model["provider"], model.get("api_model", model["id"]), prompt)
            except Exception:
                budget.finish_call(reservation["id"], model, input_tokens, 0, failed=True)
                raise
            except KeyboardInterrupt:
                budget.finish_call(reservation["id"], model, input_tokens, 0, failed=True)
                raise
            used_input = response["input_tokens"] or input_tokens
            used_output = response["output_tokens"] or budget.estimate_tokens(response["text"])
            budget.finish_call(
                reservation["id"],
                model,
                used_input,
                used_output,
                failed=False,
            )
            print(response["text"])
    elif command == "team":
        if args.action == "list":
            _json(team.list_tasks())
        elif args.action == "run":
            if not args.value or not args.agent:
                raise ValueError("Usage: trmxai team run <task-id> --agent <agy|copilot|gemini> [--agent ...]")
            _json(
                orchestrator.run_task(
                    args.value[0],
                    args.agent,
                    external_confirmed=args.confirm_external,
                    paid_confirmed=args.confirm_paid,
                    unknown_cost_confirmed=args.confirm_unknown_cost,
                    cwd=Path(args.cwd),
                    timeout=args.timeout,
                )
            )
        elif args.action == "create":
            if not args.value:
                raise ValueError("Provide a task description and optional roles.")
            record = team.create_task(" ".join(args.value), ["ARCHITECT", "DEVELOPER", "REVIEWER", "TESTER"])
            _json(record)
        else:
            if len(args.value) < 2:
                raise ValueError("Provide task ID and evidence.")
            _json(team.complete_task(args.value[0], " ".join(args.value[1:])))
    elif command == "project":
        _json(projects.inspect_project(Path(args.path)))
    elif command == "review":
        _json(security.review_diff(Path(args.path)))
    elif command == "security":
        result = {"findings": security.scan_project(Path(args.path)), "dependencies": security.dependency_inventory(Path(args.path))}
        if args.dependency_audit:
            result["npm_audit"] = security.run_npm_audit(Path(args.path), network_confirmed=args.confirm_network)
        _json(result)
    elif command == "backup":
        print(projects.create_backup(Path(args.path)))
    elif command == "restore":
        print(projects.restore_backup(Path(args.backup), Path(args.destination)))
    elif command == "config":
        settings = config.load_config()
        if args.action == "show":
            _json(settings)
        elif args.action == "set-mode":
            if args.value not in router.MODES:
                raise ValueError(f"Mode must be one of: {', '.join(router.MODES)}")
            settings["mode"] = args.value
            config.save_config(settings)
        else:
            settings["safe_mode"] = args.value != "off"
            config.save_config(settings)
        if args.action != "show":
            print("Configuration updated.")
    elif command == "logs":
        log_path = config.home_dir() / "trmxai.log"
        print(log_path.read_text(encoding="utf-8") if log_path.exists() else "No logs.")
    elif command == "install":
        if not args.target:
            raise ValueError("Provide an explicit --target installation path.")
        source = Path(__file__).resolve().parents[1]
        print(install_release(source, Path(args.target)))
    elif command == "update":
        if args.source:
            target, backup = release_update.update_from_source(Path(args.source), Path(args.target))
            print(f"Updated {target}" + (f"; previous release retained at {backup}" if backup else ""))
        else:
            result = release_update.update_from_github(Path(args.target))
            if result is None:
                print(f"Already running the latest stable release ({__version__}).")
            else:
                target, backup, tag = result
                print(f"Updated to {tag} at {target}" + (f"; previous release retained at {backup}" if backup else ""))
    elif command == "rollback":
        target, backup = rollback_release(Path(args.target))
        print(f"Rolled back {target}" + (f"; previous release retained at {backup}" if backup else ""))
    elif command == "uninstall":
        archived = uninstall_release(Path(args.target), confirmed=args.confirm)
        print(f"Installation moved to {archived}; configuration and API credentials were kept.")
    elif command == "budget":
        if args.action == "show":
            _json(budget.usage_report())
        else:
            current = config.load_config()["budget"]
            budget.set_limits(
                args.daily if args.daily is not None else float(current["daily"]),
                args.monthly if args.monthly is not None else float(current["monthly"]),
                args.unknown_calls_daily if args.unknown_calls_daily is not None else int(current["unknown_calls_daily"]),
            )
            _json(budget.usage_report())
    elif command == "usage":
        _json(budget.usage_report())
    elif command == "memory":
        if args.action == "index":
            _json(memory.index_project(Path(args.path)))
        elif args.action == "forget":
            print("Memory removed." if memory.forget_project(Path(args.path)) else "No indexed memory found.")
        else:
            if not args.query:
                raise ValueError("Provide search terms.")
            _json(memory.search_project(Path(args.path), " ".join(args.query)))
    elif command == "schedule":
        if args.action == "list":
            _json(scheduler.list_schedules())
        elif args.action == "due":
            _json(scheduler.list_schedules(due_only=True))
        elif args.action == "add":
            if len(args.value) < 2:
                raise ValueError("Usage: trmxai schedule add <ISO-8601-time-with-timezone> <description>")
            _json(scheduler.add_schedule(args.value[0], " ".join(args.value[1:])))
        else:
            if not args.value:
                raise ValueError("Provide a schedule ID.")
            print("Reminder removed." if scheduler.remove_schedule(args.value[0]) else "Reminder not found.")
    elif command == "plugins":
        if args.action == "list":
            _json(plugins.list_plugins())
        elif args.action == "install":
            if len(args.value) != 1:
                raise ValueError("Provide a local plugin directory.")
            print(plugins.install_local_plugin(Path(args.value[0])))
        else:
            if not args.value:
                raise ValueError("Provide a plugin ID.")
            output = plugins.run_plugin(
                args.value[0],
                args.value[1:],
                Path(args.cwd),
                approved=args.approve,
                timeout=args.timeout,
            )
            print(output)
    else:
        raise ValueError(f"Unsupported command: {command}")
    config.append_log(f"command={command} result=completed")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return _handle(args)
    except (OSError, RuntimeError, ValueError, LookupError, PermissionError, subprocess.TimeoutExpired) as exc:
        print(f"trmxai: error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
