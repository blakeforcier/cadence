"""Short-lived OS context and playback. Never put an application or host in a prompt."""
from concurrent.futures import Future
import json
import sys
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


def context(target, sites, selection=True):
    if not target or not bridge:
        return {}
    try:
        result = bridge.context(target, sites=sites, selection=selection)
        if sys.platform == "win32":
            result["app"] = result.get("app", "").lower()
        result["host"] = websites.hostname(result.get("host", "")) if sites else ""
        if result.get("password"):
            result.pop("selected", None)
        return result
    except Exception:
        return {"unavailable": True}


def snapshot(target, sites, selection=True):
    result = Future()
    Thread(target=lambda: result.set_result(context(target, sites, selection)), daemon=True).start()
    return result


def matches(before, after):
    if any(x.get("password") or x.get("unavailable") for x in (before, after)):
        return False
    for key in ("app", "host", "field"):
        if before.get(key) and before.get(key) != after.get(key):
            return False
    return before.get("selected", "") == after.get("selected", "")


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
