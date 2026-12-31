"""Check the focused XWayland chat box without reading its text."""
import json
import os
import re
import socket
import struct
import sys
import time


def assistant(pid):
    """Only trust a local reply from the focused Unreal Editor process."""
    with socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET) as client:
        client.settimeout(0.55)
        try:
            client.connect(f"\0cadence-assistant-{pid}")
        except ConnectionRefusedError:
            return "unavailable"
        peer, uid, _ = struct.unpack("iII", client.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
        if peer != pid or uid != os.geteuid():
            return None
        token = client.recv(33)
        if re.fullmatch(b"[A-F0-9]{32}", token):
            return [pid, token.decode("ascii")]
        return None


def snapshot(pid):
    """Identify one focused multiline editor without requesting any prompt text."""
    import gi
    gi.require_version("Atspi", "2.0")
    from gi.repository import Atspi

    Atspi.set_timeout(150, 250)
    state, match = Atspi.StateType, Atspi.CollectionMatchType
    rule = Atspi.MatchRule.new(Atspi.StateSet.new([state.FOCUSED, state.EDITABLE, state.MULTI_LINE]),
                               match.ALL, {}, match.ALL, [Atspi.Role.ENTRY], match.ANY, [], match.ALL, False)
    desktop = Atspi.get_desktop(0)
    app = next((a for a in desktop if a and a.get_process_id() == pid), None)
    if not app:
        return None
    frames = [w for w in app if w and w.get_role() == Atspi.Role.FRAME
              and w.get_state_set().contains(state.ACTIVE)]
    if len(frames) != 1:
        return None
    frame = frames[0]
    # Requesting attributes wakes Chromium's accessibility tree on first use.
    frame.get_attributes()
    for attempt in range(4):
        if attempt:
            time.sleep(.04)
            frame.clear_cache()
            if not frame.get_state_set().contains(state.ACTIVE):
                return None
        fields = frame.get_matches(rule, Atspi.CollectionSortOrder.CANONICAL, 2, True)
        if not fields:
            continue
        if len(fields) != 1:
            return None
        field = fields[0]
        states = field.get_state_set()
        if (field.get_role() != Atspi.Role.ENTRY or
                not all(states.contains(s) for s in (state.ENABLED, state.FOCUSED, state.EDITABLE,
                                                      state.MULTI_LINE, state.SHOWING, state.VISIBLE)) or
                field.get_attributes().get("text-input-type", "").lower() == "password" or
                field.get_n_selections() != 0):
            return None
        cursor, length = field.get_caret_offset(), field.get_character_count()
        if 0 <= cursor <= length and frame.path and field.path:
            return [pid, frame.path, field.path, cursor, length]
        return None
    return None


if __name__ == "__main__":
    pid = int(sys.argv[1])
    result = assistant(pid) if sys.argv[2] == "unrealeditor" else snapshot(pid)
    if result:
        print(result if isinstance(result, str) else json.dumps(result))
