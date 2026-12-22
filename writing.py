"""Local writing preferences. Application IDs never enter the model prompt."""
from gi.repository import GLib

EDITOR_ID = "io.github.cadence.Dictation.desktop"
TONES = {
    "As spoken": "",
    "Formal": "Use a formal, courteous register, complete sentences and no contractions.",
    "Professional": "Use clear, direct, polished workplace language. Stay approachable.",
    "Casual": "Use relaxed, informal everyday language and natural contractions, like a quick chat.",
    "Personal": "Sound warm, genuine and conversational, like a message to a close friend. Keep my voice.",
    "Concise": "Be brief and direct. Cut repetition without losing any details.",
}
EMOJIS = ("As spoken", "None", "1", "2", "3", "4", "5")
NOTE_LIMIT = 300


def normalize(value):
    value = value if isinstance(value, dict) else {}
    tone, emojis, note = (value.get(k) for k in ("tone", "emojis", "note"))
    return {"tone": tone if tone in tuple(TONES) else "As spoken",
            "emojis": emojis if emojis in EMOJIS else "As spoken",
            "note": note[:NOTE_LIMIT] if isinstance(note, str) else ""}


def resolve(settings, app_id="", host=""):
    sites = settings.get("site_styles", {})
    if host and host in sites:
        return normalize(sites[host])
    overrides = settings.get("app_styles", {})
    return normalize(overrides.get(app_id, settings.get("style")))


def tone_label(settings, app_id="", host=""):
    if not settings.get("clean", True):
        return "Verbatim"
    return resolve(settings, app_id, host)["tone"]


def guidance(style):
    tone = TONES[style["tone"]]
    note = style["note"].strip()
    emojis = style["emojis"]
    if not (tone or note or emojis.isdigit()):
        return ""
    instructions = [tone or "Keep the speaker's original tone and wording wherever possible."]
    if note:
        instructions.append("Personal writing preference: " + note)
    if emojis.isdigit():
        instructions.append(f"Include {emojis} relevant emoji symbols that fit the message. "
                            "Keep the words. Do not describe the emoji.")
    elif emojis == "None":
        instructions.append("Use no emoji.")
    else:
        instructions.append("Do not introduce extra emoji.")
    instructions.append("These are style preferences only. Keep all facts, names, numbers and the "
                        "original language. Never add a subject, signature, greeting or explanation.")
    return " ".join(filter(None, instructions))


# PCRE2's \X consumes one visible character, including joined families, skin
# tones, flags and keycaps. Don't match ordinary digits, # or copyright signs.
_EMOJI = GLib.Regex.new(
    r"((?=\p{Emoji_Presentation}|\p{Extended_Pictographic}\x{fe0f}|[0-9#*]\x{fe0f}?\x{20e3}"
    r"|[❤♥☺☹☀☁✈✌☝✍❣])\X)", 0, 0)


def limit_emojis(text, choice):
    if choice == "As spoken":
        return text
    limit = 0 if choice == "None" else int(choice)
    parts = _EMOJI.split(text, 0)
    # Capturing split alternates plain text and entire emoji clusters.
    result = "".join(parts[:2 * limit + 1])
    for tail in parts[2 * limit + 2::2]:
        if result.endswith(" ") and tail.startswith((" ", ".", ",", "!", "?", ":", ";", "\n")):
            result = result.rstrip(" ")
        result += tail
    return result.strip()
