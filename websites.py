"""Resolve an active Chrome web document in a short-lived, local AT-SPI client."""
import re
import subprocess
import sys
import time
from urllib.parse import urlsplit


def hostname(value, *, require_url=False):
    """Keep only an exact, canonical HTTP(S) host. Reject ambiguous input."""
    if not isinstance(value, str):
        return ""
    value = value.strip()
    if not value or "\\" in value or any(ord(c) < 32 for c in value):
        return ""
    if not require_url and "://" not in value:
        value = "https://" + value
    try:
        url = urlsplit(value)
        if url.scheme not in ("https", "http") or not url.hostname or url.username is not None:
            return ""
        if url.port == 0:
            return ""
        host = url.hostname.removesuffix(".").encode("idna").decode().lower()
    except ValueError:
        return ""
    if len(host) > 253 or not all(re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label)
                                  for label in host.split(".")):
        return ""
    return host


def is_browser(app_id):
    return app_id.lower() in ("google-chrome.desktop", "google-chrome-beta.desktop",
                              "google-chrome-unstable.desktop", "chromium.desktop",
                              "chromium-browser.desktop", "chromium_chromium.desktop")


def browser_pid(context):
    pid = context.get("pid", 0)
    return pid if isinstance(pid, int) and pid > 0 and is_browser(context.get("appId", "")) else 0


def lookup(pid):
    # Isolate AT-SPI's own main loop and cache from recording and the next tab.
    try:
        result = subprocess.run([sys.executable, __file__, str(pid)], stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL,
                                timeout=0.65, check=True)
        return hostname(result.stdout.decode())
    except (OSError, subprocess.SubprocessError, UnicodeError):
        return ""


def active_host(pid):
    import gi
    gi.require_version("Atspi", "2.0")
    from gi.repository import Atspi

    Atspi.set_timeout(100, 200)
    role = Atspi.Role
    state = Atspi.StateType

    def children(node):
        for i in range(node.get_child_count()):
            child = node.get_child_at_index(i)
            if child:
                yield child

    def documents(node, depth=0):
        # Walk the browser frame's layout containers only. Stop before page
        # contents and embedded frames. Ignore toolbars and the list of tabs.
        if depth >= 14:
            return
        for child in children(node):
            kind = child.get_role()
            if kind == role.DOCUMENT_WEB:
                if child.get_state_set().contains(state.SHOWING):
                    yield child
            elif kind in (role.PANEL, role.FILLER, role.SPLIT_PANE, role.ROOT_PANE, role.SCROLL_PANE):
                yield from documents(child, depth + 1)

    desktop = Atspi.get_desktop(0)
    app = next((app for app in children(desktop) if app.get_process_id() == pid), None)
    if not app:
        return ""
    frames = [w for w in children(app) if w.get_role() == role.FRAME
              and w.get_state_set().contains(state.ACTIVE)]
    if len(frames) != 1:
        return ""
    frame = frames[0]
    # Chrome initially exposes a placeholder until an accessibility client
    # requests the frame's attributes. Give it a moment to publish the tree.
    frame.get_attributes()
    for attempt in range(4):
        if attempt:
            time.sleep(0.04)
            frame.clear_cache()
        docs = list(documents(frame))
        if docs:
            if len(docs) != 1:
                return ""
            uri = docs[0].get_document_attribute_value("URI")
            if uri:
                return hostname(uri, require_url=True)
    return ""


if __name__ == "__main__":
    print(active_host(int(sys.argv[1])))
