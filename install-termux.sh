#!/data/data/com.termux/files/usr/bin/sh
set -eu

fail() {
    printf 'TRMX AI installer: %s\n' "$*" >&2
    exit 1
}

SOURCE_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd -P)
TEST_MODE=${TRMXAI_TEST_MODE:-0}

if [ "$TEST_MODE" = "1" ]; then
    PREFIX=${TRMXAI_TEST_PREFIX:-}
    [ -n "$PREFIX" ] || fail "TRMXAI_TEST_PREFIX must name an isolated test directory."
    case "$PREFIX" in /*) ;; *) fail "Test prefix must be an absolute path." ;; esac
else
    [ -n "${PREFIX:-}" ] || fail "Termux PREFIX is missing. Run this from native Termux, not Ubuntu PRoot."
    case "$PREFIX" in
        /data/data/*/files/usr|/data/user/0/*/files/usr) ;;
        *) fail "Unexpected PREFIX '$PREFIX'; this installer supports native Termux only." ;;
    esac
    case "$(uname -m)" in
        aarch64|arm64) ;;
        *) fail "Android ARM64 is required; detected $(uname -m)." ;;
    esac
    [ -x /system/bin/getprop ] || fail "Android system tools are unavailable; this is not native Android Termux."
    [ -x "$PREFIX/bin/termux-info" ] || fail "termux-info was not found under PREFIX; refusing to install."
    if grep -qi proot /proc/version 2>/dev/null; then
        fail "Ubuntu PRoot is not supported by this installer. Run it in the Termux shell."
    fi
fi

if ! command -v python3 >/dev/null 2>&1; then
    [ "$TEST_MODE" = "0" ] || fail "python3 is required for isolated installer tests."
    [ -x "$PREFIX/bin/pkg" ] || fail "Termux pkg was not found; install Python with 'pkg install python'."
    "$PREFIX/bin/pkg" install -y python || fail "Could not install the required Termux Python package."
fi
PYTHON=$(command -v python3) || fail "Python 3 is required."
"$PYTHON" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)' \
    || fail "Python 3.11 or newer is required."

if [ "$TEST_MODE" = "0" ]; then
    [ "$("$PYTHON" -c 'import platform; print(platform.machine())')" = "aarch64" ] \
        || fail "Python is not running on Android ARM64."
    [ "$("$PYTHON" -c 'import sys; print(sys.platform)')" = "android" ] \
        || fail "Python is not the native Termux Android build."
fi

"$PYTHON" - <<'PY' || fail "Python lacks required file-locking or SQLite FTS5 support."
import fcntl
import sqlite3
connection = sqlite3.connect(":memory:")
connection.execute("CREATE VIRTUAL TABLE trmxai_fts_test USING fts5(value)")
connection.close()
PY

for required in trmxai/cli.py trmxai/__init__.py pyproject.toml tests/test_trmxai.py; do
    [ -f "$SOURCE_DIR/$required" ] || fail "Required project file is missing: $required"
done

if [ "$TEST_MODE" = "1" ]; then
    APP_PREFIX=$PREFIX
    PYTHON_BIN=$PYTHON
else
    APP_PREFIX=$PREFIX
    PYTHON_BIN=$PREFIX/bin/python3
fi
APP_HOME=$APP_PREFIX/opt/trmx-ai-ultimate
BIN_DIR=$APP_PREFIX/bin
LAUNCHER=$BIN_DIR/trmxai

if [ -L "$LAUNCHER" ]; then
    [ "$(readlink "$LAUNCHER")" = "$APP_HOME/bin/trmxai" ] \
        || fail "A different command already occupies $LAUNCHER; it was not changed."
elif [ -e "$LAUNCHER" ]; then
    fail "A non-TRMX command already occupies $LAUNCHER; it was not changed."
fi

[ ! -L "$APP_PREFIX/opt" ] || fail "Refusing to install through a symlinked opt directory."
[ ! -L "$BIN_DIR" ] || fail "Refusing to modify a symlinked Termux bin directory."
mkdir -p "$APP_PREFIX/opt" "$BIN_DIR"
STAGE=$(mktemp -d "$APP_PREFIX/opt/.trmxai-stage.XXXXXX") || fail "Could not create an isolated staging directory."
trap 'if [ -n "${STAGE:-}" ] && [ -d "$STAGE" ]; then rm -rf "$STAGE"; fi' EXIT HUP INT TERM

fingerprint_tree() {
    TRMXAI_SOURCE_DIR=$1 "$PYTHON" - <<'PY'
import hashlib
import os
from pathlib import Path

root = Path(os.environ["TRMXAI_SOURCE_DIR"])
paths = []
for name in ("pyproject.toml", "README.md", "INSTALL.md", "CHANGELOG.md", "install-termux.sh"):
    path = root / name
    if path.is_symlink():
        raise SystemExit(f"Refusing source symlink: {path}")
    if path.is_file():
        paths.append(path)
for name in ("trmxai", "tests", "docs", "termux"):
    directory = root / name
    if directory.is_symlink():
        raise SystemExit(f"Refusing source symlink: {directory}")
    if not directory.is_dir():
        continue
    for path in directory.rglob("*"):
        if path.is_symlink():
            raise SystemExit(f"Refusing source symlink: {path}")
        if path.is_file() and "__pycache__" not in path.parts and path.suffix != ".pyc":
            paths.append(path)
digest = hashlib.sha256()
total_size = 0
if len(paths) > 20000:
    raise SystemExit("Source contains too many files.")
for path in sorted(set(paths)):
    size = path.stat().st_size
    total_size += size
    if size > 20000000 or total_size > 100000000:
        raise SystemExit("Source exceeds the installer size limit.")
    digest.update(path.relative_to(root).as_posix().encode())
    digest.update(b"\0")
    digest.update(path.read_bytes())
    digest.update(b"\0")
print(digest.hexdigest())
PY
}

FINGERPRINT=$(fingerprint_tree "$SOURCE_DIR") || fail "Could not fingerprint the source tree."

VERSION=$(PYTHONPATH=$SOURCE_DIR "$PYTHON" -c 'from trmxai import __version__; print(__version__)') \
    || fail "Could not read the project version."

cp -R "$SOURCE_DIR/trmxai" "$STAGE/trmxai"
cp -R "$SOURCE_DIR/tests" "$STAGE/tests"
for name in README.md INSTALL.md CHANGELOG.md pyproject.toml install-termux.sh; do
    [ ! -f "$SOURCE_DIR/$name" ] || cp "$SOURCE_DIR/$name" "$STAGE/$name"
done
for name in docs termux; do
    [ ! -d "$SOURCE_DIR/$name" ] || cp -R "$SOURCE_DIR/$name" "$STAGE/$name"
done
mkdir -m 755 "$STAGE/bin"
cat > "$STAGE/bin/trmxai" <<EOF
#!$APP_PREFIX/bin/sh
set -eu
TRMXAI_INSTALL_ROOT='$APP_HOME'
export TRMXAI_INSTALL_ROOT
PYTHONPATH='$APP_HOME'\${PYTHONPATH:+:\$PYTHONPATH} exec '$PYTHON_BIN' -P -m trmxai.cli "\$@"
EOF
chmod 755 "$STAGE/bin/trmxai"
printf '%s\n%s\n' "$VERSION" "$FINGERPRINT" > "$STAGE/.trmxai-termux-install"
chmod 644 "$STAGE/.trmxai-termux-install"

PYTHONPATH=$STAGE "$PYTHON" -m compileall -q "$STAGE/trmxai" "$STAGE/tests" \
    || fail "The staged Python source did not compile."
STAGED_VERSION=$(PYTHONPATH=$STAGE "$PYTHON" -m trmxai.cli --version) \
    || fail "The staged CLI did not start."
[ "$STAGED_VERSION" = "$VERSION" ] || fail "The staged CLI version did not match package metadata."

if [ -e "$APP_HOME" ] || [ -L "$APP_HOME" ]; then
    [ ! -L "$APP_HOME" ] || fail "Refusing to replace a symlinked application directory."
    [ -d "$APP_HOME" ] || fail "The application path exists but is not a directory."
    [ -f "$APP_HOME/.trmxai-termux-install" ] \
        || fail "An unrecognized directory already exists at $APP_HOME; it was not changed."
    OLD_VERSION=$(sed -n '1p' "$APP_HOME/.trmxai-termux-install")
    OLD_FINGERPRINT=$(sed -n '2p' "$APP_HOME/.trmxai-termux-install")
    case "$OLD_VERSION" in *[!0-9.]*|'') OLD_VERSION=unknown ;; esac
    INSTALLED_FINGERPRINT=$(fingerprint_tree "$APP_HOME") \
        || fail "Could not verify the installed application; it was not changed."
    if [ "$OLD_VERSION" = "$VERSION" ] \
        && [ "$OLD_FINGERPRINT" = "$FINGERPRINT" ] \
        && [ "$INSTALLED_FINGERPRINT" = "$FINGERPRINT" ]; then
        [ -x "$APP_HOME/bin/trmxai" ] || fail "The existing installation is incomplete."
        rm -rf "$STAGE"
        STAGE=
        printf 'TRMX AI ULTIMATE %s is already installed; no files changed.\n' "$VERSION"
    else
        BACKUP=$APP_HOME.backup-$OLD_VERSION-$(date -u +%Y%m%dT%H%M%SZ)
        [ ! -e "$BACKUP" ] && [ ! -L "$BACKUP" ] || fail "Backup path already exists: $BACKUP"
        mv "$APP_HOME" "$BACKUP" || fail "Could not preserve the previous installation."
        if mv "$STAGE" "$APP_HOME"; then
            STAGE=
            printf 'Previous installation retained at %s\n' "$BACKUP"
        else
            mv "$BACKUP" "$APP_HOME" || fail "Install failed and automatic restoration also failed; previous files remain at $BACKUP."
            fail "Could not activate the staged installation; the previous installation was restored."
        fi
    fi
else
    mv "$STAGE" "$APP_HOME" || fail "Could not activate the staged installation."
    STAGE=
fi

if [ ! -e "$LAUNCHER" ] && [ ! -L "$LAUNCHER" ]; then
    ln -s "$APP_HOME/bin/trmxai" "$LAUNCHER" || fail "Could not create the Termux command link."
fi

printf 'Installed TRMX AI ULTIMATE %s.\n' "$VERSION"
printf 'Command: trmxai\nApplication: %s\n' "$APP_HOME"
if ! "$PYTHON" -c 'from cryptography.hazmat.primitives.ciphers.aead import AESGCM' >/dev/null 2>&1 \
    && ! command -v node >/dev/null 2>&1; then
    printf '%s\n' "Warning: API-key encryption needs Python cryptography or Node.js; provider credentials remain unavailable until one is installed."
fi
