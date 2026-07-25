#!/bin/sh
set -eu

ROOT=$(CDPATH= cd -- "$(dirname "$0")/.." && pwd)
TMP=$(mktemp -d)
cleanup() { rm -rf "$TMP"; }
trap cleanup EXIT HUP INT TERM

export HOME=$TMP/home
export PATH=$HOME/.local/bin:$PATH
mkdir -p "$HOME"

"$ROOT/install.sh" --version | grep -q '^vps-edit installer 0.1.0$'
source_sha=$(sha256sum "$ROOT/vps_edit.py" | awk '{print $1}')
"$ROOT/install.sh" --source "$ROOT/vps_edit.py" --sha256 "$source_sha" --prefix "$HOME/.local"
vps-edit --version | grep -q '^vps-edit 0.1.0$'
"$ROOT/install.sh" verify --prefix "$HOME/.local"

before=$(sha256sum "$HOME/.local/bin/vps-edit" | awk '{print $1}')
if "$ROOT/install.sh" upgrade --source "$ROOT/vps_edit.py" --sha256 deadbeef --prefix "$HOME/.local" >/dev/null 2>&1; then
    echo 'expected SHA mismatch to fail' >&2
    exit 1
fi
if "$ROOT/install.sh" upgrade --sha256 deadbeef --source "$ROOT/vps_edit.py" --prefix "$HOME/.local" >/dev/null 2>&1; then
    echo 'expected reverse-order SHA mismatch to fail' >&2
    exit 1
fi
after=$(sha256sum "$HOME/.local/bin/vps-edit" | awk '{print $1}')
[ "$before" = "$after" ]

"$ROOT/install.sh" upgrade --source "$ROOT/vps_edit.py" --sha256 "$before" --prefix "$HOME/.local"
"$ROOT/install.sh" --uninstall --yes --prefix "$HOME/.local"
[ ! -e "$HOME/.local/bin/vps-edit" ]

echo 'installer tests passed'
