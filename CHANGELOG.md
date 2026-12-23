# Changelog

## 0.3.1

- Fix agent plan validation so invalid working directories do not leave budget reservations pending.
- Add CLI startup, menu, and error-reporting smoke tests.

## 0.3.0

- Added a native Termux ARM64 installer with strict Android/Termux/PRoot checks, isolated staging, smoke checks, safe command ownership, idempotent installs, and retained backups.
- Added `trmxai test`, runtime environment detection in `doctor`, and install-root-aware update/rollback paths.
- Added HTTPS-only official GitHub release updates with archive traversal/link rejection, version validation, pre-activation compilation and test execution, and rollback preservation.
- Kept the runtime Python standard-library-only; documented optional AES-GCM support and the native-device verification requirement.
- Added Termux installation, update, rollback, security, provider, and on-device test documentation.

## 0.2.0

- Added provider management, credential encryption, model profiles, budget reservations, local project memory, sequential agent handoffs, local plugins, reminders, security checks, and reversible release operations.
