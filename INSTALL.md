# Termux installation

## Requirements

- The Termux Android application, running natively (not inside Ubuntu PRoot).
- Android ARM64 (`aarch64`/`arm64`).
- Termux's `pkg` and `termux-info`.
- Python 3.11 or newer. The installer installs the official Termux `python` package only if Python is absent.
- SQLite built with FTS5 and Python file-locking support.

The application itself uses Python's standard library. Git is needed to clone this repository, not to run the installed application. Node.js or Python `cryptography` is optional and is needed only for AES-GCM API-key storage.

## Install

Run these commands in the Termux shell:

```sh
pkg install git
git clone https://github.com/valsecchistefanox-ship-it/trmx-ai-ultimate.git
cd trmx-ai-ultimate
./install-termux.sh
```

The installer refuses Ubuntu PRoot, non-Android hosts, non-ARM64 architectures, unknown Termux prefixes, and unrecognized existing app or command paths. It builds and smoke-tests a staging directory before activation. It never writes to the project repository that was used to clone it, changes no shell startup files, and does not request shared-storage access.

The app and command are installed at:

- App: `$PREFIX/opt/trmx-ai-ultimate`
- Command: `$PREFIX/bin/trmxai`
- Private configuration, API vault, logs, local memory, and backups: `$HOME/.local/share/trmxai`

The files under `$PREFIX` and `$HOME` remain available after closing and reopening Termux. Android may remove app-private data if Termux itself is uninstalled or its data is cleared. To access shared Android storage, use `termux-setup-storage` yourself; TRMX does not invoke it automatically.

## Verify on the phone

Run these in Termux after installation:

```sh
command -v trmxai
trmxai --version
trmxai doctor
trmxai test
trmxai
```

In the doctor output, verify `"environment": "termux-native"`, `"termux_native": true`, and `"architecture": "aarch64"`. If it reports `android-proot`, the command is running in the wrong environment. `trmxai test` uses local mocks; it does not authenticate or contact AI providers. Native Android compatibility is confirmed only by running these checks on the actual device.

## Update and rollback

`trmxai update` retrieves the latest stable source archive from this repository's GitHub Releases. It validates the tag/version, rejects unsafe archive members, compiles and runs the release test suite, and activates the update only when those checks pass. The previous installation is retained under `$PREFIX/opt` with a versioned `.backup-...` suffix. No `pkg`, CLI-agent, or provider update is performed.

Use `trmxai rollback` to restore the most recent valid app backup. Re-running `./install-termux.sh` from the checkout is safe; if source has changed, it creates a backup before replacing the app. It does not overwrite a non-TRMX command at `$PREFIX/bin/trmxai`.

## Providers and agents

Configure a provider only when you want to use it:

```sh
trmxai api add openai
trmxai models discover openai --confirm-network
trmxai api test openai --confirm-network
```

API-key storage requires AES-GCM support through Python `cryptography` or Node.js. The installer does not install optional crypto packages automatically; if neither is present, check the official Termux package repository for a provider before adding keys. Keys are never printed or logged. Network calls require the relevant confirmation flags, and premium requests require paid-use confirmation plus budget checks.

Agent CLIs are separate, optional user-managed software. Detection does not prove that a CLI is authenticated or that it can return a response. TRMX does not install agent CLIs or pass API-key environment variables to agents automatically.

## Troubleshooting

- **Installer says PRoot:** exit Ubuntu and run the installer in the native Termux shell.
- **Installer says `termux-info` is missing:** verify the official Termux package environment and `$PREFIX`; the script will not guess another installation.
- **FTS5 or file-locking check fails:** the installer stops before installing. The local memory and budget reservations depend on these SQLite/Python features.
- **Existing command conflict:** inspect `$PREFIX/bin/trmxai` yourself. The installer does not replace an unrecognized file or symlink.
- **API-key encryption unavailable:** install Node.js or the supported Termux Python cryptography package from `pkg`, then retry. There is intentionally no plaintext credential fallback.
- **No network/provider response:** run `trmxai api test PROVIDER --confirm-network` explicitly. Diagnostics do not claim a connection is active.

Application logs and API credentials are stored in the private Termux home directory. The credential-encryption key is stored beside the encrypted vault, so this protects against accidental plaintext exposure, not against compromise of the Termux app/account.
