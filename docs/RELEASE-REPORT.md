# TRMX AI ULTIMATE 0.3.0 — Release report

## Status

The native-Termux installer and update path are implemented and covered by automated isolated tests. **Native Termux installation and launch have not been tested on the actual Android device. This report does not certify on-device compatibility.**

## Environment used

- Host kernel: aarch64 Linux 6.17 in Ubuntu PRoot-Distro.
- The Termux-built Python 3.13.13 runtime reported `sys.platform == "android"`; Python 3.12.3 was also used by the installed CLI in Ubuntu PRoot.
- SQLite FTS5 and Python `fcntl.flock` were available.
- `PREFIX` was unset in the active shell; `trmxai doctor` reported `android-proot`, `termux_native: false`, `architecture: aarch64`.
- PRoot was detected by diagnostics. The installer was not run against a real Termux prefix; its missing-`PREFIX` refusal path was tested, and successful installs were exercised only in isolated fake-prefix directories.

## Implemented

- `install-termux.sh`: checks native Termux, ARM64, Python 3.11+, Android system tools, `termux-info`, file locking, and SQLite FTS5; installs only Python if it is missing; stages, smoke-tests, and verifies app files; does not overwrite unknown commands or directories; repeated unchanged installs are no-ops; upgrades retain a backup.
- Native launcher at `$PREFIX/bin/trmxai`, app files at `$PREFIX/opt/trmx-ai-ultimate`, and environment-aware install/update/rollback targets. `termux/aihub` no longer invokes Ubuntu PRoot.
- `trmxai test`, improved Termux/PRoot diagnostics, and HTTPS GitHub stable-release updates. Updates reject unsafe archive members, check release/package versions, run compile and unit tests before activation, and preserve the previous install.
- Updated 0.3.0 package metadata, README, install instructions, changelog, and provider/runtime limitations. No runtime third-party Python package is required.

## Validation actually performed

- **39 unit/integration tests passed**, including provider HTTP mocks, budgets, credential permissions, memory and secret exclusion, plugins, agent handoffs, rollback, restore, update gating, archive traversal rejection, Android/PRoot detection, isolated Termux installation, idempotency, upgrade backup, tamper repair, command-conflict preservation, and PRoot refusal.
- Test suite passed under both the Android-built Python 3.13.13 process inside PRoot and the installed CLI's Python 3.12.3 runtime.
- `compileall`, shell syntax checks, CLI `--version`/`--help`, menu, doctor, backup smoke test, and an isolated `trmxai test` run passed.
- A `py3-none-any` wheel built successfully using temporary PEP 517 build dependencies.
- GitHub release-update behavior has mocked unit coverage and was also run against the published v0.3.0 release in a temporary installation: archive download, release tests, activation, and backup retention passed. This was not an update of the actual Termux installation. Provider behavior used a local HTTP mock; no real API key, agent authentication, or paid/live provider call was used.

## Not validated on the actual device

- Running `./install-termux.sh` in native Termux, invoking `$PREFIX/bin/trmxai`, closing/reopening Termux, or reboot persistence.
- Android-native `pkg install python` recovery path, native FTS5/file-lock behavior on the target device, and Android shared-storage permissions.
- Provider connectivity, real agent authentication/responses, or any paid call.

On-device verification instructions are in [INSTALL.md](../INSTALL.md). Until those commands pass in native Termux and doctor reports `termux_native: true`, native compatibility remains unverified.
