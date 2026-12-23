"""Small signed app updates. Models, native dependencies and settings stay put."""
import io
import json
import os
from pathlib import Path
import ssl
import subprocess
import sys
import tempfile
from urllib.request import Request, urlopen
from zipfile import ZipFile

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

PUBLIC = bytes.fromhex("9189972927139da244667239206a20c454f4c89d0ac4d47d983bd4ca0419578d")
URL = "https://github.com/blakeforcier/cadence/releases/download/cadence-updates-v1/cadence-v1.bin"
LIMIT = 4 * 1024 * 1024
ROOT = Path(__file__).resolve().parent
DESKTOP = ("desktop/app.py", "desktop/native.py", "desktop/speech.py", "gemini_live.py",
           "hotkeys.py", "cadence.svg")
COMPONENTS = ("engine.py", "editor_server.py", "writing.py", "websites.py", "antigravity_acp.py", "gemini.py",
              "desktop/integration.py", "desktop/models.py", "desktop/options.py", "desktop/floating.py",
              "desktop/turns.py", "desktop/mac_bridge.py", "desktop/windows_bridge.py",
              "extension/gemini-live.svg", "extension/antigravity.png",
              "extension/tone-as-spoken.svg", "extension/tone-formal.svg",
              "extension/tone-professional.svg", "extension/tone-casual.svg",
              "extension/tone-personal.svg", "extension/tone-concise.svg")
CONFIG = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "cadence-dictation"


def fetch():
    if sys.platform in ("darwin", "win32"):
        import certifi
        ctx = ssl.create_default_context(cafile=certifi.where())
    else:
        ctx = ssl.create_default_context()
    with urlopen(Request(URL, headers={"Cache-Control": "no-cache"}), timeout=20, context=ctx) as stream:
        packet = stream.read(LIMIT + 1)
        if len(packet) > LIMIT:
            raise ValueError("Oversized update")
        return packet


def verify(packet):
    signature, payload = packet[:64], packet[64:]
    Ed25519PublicKey.from_public_bytes(PUBLIC).verify(signature, payload)
    with ZipFile(io.BytesIO(payload)) as archive:
        if sum(i.file_size for i in archive.infolist()) > LIMIT:
            raise ValueError("Oversized update")
        files = {}
        for name in archive.namelist():
            if (not name or name.startswith("/") or "\\" in name or ":" in name
                    or ".." in name.split("/") or name in files):
                raise ValueError("Invalid path")
            files[name] = archive.read(name)
    info = json.loads(files.pop("manifest.json"))
    if info["format"] != 1 or type(info["sequence"]) is not int or info["sequence"] <= 0:
        raise ValueError("Incompatible update")
    return info, files


def atomic(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=path.parent) as stage:
        tmp = Path(stage) / "part"
        tmp.write_bytes(data)
        tmp.replace(path)


def unpack(files, folder):
    for name, data in files.items():
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        if name.endswith(".py"):
            compile(data, name, "exec")
        path.write_bytes(data)


def desktop_files(files):
    return {name: files[name] for name in DESKTOP}


def stage_desktop(folder, running, allowed):
    packet = fetch()
    info, files = verify(packet)
    path = folder / "current.bin"
    if path.exists():
        current, _ = verify(path.read_bytes())
        if info["sequence"] <= current["sequence"]:
            return False
    code = desktop_files(files)
    for name, data in code.items():
        if name.endswith(".py"):
            compile(data, name, "exec")
    if not allowed():
        return False
    changed = any((running / name).read_bytes() != data for name, data in code.items())
    atomic(path, packet)
    return changed


def install_linux(folder, packet):
    info, files = verify(packet)
    marker = folder / "update-sequence"
    if marker.exists() and info["sequence"] <= int(marker.read_text()):
        return False
    with tempfile.TemporaryDirectory() as stage:
        unpack(files, Path(stage))
        subprocess.run(["/usr/bin/python3", "-I", str(Path(stage) / "update.py"),
                        "--automatic"], check=True, cwd=stage)
    atomic(marker, str(info["sequence"]).encode())
    return True


def enable_timer(app):
    units = CONFIG.parent / "systemd/user"
    exe = str(app / "updates.py").replace("%", "%%").replace('"', '\\"')
    atomic(units / "cadence-update.service", f"""[Unit]
Description=Install signed Cadence app updates
[Service]
Type=oneshot
ExecStart=/usr/bin/python3 -I "{exe}" --check
TimeoutStartSec=2min
NoNewPrivileges=yes
""".encode())
    atomic(units / "cadence-update.timer", b"""[Unit]
Description=Check for Cadence updates during login sessions
[Timer]
OnStartupSec=2min
OnUnitActiveSec=30min
RandomizedDelaySec=1min
[Install]
WantedBy=timers.target
""")
    subprocess.run(["systemctl", "--user", "daemon-reload"], check=True)
    subprocess.run(["systemctl", "--user", "enable", "--now", "cadence-update.timer"], check=True)


if __name__ == "__main__" and sys.argv[1:] == ["--check"]:
    if not (CONFIG / "updates-off").exists():
        packet = fetch()
        if not (CONFIG / "updates-off").exists():
            print("Updated" if install_linux(ROOT, packet) else "Already current")
