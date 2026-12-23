# TRMX AI ULTIMATE

Local-first command center prototype for Termux and Ubuntu Proot, implemented with Python's standard library. The current release focuses on safe local configuration, agent detection, project inspection, non-overwriting backups, offline review checks, and deterministic routing over user-configured models.

## Development and tests

```sh
python3 -m unittest discover -s tests -v
PYTHONPATH=. python3 -m trmxai.cli doctor
```

Set `TRMXAI_HOME` to isolate application state. API credentials are not printed or logged. Credentials use AES-GCM through Python `cryptography` or Node.js built-in crypto; if neither backend exists, storage fails closed. No provider requests or paid calls are made by this release.

## Safety and scope

Agent binaries are detected locally; a binary's presence does not prove its authentication, account status, or successful operation. Explicit agent execution is gated and strips API-key environment variables. Provider connectivity checks, live model discovery, agent-specific coding workflows, and comprehensive static analysis are not implemented. The multi-agent component stores workflow records and requires evidence; it does not fabricate agent output.

Backups exclude VCS and common generated directories. Restore refuses to overwrite an existing destination. No database or existing application files are changed.

`termux/aihub` launches the Proot-Distro container named `ubuntu`. Its shell syntax is tested; invoking `proot-distro` from inside a root PRoot shell is intentionally not attempted.

Add a model recommendation profile with `trmxai models add <id> <provider-id> <free|premium|local> <name> --capability coding`. `enabled` means selected for routing recommendations, not that connectivity or quota was tested. `trmxai update --source <local-release-directory>` updates `/root/trmx-ai-ultimate` from a local source and retains the previous installation as a sibling backup.
