"""Local writing preferences. Application IDs never enter the model prompt."""
import re
try:
    from gi.repository import GLib
except ImportError:
    from PySide6.QtCore import QRegularExpression
    GLib = None

EDITOR_ID = "io.github.cadence.Dictation.desktop"
TONES = {
    "As spoken": "",
    "Formal": "Use a formal, courteous register, complete sentences and no contractions.",
    "Professional": "Use clear, direct, polished workplace language. Stay approachable.",
    "Casual": "Use relaxed, informal everyday language and natural contractions, like a quick chat.",
    "Personal": "Sound warm, genuine and conversational, like a message to a close friend. Keep my voice.",
    "Concise": "Be brief and direct. Cut repetition without losing any details.",
}
EMOJI_GUIDES = {
    "Light": "Use emoji sparingly, mainly for greetings, thanks or clear emotion.",
    "Moderate": "Add natural, relevant emoji to friendly messages. Leave neutral details plain.",
    "Expressive": "Use playful, varied emoji throughout the message where they fit the meaning.",
}
EMOJIS = ("As spoken", "None", *EMOJI_GUIDES)
_LEGACY = {"1": "Light", "2": "Moderate", "3": "Moderate", "4": "Expressive", "5": "Expressive"}
NOTE_LIMIT = 300


def normalize(value):
    value = value if isinstance(value, dict) else {}
    tone, emojis, note = (value.get(k) for k in ("tone", "emojis", "note"))
    if isinstance(emojis, str):
        emojis = _LEGACY.get(emojis, emojis)
    return {"tone": tone if tone in tuple(TONES) else "As spoken",
            "emojis": emojis if emojis in EMOJIS else "As spoken",
            "note": note[:NOTE_LIMIT] if isinstance(note, str) else ""}


def pair(style):
    clean = normalize(style)
    return {field: clean[field] for field in ("tone", "emojis")}


def resolve(settings, app_id="", host=""):
    sites = settings.get("site_styles", {})
    if host and host in sites:
        return normalize(sites[host])
    overrides = settings.get("app_styles", {})
    return normalize(overrides.get(app_id, settings.get("style")))


def effective(settings, app_id="", host=""):
    style = resolve(settings, app_id, host)
    if settings.get("carried_style"):
        style.update(pair(settings["carried_style"]))
    return style


def tone_label(settings, app_id="", host=""):
    if not settings.get("clean", True):
        return "Verbatim"
    return effective(settings, app_id, host)["tone"]


def quick_light(style):
    """Only emoji placement remains after a successful SMART transcription."""
    return style["tone"] == "As spoken" and style["emojis"] == "Light" and not style["note"].strip()


def guidance(style):
    tone = TONES[style["tone"]]
    note = style["note"].strip()
    emojis = style["emojis"]
    if not (tone or note or emojis in EMOJI_GUIDES):
        return ""
    instructions = [tone or "Keep the speaker's original tone and wording wherever possible."]
    if note:
        instructions.append("Personal writing preference: " + note)
    if emojis in EMOJI_GUIDES:
        instructions.append(f"Emoji level: {emojis}. {EMOJI_GUIDES[emojis]} "
                            "Fit the length and tone. Use actual symbols, never descriptions or "
                            "shortcodes. Keep the words. Avoid emoji for serious or sensitive messages.")
    elif emojis == "None":
        instructions.append("Use no emoji.")
    else:
        instructions.append("Do not introduce extra emoji.")
    instructions.append("These are style preferences only. Keep all facts, names, numbers and the "
                        "original language. Never add a subject, signature, greeting or explanation.")
    return " ".join(filter(None, instructions))


# PCRE2's \X consumes one visible character, including joined families, skin
# tones, flags and keycaps. Don't match ordinary digits, # or copyright signs.
_PATTERN = (
    r"((?=\p{Emoji_Presentation}|\p{Extended_Pictographic}\x{fe0f}|[0-9#*]\x{fe0f}?\x{20e3}"
    r"|[❤♥☺☹☀☁✈✌☝✍❣])\X)")


_EMOJI = GLib.Regex.new(_PATTERN, 0, 0) if GLib else QRegularExpression(_PATTERN)


def _parts(text):
    if GLib:
        return _EMOJI.split(text, 0)
    # Qt reports UTF-16 offsets. Slice bytes so a surrogate pair stays together.
    encoded = text.encode("utf-16-le")
    pieces, pos = [], 0
    matches = _EMOJI.globalMatch(text)
    while matches.hasNext():
        match = matches.next()
        pieces.extend([encoded[pos:match.capturedStart() * 2].decode("utf-16-le"), match.captured()])
        pos = match.capturedEnd() * 2
    return pieces + [encoded[pos:].decode("utf-16-le")]


def _limit_emojis(text, limit):
    parts = _parts(text)
    # Capturing split alternates plain text and entire emoji clusters.
    result = "".join(parts[:2 * limit + 1])
    for tail in parts[2 * limit + 2::2]:
        if result.endswith(" ") and tail.startswith((" ", ".", ",", "!", "?", ":", ";", "\n")):
            result = result.rstrip(" ")
        result += tail
    return result.strip()


# If the editor skipped emoji, use a matching cue instead of generic padding.
_SOCIAL = (
    (r"\b(birthday|congratulations|congrats|celebrate|celebrating)\b", "🎉🥳"),
    (r"\b(thanks|thank|appreciate|grateful)\b", "🙏😊"),
    (r"\b(love|miss you|sweetheart)\b", "❤️🥰"),
    (r"\b(excited|amazing|awesome|fantastic|great news)\b", "🙌✨"),
    (r"\b(hi|hey|hello|bye)\b", "👋😊"),
)
_TOPICS = (
    (r"\b(coffee|café)\b", "☕"),
    (r"\b(photos?|pictures?|camera)\b", "📸"),
    (r"\b(meet|meeting|calendar|tomorrow|schedule)\b", "📅"),
)
_SERIOUS = re.compile(r"\b(sorry|condolences|grief|loss|funeral|hospital|sick|passed away|died|death)\b", re.I)


def apply_emojis(text, level):
    if level == "As spoken":
        return text
    if level == "None":
        return _limit_emojis(text, 0)
    # Limit density rather than requiring a quota. Only fill in when the model
    # supplied no emoji at all and the message has a recognizable cue.
    words = len(text.split())
    ceiling = {"Light": 1 + words // 50, "Moderate": 2 + words // 25,
               "Expressive": 3 + words // 12}[level]
    if len(_parts(text)) > 1:
        return _limit_emojis(text, ceiling)
    if not text.strip() or _SERIOUS.search(text):
        return text
    cues = _SOCIAL if level == "Light" else _SOCIAL + _TOPICS
    for pattern, symbols in cues:
        if re.search(pattern, text, re.I):
            extra = symbols if level == "Expressive" else _limit_emojis(symbols, 1)
            return text.rstrip() + " " + extra
    return text
