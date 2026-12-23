"""Shared configuration for the editor and GNOME's dictation worker."""
from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
from gi.repository import GLib

import websites
import writing

DEFAULT_ACCENT = "green"
CONFIG = Path(GLib.get_user_config_dir()) / "cadence-dictation/settings.json"


def load(*, strict=False):
    try:
        saved = json.loads(CONFIG.read_text())
        if not isinstance(saved, dict):
            raise ValueError("Invalid settings")
    except FileNotFoundError:
        saved = {}
    except (OSError, ValueError):
        if strict:
            raise OSError("Could not read Cadence settings") from None
        saved = {}
    legacy = saved.pop("gemini", False)
    provider = saved.get("provider", "gemini" if legacy is True else "local")
    if provider not in ("local", "gemini", "antigravity", "live"):
        provider = "local"
    if saved.get("accent") not in (DEFAULT_ACCENT, "blue", "lilac", "mint", "rose", "amber"):
        saved["accent"] = DEFAULT_ACCENT
    saved["style"] = writing.normalize(saved.get("style"))
    saved["remember_tones"] = saved.get("remember_tones") is True
    for key in ("fast_light", "prepare_style"):
        saved[key] = saved.get(key, True) is True
    pair = saved.get("carried_style")
    saved["carried_style"] = None
    if isinstance(pair, dict) and not saved["remember_tones"]:
        saved["carried_style"] = writing.pair(pair)
    if saved.get("recording_mode") not in ("tap", "hold", "both"):
        saved["recording_mode"] = "both"
    if saved.get("caption_lines") not in (2, 4, 6, 10):
        saved["caption_lines"] = 6
    overrides = saved.get("app_styles")
    saved["app_styles"] = {key: writing.normalize(value) for key, value in overrides.items()
                           if key and isinstance(value, dict)} if isinstance(overrides, dict) else {}
    sites = saved.get("site_styles")
    saved["site_styles"] = {host: writing.normalize(value) for key, value in sites.items()
                            if (host := websites.hostname(key)) and isinstance(value, dict)
                            } if isinstance(sites, dict) else {}
    return {"clean": True, "preview": True, "auto": False, "words": "", "pause_media": True,
            "border": True, "shimmer": True, **saved, "provider": provider}


def save(settings):
    CONFIG.parent.mkdir(parents=True, exist_ok=True)
    temp = CONFIG.with_suffix(".tmp")
    temp.write_text(json.dumps(settings, ensure_ascii=False))
    temp.replace(CONFIG)


@contextmanager
def locked_settings():
    """Serialize the editor and F10 worker across atomic file replacements."""
    CONFIG.parent.mkdir(parents=True, exist_ok=True)
    directory = os.open(CONFIG.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(directory, fcntl.LOCK_EX)
        yield load(strict=True)
    finally:
        os.close(directory)


def update(previous, **changes):
    """Apply only the editor's changes, preserving tones picked since it opened."""
    with locked_settings() as latest:
        for key, value in changes.items():
            if key not in ("app_styles", "site_styles"):
                latest[key] = value
                continue
            before = previous[key]
            rules = latest[key]
            for target in before.keys() - value.keys():
                rules.pop(target, None)
            for target, rule in value.items():
                old = before.get(target, {})
                if old != rule:
                    rules.setdefault(target, dict(rule)).update(
                        {k: v for k, v in rule.items() if old.get(k) != v})
        save(latest)
        return latest


def remember_choice(app_id, host, field, value):
    """Update only the selected field, inheriting the rest for a new rule."""
    with locked_settings() as latest:
        if not latest["remember_tones"] or not latest["clean"]:
            return False
        rules = latest["site_styles" if host else "app_styles"]
        style = writing.resolve(latest, app_id, host)
        style[field] = value
        rules[host or app_id] = style
        save(latest)
        return True


def carry(pair, *, explicit=False):
    """Only an explicit toggle can enable memory after the editor turns it off."""
    with locked_settings() as latest:
        if not latest["clean"] or (not explicit and not latest["carried_style"]):
            return False
        latest["carried_style"] = writing.pair(pair) if pair else None
        if pair:
            latest["remember_tones"] = False
        save(latest)
        return True
