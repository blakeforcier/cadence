"""Shortcut presets, parsing and native physical key codes."""
import string

FUNCTIONS = ("F10", "F7", "F6", "F12", "F1", "F2", "F3", "F4", "F5", "F8", "F9", "F11")
KEYS = ("Space", *string.ascii_uppercase, *string.digits, *FUNCTIONS)
WIN_MODS = {"Ctrl": 2, "Alt": 1, "Shift": 4, "Win": 8}
RIGHT_ALT = "Right Alt"
RIGHT_OPTION = "Right Option"
VK_RIGHT_OPTION = 61
VK_RMENU = 0xA5
MAC_MODS = {"Ctrl": 4096, "Option": 2048, "Shift": 512, "Cmd": 256}
WIN = {k: ord(k) for k in string.ascii_uppercase + string.digits}
WIN.update({f"F{i}": 0x6f + i for i in range(1, 25)})
WIN.update({f"Num{i}": 96 + i for i in range(10)})
WIN.update(Backspace=8, Tab=9, Enter=13, Pause=19, CapsLock=20, Escape=27, Space=32,
           PageUp=33, PageDown=34, End=35, Home=36, Left=37, Up=38, Right=39, Down=40,
           PrintScreen=44, Insert=45, Delete=46, Menu=93, NumMultiply=106, NumAdd=107,
           NumSubtract=109, NumDecimal=110, NumDivide=111, NumLock=144, ScrollLock=145,
           VolumeMute=173, VolumeDown=174, VolumeUp=175, NextTrack=176, PrevTrack=177,
           MediaStop=178, PlayPause=179, Semicolon=186, Equal=187, Comma=188, Minus=189,
           Period=190, Slash=191, Grave=192, BracketLeft=219, Backslash=220,
           BracketRight=221, Quote=222, IntlBackslash=226)

# Carbon virtual keys are physical positions, including punctuation on ANSI keyboards.
MAC = dict(zip(string.ascii_uppercase,
               (0,11,8,2,14,3,5,4,34,38,40,37,46,45,31,35,12,15,1,17,32,9,13,7,16,6)))
MAC.update(zip(string.digits, (29,18,19,20,21,23,22,26,28,25)))
MAC.update({f"F{i}": k for i, k in enumerate(
    (122,120,99,118,96,97,98,100,101,109,103,111,105,107,113,106,64,79,80,90), 1)})
MAC.update({f"Num{i}": k for i, k in enumerate((82,83,84,85,86,87,88,89,91,92))})
MAC.update(Backspace=51, Tab=48, Enter=36, Escape=53, Space=49, PageUp=116, PageDown=121,
           End=119, Home=115, Left=123, Up=126, Right=124, Down=125, Insert=114, Delete=117,
           NumMultiply=67, NumAdd=69, NumSubtract=78, NumDecimal=65, NumDivide=75, NumClear=71,
           NumEnter=76, NumEqual=81, Semicolon=41, Equal=24, Comma=43, Minus=27, Period=47,
           Slash=44, Grave=50, BracketLeft=33, Backslash=42, BracketRight=30, Quote=39,
           IntlBackslash=10, VolumeMute=74, VolumeDown=73, VolumeUp=72)

SYMBOLS = dict(zip(";,./`[]\\'-=", ("Semicolon", "Comma", "Period", "Slash", "Grave",
                 "BracketLeft", "BracketRight", "Backslash", "Quote", "Minus", "Equal")))


def combinations(platform):
    if platform == "darwin":
        return ("Ctrl+Option", "Ctrl+Shift", "Option+Shift", "Cmd+Shift", "Cmd+Option", "Ctrl+Cmd")
    return ("Ctrl+Shift", "Ctrl+Alt", "Alt+Shift", "Ctrl+Super" if platform == "linux" else "Ctrl+Win")


def choices(platform):
    """Suggested shortcuts only. Capture and manual entry accept many more."""
    functions = [key for key in FUNCTIONS if not (platform == "win32" and key == "F12")]
    if platform == "win32":
        functions.insert(1, RIGHT_ALT)
    elif platform == "darwin":
        functions.insert(1, RIGHT_OPTION)
    keys = [k for k in KEYS if k != "F12" or platform != "win32"]
    return [*functions, "Off", *(f"{mods}+{key}" for mods in combinations(platform) for key in keys)]


def normalize(value, platform):
    if not isinstance(value, str):
        raise ValueError("Enter a shortcut.")
    if value.strip().lower() == "off":
        return "Off"
    if platform == "win32" and value.strip().lower() in ("right alt", "rightalt", "ralt"):
        return RIGHT_ALT
    macos = platform == "darwin"
    if macos and value.strip().lower() in ("right option", "rightoption", "roption", "right ⌥"):
        return RIGHT_OPTION
    codes = MAC if macos else WIN
    names = {key.lower(): key for key in codes}
    names.update(SYMBOLS)
    names.update({"esc": "Escape", "return": "Enter", "del": "Delete",
                  "pgup": "PageUp", "pgdn": "PageDown", "ins": "Insert"})
    aliases = {"control":"Ctrl", "ctrl":"Ctrl", "shift":"Shift", "alt":"Option" if macos else "Alt",
               "super":"Cmd" if macos else "Win", "meta":"Cmd" if macos else "Win"}
    aliases.update({"cmd":"Cmd", "option":"Option", "command":"Cmd"} if macos else
                   {"win":"Win", "windows":"Win"})
    *mods, name = [part.strip().lower() for part in value.split("+")]
    if name not in names or any(mod not in aliases for mod in mods):
        raise ValueError("Press a key with optional modifiers, or enter Off.")
    key = names[name]
    if platform == "win32" and key == "F12":
        raise ValueError("Windows reserves F12 for debugging.")
    mods = [aliases[mod] for mod in mods]
    if len(set(mods)) != len(mods):
        raise ValueError("Use each modifier only once.")
    return "+".join([*(m for m in (MAC_MODS if macos else WIN_MODS) if m in mods), key])


def from_native(code, modifiers, platform):
    if platform == "darwin" and code == VK_RIGHT_OPTION and not modifiers:
        return RIGHT_OPTION
    if platform == "win32" and code == VK_RMENU and not modifiers:
        return RIGHT_ALT
    codes = MAC if platform == "darwin" else WIN
    key = next((name for name, number in codes.items() if code == number), None)
    if not key:
        raise ValueError("This key is unavailable. Try another key or type the shortcut.")
    return normalize("+".join([*modifiers, key]), platform)


def gnome(value):
    if value == "Off":
        return ""
    *mods, key = value.split("+")
    prefix = "".join("<Control>" if mod == "Ctrl" else f"<{mod}>" for mod in mods)
    return prefix + (key.lower() if key not in FUNCTIONS else key)


def windows(value):
    *mods, key = normalize(value, "win32").split("+")
    if key == RIGHT_ALT:
        return VK_RMENU, 0x4000
    return WIN[key], 0x4000 | sum(WIN_MODS[m] for m in mods)  # MOD_NOREPEAT


def mac(value):
    *mods, key = normalize(value, "darwin").split("+")
    if key == RIGHT_OPTION:
        return VK_RIGHT_OPTION, 0
    return MAC[key], sum(MAC_MODS[m] for m in mods)


def typing_key(value):
    """Ask before an unmodified or Shift-only shortcut takes over typing."""
    *mods, key = value.split("+")
    return (not set(mods) - {"Shift"} and
            (len(key) == 1 or key in SYMBOLS.values() or key.startswith("Num") or
             key in ("Space", "Tab", "Enter", "Delete", "Backspace", "Escape", "CapsLock")))
