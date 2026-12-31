#!/bin/bash
# Exercise the production key binding and output in a separate headless GNOME.
set -euo pipefail
if [[ -n ${CADENCE_TEST_CLIPBOARD:-} || -n ${CADENCE_TEST_T3:-} || -n ${CADENCE_TEST_CHATGPT:-} ]]; then export CADENCE_TEST_FALLBACK=1; fi
if [[ -n ${CADENCE_TEST_FALLBACK:-} ]]; then export CADENCE_TEST_LIVE=1; fi
cd "$(dirname "$0")/.."
root="$PWD"
tmp=$(mktemp -d)
cleanup() {
    for path in "$tmp/run/doc" "$tmp/run/gvfs"; do
        # The private bus can finish unmounting between these two calls.
        if findmnt -rn -M "$path" >/dev/null; then
            fusermount3 -uz "$path" 2>/dev/null || ! findmnt -rn -M "$path" >/dev/null
        fi
    done
    rm -rf --one-file-system -- "$tmp"
}
trap cleanup EXIT
export HOME="$tmp" XDG_DATA_HOME="$tmp/data" XDG_CONFIG_HOME="$tmp/config"
export XDG_CACHE_HOME="$tmp/cache" XDG_RUNTIME_DIR="$tmp/run" XDG_CURRENT_DESKTOP=GNOME
export GSETTINGS_BACKEND=keyfile GDK_BACKEND=wayland WAYLAND_DISPLAY=cadence-test
export GTK_A11Y=none GDK_DEBUG=no-portals LIBGL_ALWAYS_SOFTWARE=1
unset DISPLAY XAUTHORITY DBUS_SESSION_BUS_ADDRESS GNOME_SHELL_SESSION_MODE
ext="$XDG_DATA_HOME/gnome-shell/extensions/cadence@local"
app="$XDG_DATA_HOME/cadence-dictation"
mkdir -p "$ext" "$app" "$XDG_RUNTIME_DIR"
chmod 700 "$XDG_RUNTIME_DIR"
# Give the target window a real desktop identity for per-app routing.
mkdir -p "$XDG_DATA_HOME/applications"
cat > "$XDG_DATA_HOME/applications/org.cadence.TestTarget.desktop" <<'DESKTOP'
[Desktop Entry]
Type=Application
Name=Cadence Test Target
Exec=/usr/bin/true
DESKTOP
cp -r extension/{extension.js,metadata.json,schemas} "$ext/"
cp -r extension "$app/"
glib-compile-schemas --strict "$ext/schemas"
cp audio.py media.py prompt_check.py websites.py writing.py preferences.py engine.py editor_server.py gemini.py gemini_live.py antigravity_acp.py "$app/"
ln -s "$root/.runtime" "$app/.runtime"
# Replace the microphone entry point only in the private test copy.
cp worker.py "$app/worker.py"
sed -i '/^if __name__ == /,$d' "$app/worker.py"
cat >> "$app/worker.py" <<'PY'
import os
if os.getenv("CADENCE_TEST_LIVE") or os.getenv("CADENCE_TEST_TONE"):
    from contextlib import nullcontext
    case = "follow" if os.getenv("CADENCE_TEST_CHATGPT") else os.getenv("CADENCE_TEST_T3", "")
    destination = ("original" if case.startswith("original") else
                   "follow" if case in ("follow", "follow-switch", "late", "unverified") else "review")
    preferences.save({"provider": "live", "live_project": "cadence-test",
                      "destination": destination,
                      "remember_tones": bool(os.getenv("CADENCE_TEST_TONE")),
                      "app_styles": {"org.cadence.TestTarget.desktop": {"emojis": "None"}}})
    class Simulated:
        def __init__(self):
            self.messages = []
            self.heard = False
        def send(self, message):
            obj = json.loads(message)
            if "setup" in obj:
                self.messages.append({"setupComplete": {}})
            elif "audio" in obj["realtimeInput"] and not self.heard:
                self.heard = True
                self.messages.append({"serverContent": {"interimInputTranscription": {"text": "Live sample"}}})
            elif "activityEnd" in obj["realtimeInput"] and self.heard:
                self.messages.append({"serverContent": {"inputTranscription": {"text": "Wikipedia live test 🥳"}}})
        def recv(self, timeout):
            if not self.messages:
                raise TimeoutError()
            return json.dumps(self.messages.pop(0))
    gemini_live.connect = lambda *_: nullcontext(Simulated())
    if os.getenv("CADENCE_TEST_FALLBACK"):
        def offline(*args):
            raise gemini_live.LiveError("Google authorization failed.")
        gemini_live.LiveSession.dictate = offline
        engine.transcribe = lambda *args: "Wikipedia local test"
        engine.revise = lambda *args, **kwargs: "Wikipedia local test\nSecond paragraph."
    if os.getenv("CADENCE_TEST_TONE"):
        def rewrite(text, words, style_guide, *, editor=None):
            assert writing.TONES["Personal"] in style_guide
            assert "Emoji level: Moderate" in style_guide
            return "Wikipedia Personal thanks"
        engine.revise = rewrite
elif os.getenv("CADENCE_TEST_SITES"):
    follow = os.getenv("CADENCE_TEST_SITES") == "follow"
    preferences.save({"remember_tones": True, "destination": "follow", "site_styles": {
        "mail.example.test": {"tone": "Formal", "emojis": "None"},
        "messages.example.test": {"tone": "Personal", "emojis": "Moderate", "note": "Friendly"}
    }} if follow else {"remember_tones": True})
    def simulated(audio, mode, **kwargs):
        style = kwargs["style"]
        tone = "/".join(style[k] for k in ("tone", "emojis", "note")) if follow else style["tone"]
        return tone, tone, None
    engine.process = simulated
elif os.getenv("CADENCE_TEST_EDITS"):
    import antigravity_acp
    engine.prepare = lambda provider: None
    preferences.save({"provider": "antigravity"})
    results = iter([("Welcome 🦊 Friday.", "um Welcome 🦊 Friday."),
                    ("Change Friday to Monday.", "Change Friday to Monday."),
                    ("Change Monday to Tuesday.", "Change Monday to Tuesday.")])
    antigravity_acp.dictate = lambda *_: next(results)
elif os.getenv("CADENCE_TEST_GEMINI") or os.getenv("CADENCE_TEST_ANTIGRAVITY"):
    import antigravity_acp, gemini, preferences, engine
    engine.prepare = lambda provider: None
    agy = os.getenv("CADENCE_TEST_ANTIGRAVITY")
    preferences.save({"provider": "antigravity"} if agy else
                     {"provider": "gemini", "border": False, "accent": "mint", "shimmer": False})
    def simulated(audio, language, clean, words):
        assert audio[:4] == b"RIFF"
        return "Wikipedia cloud test", "Wikipedia cloud test"
    backend = antigravity_acp if agy else gemini
    backend.dictate = simulated
from engine import RUNTIME
audio = next((RUNTIME / "usr/share/sounds/debian/samples").glob("en*.wav"))
# Exercise the low-volume range that used to leave the indicator dark.
gain = "volume volume=0.05 ! " if os.getenv("CADENCE_TEST_ANTIGRAVITY") else ""
Worker(Recorder(f'filesrc location="{audio}" ! wavparse ! {gain}identity sync=true')).run()
PY
if [[ -n ${CADENCE_TEST_EDITS:-} ]]; then
    sed -i '/^        this._launch();$/r tests/actions.js' "$app/extension/dictation.js"
    export CADENCE_TARGET=tests/actions.py
else
    sed -i '/^        this._launch();$/r tests/keys.js' "$app/extension/dictation.js"
    export CADENCE_TARGET=tests/target.py
    if [[ -n ${CADENCE_TEST_CHATGPT:-} ]]; then
        export CADENCE_TARGET=tests/chatgpt.py
        cp extension/antigravity.png "$HOME/image.png"
    fi
    if [[ -n ${CADENCE_TEST_SITES:-} ]]; then
        export CADENCE_TARGET=tests/chrome_sites.py
    fi
fi
export PYTHONPATH="$root"
python3 -c 'from update import APP, EXT, publish; publish(APP, EXT, APP / ".runtime")'
if ! dbus-run-session -- bash -eu -c '
    gsettings set org.gnome.shell enabled-extensions "[\"cadence@local\"]"
    x11=(--no-x11)
    if [[ -n ${CADENCE_TEST_CHATGPT:-} ]]; then x11=(); fi
    gnome-shell --headless --wayland "${x11[@]}" --wayland-display=cadence-test --virtual-monitor=1280x720 &
    shell=$!
    trap "kill $shell 2>/dev/null || true" EXIT
    for attempt in {1..100}; do
        if [ -S "$XDG_RUNTIME_DIR/cadence-test" ]; then break; fi
        sleep .1
    done
    if [[ -n ${CADENCE_TEST_CLIPBOARD:-} ]]; then export GTK_IM_MODULE=gtk-im-context-simple; fi
    if [[ -n ${CADENCE_TEST_CHATGPT:-} ]]; then
        # Only connect to the private nested Shell and its Xauthority file.
        for step in {1..80}; do
            display=$(ps -o comm=,args= --ppid "$shell" | grep "^Xwayland " | head -1 | cut -d : -f 2 | cut -d " " -f 1 || :)
            if [[ "$display" =~ ^[0-9]+$ ]]; then break; fi
            sleep .05
        done
        [[ "$display" =~ ^[0-9]+$ ]]
        auth=("$XDG_RUNTIME_DIR"/.mutter-Xwaylandauth.*)
        test -f "${auth[0]}"
        export DISPLAY=":$display" XAUTHORITY="${auth[0]}"
    fi
    python3 "$CADENCE_TARGET"
' > "$tmp/log" 2>&1; then
    tail -50 "$tmp/log"
    exit 1
fi
if [[ -n ${CADENCE_TEST_EDITS:-} ]]; then
    if grep -q 'JS ERROR' "$tmp/log"; then tail -45 "$tmp/log"; exit 1; fi
    grep 'Cadence selection verified' "$tmp/log"
    grep 'Cadence edit label verified' "$tmp/log"
    grep 'Cadence local preview verified' "$tmp/log"
    grep 'Cadence stale action rejected' "$tmp/log"
    grep 'Wayland test passed' "$tmp/log"
    exit 0
fi
if [[ -n ${CADENCE_TEST_GEMINI:-} ]]; then
    grep 'Cadence panel cancellation verified' "$tmp/log"
    grep 'Cadence panel recording verified' "$tmp/log"
    grep 'Cadence custom overlay verified' "$tmp/log" || { tail -35 "$tmp/log"; exit 1; }
else
    grep 'Cadence shimmer verified' "$tmp/log" || { tail -35 "$tmp/log"; exit 1; }
fi
if [[ -n ${CADENCE_TEST_ANTIGRAVITY:-} ]]; then
    grep 'Cadence live update verified' "$tmp/log"
fi
grep 'Wayland test passed' "$tmp/log"
if [[ -n ${CADENCE_TEST_CLIPBOARD:-} ]]; then
    grep 'Cadence clipboard verified' "$tmp/log"
fi
if [[ -n ${CADENCE_TEST_SITES:-} ]]; then
    grep 'Cadence recording tone verified Formal' "$tmp/log"
    grep 'Cadence recording tone verified Personal' "$tmp/log"
    if [[ $CADENCE_TEST_SITES == follow ]]; then
        grep 'Cadence started outside Chrome' "$tmp/log"
    fi
fi
if [[ -n ${CADENCE_TEST_FALLBACK:-} ]]; then
    grep 'Cadence fallback notice verified' "$tmp/log"
fi
if [[ -n ${CADENCE_TEST_LIVE:-} ]]; then
    grep 'Cadence streaming preview verified' "$tmp/log"
    grep 'Cadence long caption verified' "$tmp/log"
    if [[ -z ${CADENCE_TEST_CHATGPT:-} ]]; then
        grep 'Cadence voice glow verified on all four edges' "$tmp/log"
    fi
fi
if [[ -n ${CADENCE_TEST_TONE:-} ]]; then
    grep "Cadence first tone click verified" "$tmp/log"
    grep "Cadence dismissed tone menu" "$tmp/log"
    grep "Cadence tone choices verified" "$tmp/log"
    grep "Cadence live tone change verified" "$tmp/log"
    grep "Cadence emoji level verified" "$tmp/log"
    grep "Cadence finalization verified" "$tmp/log"
    grep "Cadence styling verified" "$tmp/log"
    grep -Fx "Wayland test passed Wikipedia Personal thanks 🙏" "$tmp/log"
fi
