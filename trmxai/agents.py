"""Detection and explicit, opt-in execution of installed AI command-line tools."""

from __future__ import annotations

import os
import shutil
import subprocess
from dataclasses import asdict, dataclass
from pathlib import Path

from . import budget

PLAN_COMMANDS = {
    "agy": lambda prompt: ["agy", "--print", prompt, "--mode", "plan"],
    "copilot": lambda prompt: ["copilot", "--prompt", prompt, "--mode", "plan"],
    "gemini": lambda prompt: ["gemini", "--prompt", prompt, "--approval-mode", "plan"],
}


@dataclass(frozen=True)
class Agent:
    name: str
    command: str
    category: str
    note: str


AGENTS = (
    Agent("OpenCode", "opencode", "coding-cli", "Detected locally; installation/authentication are not inferred."),
    Agent("Antigravity CLI", "agy", "coding-cli", "Detected locally; installation/authentication are not inferred."),
    Agent("GitHub Copilot CLI", "copilot", "coding-cli", "Detected locally; installation/authentication are not inferred."),
    Agent("Gemini CLI", "gemini", "coding-cli", "Detected locally; installation/authentication are not inferred."),
    Agent("Claude Code", "claude", "coding-cli", "Detected locally; installation/authentication are not inferred."),
    Agent("Codex CLI", "codex", "coding-cli", "Detected locally; installation/authentication are not inferred."),
    Agent("Aider", "aider", "coding-cli", "Detected locally; installation/authentication are not inferred."),
    Agent("Cline", "cline", "coding-cli", "Detected locally; installation/authentication are not inferred."),
    Agent("Kiro CLI", "kiro", "coding-cli", "Detected locally; installation/authentication are not inferred."),
    Agent("Ollama", "ollama", "local-provider", "Binary detection does not prove a running server or model."),
    Agent("LM Studio CLI", "lms", "local-provider", "Binary detection does not prove a running server or model."),
)


def detect_agents() -> list[dict[str, str | bool]]:
    found = []
    for agent in AGENTS:
        executable = shutil.which(agent.command)
        version = "not queried"
        if executable:
            try:
                result = subprocess.run(
                    [executable, "--version"],
                    capture_output=True,
                    text=True,
                    timeout=3,
                    check=False,
                    env={"PATH": os.environ.get("PATH", ""), "HOME": os.environ.get("HOME", "")},
                )
                output = (result.stdout or result.stderr).strip().splitlines()
                if output:
                    version = output[0][:160]
            except (OSError, subprocess.TimeoutExpired):
                version = "version check unavailable"
        found.append({**asdict(agent), "installed": bool(executable), "path": executable or "", "version": version})
    return found


def run_agent(command: str, args: list[str], cwd: Path, *, approved: bool = False, timeout: int = 120) -> str:
    if not approved:
        raise PermissionError("Agent execution can modify files or use paid accounts; pass --approve explicitly.")
    agent = next((item for item in AGENTS if item.command == command), None)
    executable = shutil.which(command)
    if agent is None or executable is None:
        raise FileNotFoundError(f"Supported installed agent not found: {command}")
    working_directory = cwd.resolve(strict=True)
    if not working_directory.is_dir():
        raise NotADirectoryError(working_directory)
    safe_env = {
        "PATH": os.environ.get("PATH", ""),
        "HOME": os.environ.get("HOME", ""),
        "TERM": os.environ.get("TERM", "dumb"),
        "LANG": os.environ.get("LANG", "C.UTF-8"),
    }
    result = subprocess.run(
        [executable, *args],
        cwd=working_directory,
        capture_output=True,
        text=True,
        timeout=max(1, min(timeout, 3600)),
        check=False,
        env=safe_env,
    )
    return f"exit={result.returncode}\n{result.stdout}{result.stderr}"


def run_plan(
    command: str,
    prompt: str,
    cwd: Path,
    *,
    external_confirmed: bool = False,
    paid_confirmed: bool = False,
    unknown_cost_confirmed: bool = False,
    timeout: int = 300,
) -> dict[str, str | int]:
    if command not in PLAN_COMMANDS:
        raise ValueError(f"No verified non-interactive plan adapter for {command}.")
    if not external_confirmed:
        raise PermissionError("This prompt sends project context to an external provider; pass --confirm-external.")
    if not paid_confirmed:
        raise PermissionError("CLI use may consume a paid subscription or quota; pass --confirm-paid.")
    if not prompt.strip():
        raise ValueError("Prompt cannot be empty.")
    executable = shutil.which(command)
    if not executable:
        raise FileNotFoundError(f"Agent is not installed: {command}")
    usage_model = {"id": command, "provider": command, "access": "premium"}
    input_tokens = budget.estimate_tokens(prompt)
    reservation = budget.reserve_call(
        usage_model,
        input_tokens,
        paid_confirmed=True,
        unknown_cost_confirmed=unknown_cost_confirmed,
    )
    workdir = cwd.expanduser().resolve(strict=True)
    if not workdir.is_dir():
        raise NotADirectoryError(workdir)
    args = PLAN_COMMANDS[command](prompt)
    args[0] = executable
    environment = {
        "PATH": os.environ.get("PATH", ""),
        "HOME": os.environ.get("HOME", ""),
        "TERM": os.environ.get("TERM", "dumb"),
        "LANG": os.environ.get("LANG", "C.UTF-8"),
    }
    try:
        result = subprocess.run(
            args,
            cwd=workdir,
            env=environment,
            capture_output=True,
            text=True,
            timeout=max(1, min(timeout, 1800)),
            check=False,
        )
    except subprocess.TimeoutExpired:
        budget.finish_call(reservation["id"], usage_model, input_tokens, 0, failed=True)
        raise TimeoutError(f"{command} did not finish within {timeout} seconds.") from None
    except KeyboardInterrupt:
        budget.finish_call(reservation["id"], usage_model, input_tokens, 0, failed=True)
        raise
    except OSError:
        budget.cancel_reservation(reservation["id"])
        raise
    output = (result.stdout + result.stderr).strip()
    budget.finish_call(
        reservation["id"],
        usage_model,
        input_tokens,
        budget.estimate_tokens(output) if output else 0,
        failed=result.returncode != 0,
    )
    if not output:
        raise RuntimeError(f"{command} exited {result.returncode} without output.")
    return {"agent": command, "exit_code": result.returncode, "output": output[:200_000]}
