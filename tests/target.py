"""Disposable GTK text target for the headless Wayland test."""
import os
from pathlib import Path
import gi
gi.require_version("Gtk", "4.0")
from gi.repository import Gtk, GLib

loop = GLib.MainLoop()
app = Gtk.Application(application_id="org.cadence.TestTarget")
app.register()
window = Gtk.ApplicationWindow(application=app, title="Cadence test")
view = Gtk.TextView()
window.set_child(view)
window.present()
view.grab_focus()
live_update = os.getenv("CADENCE_TEST_ANTIGRAVITY")
if live_update:
    from update import APP, EXT, active_release, publish

    def install_during_recording():
        if not (Path.home() / "recording").exists():
            return True
        # Change both imports and the helper. The current recording must finish
        # with the old version before the new helper can take over F10.
        for path, old, new in [
            ("extension/dictation.js", "const updated = false", "const updated = true"),
            ("extension/glow.js", "this.root =", "this.testVersion = 2; this.root ="),
            ("worker.py", "Wikipedia cloud test", "Wikipedia updated test"),
        ]:
            file = APP / path
            file.write_text(file.read_text().replace(old, new))
        before = active_release()
        revision = publish(APP, EXT, APP / ".runtime")
        assert before and before != revision
        assert active_release() == before
        return False

    GLib.timeout_add(50, install_during_recording)


if os.getenv("CADENCE_TEST_SHORTCUTS"):
    import shortcuts
    def check_shortcuts():
        if not (Path(os.environ["XDG_RUNTIME_DIR"]) / "cadence-active").exists():
            return True
        checks = [shortcuts.available(key) for key in ["F10", "<Alt>Tab", "<Control><Alt><Shift>F8"]]
        print("Shortcut availability", checks, flush=True)
        if checks == [False, False, True]:
            (Path.home() / "shortcut-ok").touch()
        return False
    GLib.timeout_add(50, check_shortcuts)


def changed(buf):
    if not live_update or "updated test" in buf.props.text:
        loop.quit()


view.get_buffer().connect("changed", changed)
GLib.timeout_add_seconds(45, loop.quit)
loop.run()
if os.getenv("CADENCE_TEST_SHORTCUTS"):
    assert (Path.home() / "shortcut-ok").exists()
text = view.get_buffer().props.text
assert "wikipedia" in text.lower(), f"Unexpected text {text!r}"
if live_update:
    assert text == "Wikipedia cloud testWikipedia updated test", text
    assert active_release() == (EXT / "current").read_text().strip()
elif os.getenv("CADENCE_TEST_TONE"):
    import preferences
    assert preferences.load()["app_styles"]["org.cadence.TestTarget.desktop"] == {
        "tone": "Personal", "emojis": "Moderate", "note": ""}
elif os.getenv("CADENCE_TEST_LIVE"):
    expected = "Wikipedia local test\nSecond paragraph." if os.getenv("CADENCE_TEST_FALLBACK") else "Wikipedia live test"
    assert text == expected, repr(text)
    from gi.repository import GdkPixbuf

    def greens(name):
        frame = GdkPixbuf.Pixbuf.new_from_file(str(Path.home() / (name + ".png")))
        pixels = frame.get_pixels()
        # Sample inside the glow, beyond the two-pixel recording line.
        return [pixels[y * frame.get_rowstride() + x * frame.get_n_channels() + 1]
                for x, y in [(4, 360), (1275, 360), (280, 4), (280, 715)]]

    idle, speaking = greens("idle"), greens("speaking")
    assert all(b > a + 8 for a, b in zip(idle, speaking)), (idle, speaking)
    print("Cadence voice glow verified on all four edges")
elif os.getenv("CADENCE_TEST_GEMINI"):
    assert text == "Wikipedia cloud test"
print("Wayland test passed", text, flush=True)
