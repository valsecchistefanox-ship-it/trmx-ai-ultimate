# TRMX AI ULTIMATE

TRMX AI ULTIMATE is a local-first Python CLI for Termux on Android ARM64. It runs directly in Termux; Ubuntu, PRoot, systemd, Docker, and compiled Python packages are not required.

## Install in native Termux

Clone this public repository in the Termux app, then run its installer:

```sh
pkg install git
git clone https://github.com/valsecchistefanox-ship-it/trmx-ai-ultimate.git
cd trmx-ai-ultimate
./install-termux.sh
```

The installer checks for native Termux, ARM64, Python, file locking, and SQLite FTS5. It installs Python with `pkg` only if Python is missing. It installs the app under `$PREFIX/opt/trmx-ai-ultimate` and adds `$PREFIX/bin/trmxai`; personal settings and credentials stay under `$HOME/.local/share/trmxai`. Re-running the installer with unchanged source is a no-op. A changed installation is staged and checked before the previous app is moved to a recoverable backup.

See [INSTALL.md](INSTALL.md) for recovery, test, storage, and provider instructions. **Native Termux execution must be verified on the Android device itself**; tests run on another Linux/PRoot host do not establish native-device compatibility.

## Commands

```sh
trmxai                 # interactive menu
trmxai --version
trmxai --help
trmxai doctor
trmxai test            # bundled offline tests; no paid or live AI requests
trmxai update          # fetch official latest stable GitHub release, test, back up, update
trmxai backup .        # local backup of the current project
trmxai rollback        # restore the previous application release
```

Other commands cover provider credentials, model profiles and routing, sequential agent plans, project inspection, code review, local project memory, plugins, reminders, usage budgets, and security checks. `trmxai doctor` distinguishes native Termux from Android PRoot and ordinary Linux; it does not claim that provider connections are active unless separately tested.

## Provider access and privacy

The core has no third-party Python dependencies. Provider calls are opt-in and require explicit network/data consent; premium use also requires explicit paid-use consent. This application does not invent provider quotes or free quotas. API keys require AES-GCM support through Python `cryptography` or Node.js; without either, credential storage fails closed (there is no plaintext fallback). The encryption key and encrypted vault are in the same private app-data directory, so encryption does not protect against compromise of the same Android app/account.

Project indexing uses local SQLite FTS5 and excludes obvious credential files and detected secret-bearing text. It is manually refreshed and does not upload project contents. Local plugins execute only with `--approve`. Reminders are stored and listed; they do not run background tasks.

The release updater downloads only from the official GitHub repository over HTTPS, verifies release metadata and archive paths, runs the downloaded offline test suite, then preserves the prior installation before activating an update. It does not execute a remote shell script. Running `trmxai update` is an explicit request to access GitHub.

## Development checks

```sh
python3 -m unittest discover -s tests -v
python3 -m compileall -q trmxai tests
PYTHONPATH=. python3 -m trmxai.cli doctor
sh -n install-termux.sh
```
