"""Per-device dictation accelerators. Never register bare typing keys."""
import string

FUNCTIONS = ("F10", "F7", "F6", "F12", "F1", "F2", "F3", "F4", "F5", "F8", "F9", "F11")
KEYS = ("Space", *string.ascii_uppercase, *string.digits, *FUNCTIONS)


def combinations(platform):
    if platform == "darwin":
        return ("Ctrl+Option", "Ctrl+Shift", "Option+Shift", "Cmd+Shift", "Cmd+Option", "Ctrl+Cmd")
    return ("Ctrl+Shift", "Ctrl+Alt", "Alt+Shift", "Ctrl+Super" if platform == "linux" else "Ctrl+Win")


def choices(platform):
    functions = [key for key in FUNCTIONS if not (platform == "win32" and key == "F12")]
    return [*functions, "Off", *(f"{mods}+{key}" for mods in combinations(platform) for key in KEYS)]


def gnome(value):
    if value == "Off":
        return ""
    *mods, key = value.split("+")
    prefix = "".join("<Control>" if mod == "Ctrl" else f"<{mod}>" for mod in mods)
    return prefix + (key.lower() if key not in FUNCTIONS else key)


def windows(value):
    *mods, key = value.split("+")
    mask = {"Ctrl": 2, "Shift": 4, "Alt": 1, "Win": 8}
    code = 0x6f + int(key[1:]) if key in FUNCTIONS else (32 if key == "Space" else ord(key))
    return code, 0x4000 | sum(mask[m] for m in mods)  # MOD_NOREPEAT


def mac(value):
    # Carbon virtual key codes use physical positions on an ANSI keyboard.
    codes = dict(zip(string.ascii_uppercase,
                     (0,11,8,2,14,3,5,4,34,38,40,37,46,45,31,35,12,15,1,17,32,9,13,7,16,6)))
    codes.update(zip(string.digits, (29,18,19,20,21,23,22,26,28,25)))
    codes.update({f"F{i}": k for i, k in enumerate((122,120,99,118,96,97,98,100,101,109,103,111), 1)})
    codes["Space"] = 49
    *mods, key = value.split("+")
    mask = {"Cmd": 256, "Shift": 512, "Option": 2048, "Ctrl": 4096}
    return codes[key], sum(mask[m] for m in mods)
