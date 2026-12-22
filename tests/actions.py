"""Exercise the real GTK buffer with the shell's toolbar and simulated speech."""
import gi
gi.require_version("Gtk", "4.0")
from gi.repository import Gtk, GLib

loop = GLib.MainLoop()
window = Gtk.Window(title="Cadence actions")
view = Gtk.TextView()
window.set_child(view)
window.present()
view.grab_focus()
buf = view.get_buffer()
changes = []


def changed(buf):
    text = buf.props.text
    changes.append(text)
    print("Test buffer", repr(text), flush=True)
    if text == "Welcome 🦊 Tuesday." and changes.count(text) == 2:
        GLib.timeout_add(100, lambda: buf.place_cursor(buf.get_start_iter()))


buf.connect("changed", changed)
GLib.timeout_add(16100, loop.quit)
loop.run()
assert buf.props.text == "Welcome 🦊 Tuesday.", changes
assert changes.count("Welcome 🦊 Friday.") == 3, changes
assert "um Welcome 🦊 Friday." in changes
assert changes.count("Welcome 🦊 Monday.") == 2, changes
assert changes.count("Welcome 🦊 Tuesday.") == 2, changes
print("Wayland test passed for voice edits and toolbar")
