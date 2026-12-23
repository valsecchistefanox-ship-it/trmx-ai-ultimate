import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from trmxai import agents, config, installer, projects, providers, router, security, team


class ConfigTests(unittest.TestCase):
    def test_config_persists_restrictive_permissions(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {"TRMXAI_HOME": directory}):
            saved = config.save_config({"mode": "local-only"})
            self.assertEqual(config.load_config()["mode"], "local-only")
            self.assertEqual(saved.stat().st_mode & 0o777, 0o600)
            self.assertEqual(Path(directory).stat().st_mode & 0o777, 0o700)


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
            self.assertTrue(providers.remove_key("openai"))
            self.assertFalse(providers.has_key("openai"))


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
            self.assertEqual(version.stdout.strip(), "0.1.0")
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
            self.assertEqual(linked_version.stdout.strip(), "0.1.0")
            menu = subprocess.run(
                [str(target / "bin" / "aihub")],
                input="10\n",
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
            with self.assertRaises(FileExistsError):
                installer.install_release(source, target)


class TermuxLauncherTests(unittest.TestCase):
    def test_launcher_is_valid_shell_and_targets_ubuntu_release(self):
        launcher = ROOT / "termux" / "aihub"
        shell = shutil.which("sh")
        self.assertIsNotNone(shell)
        result = subprocess.run([shell, "-n", str(launcher)], check=False)
        self.assertEqual(result.returncode, 0)
        content = launcher.read_text()
        self.assertIn("proot-distro login ubuntu --", content)
        self.assertIn("/root/trmx-ai-ultimate/bin/aihub", content)


if __name__ == "__main__":
    unittest.main()
