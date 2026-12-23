#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
export GDK_DEBUG=no-portals GIO_USE_VFS=local GDK_BACKEND=x11 GTK_A11Y=none
export GSK_RENDERER=cairo GSETTINGS_BACKEND=memory
export PYTHONPATH="${CADENCE_TEST_ROOT:-$PWD}"
export PATH="$PWD/.runtime/test/usr/bin:$PATH"
temp=$(mktemp -d)
trap 'rm -rf -- "$temp"' EXIT
export XDG_RUNTIME_DIR="$temp" EDIT_WAV="$temp/edit.wav" XDG_CONFIG_HOME="$temp/config"
espeak-ng -v en-us -s 135 -w "$EDIT_WAV" 'Replace Thursday with Friday.'
dbus-run-session -- xvfb-run -a -s '-screen 0 900x840x24' \
    /usr/bin/python3 -W ignore::DeprecationWarning tests/smoke.py
