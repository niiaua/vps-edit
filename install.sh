#!/bin/sh
set -eu

PROGRAM='vps-edit'
VERSION='0.1.0'
MIN_PYTHON='3.9'
DEFAULT_SOURCE="https://raw.githubusercontent.com/niiaua/vps-edit/v${VERSION}/vps_edit.py"
DEFAULT_SHA256='aebaedbd2ab602504d0ad47fe40034c974c9e0da03e13cedd3ef3405891ec18a'

usage() {
    cat <<'EOF'
Usage: install.sh [install|upgrade|verify|uninstall] [options]

Options:
  --source PATH_OR_URL  override the pinned vps_edit.py source
  --sha256 HASH         require source to match HASH (pinned by default)
  --prefix DIR          installation prefix (default: /usr/local as root,
                        otherwise ~/.local)
  --system              install under /usr/local
  --upgrade             upgrade an existing installation
  --verify              verify an existing installation
  --uninstall           remove the executable and keep state/backups
  --yes                 do not prompt before uninstalling
  --version             show installer version
  -h, --help            show this help

Environment equivalents: VPS_EDIT_SOURCE_URL, VPS_EDIT_SHA256,
VPS_EDIT_INSTALL_PREFIX.
EOF
}

die() {
    printf '%s: %s\n' "$PROGRAM installer" "$*" >&2
    exit 1
}

command_exists() {
    command -v "$1" >/dev/null 2>&1
}

hash_file() {
    if command_exists sha256sum; then
        sha256sum "$1" | awk '{print $1}'
    elif command_exists shasum; then
        shasum -a 256 "$1" | awk '{print $1}'
    else
        die 'sha256sum or shasum is required'
    fi
}

fetch_source() {
    case "$SOURCE" in
        http://*|https://*)
            if command_exists curl; then
                curl -fL --proto '=https' --tlsv1.2 "$SOURCE" -o "$1"
            elif command_exists wget; then
                wget -qO "$1" "$SOURCE"
            else
                die 'curl or wget is required for URL installs'
            fi
            ;;
        *)
            [ -f "$SOURCE" ] || die "source not found: $SOURCE"
            cp "$SOURCE" "$1"
            ;;
    esac
}

python_check() {
    command_exists python3 || die 'Python 3.9 or newer is required'
    python3 - "$MIN_PYTHON" <<'PY'
import sys
minimum = tuple(map(int, sys.argv[1].split('.')))
if sys.version_info < minimum:
    raise SystemExit(f'Python {sys.argv[1]} or newer is required')
PY
}

ACTION='install'
SOURCE=$DEFAULT_SOURCE
EXPECTED_SHA=$DEFAULT_SHA256
SHA_EXPLICIT=0
if [ "${VPS_EDIT_SOURCE_URL+x}" ]; then
    SOURCE=$VPS_EDIT_SOURCE_URL
    EXPECTED_SHA=''
fi
if [ "${VPS_EDIT_SHA256+x}" ]; then
    EXPECTED_SHA=$VPS_EDIT_SHA256
    SHA_EXPLICIT=1
fi
if [ "$(id -u)" -eq 0 ]; then
    DEFAULT_PREFIX='/usr/local'
else
    DEFAULT_PREFIX="${HOME:?HOME is required}/.local"
fi
PREFIX=${VPS_EDIT_INSTALL_PREFIX:-$DEFAULT_PREFIX}
ASSUME_YES=0

case ${1:-} in
    install|upgrade|verify|uninstall) ACTION=$1; shift ;;
    --upgrade) ACTION='upgrade'; shift ;;
    --verify) ACTION='verify'; shift ;;
    --uninstall) ACTION='uninstall'; shift ;;
esac

while [ "$#" -gt 0 ]; do
    case "$1" in
        --source)
            [ "$#" -ge 2 ] || die '--source requires a value'
            SOURCE=$2
            [ "$SHA_EXPLICIT" -eq 1 ] || EXPECTED_SHA=''
            shift 2
            ;;
        --sha256)
            [ "$#" -ge 2 ] || die '--sha256 requires a value'
            EXPECTED_SHA=$2
            SHA_EXPLICIT=1
            shift 2
            ;;
        --prefix) [ "$#" -ge 2 ] || die '--prefix requires a value'; PREFIX=$2; shift 2 ;;
        --system) PREFIX='/usr/local'; shift ;;
        --yes) ASSUME_YES=1; shift ;;
        --version) printf '%s installer %s\n' "$PROGRAM" "$VERSION"; exit 0 ;;
        -h|--help) usage; exit 0 ;;
        *) die "unknown argument: $1" ;;
    esac
done

BIN_DIR=$PREFIX/bin
TARGET=$BIN_DIR/$PROGRAM

case "$ACTION" in
    verify)
        [ -f "$TARGET" ] || die "not installed: $TARGET"
        python_check
        python3 -m py_compile "$TARGET"
        "$TARGET" --version
        printf 'verified: %s\n' "$TARGET"
        exit 0
        ;;
    uninstall)
        [ -e "$TARGET" ] || { printf 'not installed: %s\n' "$TARGET"; exit 0; }
        if [ "$ASSUME_YES" -ne 1 ]; then
            [ -t 0 ] || die 'use --yes for non-interactive uninstall'
            printf 'Remove %s? [y/N] ' "$TARGET"
            read -r answer
            case "$answer" in y|Y|yes|YES) ;; *) printf 'cancelled\n'; exit 0 ;; esac
        fi
        rm -f "$TARGET"
        printf 'removed: %s\n' "$TARGET"
        printf 'state and backups were kept under %s\n' "${VPS_EDIT_HOME:-${XDG_STATE_HOME:-$HOME/.local/state}/vps-edit}"
        exit 0
        ;;
esac

python_check
[ "$ACTION" != 'upgrade' ] || [ -e "$TARGET" ] || die "cannot upgrade; not installed: $TARGET"

mkdir -p "$BIN_DIR"
TMP=$(mktemp "$BIN_DIR/.vps-edit.install.XXXXXX") || die 'cannot create installation candidate'
cleanup() { rm -f "$TMP"; }
trap cleanup EXIT HUP INT TERM

fetch_source "$TMP"
ACTUAL_SHA=$(hash_file "$TMP")
if [ -n "$EXPECTED_SHA" ] && [ "$ACTUAL_SHA" != "$EXPECTED_SHA" ]; then
    die "SHA-256 mismatch: expected $EXPECTED_SHA, got $ACTUAL_SHA"
fi

python3 -m py_compile "$TMP"
chmod 755 "$TMP"
mv -f "$TMP" "$TARGET"
trap - EXIT HUP INT TERM

"$TARGET" --version
printf '%s: %s\n' "$ACTION complete" "$TARGET"
printf 'sha256: %s\n' "$ACTUAL_SHA"
case ":${PATH:-}:" in
    *:"$BIN_DIR":*) ;;
    *) printf 'add to PATH: export PATH="%s:$PATH"\n' "$BIN_DIR" ;;
esac
