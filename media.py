"""Pause active MPRIS players for the lifetime of one microphone recording."""
import fcntl
from pathlib import Path
import select
import sys
from gi.repository import Gio, GLib

PLAYER = "org.mpris.MediaPlayer2.Player"
PATH = "/org/mpris/MediaPlayer2"
PROPS = "org.freedesktop.DBus.Properties"
DBUS = "org.freedesktop.DBus"


def begin():
    # The pipe closes even if GNOME or the recorder exits unexpectedly. Keep
    # player calls off the audio thread and never inherit the worker's stdout.
    try:
        helper = Gio.Subprocess.new([sys.executable, "-I", str(Path(__file__).resolve())],
                                    Gio.SubprocessFlags.STDIN_PIPE | Gio.SubprocessFlags.STDOUT_SILENCE)
        return helper.get_stdin_pipe()
    except GLib.Error:
        return None


def call(bus, name, interface, method, args=None):
    path = "/org/freedesktop/DBus" if interface == DBUS else PATH
    return bus.call_sync(name, path, interface, method, args, None,
                         Gio.DBusCallFlags.NO_AUTO_START, 400, None).unpack()


def properties(bus, owner):
    return call(bus, owner, PROPS, "GetAll", GLib.Variant("(s)", (PLAYER,)))[0]


def track(info):
    metadata = info.get("Metadata", {})
    return tuple(metadata.get(k) for k in ("mpris:trackid", "xesam:url", "xesam:title"))


def owner_of(bus, name):
    return call(bus, DBUS, DBUS, "GetNameOwner", GLib.Variant("(s)", (name,)))[0]


def pause_players(bus, finished):
    paused = {}
    for name in call(bus, DBUS, DBUS, "ListNames")[0]:
        if not name.startswith("org.mpris.MediaPlayer2.") or finished():
            continue
        try:
            owner = owner_of(bus, name)
            if owner in paused:
                continue
            info = properties(bus, owner)
            if (info.get("PlaybackStatus") == "Playing" and info.get("CanPause") and
                    info.get("CanPlay") and info.get("CanControl", True) and not finished()):
                call(bus, owner, PLAYER, "Pause")
                paused[owner] = (name, track(info))
        except GLib.Error:
            continue
    return paused


def resume_players(bus, paused):
    for owner, (name, original) in paused.items():
        try:
            if owner_of(bus, name) != owner:
                continue
            info = properties(bus, owner)
            if (info.get("PlaybackStatus") == "Paused" and track(info) == original
                    and info.get("CanPlay") and info.get("CanControl", True)):
                call(bus, owner, PLAYER, "Play")
        except GLib.Error:
            continue


def run():
    bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
    # An overlapping F10 and editor session must both end before playback.
    lock = Path(GLib.get_user_runtime_dir()) / "cadence-media.lock"
    with lock.open("a") as guard:
        fcntl.flock(guard, fcntl.LOCK_SH)
        paused = pause_players(bus, lambda: bool(select.select([sys.stdin], [], [], 0)[0]))
        sys.stdin.buffer.read()
        if paused:
            fcntl.flock(guard, fcntl.LOCK_EX)
            resume_players(bus, paused)


if __name__ == "__main__":
    try:
        run()
    except (OSError, GLib.Error):
        pass  # A missing desktop bus must never interrupt dictation.
