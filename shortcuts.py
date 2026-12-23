"""Opt-in, per-user GNOME shortcut. Only touch our own custom entry."""
from pathlib import Path
import shlex
from gi.repository import Gio

SCHEMA = "org.gnome.settings-daemon.plugins.media-keys"
KEY = "custom-keybindings"
PATH = "/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/cadence-dictation/"
BINDING = "<Control><Super>space"
APP = Path(__file__).resolve().parent / "cadence.py"


def settings():
    source = Gio.SettingsSchemaSource.get_default()
    if not source.lookup(SCHEMA, True) or not source.lookup(SCHEMA + ".custom-keybinding", True):
        return None
    return Gio.Settings.new(SCHEMA)


def enabled():
    store = settings()
    return store is not None and PATH in store.get_strv(KEY)


def set_enabled(active):
    store = settings()
    if not store:
        raise RuntimeError("GNOME shortcuts unavailable.")
    paths = list(store.get_strv(KEY))
    custom = Gio.Settings.new_with_path(SCHEMA + ".custom-keybinding", PATH)
    if active:
        keys = desktop_keys()
        if keys and any(same_key(value, BINDING) for value in keys.get_strv(HOTKEY)):
            raise RuntimeError("This shortcut is already used for dictation.")
        for other in paths:
            if other != PATH:
                other_store = Gio.Settings.new_with_path(SCHEMA + ".custom-keybinding", other)
                if same_key(other_store.get_string("binding"), BINDING):
                    raise RuntimeError("This shortcut is already in use.")
        custom.set_string("name", "Cadence quick dictation")
        custom.set_string("command", shlex.join(["/usr/bin/python3", str(APP), "--quick"]))
        custom.set_string("binding", BINDING)
        if PATH not in paths:
            paths.append(PATH)
    elif PATH in paths:
        paths.remove(PATH)
        for key in ("name", "binding", "command"):
            custom.reset(key)
    if not store.set_strv(KEY, paths):
        raise RuntimeError("GNOME could not save the shortcut.")
    Gio.Settings.sync()


UUID = "cadence@local"
SCHEMA_ID = "org.gnome.shell.extensions.cadence"
HOTKEY = "cadence-dictate"


def desktop_keys():
    from gi.repository import GLib
    directory = Path(GLib.get_user_data_dir()) / "gnome-shell/extensions" / UUID / "schemas"
    if not (directory / "gschemas.compiled").exists():
        return None
    source = Gio.SettingsSchemaSource.new_from_directory(
        str(directory), Gio.SettingsSchemaSource.get_default(), False)
    schema = source.lookup(SCHEMA_ID, False)
    if schema:
        return Gio.Settings.new_full(schema, None, None)
    return None


def register_extension(active):
    source = Gio.SettingsSchemaSource.get_default()
    if not source.lookup("org.gnome.shell", True):
        return
    shell = Gio.Settings.new("org.gnome.shell")
    key = "enabled-extensions"
    entries = shell.get_strv(key)
    if active and UUID not in entries and UUID not in shell.get_strv("disabled-extensions"):
        shell.set_strv(key, [*entries, UUID])
    elif not active:
        for name in (key, "disabled-extensions"):
            current = shell.get_strv(name)
            if UUID in current:
                shell.set_strv(name, [entry for entry in current if entry != UUID])
        keys = desktop_keys()
        if keys:
            keys.reset(HOTKEY)
    Gio.Settings.sync()


def parse_accelerator(text):
    """Convert a typed shortcut to GTK syntax, retaining GNOME keysyms."""
    from gi.repository import Gdk, Gtk
    import hotkeys
    text = text.strip()
    if text.lower() == "off":
        return ""
    if text.startswith("<"):
        valid, key, state = Gtk.accelerator_parse(text)
    else:
        *parts, name = [part.strip() for part in text.split("+")]
        mods = dict(ctrl="Control", control="Control", shift="Shift", alt="Alt",
                    super="Super", win="Super", meta="Super")
        if any(part.lower() not in mods for part in parts):
            raise ValueError("Use Ctrl, Alt, Shift or Super with one key.")
        parts = [mods[part.lower()] for part in parts]
        if len(set(parts)) != len(parts):
            raise ValueError("Use each modifier only once.")
        aliases = {"enter":"Return", "return":"Return", "esc":"Escape", "space":"space",
                   "backspace":"BackSpace", "pageup":"Page_Up", "pagedown":"Page_Down",
                   "page up":"Page_Up", "page down":"Page_Down", "capslock":"Caps_Lock",
                   "printscreen":"Print", "scrolllock":"Scroll_Lock"}
        for word in ("Left", "Right", "Up", "Down", "Delete", "Insert", "End", "Home", "Tab", "Escape", "Pause"):
            aliases[word.lower()] = word
        aliases.update({symbol:key.lower() for symbol,key in hotkeys.SYMBOLS.items()})
        aliases["'"] = "apostrophe"
        if name.lower().startswith("f") and name[1:].isdigit():
            name = name.upper()
        name = aliases.get(name.lower(), name)
        valid, key, state = Gtk.accelerator_parse("".join(f"<{p}>" for p in parts) + name)
    if not valid or not key or Gdk.keyval_name(key).startswith(("Control_", "Alt_", "Shift_", "Super_", "Meta_")):
        raise ValueError("Use one key with optional modifiers, or enter Off.")
    if key == Gdk.KEY_Escape and not state:
        raise ValueError("Escape is already used to cancel recording.")
    if state & ~(Gdk.ModifierType.SHIFT_MASK | Gdk.ModifierType.CONTROL_MASK |
                 Gdk.ModifierType.ALT_MASK | Gdk.ModifierType.SUPER_MASK):
        raise ValueError("Use Ctrl, Alt, Shift or Super with one key.")
    return Gtk.accelerator_name(Gdk.keyval_to_lower(key), state)


def same_key(first, second):
    from gi.repository import Gtk
    if not first or not second:
        return first == second
    return Gtk.accelerator_parse(first) == Gtk.accelerator_parse(second)


def available(binding):
    """Ask the running extension to test a grab before changing our binding."""
    from gi.repository import GLib
    if not binding:
        return True
    store = settings()
    for path in store.get_strv(KEY) if store else ():
        entry = Gio.Settings.new_with_path(SCHEMA + ".custom-keybinding", path)
        if same_key(entry.get_string("binding"), binding):
            return False
    if not (Path(GLib.get_user_runtime_dir()) / "cadence-active").exists():
        # Offline GNOME settings and isolated editor tests have no running shell.
        return True
    try:
        result = Gio.bus_get_sync(Gio.BusType.SESSION, None).call_sync(
            "org.gnome.Shell", "/io/github/Cadence/Shortcuts", "io.github.Cadence.Shortcuts",
            "Available", GLib.Variant("(s)", (binding,)), GLib.VariantType.new("(b)"),
            Gio.DBusCallFlags.NO_AUTO_START, 1500, None)
        return result.unpack()[0]
    except GLib.Error:
        raise RuntimeError("Could not check the shortcut. Make sure the Cadence extension is running.") from None


def display_key(binding):
    from gi.repository import Gdk, Gtk
    ok, key, state = Gtk.accelerator_parse(binding)
    if not ok:
        return binding
    prefix = "".join(name + "+" for name, mask in (
        ("Ctrl", Gdk.ModifierType.CONTROL_MASK), ("Alt", Gdk.ModifierType.ALT_MASK),
        ("Shift", Gdk.ModifierType.SHIFT_MASK), ("Super", Gdk.ModifierType.SUPER_MASK)) if state & mask)
    symbol = Gdk.keyval_name(key)
    return prefix + (symbol.upper() if len(symbol) == 1 else symbol)
