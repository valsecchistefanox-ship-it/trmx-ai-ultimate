# TRMX AI ULTIMATE — Release 0.2.0

## Validation

- **Test suite:** 29 passed, 0 failed.
- Python compile check, CLI help, diagnostics, shell syntax and `git diff --check`: passed.
- Provider behavior tested with an in-process HTTP mock; no external provider/API request or paid call was made.
- Tests cover AES-GCM credential storage, endpoint validation, consent gates, model routing, usage/budget reservations, local RAG indexing and secret exclusion, agent handoffs, plugin approval, reminders, npm-audit consent, install/update/rollback/quarantine, CLI launchers, backup/restore and secrets scanning.
- Agent adapters were checked against locally installed CLI help. No real CLI authentication or model response was tested.

## Implemented

- Provider endpoints, explicit connection/model discovery, OpenAI-compatible/Anthropic/Gemini/Ollama chat adapters, AES-GCM credential vault, HTTP redirect and endpoint guards.
- Manual model profiles and deterministic routing; paid requests require consent, configured prices and budget limits, or explicit unknown-cost consent plus a daily unknown-request cap. Concurrent requests reserve budget before dispatch.
- Token/cost usage records; local SQLite FTS project index that excludes obvious credential files and secret-bearing text.
- Plan-only Gemini, Copilot and Antigravity adapters with external-data, paid-usage and unknown-cost consent. Sequential multi-agent handoffs preserve private output artifacts and evidence.
- Local manifest plugins with approval to execute; reminders are stored and listed when due but do not run as background jobs.
- Local dependency inventory and opt-in `npm audit`; update, rollback and quarantine-style uninstall preserve recoverable files.

## Environment and remaining limits

- Validated on `aarch64`, Ubuntu PRoot-Distro, Python 3.12.3, Node 22.24.0, npm 10.9.9, Bun 1.4.5, Git 2.43.0 and PRoot-Distro 5.3.0.
- Production remains `/root/trmx-ai-ultimate`; development and tests are `/root/trmx-ai-ultimate-dev` and `/root/trmx-ai-ultimate-test`.
- Native Termux-to-Proot launcher execution and reboot persistence remain unverified from this PRoot session.
- Agent execution is plan/review-only; no autonomous file editing, parallel agent run, retry loop or real authentication check is implemented.
- Provider prices and free/premium classifications are entered by the user, not fetched or independently verified. Token estimates are approximate. Provider live calls, real `npm audit`, Python vulnerability feeds and broad static analysis were not run.
- Memory indexing is local and manually refreshed; there are no embeddings or automatic change watcher. Scheduler entries are reminders, not autonomous jobs. Plugins are local-only; there is no remote marketplace.
- Rollback and uninstall were tested in isolated temporary installations; production rollback/uninstall was not invoked. Uninstall preserves the installation as a sibling archive and leaves application config/credentials intact.

No API key or real provider credential was included in this repository or test data.
