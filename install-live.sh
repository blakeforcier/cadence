#!/bin/bash
# Install OAuth and WebSocket support privately, without root or shell changes.
set -euo pipefail
cd "$(dirname "$0")"
runtime="$PWD/.runtime"
app="${XDG_DATA_HOME:-$HOME/.local/share}/cadence-dictation/.runtime"
mkdir -p "$runtime" "$app/usr/lib/python3/dist-packages"
temp=$(mktemp -d "$runtime/live.XXXXXXXX")
trap 'rm -rf -- "$temp"' EXIT
version=596.0.1
hash=75a98e5fd27078170a9ad33ff87a630d1248595cacf91b464a9c341b2213de61
if [[ ! -x "$app/google-cloud-sdk/bin/gcloud" && ! -d "$runtime/google-cloud-sdk" ]]; then
    curl -q -fsSL --proto '=https' --connect-timeout 30 --speed-limit 1024 --speed-time 90 --retry 3 "https://dl.google.com/dl/cloudsdk/channels/rapid/downloads/google-cloud-cli-$version-linux-x86_64.tar.gz" -o "$temp/sdk.tar.gz"
    echo "$hash  $temp/sdk.tar.gz" | sha256sum -c -
    tar -xzf "$temp/sdk.tar.gz" -C "$temp"
    mv "$temp/google-cloud-sdk" "$runtime/"
fi
(
    cd "$temp"
    apt-get download python3-websockets
    dpkg-deb -x python3-websockets_*.deb "$runtime"
)
cp -a "$runtime/usr/lib/python3/dist-packages/websockets" "$app/usr/lib/python3/dist-packages/"
if [[ ! -x "$app/google-cloud-sdk/bin/gcloud" ]]; then
    cp -a "$runtime/google-cloud-sdk/." "$app/google-cloud-sdk/"
fi
