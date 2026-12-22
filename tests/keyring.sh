#!/bin/bash
# Exercise libsecret on an isolated bus with a disposable login collection.
set -euo pipefail
cd "$(dirname "$0")/.."
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
export HOME="$tmp" XDG_DATA_HOME="$tmp/data" XDG_CONFIG_HOME="$tmp/config" XDG_RUNTIME_DIR="$tmp/run"
mkdir -m700 "$XDG_RUNTIME_DIR"
unset GNOME_KEYRING_CONTROL DBUS_SESSION_BUS_ADDRESS
dbus-run-session -- bash -eu -c '
    printf dummy | gnome-keyring-daemon --unlock --components=secrets
    /usr/bin/python3 - <<PY
import gemini
gemini.keyring("store", "test-only")
assert gemini.keyring("read") == "test-only"
gemini.keyring("store", "replaced")
assert gemini.keyring("read") == "replaced"
gemini.keyring("remove")
try:
    gemini.keyring("read")
except gemini.GeminiError as e:
    assert "Add a Gemini API key" in str(e)
else:
    raise AssertionError("Key still present")
print("Isolated keyring test passed")
PY
'
