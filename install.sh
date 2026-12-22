#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
. /etc/os-release
if [[ $ID != ubuntu || $VERSION_ID != 26.04 || $(dpkg --print-architecture) != amd64 ]]; then
    echo "This installer targets Ubuntu 26.04 amd64." >&2
    exit 1
fi
/usr/bin/python3 - <<'PY'
import audio, cadence
from gi.repository import Gst
for element in ("pulsesrc", "audioconvert", "audioresample", "appsink"):
    if not Gst.ElementFactory.find(element):
        raise SystemExit(f"Missing {element}. See README.md for prerequisites.")
PY
mkdir -p .runtime/{models,packages}
# Only unpack packages downloaded by apt in this invocation.
packages=$(mktemp -d "$PWD/.runtime/packages/run.XXXXXXXX")
trap 'rm -rf -- "$packages"' EXIT
(
    cd "$packages"
    apt-get download whisper.cpp libwhisper1 libggml0 libggml0-backend-vulkan libllama0 llama.cpp-tools
    for pkg in *.deb; do dpkg-deb -x "$pkg" ../..; done
)
gcc -shared -fPIC -O2 -o .runtime/setup.so backends.c
(
    cd .runtime/usr/lib/x86_64-linux-gnu/ggml
    mkdir -p cpu
    for file in backends0/libggml-cpu-*.so; do ln -sfn "../$file" cpu/; done
)
fetch_model() {
    local dest=".runtime/models/$1" hash=$2 url=$3
    if [[ -f "$dest" ]] && echo "$hash  $dest" | sha256sum -c -; then
        return
    fi
    curl -fL --retry 3 -o "$dest.part" "$url"
    echo "$hash  $dest.part" | sha256sum -c -
    mv "$dest.part" "$dest"
}
fetch_model whisper.bin 394221709cd5ad1f40c46e6031ca61bce88931e6e088c188294c6d5a55ffa7e2 \
    https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-large-v3-turbo-q5_0.bin
fetch_model editor.gguf 3605803b982cb64aead44f6c1b2ae36e3acdb41d8e46c8a94c6533bc4c67e597 \
    https://huggingface.co/unsloth/Qwen3-4B-Instruct-2507-GGUF/resolve/a06e946bb6b655725eafa393f4a9745d460374c9/Qwen3-4B-Instruct-2507-Q4_K_M.gguf

data="${XDG_DATA_HOME:-$HOME/.local/share}"
app="$data/cadence-dictation"
desktop="$data/applications/io.github.cadence.Dictation.desktop"
mkdir -p "$app/.runtime/models" "$data/applications"
cp -a .runtime/{usr,setup.so} "$app/.runtime/"
for name in whisper.bin editor.gguf; do
    source_file=".runtime/models/$name"
    target="$app/.runtime/models/$name"
    if [[ ! "$source_file" -ef "$target" ]]; then
        ln -f "$source_file" "$target" 2>/dev/null || cp "$source_file" "$target"
    fi
done
cat > "$desktop" <<DESKTOP
[Desktop Entry]
Type=Application
Name=Cadence
GenericName=Voice Dictation
Comment=Dictate and edit text on device, with Antigravity or with Gemini
Exec=/usr/bin/python3 "$app/cadence.py"
Icon=$app/cadence.svg
Terminal=false
Categories=Utility;
Keywords=Dictation;Rambler;Antigravity;Voice;Whisper;Speech;
StartupNotify=true
DESKTOP
./install-live.sh
./update.py
if gnome-shell --version 2>/dev/null | grep -q 'GNOME Shell 50'; then
    /usr/bin/python3 -c 'import shortcuts; shortcuts.register_extension(True)'
fi
echo "Installed for this user. Open Cadence in Applications."
