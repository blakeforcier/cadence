"""Disposable GTK text target for the headless Wayland test."""
import os
from pathlib import Path
import gi
gi.require_version("Gtk", "4.0")
from gi.repository import Gtk, GLib, Gdk

t3 = os.getenv("CADENCE_TEST_T3")
loop = GLib.MainLoop()
app = Gtk.Application(application_id="com.t3tools.T3Code" if t3 else "org.cadence.TestTarget")
app.register()
window = Gtk.ApplicationWindow(application=app, title="Cadence test")
view = Gtk.TextView()
if t3 == "switch":
    fields = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
    other = Gtk.TextView()
    for widget in (view, other):
        widget.set_size_request(400, 90)
        fields.append(widget)
    window.set_child(fields)

    def switch_field():
        other.grab_focus()
        return False

    GLib.timeout_add(5100, switch_field)
else:
    window.set_child(view)
window.present()
view.grab_focus()
clipboard_test = os.getenv("CADENCE_TEST_CLIPBOARD")
if clipboard_test:
    clipboard = view.get_clipboard()
    if clipboard_test == "files":
        mime = "text/uri-list"
        original = b"file:///tmp/cadence-example.txt\r\n"
    else:
        mime = "image/png"
        original = (Path(__file__).resolve().parents[1] / "extension/antigravity.png").read_bytes()

    def offer():
        if not window.is_active():
            return True
        clipboard.set_content(Gdk.ContentProvider.new_for_bytes(mime, GLib.Bytes.new(original)))
        return False

    GLib.timeout_add(100, offer)
    restored = []

    def verify_clipboard():
        def check(cb, result):
            stream, actual = cb.read_finish(result)
            data = bytearray()
            while chunk := stream.read_bytes(65536, None).get_data():
                data.extend(chunk)
            restored.append((actual, data))
            loop.quit()

        def check_text(cb, result):
            restored.append(cb.read_text_finish(result))
            loop.quit()

        if clipboard_test == "race":
            clipboard.read_text_async(None, check_text)
        else:
            clipboard.read_async([mime], 0, None, check)
        return False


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
    if clipboard_test:
        if clipboard_test == "race":
            clipboard.set("New copy during paste")
        GLib.timeout_add(900, verify_clipboard)
    elif not live_update or "updated test" in buf.props.text:
        loop.quit()


view.get_buffer().connect("changed", changed)
GLib.timeout_add_seconds(14 if clipboard_test or t3 else 45, loop.quit)
if t3 == "switch":
    GLib.timeout_add(8200, loop.quit)
loop.run()
if os.getenv("CADENCE_TEST_SHORTCUTS"):
    assert (Path.home() / "shortcut-ok").exists()
text = view.get_buffer().props.text
if t3 == "switch":
    assert not text and not other.get_buffer().props.text
    assert (Path.home() / "reviewed-switch").exists()
    print("Cadence held the result for a different empty field")
else:
    assert "wikipedia" in text.lower(), f"Unexpected text {text!r}"
if clipboard_test:
    assert restored == (["New copy during paste"] if clipboard_test == "race" else [(mime, original)])
    print("Cadence clipboard verified", clipboard_test)
if live_update:
    assert text == "Wikipedia cloud testWikipedia updated test", text
    assert active_release() == (EXT / "current").read_text().strip()
elif os.getenv("CADENCE_TEST_TONE"):
    import preferences
    assert preferences.load()["app_styles"]["org.cadence.TestTarget.desktop"] == {
        "tone": "Personal", "emojis": "Moderate", "note": ""}
elif os.getenv("CADENCE_TEST_LIVE"):
    expected = "Wikipedia local test\nSecond paragraph." if os.getenv("CADENCE_TEST_FALLBACK") else "Wikipedia live test"
    if t3 != "switch":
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
