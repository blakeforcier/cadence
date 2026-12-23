"""Playback ownership tests. All media calls use mocks or a private bus."""
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import patch

from gi.repository import Gio, GLib
if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import media


class MediaTests(unittest.TestCase):
    def test_only_resume_same_paused_track_and_owner(self):
        playing = dict(PlaybackStatus="Playing", CanPause=True, CanPlay=True,
                       Metadata={"mpris:trackid": "/audio/one"})
        name = "org.mpris.MediaPlayer2.player"
        for status, track, owner in [("Stopped", "/audio/one", ":1.1"),
                                     ("Playing", "/audio/one", ":1.1"),
                                     ("Paused", "/audio/two", ":1.1"),
                                     ("Paused", "/audio/one", ":1.2")]:
            with self.subTest(status=status, track=track, owner=owner), \
                    patch("media.owner_of", return_value=owner), \
                    patch("media.properties", return_value=dict(playing, PlaybackStatus=status,
                                                                Metadata={"mpris:trackid": track})), \
                    patch("media.call") as call:
                media.resume_players(None, {":1.1": (name, media.track(playing))})
                call.assert_not_called()

    def test_skip_inactive_or_incapable_players(self):
        for status, pause, play in [("Stopped", True, True), ("Paused", True, True),
                                    ("Playing", False, True), ("Playing", True, False)]:
            with patch("media.call", return_value=(["org.mpris.MediaPlayer2.demo"],)) as call, \
                    patch("media.owner_of", return_value=":1.1"), \
                    patch("media.properties", return_value=dict(PlaybackStatus=status, CanPause=pause,
                                                                CanPlay=play)):
                self.assertEqual(media.pause_players(None, lambda: False), {})
                self.assertEqual(call.call_count, 1)

    def test_audio_lifecycle_on_private_bus(self):
        with TemporaryDirectory() as folder:
            subprocess.run(["dbus-run-session", "--", sys.executable, str(Path(__file__).resolve()), folder],
                           check=True, timeout=15)


def integration(folder):
    import os
    os.environ["XDG_RUNTIME_DIR"] = folder
    from audio import Recorder
    bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
    info = Gio.DBusNodeInfo.new_for_xml('''<node><interface name="org.mpris.MediaPlayer2.Player">
        <method name="Pause"/><method name="Play"/>
        <property name="PlaybackStatus" type="s" access="read"/>
        <property name="CanPause" type="b" access="read"/>
        <property name="CanPlay" type="b" access="read"/>
        <property name="Metadata" type="a{sv}" access="read"/>
    </interface></node>''')
    events = []
    status = "Playing"

    def invoke(conn, sender, path, iface, method, params, invocation):
        nonlocal status
        events.append(method)
        status = "Paused" if method == "Pause" else "Playing"
        invocation.return_value(None)

    def get(conn, sender, path, iface, key):
        if key == "PlaybackStatus":
            return GLib.Variant("s", status)
        if key == "Metadata":
            return GLib.Variant("a{sv}", {"mpris:trackid": GLib.Variant("o", "/song")})
        return GLib.Variant("b", True)

    bus.register_object(media.PATH, info.interfaces[0], invoke, get, None)
    media.call(bus, media.DBUS, media.DBUS, "RequestName",
               GLib.Variant("(su)", ("org.mpris.MediaPlayer2.CadenceTest", 0)))

    def wait(count):
        deadline = time.monotonic() + 2
        while len(events) < count and time.monotonic() < deadline:
            GLib.MainContext.default().iteration(False)
            time.sleep(.005)
        assert len(events) == count, events

    mic = Recorder("audiotestsrc wave=sine is-live=true")
    mic.start(mic.stop, mic.stop, pause_media=True)
    wait(1)
    mic.stop()
    mic.stop()
    wait(2)
    mic.start(mic.stop, mic.stop, pause_media=True)
    wait(3)
    time.sleep(.6)
    mic.finish()
    wait(4)
    assert events == ["Pause", "Play", "Pause", "Play"], events
    mic.start(mic.stop, mic.stop, pause_media=False)
    assert mic.media_pipe is None
    mic.stop()


if __name__ == "__main__":
    integration(sys.argv[1])
