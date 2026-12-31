"""Short-lived OS context and playback. Never put an application or host in a prompt."""
from concurrent.futures import Future
import json
import sys
import time
from threading import Event, Thread
import websites
import writing

if sys.platform == "darwin":
    from desktop import mac_bridge as bridge
elif sys.platform == "win32":
    from desktop import windows_bridge as bridge
else:
    bridge = None


def rules(settings):
    try:
        data = json.loads(settings.value("writing", "{}"))
    except (ValueError, TypeError):
        data = {}
    return {name: data.get(name, {}) if isinstance(data, dict) and isinstance(data.get(name), dict)
            else {} for name in ("app_styles", "site_styles", "style")}


def save(settings, data):
    settings.setValue("writing", json.dumps(data, ensure_ascii=False))


def scope(info):
    host = info.get("host")
    return ("site_styles", host) if host else ("app_styles", info.get("app", ""))


def context(target, sites, selection=True, *, caret=False):
    if not target or not bridge:
        return {}
    try:
        result = bridge.context(target, sites=sites, selection=selection, caret=caret)
        if sys.platform == "win32":
            result["app"] = result.get("app", "").lower()
        result["host"] = websites.hostname(result.get("host", "")) if sites else ""
        if not result.get("app") and not result.get("field"):
            result["unavailable"] = True
        if result.get("password"):
            result.pop("selected", None)
        return result
    except Exception:
        return {"unavailable": True}


ELECTRON_APPS = frozenset((
    "com.t3tools.t3code", "t3 code.exe", "t3code.exe",
    "antigravity.exe", "chatgpt.exe",
    "code.exe", "cursor.exe", "windsurf.exe",
    "slack.exe", "discord.exe", "notion.exe", "electron.exe",
))
CHROMIUM_APPS = ELECTRON_APPS | frozenset((
    "chrome.exe", "msedge.exe", "brave.exe", "vivaldi.exe", "opera.exe",
))


def _chromium(info):
    return info.get("app", "").lower() in CHROMIUM_APPS


def _electron(info):
    return info.get("app", "").lower() in ELECTRON_APPS


def snapshot(target, sites, selection=True, *, caret=False):
    result = Future()

    def capture():
        def read():
            return context(target, sites, selection, caret=True) if caret else context(target, sites, selection)
        first = read()
        # Electron can publish its accessibility tree just after the shortcut;
        # browsers only need a retry when no focused field was reported yet.
        retry = (not first.get("password") and (
            (_electron(first) and not first.get("text_field")) or
            (_chromium(first) and not first.get("field"))
        ))
        if retry:
            time.sleep(.05)
            current = read()
            if not matches(first, current):
                current["unavailable"] = True
            first = current
        result.set_result(first)

    Thread(target=capture, daemon=True).start()
    return result


def mismatch(before, after):
    if before.get("password") or after.get("password"):
        return "The destination is a protected field."
    if before.get("unavailable") or after.get("unavailable"):
        return "Cadence could not verify the original field."
    for key, label in (("app", "app"), ("host", "website"), ("field", "text field")):
        if before.get(key) and before.get(key) != after.get(key):
            return f"The original {label} changed or is unavailable."
    if before.get("selected", "") != after.get("selected", ""):
        return "The selection changed."
    return ""


def matches(before, after):
    return not mismatch(before, after)


def recheck(target, before, selection):
    def read():
        if before.get("pinned"):
            return context(target, bool(before.get("host")), False, caret=True)
        return context(target, bool(before.get("host")), selection)

    current = read()
    # Retry an incomplete accessibility response once, never a positive
    # mismatch or protected field. Do not replay any paste or keystrokes.
    keys = ("app", "host", "field")
    missing = any(before.get(k) and not current.get(k) for k in keys)
    if _chromium(before) and before.get("text_field") and not current.get("text_field"):
        missing = True
    if (not current.get("password") and before.get("field") and missing and
            not any(before.get(k) and current.get(k) and before[k] != current[k] for k in keys) and
            before.get("selected", "") == current.get("selected", "")):
        time.sleep(.05)
        current = read()
    return current


def editable(info):
    app = info.get("app", "").lower()
    terminal = any(name in app for name in ("terminal", "iterm", "wezterm", "powershell",
                   "cmd.exe", "pwsh.exe", "conhost", "mintty", "putty", "alacritty", "ghostty"))
    return bool(app and not terminal and info.get("field")
                and not info.get("password") and not info.get("unavailable"))


def supports_paragraphs(info):
    return editable(info) and bool(info.get("text_field"))


def supports_cursor(info):
    """A stable native field and collapsed insertion point, never a selection."""
    return bool(editable(info) and (info.get("text_field") or info.get("single_line"))
                and not info.get("selected") and type(info.get("caret")) is int and info["caret"] >= 0)


class Media:
    """Even a quick cancellation must release a late pause."""
    def __init__(self):
        self.done = Event()
        if bridge:
            Thread(target=self.run, daemon=False).start()

    def run(self):
        try:
            token = bridge.pause()
            self.done.wait()
            if token:
                bridge.resume(token)
        except Exception:
            pass

    def finish(self):
        self.done.set()


def applications():
    """Local identifiers for the app rule picker. No window titles."""
    from pathlib import Path
    import plistlib
    if sys.platform == "darwin":
        for folder in (Path("/Applications"), Path("/System/Applications"), Path.home() / "Applications"):
            for path in folder.glob("*.app/Contents/Info.plist"):
                try:
                    name = plistlib.loads(path.read_bytes()).get("CFBundleIdentifier")
                    if isinstance(name, str) and name:
                        yield name
                except (OSError, ValueError, plistlib.InvalidFileException):
                    continue
    elif sys.platform == "win32":
        import winreg
        for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            try:
                with winreg.OpenKey(hive, r"Software\Microsoft\Windows\CurrentVersion\App Paths") as key:
                    for i in range(winreg.QueryInfoKey(key)[0]):
                        name = winreg.EnumKey(key, i).lower()
                        if name.endswith(".exe"):
                            yield name
            except OSError:
                continue
        yield from ("chrome.exe", "notepad.exe", "msedge.exe", "winword.exe", "outlook.exe")


def tray_launch():
    if sys.platform == "darwin":
        # The embedded launcher passes its own arguments to Python. Cocoa
        # still sees the original process arguments supplied by open --args.
        from Foundation import NSProcessInfo
        return "--tray" in NSProcessInfo.processInfo().arguments()
    if sys.platform != "win32":
        return False
    # Preview 2's native launcher supplies its own argv to Python.
    import ctypes
    command_line = ctypes.WinDLL("kernel32").GetCommandLineW
    command_line.restype = ctypes.c_wchar_p
    return command_line().rstrip().endswith(" --tray")


def login_item(enable=None):
    """Read or change only Cadence's own per-user startup entry."""
    from pathlib import Path
    import plistlib
    import updates
    if sys.platform == "win32":
        import winreg
        exe = updates.ROOT.parent / "Cadence.exe"
        if not exe.is_file():
            return False
        access = winreg.KEY_READ if enable is None else winreg.KEY_SET_VALUE | winreg.KEY_QUERY_VALUE
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run",
                                0, access) as key:
                name = "CadenceDictation"
                if enable:
                    winreg.SetValueEx(key, name, 0, winreg.REG_SZ, f'"{exe}" --tray')
                elif enable is False:
                    winreg.DeleteValue(key, name)
                return winreg.QueryValueEx(key, name)[0] in (f'"{exe}"', f'"{exe}" --tray')
        except FileNotFoundError:
            return False
    if sys.platform == "darwin":
        bundle = updates.ROOT.parents[2]
        if bundle.suffix != ".app" or not (bundle / "Contents/MacOS/Cadence").is_file():
            return False
        label = "io.github.blakeforcier.cadence.login"
        path = Path.home() / "Library/LaunchAgents" / (label + ".plist")
        args = ["/usr/bin/open", "-g", str(bundle)]
        def item(arguments):
            return plistlib.dumps(dict(Label=label, ProgramArguments=arguments, RunAtLoad=True))
        data = item(args + ["--args", "--tray"])
        if enable:
            updates.atomic(path, data)
        elif enable is False:
            path.unlink(missing_ok=True)
        # Keep previous sign-in choices intact until explicitly changed.
        return path.is_file() and path.read_bytes() in (data, item(args))
    return False


HISTORY_LIMIT = 20


def history_path():
    from pathlib import Path
    from PySide6.QtCore import QStandardPaths
    folder = QStandardPaths.writableLocation(QStandardPaths.AppLocalDataLocation)
    return Path(folder or Path.home() / ".local/share/Cadence") / "history.json"


def _write_history(path, items):
    import os
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC
    fd = os.open(temp, flags, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(items, handle, ensure_ascii=False)
    except Exception:
        temp.unlink(missing_ok=True)
        raise
    temp.replace(path)


def load_history(path=None):
    target = path or history_path()
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
        if not isinstance(data, list):
            return []
        return [item for item in data
                if isinstance(item, dict) and isinstance(item.get("text"), str)
                and item["text"].strip()][:HISTORY_LIMIT]
    except (OSError, ValueError):
        return []


def append_history(text, kind="dictate", path=None):
    """Save a completed dictation locally, capped at HISTORY_LIMIT entries."""
    cleaned = text.strip() if isinstance(text, str) else ""
    if not cleaned:
        return
    target = path or history_path()
    try:
        items = load_history(target)
        entry = {"text": cleaned, "time": int(time.time()), "kind": kind}
        if items and items[0].get("text") == cleaned:
            items[0] = entry
        else:
            items.insert(0, entry)
        _write_history(target, items[:HISTORY_LIMIT])
    except OSError:
        pass


def clear_history(path=None):
    target = path or history_path()
    try:
        _write_history(target, [])
    except OSError:
        pass
