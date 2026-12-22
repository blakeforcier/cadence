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
        for other in paths:
            if other != PATH:
                other_store = Gio.Settings.new_with_path(SCHEMA + ".custom-keybinding", other)
                if other_store.get_string("binding") == BINDING:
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
