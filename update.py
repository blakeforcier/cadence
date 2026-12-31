#!/usr/bin/python3
"""Install a local Cadence update without downloading models or restarting GNOME."""
import hashlib
import re
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
import sys

from gi.repository import GLib

ROOT = Path(__file__).resolve().parent
DATA = Path(GLib.get_user_data_dir())
APP = DATA / "cadence-dictation"
EXT = DATA / "gnome-shell/extensions/cadence@local"
WORKER = ("worker.py", "prompt_check.py", "websites.py", "writing.py", "audio.py", "media.py", "engine.py", "editor_server.py", "gemini.py", "gemini_live.py", "antigravity_acp.py", "preferences.py")
EDITOR = ("hotkeys.py", "updates.py", "widgets.py", "settings_ui.py", "styles_ui.py", "cadence.py", "shortcuts.py", "style.css", "cadence.svg")
SHARED_ICONS = ("antigravity.png", "gemini-live.svg") + tuple(
    path.name for path in sorted((ROOT / "extension").glob("tone-*.svg")))
OVERLAY = ("dictation.js", "glow.js", "panel.js", "panel-wave.svg", "stylesheet.css") + SHARED_ICONS


def replace(path, data):
    if path.is_file() and path.read_bytes() == data:
        return False
    with tempfile.TemporaryDirectory(dir=path.parent) as stage:
        temp = Path(stage) / path.name
        temp.write_bytes(data)
        temp.replace(path)
    return True


def publish(source, ext, runtime):
    """Publish one complete, immutable set of UI and worker files."""
    files = [source / "extension" / name for name in OVERLAY] + [source / name for name in WORKER]
    releases = ext / "releases"
    releases.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256()
    with tempfile.TemporaryDirectory(dir=releases) as stage:
        folder = Path(stage)
        for path in files:
            data = path.read_bytes()
            if path.suffix == ".py":
                compile(data, str(path), "exec")
            digest.update(path.name.encode() + b"\0" + hashlib.sha256(data).digest())
            (folder / path.name).write_bytes(data)
        (folder / ".runtime").symlink_to(runtime, target_is_directory=True)
        revision = digest.hexdigest()
        if not (releases / revision).exists():
            folder.rename(releases / revision)
    # Only this final atomic rename triggers the running extension.
    replace(ext / "current", (revision + "\n").encode())
    return revision


def active_release():
    try:
        return (Path(GLib.get_user_runtime_dir()) / "cadence-active").read_text().strip()
    except OSError:
        return None


def update():
    if not (APP / ".runtime/models/whisper.bin").is_file():
        raise SystemExit("Run ./install.sh first to install the local models.")
    for name in SHARED_ICONS:
        replace(APP / name, (ROOT / "extension" / name).read_bytes())
    for name in EDITOR + WORKER:
        data = (ROOT / name).read_bytes()
        if name.endswith(".py"):
            compile(data, name, "exec")
        replace(APP / name, data)

    if not shutil.which("gnome-shell") or "GNOME Shell 50" not in subprocess.check_output(
            ["gnome-shell", "--version"], text=True):
        return
    source = ROOT / "extension"
    schemas = EXT / "schemas"
    schemas.mkdir(parents=True, exist_ok=True)
    new_loader = replace(EXT / "extension.js", (source / "extension.js").read_bytes())
    new_loader |= replace(EXT / "metadata.json", (source / "metadata.json").read_bytes())
    for schema in (source / "schemas").glob("*.xml"):
        new_loader |= replace(schemas / schema.name, schema.read_bytes())
    if new_loader or not (schemas / "gschemas.compiled").exists():
        subprocess.run(["glib-compile-schemas", "--strict", schemas], check=True)
    # Remove the legacy auto-loaded stylesheet. The loader manages each release's CSS.
    (EXT / "stylesheet.css").unlink(missing_ok=True)
    previous = active_release()
    revision = publish(ROOT, EXT, APP / ".runtime")
    print(f"Cadence {revision[:12]} installed.")
    if new_loader:
        print("GNOME loader changed. Sign out and back in once to load it.")
    elif not previous:
        print("Cadence is inactive. The update will load when the GNOME extension resumes.")
    else:
        for _ in range(20):
            if active_release() == revision:
                print("The dictation shortcut is using this version.")
                break
            time.sleep(0.05)
        else:
            print("Awaiting activation. Cadence waits for dictation and review to finish.")

    # Keep the active release and the latest builds. Never follow the model symlink.
    builds = [p for p in (EXT / "releases").iterdir()
              if re.fullmatch("[0-9a-f]{64}", p.name) and p.is_dir() and not p.is_symlink()]
    keep = {revision, previous, active_release()}
    for path in sorted(builds, key=lambda p: p.stat().st_mtime, reverse=True)[3:]:
        if path.name not in keep:
            shutil.rmtree(path)


if __name__ == "__main__":
    update()
    if "--automatic" not in sys.argv:
        import updates
        updates.enable_timer(APP)
