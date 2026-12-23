#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
data="${XDG_DATA_HOME:-$HOME/.local/share}"
/usr/bin/python3 - <<'PY'
import shortcuts
shortcuts.register_extension(False)
if shortcuts.enabled():
    shortcuts.set_enabled(False)
PY
systemctl --user disable --now cadence-update.timer 2>/dev/null || true
systemctl --user stop cadence-update.service 2>/dev/null || true
config="${XDG_CONFIG_HOME:-$HOME/.config}"
rm -f -- "$config/systemd/user/cadence-update.service" "$config/systemd/user/cadence-update.timer"
systemctl --user daemon-reload || true
rm -f -- "$data/applications/io.github.cadence.Dictation.desktop"
rm -rf -- "$data/cadence-dictation" "$data/gnome-shell/extensions/cadence@local"
rm -f -- "${XDG_CONFIG_HOME:-$HOME/.config}/cadence-dictation/settings.json"
rm -rf -- "${XDG_CONFIG_HOME:-$HOME/.config}/cadence-dictation/google-cloud"
echo "Removed Cadence. The source checkout and its local model cache are unchanged."
