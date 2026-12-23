# TRMX AI ULTIMATE

Local-first command center for Termux and Ubuntu Proot. Release 0.2.0 adds confirmed provider requests, manual model profiles, budget gates and usage accounting, local SQLite/FTS project memory, plan-only CLI adapters, sequential agent handoffs, local plugins, reminders, dependency inventory/audit, and reversible update/rollback/uninstall.

## Requirements and tests

- Python 3.11+; no Python runtime dependencies.
- Node.js is used for AES-GCM credential encryption when Python `cryptography` is unavailable.
- SQLite must include FTS5 for project memory.

```sh
python3 -m unittest discover -s tests -v
python3 -m compileall -q trmxai tests
PYTHONPATH=. python3 -m trmxai.cli doctor
```

Set `TRMXAI_HOME` to isolate application state. Configuration and usage data are private local files; credentials are encrypted with AES-GCM and never written in plaintext. The encryption key is stored alongside the vault with restrictive permissions, so this protects against accidental file disclosure, not compromise of the same OS account.

## Providers, models, budget

Add a key with hidden input: `trmxai api add openai`. Discover models or test a connection only when explicitly requested: `trmxai models discover openai --confirm-network` or `trmxai api test openai --confirm-network`. Use `trmxai providers set-endpoint ID https://...` for custom endpoints; non-loopback HTTP is rejected.

Add model profiles explicitly, for example:

```sh
trmxai models add my-model openai premium "My model" \
  --api-model provider-model-id \
  --input-price-per-million 1.0 \
  --output-price-per-million 2.0 \
  --capability coding
trmxai budget set --daily 2 --monthly 20
trmxai api chat my-model "Explain this prompt" \
  --confirm-network --confirm-data --confirm-paid
```

Provider costs and the `free`/`premium`/`local` classification are user-supplied, not live-verified. Unknown-price paid requests require `--confirm-unknown-cost` and an explicitly configured daily unknown-cost request limit. No CLI command makes a provider call unless its confirmation flags are present.

## Agents and project memory

`trmxai agents run gemini "Review this project" --cwd . --confirm-external --confirm-paid --confirm-unknown-cost` uses a verified non-interactive plan mode. Supported plan adapters are Gemini CLI, GitHub Copilot CLI, and Antigravity CLI (`agy`). Authentication and actual calls depend on the user's existing CLI sessions. Calls are cost-unknown and subject to the budget's unknown-call limit. `trmxai team run TASK_ID --agent gemini --agent copilot ...` runs sequential role handoffs, stores private output artifacts and evidence, and requires the same consent. These adapters produce plans/reviews; they do not automatically edit code.

`trmxai memory index PROJECT`, `trmxai memory search PROJECT TERMS...`, and `trmxai memory forget PROJECT` maintain a local SQLite FTS index. Obvious credential files and detected secret-containing files are excluded. Indexing and retrieval are local; no project text is sent to a provider unless separately confirmed through an agent/API command.

## Plugins, scheduler, security and releases

- Local plugins use a `plugin.json` manifest with an `id` and relative `entrypoint`. Install from a local directory; execution requires `trmxai plugins run ID --approve`.
- `trmxai schedule add ISO-8601-TIME DESCRIPTION` stores reminders. `schedule due` lists due reminders; it does not run background jobs or trigger AI calls.
- `trmxai security PROJECT` performs local secret/permission checks and dependency inventory. `--dependency-audit --confirm-network` runs `npm audit` only when a lockfile is present; npm transmits dependency metadata to its registry.
- `trmxai update --source LOCAL_RELEASE` retains the previous install. `trmxai rollback` restores a retained release. `trmxai uninstall --confirm` moves the install to a recoverable sibling archive and removes only launchers it can verify as its own; application data and credentials remain.

`termux/aihub` enters a Proot-Distro container named `ubuntu`. Its shell syntax is tested, but native Termux-to-Proot startup and reboot persistence have not been verified from this PRoot session.
