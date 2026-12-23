# Repository guidance

## Project shape

- This is a Python 3.11+ local-first CLI for native Termux/Android ARM64. The core package uses the standard library; `pyproject.toml` declares no runtime dependencies.
- The executable entry point is `trmxai.cli:main`, registered by the `trmxai` script in `pyproject.toml`.
- `trmxai/cli.py` owns argparse definitions and command dispatch. Feature modules are thin, direct implementations rather than framework-based services:
  - `config.py`: defaults and private local state in `TRMXAI_HOME`
  - `providers.py` / `router.py`: provider protocols and model selection
  - `budget.py`: reservations and spend limits
  - `agents.py` / `orchestrator.py` / `team.py`: external agent execution and sequential handoffs
  - `memory.py`: SQLite FTS5 project indexing
  - `projects.py` / `security.py`: project inspection, backups, and secret/dependency checks
  - `plugins.py` / `scheduler.py`: explicitly approved local plugins and persistent reminders
  - `installer.py` / `release_update.py`: staging, backups, rollback, and verified GitHub releases
- `trmxai test` runs the bundled suite with an isolated temporary `TRMXAI_HOME` and strips provider API-key variables.
- Installed state is separate from the source checkout: private data goes under `~/.local/share/trmxai` by default, with `TRMXAI_HOME` available for testing and redirection.

## Build, test, and lint

The repository has no separate lint or test framework configuration. Use the documented Python and shell checks:

```sh
# Bundled offline suite
python3 -m unittest discover -s tests -v

# Run one test class or test method
python3 -m unittest -v tests.test_trmxai.ConfigTests.test_config_persists_restrictive_permissions

# Compile Python sources
python3 -m compileall -q trmxai tests

# Run the CLI's diagnostics from the checkout
PYTHONPATH=. python3 -m trmxai.cli doctor

# Validate the shell installer syntax
sh -n install-termux.sh
```

Tests are `unittest` cases in `tests/test_trmxai.py`. Keep network calls and live credentials out of tests: patch provider/agent/subprocess operations or use the local HTTP fixture already used there. Use `tempfile.TemporaryDirectory()` and `patch.dict(os.environ, {"TRMXAI_HOME": directory})` for stateful tests.

## Conventions and invariants

- Preserve the explicit-consent model. Network, external agent, project-data sharing, paid, and local-plugin actions require the relevant confirmation argument or raises `PermissionError`; do not silently add fallback behavior.
- State-changing writes must remain atomic and private: configuration and credentials use temporary files, `os.replace`, and restrictive modes (`0700` directories, `0600` files). Do not log API keys or unredacted provider responses.
- Provider endpoints are allowlisted: HTTPS is required, while HTTP is permitted only for localhost/loopback. Cross-origin redirects are rejected. Credential storage has no plaintext fallback.
- `TRMXAI_HOME` is the only supported test/state override. New persistent data should live under `ensure_home()`/`home_dir()` rather than beside source or in global application directories.
- CLI output is JSON for structured command results and plain text only for simple status messages. Preserve existing argparse subcommands and aliases.
- SQLite FTS5 is a runtime requirement for project memory. File locking (`fcntl`) is also required for budget reservations and multi-agent task coordination.
- Project indexing must continue excluding obvious credential names and secret-bearing text, and it must skip symlinks and oversized/binary files.
- Agent detection must not imply authentication or availability. External plan execution strips API-key environment variables and reserves budget usage before launch.
- Release changes must keep `trmxai/__init__.py` and `pyproject.toml` versions synchronized, stage and test sources before activation, and retain rollback paths. The installer must remain native-Termux-specific and must not replace unrecognized launchers or directories.
- Native Termux behavior must be verified on a real Android device; ordinary Linux tests do not establish Termux compatibility.
