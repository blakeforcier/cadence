#!/bin/bash
# Build only from committed files. Never include local profiles or the .runtime cache.
set -euo pipefail
cd "$(dirname "$0")/.."
version=0.2.0~preview2
out="dist/cadence-setup_${version/\~/.}_amd64.deb"
[[ $(dpkg --print-architecture) == amd64 ]] || { echo "Build on Ubuntu amd64." >&2; exit 1; }
export SOURCE_DATE_EPOCH=$(git log -1 --format=%ct)
umask 022
mkdir -p dist
stage=$(mktemp -d)
trap 'rm -r -- "$stage"' EXIT
root="$stage/root"
src="$root/usr/lib/cadence-setup"
mkdir -p "$src" "$root/DEBIAN" "$root/usr/share/applications" "$root/usr/share/icons/hicolor/scalable/apps"
git -c tar.umask=0022 archive HEAD -- '*.py' '*.sh' backends.c cadence.svg style.css extension ':!tests' ':!packaging' ':!desktop' | tar -x -C "$src"
git show HEAD:packaging/setup_ui.py > "$src/setup_ui.py"
git show HEAD:packaging/cadence-setup.desktop > "$root/usr/share/applications/cadence-setup.desktop"
cp "$src/cadence.svg" "$root/usr/share/icons/hicolor/scalable/apps/cadence-setup.svg"
gcc -shared -fPIC -Os -s -Wl,-z,relro,-z,now -o "$src/packaged-setup.so" "$src/backends.c"
cat > "$root/DEBIAN/control" <<CONTROL
Package: cadence-setup
Version: $version
Architecture: amd64
Section: utils
Priority: optional
Maintainer: blakeforcier <116753925+blakeforcier@users.noreply.github.com>
Homepage: https://github.com/blakeforcier/cadence
Installed-Size: $(du -ks "$root/usr" | cut -f1)
Depends: apt, ca-certificates, curl, libglib2.0-bin, gir1.2-atspi-2.0, gir1.2-secret-1, gnome-keyring, python3-gi, python3-cryptography, gir1.2-gtk-4.0, gir1.2-gst-plugins-base-1.0, gstreamer1.0-pulseaudio, gstreamer1.0-plugins-base, libvulkan1, libsdl2-2.0-0, libgomp1
Description: Set up Cadence voice dictation on Ubuntu 26.04
 Open Cadence Setup in Applications to download the speech and editing
 models and install the app and F10 shortcut for your desktop account.
 Requires GNOME Shell 50, an internet connection and about 5 GB free.
CONTROL
dpkg-deb --root-owner-group --build "$root" "$out"
(cd dist && sha256sum "$(basename "$out")" > SHA256SUMS)
