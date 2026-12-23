import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch
from threading import Thread
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO

import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from trmxai import agents, budget, cli, config, installer, memory, orchestrator, plugins, projects, providers, release_update, router, scheduler, security, team


class ConfigTests(unittest.TestCase):
    def test_config_persists_restrictive_permissions(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {"TRMXAI_HOME": directory}):
            saved = config.save_config({"mode": "local-only"})
            self.assertEqual(config.load_config()["mode"], "local-only")
            self.assertEqual(saved.stat().st_mode & 0o777, 0o600)
            self.assertEqual(Path(directory).stat().st_mode & 0o777, 0o700)

    def test_old_budget_configuration_receives_new_defaults(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {"TRMXAI_HOME": directory}):
            (Path(directory) / "config.json").write_text(json.dumps({"budget": {"daily": 2.0}}))
            self.assertEqual(config.load_config()["budget"]["daily"], 2.0)
            self.assertEqual(config.load_config()["budget"]["unknown_calls_daily"], 0)


class TermuxEnvironmentTests(unittest.TestCase):
    def test_doctor_distinguishes_native_termux_from_proot(self):
        prefix = "/data/data/com.termux/files/usr"
        native = cli.detect_environment(
            prefix=prefix,
            proot=False,
            termux_info_available=True,
            android=True,
            machine="aarch64",
        )
        self.assertEqual(native["environment"], "termux-native")
        self.assertTrue(native["termux_native"])
        proot = cli.detect_environment(
            prefix=prefix,
            proot=True,
            termux_info_available=True,
            android=True,
            machine="aarch64",
        )
        self.assertEqual(proot["environment"], "android-proot")
        self.assertFalse(proot["termux_native"])

    def test_test_command_is_registered_and_isolates_state(self):
        self.assertEqual(cli.build_parser().parse_args(["test"]).command, "test")
        with patch.object(cli.subprocess, "run", return_value=subprocess.CompletedProcess([], 0)) as run:
            self.assertEqual(cli._run_test_suite(), 0)
        env = run.call_args.kwargs["env"]
        self.assertIn("TRMXAI_HOME", env)
        self.assertNotIn("OPENAI_API_KEY", env)


class CliSmokeTests(unittest.TestCase):
    def test_version_help_and_menu_startup(self):
        output = StringIO()
        with redirect_stdout(output):
            with self.assertRaises(SystemExit) as version:
                cli.main(["--version"])
            self.assertEqual(version.exception.code, 0)
            self.assertIn("0.3.1", output.getvalue())

            output.seek(0)
            output.truncate()
            with self.assertRaises(SystemExit) as help_result:
                cli.main(["--help"])
            self.assertEqual(help_result.exception.code, 0)
            self.assertIn("usage:", output.getvalue().lower())

            output.seek(0)
            output.truncate()
            with patch("builtins.input", side_effect=EOFError):
                self.assertEqual(cli.main([]), 0)
            self.assertIn("TRMX AI ULTIMATE", output.getvalue())

    def test_user_input_error_returns_cli_error_status(self):
        with tempfile.TemporaryDirectory() as directory:
            error = StringIO()
            with redirect_stderr(error):
                self.assertEqual(cli.main(["memory", "search", directory]), 2)
            self.assertIn("trmxai: error: Provide search terms.", error.getvalue())


class RouterTests(unittest.TestCase):
    def setUp(self):
        self.models = [
            {"id": "local", "access": "local", "available": True, "capabilities": ["coding"], "quality": 1},
            {"id": "paid", "access": "premium", "available": True, "capabilities": ["coding"], "quality": 100},
            {"id": "unknown", "access": "unknown", "available": True, "quality": 500},
        ]

    def test_free_first_never_selects_paid_or_unknown(self):
        self.assertEqual(router.route("coding", self.models, "free-first")["id"], "local")

    def test_premium_requires_explicit_consent(self):
        with self.assertRaises(LookupError):
            router.route("coding", [self.models[1]], "premium-on-demand")
        self.assertEqual(router.route("coding", [self.models[1]], "premium-on-demand", allow_paid=True)["id"], "paid")

    def test_local_only_never_falls_back_to_cloud(self):
        self.assertEqual(router.route("coding", self.models, "local-only")["id"], "local")


class ModelCliTests(unittest.TestCase):
    def test_model_add_and_router_recommendation(self):
        with tempfile.TemporaryDirectory() as directory:
            env = {**os.environ, "TRMXAI_HOME": directory, "PYTHONPATH": str(ROOT)}
            added = subprocess.run(
                [
                    sys.executable, "-m", "trmxai.cli", "models", "add",
                    "test-local", "ollama", "local", "Test local model", "--capability", "coding",
                ],
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(added.returncode, 0, added.stderr)
            routed = subprocess.run(
                [sys.executable, "-m", "trmxai.cli", "router", "coding", "--mode", "local-only"],
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(routed.returncode, 0, routed.stderr)
            self.assertEqual(json.loads(routed.stdout)["id"], "test-local")

    def test_api_chat_requires_data_and_network_confirmation_before_call(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {"TRMXAI_HOME": directory}):
            settings = config.load_config()
            settings["models"] = [{
                "id": "test-premium",
                "provider": "openai",
                "api_model": "mock-model",
                "name": "mock",
                "enabled": True,
                "access": "premium",
                "input_price_per_million": 1.0,
                "output_price_per_million": 1.0,
            }]
            config.save_config(settings)
            budget.set_limits(1.0, 5.0)
            with patch.object(providers, "chat") as chat, redirect_stderr(StringIO()):
                self.assertEqual(cli.main(["api", "chat", "test-premium", "private prompt", "--confirm-data"]), 2)
                chat.assert_not_called()
            with patch.object(
                providers, "chat",
                return_value={"text": "mocked", "input_tokens": 2, "output_tokens": 1},
            ) as chat, redirect_stdout(StringIO()):
                self.assertEqual(
                    cli.main([
                        "api", "chat", "test-premium", "prompt",
                        "--confirm-network", "--confirm-data", "--confirm-paid",
                    ]),
                    0,
                )
                chat.assert_called_once()


class AgentTests(unittest.TestCase):
    def test_agent_detection_does_not_run_missing_tools(self):
        with patch.object(agents.shutil, "which", return_value=None):
            detected = agents.detect_agents()
        self.assertTrue(detected)
        self.assertTrue(all(not item["installed"] for item in detected))

    def test_execution_requires_approval_before_spawn(self):
        with self.assertRaises(PermissionError):
            agents.run_agent("copilot", ["--help"], Path.cwd())


class ProviderTests(unittest.TestCase):
    def test_api_key_is_encrypted_and_retrievable(self):
        if not shutil.which("node"):
            self.skipTest("Node.js is unavailable for AES-GCM fallback")
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {"TRMXAI_HOME": directory}):
            secret = "trmx-test-secret-do-not-log-123"
            providers.store_key("openai", secret)
            vault = (Path(directory) / "credentials.enc").read_text()
            self.assertNotIn(secret, vault)
            self.assertEqual(providers.read_key("openai"), secret)
            self.assertEqual((Path(directory) / "credentials.key").stat().st_mode & 0o777, 0o600)
            self.assertTrue(providers.remove_key("openai"))
            self.assertFalse(providers.has_key("openai"))

    def test_local_mock_provider_discovery_and_chat(self):
        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(b'{"data":[{"id":"mock-model"}]}')

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                self.server.received_authorization = self.headers.get("Authorization")
                self.server.received_prompt = body["messages"][0]["content"]
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(b'{"choices":[{"message":{"content":"mock response"}}],"usage":{"prompt_tokens":3,"completion_tokens":2}}')

            def log_message(self, *_):
                pass

        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {"TRMXAI_HOME": directory}):
            server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            self.addCleanup(thread.join)
            self.addCleanup(server.server_close)
            self.addCleanup(server.shutdown)
            providers.store_key("custom-openai", "mock-key-never-logged")
            providers.set_endpoint("custom-openai", f"http://127.0.0.1:{server.server_port}/v1")
            self.assertEqual(providers.test_connection("custom-openai")["models_discovered"], 1)
            result = providers.chat("custom-openai", "mock-model", "test prompt")
            self.assertEqual(result["text"], "mock response")
            self.assertEqual(server.received_authorization, "Bearer mock-key-never-logged")
            self.assertEqual(server.received_prompt, "test prompt")

    def test_insecure_non_loopback_endpoint_is_rejected(self):
        with self.assertRaises(ValueError):
            providers._validate_endpoint("http://example.invalid/v1")


class BudgetTests(unittest.TestCase):
    def test_paid_budget_confirmation_and_usage_tracking(self):
        model = {
            "id": "test-premium",
            "provider": "openai",
            "access": "premium",
            "input_price_per_million": 2.0,
            "output_price_per_million": 4.0,
        }
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {"TRMXAI_HOME": directory}):
            budget.set_limits(0.01, 1.0, 0)
            with self.assertRaises(PermissionError):
                budget.authorize_call(model, 10, paid_confirmed=False, unknown_cost_confirmed=False)
            estimate = budget.authorize_call(model, 10, paid_confirmed=True, unknown_cost_confirmed=False)
            self.assertGreater(estimate, 0)
            budget.record_usage(model, 10, 5, estimate)
            report = budget.usage_report()
            self.assertEqual(report["entries"], 1)
            self.assertGreater(float(report["daily_spend"]), 0)

    def test_unknown_price_requires_confirmation_and_daily_limit(self):
        model = {"id": "unknown", "provider": "openai", "access": "premium"}
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {"TRMXAI_HOME": directory}):
            budget.set_limits(1.0, 5.0, 1)
            with self.assertRaises(PermissionError):
                budget.authorize_call(model, 4, paid_confirmed=True, unknown_cost_confirmed=False)
            budget.authorize_call(model, 4, paid_confirmed=True, unknown_cost_confirmed=True)
            budget.record_usage(model, 4, 2, None)
            with self.assertRaises(PermissionError):
                budget.authorize_call(model, 4, paid_confirmed=True, unknown_cost_confirmed=True)

    def test_budget_reservations_prevent_parallel_overspend(self):
        model = {
            "id": "bounded",
            "provider": "openai",
            "access": "premium",
            "input_price_per_million": 1.0,
            "output_price_per_million": 1.0,
        }
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {"TRMXAI_HOME": directory}):
            budget.set_limits(0.001, 0.01)
            reservation = budget.reserve_call(model, 10, paid_confirmed=True, unknown_cost_confirmed=False)
            with self.assertRaises(PermissionError):
                budget.reserve_call(model, 10, paid_confirmed=True, unknown_cost_confirmed=False)
            budget.finish_call(reservation["id"], model, 10, 512)
            self.assertEqual(budget.usage_report()["pending_requests"], 0)

    def test_unknown_cost_reservation_counts_toward_daily_cap(self):
        model = {"id": "unknown", "provider": "openai", "access": "premium"}
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {"TRMXAI_HOME": directory}):
            budget.set_limits(1.0, 5.0, 1)
            reservation = budget.reserve_call(
                model, 4, paid_confirmed=True, unknown_cost_confirmed=True
            )
            with self.assertRaises(PermissionError):
                budget.reserve_call(model, 4, paid_confirmed=True, unknown_cost_confirmed=True)
            budget.finish_call(reservation["id"], model, 4, 0, failed=True)
            with self.assertRaises(PermissionError):
                budget.reserve_call(model, 4, paid_confirmed=True, unknown_cost_confirmed=True)


class MemoryTests(unittest.TestCase):
    def test_local_index_search_and_secret_exclusion(self):
        with tempfile.TemporaryDirectory() as base, patch.dict(os.environ, {"TRMXAI_HOME": f"{base}/state"}):
            project = Path(base) / "project"
            project.mkdir()
            (project / "README.md").write_text("The authentication workflow uses short lived sessions.")
            (project / ".env").write_text('token = "must-not-be-indexed-123456"\n')
            result = memory.index_project(project)
            self.assertEqual(result["files_indexed"], 1)
            matches = memory.search_project(project, "authentication workflow")
            self.assertEqual(matches[0]["path"], "README.md")
            self.assertNotIn("must-not-be-indexed", json.dumps(matches))
            self.assertTrue(memory.forget_project(project))
            self.assertEqual(memory.search_project(project, "authentication workflow"), [])


class ScheduleTests(unittest.TestCase):
    def test_due_reminders_are_persistent_but_not_executed(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {"TRMXAI_HOME": directory}):
            record = scheduler.add_schedule("2020-01-01T10:00:00+00:00", "Review dependencies")
            self.assertEqual(scheduler.list_schedules(due_only=True)[0]["id"], record["id"])
            self.assertTrue(scheduler.remove_schedule(record["id"]))


class PluginTests(unittest.TestCase):
    def test_local_plugin_requires_approval_to_execute(self):
        with tempfile.TemporaryDirectory() as base, patch.dict(os.environ, {"TRMXAI_HOME": f"{base}/state"}):
            source = Path(base) / "plugin-src"
            source.mkdir()
            (source / "plugin.json").write_text(json.dumps({
                "id": "hello-local", "name": "Hello", "version": "1", "entrypoint": "main.py",
            }))
            (source / "main.py").write_text("print('plugin-output')\n")
            plugins.install_local_plugin(source)
            with self.assertRaises(PermissionError):
                plugins.run_plugin("hello-local", [], Path(base))
            result = plugins.run_plugin("hello-local", [], Path(base), approved=True)
            self.assertIn("plugin-output", result)


class AgentExecutionTests(unittest.TestCase):
    def test_invalid_working_directory_does_not_leave_budget_reservation(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(
            os.environ, {"TRMXAI_HOME": directory}
        ):
            budget.set_limits(0, 0, 1)
            with patch.object(agents.shutil, "which", return_value="/usr/bin/gemini"):
                with self.assertRaises(FileNotFoundError):
                    agents.run_plan(
                        "gemini",
                        "review this",
                        Path(directory) / "missing",
                        external_confirmed=True,
                        paid_confirmed=True,
                        unknown_cost_confirmed=True,
                    )
            self.assertEqual(budget.usage_report()["pending_requests"], 0)

    def test_plan_adapter_requires_consent_and_strips_api_environment(self):
        completed = subprocess.CompletedProcess(["gemini"], 0, "plan-result", "")
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {"TRMXAI_HOME": directory, "GEMINI_API_KEY": "secret-value"}):
            budget.set_limits(0, 0, 1)
            with patch.object(agents.shutil, "which", return_value="/usr/bin/gemini"), patch.object(
                agents.subprocess, "run", return_value=completed
            ) as run:
                with self.assertRaises(PermissionError):
                    agents.run_plan("gemini", "review this", Path.cwd())
                output = agents.run_plan(
                    "gemini",
                    "review this",
                    Path.cwd(),
                    external_confirmed=True,
                    paid_confirmed=True,
                    unknown_cost_confirmed=True,
                )
        self.assertEqual(output["output"], "plan-result")
        self.assertNotIn("GEMINI_API_KEY", run.call_args.kwargs["env"])


class OrchestratorTests(unittest.TestCase):
    def test_sequential_handoffs_record_local_output_evidence(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {"TRMXAI_HOME": directory}):
            task = team.create_task("Review a sample change", ["ARCHITECT", "REVIEWER"])
            budget.set_limits(0, 0, 2)
            with patch.object(
                orchestrator.agents,
                "run_plan",
                side_effect=[
                    {"agent": "gemini", "exit_code": 0, "output": "architecture plan"},
                    {"agent": "copilot", "exit_code": 0, "output": "independent review"},
                ],
            ):
                result = orchestrator.run_task(
                    task["id"],
                    ["gemini", "copilot"],
                    external_confirmed=True,
                    paid_confirmed=True,
                    unknown_cost_confirmed=True,
                    cwd=Path(directory),
                )
            self.assertEqual(result["status"], "completed")
            self.assertEqual(len(result["evidence"]), 2)
            self.assertIn("independent review", Path(result["evidence"][1]["output_path"]).read_text())


class ProjectTests(unittest.TestCase):
    def test_inspection_and_backup_restore(self):
        with tempfile.TemporaryDirectory() as base, patch.dict(os.environ, {"TRMXAI_HOME": f"{base}/state"}):
            source = Path(base) / "project"
            source.mkdir()
            (source / "package.json").write_text("{}")
            details = projects.inspect_project(source)
            self.assertTrue(details["framework_indicators"]["node"])
            backup = projects.create_backup(source)
            target = Path(base) / "restored"
            projects.restore_backup(backup, target)
            self.assertEqual((target / "package.json").read_text(), "{}")
            with self.assertRaises(FileExistsError):
                projects.restore_backup(backup, target)

    def test_restore_rejects_unmanaged_directory(self):
        with tempfile.TemporaryDirectory() as base:
            source = Path(base) / "bad"
            target = Path(base) / "restore"
            source.mkdir()
            with self.assertRaises(ValueError):
                projects.restore_backup(source, target)


class SecurityTests(unittest.TestCase):
    def test_secret_scanner_finds_fixture_without_exposing_value(self):
        with tempfile.TemporaryDirectory() as directory:
            project = Path(directory)
            (project / "settings.txt").write_text('api_key = "example-test-value-123456"\n')
            findings = security.scan_project(project)
            self.assertTrue(any(item["kind"] == "credential-assignment" for item in findings))
            self.assertNotIn("example-test-value", json.dumps(findings))

    def test_dependency_audit_needs_network_consent(self):
        with tempfile.TemporaryDirectory() as directory:
            project = Path(directory)
            (project / "package.json").write_text('{"dependencies":{"left-pad":"1.0.0"}}')
            (project / "package-lock.json").write_text("{}")
            with self.assertRaises(PermissionError):
                security.run_npm_audit(project)
            with patch.object(
                security.subprocess,
                "run",
                return_value=subprocess.CompletedProcess(
                    ["npm", "audit"], 0, '{"metadata":{"vulnerabilities":{"total":0},"dependencies":{"total":1}}}', ""
                ),
            ) as run:
                report = security.run_npm_audit(project, network_confirmed=True)
            self.assertEqual(report["vulnerabilities"]["total"], 0)
            self.assertEqual(run.call_args.args[0][:2], ["npm", "audit"])


class TeamTests(unittest.TestCase):
    def test_task_completion_requires_evidence(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {"TRMXAI_HOME": directory}):
            task = team.create_task("test workflow", ["TESTER"])
            with self.assertRaises(ValueError):
                team.complete_task(task["id"], " ")
            complete = team.complete_task(task["id"], "unit test output: passed")
            self.assertEqual(complete["status"], "completed")


class InstallerTests(unittest.TestCase):
    def test_install_creates_launcher_and_refuses_overwrite(self):
        source = ROOT
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "release"
            installer.install_release(source, target)
            self.assertTrue((target / "bin" / "trmxai").stat().st_mode & 0o111)
            self.assertTrue((target / "bin" / "aihub").is_symlink())
            version = subprocess.run(
                [str(target / "bin" / "trmxai"), "--version"],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(version.returncode, 0)
            self.assertEqual(version.stdout.strip(), "0.3.1")
            global_bin = Path(directory) / "global-bin"
            global_bin.mkdir()
            global_command = global_bin / "trmxai"
            global_command.symlink_to(target / "bin" / "trmxai")
            linked_version = subprocess.run(
                [str(global_command), "--version"],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(linked_version.returncode, 0, linked_version.stderr)
            self.assertEqual(linked_version.stdout.strip(), "0.3.1")
            menu = subprocess.run(
                [str(target / "bin" / "aihub")],
                input="q\n",
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(menu.returncode, 0)
            self.assertIn("TRMX AI ULTIMATE", menu.stdout)
            updated, backup = installer.update_release(source, target)
            self.assertEqual(updated, target)
            self.assertTrue((backup / "trmxai" / "cli.py").is_file())
            self.assertTrue((target / "bin" / "trmxai").is_file())
            rolled_back, current_backup = installer.rollback_release(target)
            self.assertEqual(rolled_back, target)
            self.assertTrue((current_backup / "trmxai" / "cli.py").is_file())
            with self.assertRaises(FileExistsError):
                installer.install_release(source, target)

    def test_uninstall_requires_confirmation_and_can_be_rolled_back(self):
        source = ROOT
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "release"
            installer.install_release(source, target)
            with self.assertRaises(PermissionError):
                installer.uninstall_release(target)
            archived = installer.uninstall_release(target, confirmed=True)
            self.assertFalse(target.exists())
            self.assertTrue((archived / "trmxai" / "cli.py").is_file())
            restored, previous = installer.rollback_release(target)
            self.assertEqual(restored, target)
            self.assertIsNone(previous)
            self.assertTrue((target / "trmxai" / "cli.py").is_file())


class TermuxLauncherTests(unittest.TestCase):
    def test_launcher_is_valid_shell_and_uses_native_termux_command(self):
        launcher = ROOT / "termux" / "aihub"
        shell = shutil.which("sh")
        self.assertIsNotNone(shell)
        result = subprocess.run([shell, "-n", str(launcher)], check=False)
        self.assertEqual(result.returncode, 0)
        content = launcher.read_text()
        self.assertIn('"$PREFIX/bin/trmxai"', content)
        self.assertNotIn("proot-distro", content)


class TermuxInstallerTests(unittest.TestCase):
    def _run_installer(self, prefix, source=ROOT):
        shell = shutil.which("sh")
        env = {
            **os.environ,
            "TRMXAI_TEST_MODE": "1",
            "TRMXAI_TEST_PREFIX": str(prefix),
        }
        return subprocess.run(
            [shell, str(source / "install-termux.sh")],
            cwd=source,
            env=env,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )

    def _make_prefix(self, path):
        (path / "bin").mkdir(parents=True)
        (path / "bin" / "sh").symlink_to(shutil.which("sh"))

    def test_isolated_termux_install_and_repeated_run_are_safe(self):
        with tempfile.TemporaryDirectory() as directory:
            prefix = Path(directory) / "prefix"
            self._make_prefix(prefix)
            first = self._run_installer(prefix)
            self.assertEqual(first.returncode, 0, first.stderr)
            app = prefix / "opt" / "trmx-ai-ultimate"
            self.assertTrue((app / "trmxai" / "cli.py").is_file())
            command = prefix / "bin" / "trmxai"
            self.assertTrue(command.is_symlink())
            launched = subprocess.run(
                [str(command), "--version"], capture_output=True, text=True, check=False
            )
            self.assertEqual(launched.returncode, 0, launched.stderr)
            self.assertEqual(launched.stdout.strip(), "0.3.1")
            second = self._run_installer(prefix)
            self.assertEqual(second.returncode, 0, second.stderr)
            self.assertIn("already installed", second.stdout)
            self.assertEqual(list((prefix / "opt").glob("trmx-ai-ultimate.backup-*")), [])

    def test_upgrade_retains_previous_termux_install(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            prefix = base / "prefix"
            self._make_prefix(prefix)
            first = self._run_installer(prefix)
            self.assertEqual(first.returncode, 0, first.stderr)
            source = base / "release"

            def ignore(path, names):
                return {name for name in names if name in {".git", ".backup", "bin", "__pycache__"}}

            shutil.copytree(ROOT, source, ignore=ignore)
            (source / "trmxai" / "__init__.py").write_text('"""TRMX AI ULTIMATE."""\n\n__version__ = "0.3.2"\n')
            metadata = (source / "pyproject.toml").read_text()
            (source / "pyproject.toml").write_text(metadata.replace('version = "0.3.1"', 'version = "0.3.2"'))
            updated = self._run_installer(prefix, source)
            self.assertEqual(updated.returncode, 0, updated.stderr)
            self.assertIn("Previous installation retained", updated.stdout)
            self.assertEqual(
                subprocess.run([str(prefix / "bin" / "trmxai"), "--version"], capture_output=True, text=True).stdout.strip(),
                "0.3.2",
            )
            self.assertEqual(len(list((prefix / "opt").glob("trmx-ai-ultimate.backup-*"))), 1)

    def test_reinstall_repairs_a_tampered_managed_install_and_keeps_backup(self):
        with tempfile.TemporaryDirectory() as directory:
            prefix = Path(directory) / "prefix"
            self._make_prefix(prefix)
            installed = self._run_installer(prefix)
            self.assertEqual(installed.returncode, 0, installed.stderr)
            app = prefix / "opt" / "trmx-ai-ultimate"
            (app / "trmxai" / "cli.py").write_text("tampered\n")
            repaired = self._run_installer(prefix)
            self.assertEqual(repaired.returncode, 0, repaired.stderr)
            self.assertIn("Previous installation retained", repaired.stdout)
            self.assertIn("Command-line entry point", (app / "trmxai" / "cli.py").read_text())
            self.assertEqual(len(list((prefix / "opt").glob("trmx-ai-ultimate.backup-*"))), 1)

    def test_unknown_command_is_not_overwritten(self):
        with tempfile.TemporaryDirectory() as directory:
            prefix = Path(directory) / "prefix"
            self._make_prefix(prefix)
            command = prefix / "bin" / "trmxai"
            command.write_text("custom command\n")
            result = self._run_installer(prefix)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("was not changed", result.stderr)
            self.assertEqual(command.read_text(), "custom command\n")
            self.assertFalse((prefix / "opt" / "trmx-ai-ultimate").exists())

    def test_native_installer_refuses_missing_termux_prefix_without_mutation(self):
        env = {**os.environ, "PREFIX": "", "TRMXAI_TEST_MODE": "0"}
        result = subprocess.run(
            [shutil.which("sh"), str(ROOT / "install-termux.sh")],
            cwd=ROOT,
            env=env,
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("native Termux", result.stderr)


class ReleaseUpdateTests(unittest.TestCase):
    def test_update_does_not_replace_install_when_release_tests_fail(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "installed"
            installer.install_release(ROOT, target)
            with patch.object(release_update, "__version__", "0.2.0"), patch.object(
                release_update, "_run_release_tests", side_effect=RuntimeError("test failure")
            ):
                with self.assertRaisesRegex(RuntimeError, "test failure"):
                    release_update.update_from_source(ROOT, target)
            version = subprocess.run(
                [str(target / "bin" / "trmxai"), "--version"],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(version.stdout.strip(), "0.3.1")
            self.assertEqual(list(Path(directory).glob("installed.backup-*")), [])

    def test_github_release_update_tests_and_backs_up_before_activation(self):
        from io import BytesIO
        import tarfile

        archive = BytesIO()
        with tarfile.open(fileobj=archive, mode="w:gz") as bundle:
            for name in (
                "pyproject.toml", "README.md", "INSTALL.md", "CHANGELOG.md",
                "install-termux.sh", "trmxai", "tests", "docs", "termux",
            ):
                path = ROOT / name
                paths = [path] if path.is_file() else sorted(path.rglob("*"))
                for item in paths:
                    if not item.is_file() or "__pycache__" in item.parts or ".git" in item.parts:
                        continue
                    relative = item.relative_to(ROOT).as_posix()
                    bundle.add(item, arcname=f"release-root/{relative}", recursive=False)
        metadata = json.dumps({
            "tag_name": "v0.3.1",
            "tarball_url": "https://api.github.com/repos/valsecchistefanox-ship-it/trmx-ai-ultimate/tarball/v0.3.1",
            "draft": False,
            "prerelease": False,
        }).encode()
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "installed"
            installer.install_release(ROOT, target)
            with patch.object(release_update, "__version__", "0.2.0"), patch.object(
                release_update, "_request_bytes", side_effect=[(metadata, release_update.API_URL), (archive.getvalue(), "https://codeload.github.com/release.tar.gz")]
            ) as request, patch.object(release_update, "_run_release_tests") as run_tests:
                result = release_update.update_from_github(target)
            self.assertIsNotNone(result)
            self.assertEqual(result[0], target)
            self.assertTrue(result[1].is_dir())
            self.assertEqual(result[2], "v0.3.1")
            run_tests.assert_called_once()
            self.assertEqual(request.call_count, 2)

    def test_release_archive_rejects_path_traversal(self):
        from io import BytesIO
        import tarfile

        archive = BytesIO()
        with tarfile.open(fileobj=archive, mode="w:gz") as bundle:
            member = tarfile.TarInfo("release/../outside")
            member.size = 1
            bundle.addfile(member, BytesIO(b"x"))
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaisesRegex(RuntimeError, "unsafe archive path"):
                release_update._extract_archive(archive.getvalue(), Path(directory) / "source")


if __name__ == "__main__":
    unittest.main()
