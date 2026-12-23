"""Command-line entry point."""

from __future__ import annotations

import argparse
import getpass
import json
import os
import platform
import shutil
import sys
from pathlib import Path
from typing import Any

from . import __version__
from . import agents, config, projects, providers, router, security, team
from .installer import install_release, update_release


MODELS: list[dict[str, Any]] = [
    {"id": "ollama-configured", "name": "User-configured Ollama model", "provider": "ollama", "access": "local", "available": False, "capabilities": ["coding"], "quality": 0, "context": 0},
]


def _json(data: Any) -> None:
    print(json.dumps(data, indent=2, ensure_ascii=False))


def _doctor() -> dict[str, Any]:
    installed = agents.detect_agents()
    return {
        "version": __version__,
        "platform": platform.platform(),
        "architecture": platform.machine(),
        "python": platform.python_version(),
        "proot_indicators": Path("/proc/self/mountinfo").exists() and "proot" in Path("/proc/version").read_text(errors="ignore").lower(),
        "termux_filesystem_accessible": Path("/data/data/com.termux/files/usr").exists(),
        "dependencies": {"python": True, "git": shutil.which("git") is not None},
        "agents_installed": [item["command"] for item in installed if item["installed"]],
        "provider_connections": "not tested",
        "paid_api_calls": "none",
        "state_directory": str(config.home_dir()),
    }


def _menu() -> int:
    options = [
        ("AI AGENTS", lambda: _json(agents.detect_agents())),
        ("API / PROVIDERS", lambda: _json(providers.list_providers())),
        ("MODEL CATALOG", lambda: _json(config.load_config()["models"])),
        ("AUTO AI ROUTER", lambda: _json({"modes": router.MODES, "note": "No network requests are made by routing."})),
        ("MULTI-AGENT TEAM", lambda: _json(team.list_tasks())),
        ("PROJECT MANAGER", lambda: print("Use: trmxai project <path>")),
        ("CODE REVIEW", lambda: print("Use: trmxai review <path>")),
        ("SECURITY CENTER", lambda: print("Use: trmxai security <path>")),
        ("DIAGNOSTICS", lambda: _json(_doctor())),
        ("EXIT", lambda: None),
    ]
    while True:
        print("\nTRMX AI ULTIMATE")
        for number, (label, _) in enumerate(options, 1):
            print(f"{number:2}. {label}")
        choice = input("Select: ").strip()
        if choice == str(len(options)):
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
    subs.add_parser("agents")
    subs.add_parser("doctor")
    models_parser = subs.add_parser("models")
    models_parser.add_argument("action", choices=("list", "add", "remove"), nargs="?", default="list")
    models_parser.add_argument("model_id", nargs="?")
    models_parser.add_argument("provider_id", nargs="?")
    models_parser.add_argument("access", choices=("free", "premium", "local"), nargs="?")
    models_parser.add_argument("name", nargs="?")
    models_parser.add_argument("--capability", action="append", default=[])
    models_parser.add_argument("--quality", type=int, default=0)
    models_parser.add_argument("--context", type=int, default=0)
    subs.add_parser("providers")
    subs.add_parser("free")
    subs.add_parser("premium")
    router_parser = subs.add_parser("router")
    router_parser.add_argument("task", nargs="?", default="coding")
    router_parser.add_argument("--mode", choices=router.MODES)
    router_parser.add_argument("--allow-paid", action="store_true")
    api = subs.add_parser("api")
    api.add_argument("action", choices=("list", "add", "remove", "test"))
    api.add_argument("provider", nargs="?")
    team_parser = subs.add_parser("team")
    team_parser.add_argument("action", choices=("create", "list", "complete"))
    team_parser.add_argument("value", nargs="*")
    project = subs.add_parser("project")
    project.add_argument("path", nargs="?", default=".")
    review = subs.add_parser("review")
    review.add_argument("path", nargs="?", default=".")
    sec = subs.add_parser("security")
    sec.add_argument("path", nargs="?", default=".")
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
    update.add_argument("--target", default="/root/trmx-ai-ultimate")
    for alias in ("aihub", "ai", "trmx"):
        subs.add_parser(alias)
    return parser


def _handle(args: argparse.Namespace) -> int:
    command = args.command
    if command in (None, "menu", "aihub", "ai", "trmx"):
        return _menu()
    if command == "agents":
        _json(agents.detect_agents())
    elif command == "doctor":
        result = _doctor()
        _json(result)
        return 0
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
            model = {
                "id": args.model_id,
                "name": args.name,
                "provider": args.provider_id,
                "access": args.access,
                "enabled": True,
                "capabilities": sorted(set(args.capability)),
                "quality": args.quality,
                "context": args.context,
            }
            configured.append(model)
            settings["models"] = configured
            config.save_config(settings)
            _json(model)
        else:
            if not args.model_id:
                raise ValueError("Provide a model ID to remove.")
            updated = [item for item in configured if item.get("id") != args.model_id]
            if len(updated) == len(configured):
                raise LookupError(f"Model not found: {args.model_id}")
            settings["models"] = updated
            config.save_config(settings)
            print(f"Removed {args.model_id}")
    elif command == "providers":
        _json(providers.list_providers())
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
            if not args.provider:
                raise ValueError("Provider ID is required.")
            secret = getpass.getpass("API key (input hidden): ")
            providers.store_key(args.provider, secret)
            print(f"Credential stored encrypted for {args.provider}; value was not displayed.")
        elif args.action == "remove":
            if not args.provider:
                raise ValueError("Provider ID is required.")
            print("Credential removed." if providers.remove_key(args.provider) else "No credential stored.")
        else:
            raise RuntimeError("Connection tests are not enabled in this release; no network request was made.")
    elif command == "team":
        if args.action == "list":
            _json(team.list_tasks())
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
        _json(security.scan_project(Path(args.path)))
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
        if not args.source:
            raise ValueError("Provide a locally validated release source with --source.")
        target, backup = update_release(Path(args.source), Path(args.target))
        print(f"Updated {target}; previous release retained at {backup}")
    else:
        raise ValueError(f"Unsupported command: {command}")
    config.append_log(f"command={command} result=completed")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return _handle(args)
    except (OSError, RuntimeError, ValueError, LookupError, PermissionError) as exc:
        print(f"trmxai: error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
