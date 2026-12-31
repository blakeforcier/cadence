"""Windows services for Cadence. No clipboard, keystrokes or external processes."""
import ctypes as c
import ntpath
import re
import threading
import time
from urllib.parse import urlsplit
from uuid import UUID

P, I, W = c.c_void_p, c.c_int, c.c_wchar_p
U = c.c_uint32
ref = c.byref
user, kernel = c.WinDLL("user32"), c.WinDLL("kernel32", use_last_error=True)
ole, auto, rt = c.WinDLL("ole32"), c.WinDLL("oleaut32"), c.WinDLL("combase")
vault = c.WinDLL("advapi32", use_last_error=True)
kernel.OpenProcess.restype = user.GetForegroundWindow.restype = P
kernel.CreateFileW.restype = kernel.CreateEventW.restype = P
auto.SysAllocString.restype = P
INVALID_HANDLE = P(-1).value


def _guid(s):
    return c.create_string_buffer(UUID(s).bytes_le, 16)


def _check(hr):
    if hr < 0:
        raise OSError(hr)


def _invoke(obj, slot, *args):
    table = c.cast(obj, c.POINTER(c.POINTER(P)))[0]
    fn = c.WINFUNCTYPE(I, P, *map(type, args))(table[slot])
    return fn(obj, *args)


class _Com:
    """Own returned interface references for the lifetime of this apartment."""
    def __enter__(self):
        self.refs = []
        hr = rt.RoInitialize(1)
        if hr != -2147417850:  # RPC_E_CHANGED_MODE on an existing STA
            _check(hr)
        self.uninit = hr >= 0
        return self

    def __exit__(self, *_):
        for obj in reversed(self.refs):
            _invoke(obj, 2)  # IUnknown.Release
        if self.uninit:
            rt.RoUninitialize()

    def own(self, obj):
        if not obj:
            raise OSError("Missing interface")
        self.refs.append(obj)
        return obj

    def get(self, obj, slot, *args, kind=P):
        out = kind()
        _check(_invoke(obj, slot, *args, c.pointer(out)))
        return self.own(out) if kind is P else out.value


def _string(obj, slot, *args):
    bstr = P()
    _check(_invoke(obj, slot, *args, c.pointer(bstr)))
    try:
        return c.wstring_at(bstr, auto.SysStringLen(bstr)) if bstr else ""
    finally:
        auto.SysFreeString(bstr)


def _foreground(pid, hwnd):
    owner = I()
    return (hwnd == user.GetForegroundWindow() and
            user.GetWindowThreadProcessId(P(hwnd), ref(owner)) and owner.value == pid)


def window_icon(target):
    """Copy the active window's borrowed icon. Never wait on a hung app."""
    from PySide6.QtGui import QImage
    pid, hwnd = target
    if not _foreground(pid, hwnd):
        return None
    icon = P()
    user.SendMessageTimeoutW(P(hwnd), 0x7f, 1, 0, 0x22, 25, ref(icon))  # WM_GETICON, ICON_BIG
    if not icon.value:
        user.GetClassLongPtrW.restype = P
        icon.value = user.GetClassLongPtrW(P(hwnd), -14) or user.GetClassLongPtrW(P(hwnd), -34)
    if icon.value:
        return QImage.fromHICON(icon.value)


def _app(pid):
    handle = P(kernel.OpenProcess(0x1000, False, pid))
    if not handle:
        return ""
    try:
        buf = c.create_unicode_buffer(32768)
        if kernel.QueryFullProcessImageNameW(handle, 0, buf, ref(I(len(buf)))):
            return ntpath.basename(buf.value)
        return ""
    finally:
        kernel.CloseHandle(handle)


def _runtime_id(element):
    array, lo, hi = P(), I(), I()
    _check(_invoke(element, 4, c.pointer(array)))
    if not array:
        return ""
    try:
        _check(auto.SafeArrayGetLBound(array, 1, ref(lo)))
        _check(auto.SafeArrayGetUBound(array, 1, ref(hi)))
        parts = []
        for index in range(lo.value, hi.value + 1):
            value = I()
            _check(auto.SafeArrayGetElement(array, ref(I(index)), ref(value)))
            parts.append(str(value.value))
        return ".".join(parts)
    finally:
        auto.SafeArrayDestroy(array)


def _selection_range(com, element):
    pattern = com.get(element, 16, I(10014))  # TextPattern
    ranges = com.get(pattern, 5)  # GetSelection
    if com.get(ranges, 3, kind=I) != 1:
        raise OSError("No single text range")
    return com.get(ranges, 4, I(0))


def _selected(com, element):
    span = _selection_range(com, element)
    return _string(span, 12, I(-1))  # TextRange.GetText


def _caret(com, element):
    # CompareEndpoints and MoveEndpointByUnit operate on a detached UIA
    # range. Never select text in the app or read the document's contents.
    span = _selection_range(com, element)
    if com.get(span, 5, I(0), span, I(1), kind=I):
        return None
    moved = com.get(span, 14, I(0), I(0), I(-262144), kind=I)
    return -moved if -262144 < moved <= 0 else None


def _writable_value(com, element):
    try:
        vpat = com.get(element, 16, I(10002))  # ValuePattern
        return not bool(com.get(vpat, 5, kind=I))  # CurrentIsReadOnly
    except OSError:
        return None


def _has_pattern(com, element, pattern_id):
    try:
        com.get(element, 16, I(pattern_id))
        return True
    except OSError:
        return False


def _is_text_field(com, element):
    """Accept editable native/web text controls while rejecting read-only pages."""
    control = com.get(element, 21, kind=I)
    if control == 50004:  # Edit
        return _writable_value(com, element) is not False
    if control == 50003:  # Editable ComboBox (e.g. ARIA role="combobox" composers)
        return _writable_value(com, element) is True and _has_pattern(com, element, 10014)
    if control in (50030, 50026):  # Editable Document or contenteditable Group
        if _has_pattern(com, element, 10032):  # TextEditPattern
            return True
        return _writable_value(com, element) is True and _has_pattern(com, element, 10014)
    return False


class _Overlapped(c.Structure):
    _fields_ = [("Internal", c.c_size_t), ("InternalHigh", c.c_size_t),
                ("Offset", U), ("OffsetHigh", U), ("hEvent", P)]


def _unreal_assistant(pid):
    """Verify Unreal Editor's embedded AI Assistant over a same-PID named pipe."""
    pipe = rf"\\.\pipe\cadence-assistant-{pid}"
    handle = kernel.CreateFileW(W(pipe), U(0x80000000), U(0), P(None), U(3), U(0x40000000), P(None))
    if handle == INVALID_HANDLE and c.get_last_error() == 231:  # ERROR_PIPE_BUSY
        if kernel.WaitNamedPipeW(W(pipe), U(450)):
            handle = kernel.CreateFileW(W(pipe), U(0x80000000), U(0), P(None), U(3), U(0x40000000), P(None))
    if not handle or handle == INVALID_HANDLE:
        return None
    event = None
    try:
        server_pid = U()
        if not kernel.GetNamedPipeServerProcessId(P(handle), ref(server_pid)) or server_pid.value != pid:
            return None
        event = kernel.CreateEventW(P(None), I(1), I(0), P(None))
        if not event:
            return None
        ov = _Overlapped(hEvent=event)
        buf = c.create_string_buffer(33)
        read = U()
        ok = kernel.ReadFile(P(handle), buf, U(33), ref(read), ref(ov))
        if not ok:
            err = c.get_last_error()
            if err != 997:  # ERROR_IO_PENDING
                return None
            if kernel.WaitForSingleObject(P(event), U(550)) != 0:
                kernel.CancelIoEx(P(handle), ref(ov))
                kernel.GetOverlappedResult(P(handle), ref(ov), ref(read), I(1))
                return None
            if not kernel.GetOverlappedResult(P(handle), ref(ov), ref(read), I(0)):
                return None
        token = buf.raw[:read.value]
        return token.decode("ascii") if re.fullmatch(rb"[A-F0-9]{32}", token) else None
    finally:
        if event:
            kernel.CloseHandle(P(event))
        kernel.CloseHandle(P(handle))


def _hostname(address):
    if not address or any(ch.isspace() or ord(ch) < 32 for ch in address):
        return ""
    try:
        explicit = "://" in address.split("?", 1)[0].split("#", 1)[0]
        url = urlsplit(address if explicit else "//" + address)
        if (url.scheme not in ("", "http", "https") or not url.hostname or
                "@" in url.netloc or "\\" in url.netloc or url.port == 0):
            return ""
        host = url.hostname.encode("idna").decode("ascii").lower()
        return host if all(ch.isalnum() or ch in ".-:_" for ch in host) else ""
    except ValueError:
        return ""


class _Variant(c.Structure):
    _fields_ = [("vt", c.c_ushort), ("reserved", c.c_ushort * 3),
                ("bstr", P), ("extra", P)]


def _chrome(com, ui, hwnd):
    root = com.get(ui, 6, P(hwnd))  # ElementFromHandle
    walker = com.get(ui, 16)  # RawViewWalker
    for name in ("OmniboxViewViews", "Chrome_OmniboxView"):
        value = _Variant(vt=8, bstr=auto.SysAllocString(name))
        try:
            cond = com.get(ui, 23, I(30012), value)  # ClassName
        finally:
            auto.VariantClear(ref(value))
        try:
            box = com.get(root, 5, I(4), cond)  # FindFirst(Descendants)
        except OSError:
            continue
        if any(com.get(box, n, kind=I) for n in (26, 35, 38)):
            return ""  # focused, password, or offscreen
        parent = box
        toolbar = False
        for _ in range(32):
            parent = com.get(walker, 3, parent)
            control = com.get(parent, 21, kind=I)
            if control == 50030:  # never accept a web document's own edit box
                return ""
            toolbar |= control == 50021
            if com.get(ui, 3, parent, root, kind=I):
                if toolbar:
                    return _hostname(_string(com.get(box, 16, I(10002)), 4))
                return ""
    return ""


def _belongs_to_window(com, ui, focus, hwnd):
    # Chromium may expose an editor owned by a child renderer process.
    # Only accept it if its UIA ancestors reach the exact foreground window.
    root = com.get(ui, 6, P(hwnd))
    walker = com.get(ui, 16)
    node = focus
    for _ in range(192):
        node = com.get(walker, 3, node)
        if com.get(ui, 3, node, root, kind=I):
            return True
    return False


def context(target, sites=False, selection=False, caret=False):
    """Return only foreground metadata and an explicitly requested selection."""
    result = dict(app="", host="", password=False, selected="", field="")
    empty = result.copy()
    try:
        pid, hwnd = target
        if not _foreground(pid, hwnd):
            return empty
        result["app"] = _app(pid)
        if result["app"].lower() == "unrealeditor.exe":
            token = _unreal_assistant(pid)
            if token and _foreground(pid, hwnd):
                result.update(field=f"unreal:{pid}:{token}", text_field=True, caret=0)
            return result if _foreground(pid, hwnd) else empty
        with _Com() as com:
            ui = P()
            cls = _guid("ff48dba4-60ef-4201-aa87-54103eef594e")
            iid = _guid("30cbe57d-d9d0-452a-ab13-7ac5ac4825ee")
            _check(ole.CoCreateInstance(ref(cls), None, 1, ref(iid), ref(ui)))
            com.own(ui)
            focus = com.get(ui, 8)
            if com.get(focus, 20, kind=I) != pid:
                try:
                    if not _belongs_to_window(com, ui, focus, hwnd):
                        return empty
                except OSError:
                    return empty
            if not _foreground(pid, hwnd):
                return empty
            result["password"] = bool(com.get(focus, 35, kind=I))
            try:
                result["field"] = _runtime_id(focus)
            except OSError:
                pass
            # UIA Edit controls and writable web/combobox editors confirm an
            # editable destination. Read-only pages and terminals do not.
            if result["field"] and not result["password"]:
                try:
                    result["text_field"] = _is_text_field(com, focus)
                    if caret and result["text_field"]:
                        result["caret"] = _caret(com, focus)
                except OSError:
                    pass
            if selection and not result["password"]:
                try:
                    result["selected"] = _selected(com, focus)
                except OSError:
                    pass
            if sites and result["app"].lower() == "chrome.exe":
                try:
                    result["host"] = _chrome(com, ui, hwnd)
                except OSError:
                    pass
            if not com.get(ui, 3, focus, com.get(ui, 8), kind=I):
                return empty
            if com.get(focus, 35, kind=I):
                result.update(password=True, selected="")
        return result if _foreground(pid, hwnd) else empty
    except OSError:
        if _foreground(pid, hwnd):
            empty.update(app=result["app"], password=result["password"])
        return empty
    except (TypeError, ValueError, c.ArgumentError):
        return empty


class _Credential(c.Structure):
    _fields_ = [("flags", I), ("type", I), ("target", W), ("comment", W),
                ("modified", I * 2), ("size", I), ("blob", P), ("persist", I),
                ("count", I), ("attrs", P), ("alias", W), ("username", W)]


def keyring(action, value=""):
    """Read returns a string. Writes and idempotent deletes return booleans."""
    name = "Cadence/Gemini"
    read = action in ("read", "get", "load")
    try:
        if read:
            ptr = c.POINTER(_Credential)()
            if not vault.CredReadW(name, 1, 0, ref(ptr)):
                return ""
            try:
                cred = ptr.contents
                if cred.blob and 0 < cred.size <= 2560:
                    try:
                        return c.string_at(cred.blob, cred.size).decode("utf-16-le")
                    finally:
                        c.memset(cred.blob, 0, cred.size)
            finally:
                vault.CredFree(ptr)
        elif action in ("store", "write", "set", "save") and isinstance(value, str):
            if value and len(value) <= 1280 and "\0" not in value:
                data = c.create_string_buffer(value.encode("utf-16-le"))
                try:
                    if len(data) - 1 > 2560:
                        return False
                    cred = _Credential(type=1, target=name, username="Gemini",
                                       persist=2, size=len(data)-1, blob=c.addressof(data))
                    return bool(vault.CredWriteW(ref(cred), 0))
                finally:
                    c.memset(data, 0, len(data))
        elif action in ("remove", "delete"):
            return bool(vault.CredDeleteW(name, 1, 0)) or c.get_last_error() == 1168
    except (OSError, ValueError, TypeError, c.ArgumentError):
        pass
    return "" if read else False


def _await_result(com, op, kind=P):
    """IAsyncOperation<T> via IAsyncInfo.Status and GetResults."""
    iid = _guid("00000036-0000-0000-c000-000000000046")
    info = com.get(op, 0, c.pointer(iid))
    deadline = time.monotonic() + 2
    while com.get(info, 7, kind=I) == 0:
        if time.monotonic() >= deadline:
            _invoke(info, 9)  # Cancel
            raise TimeoutError()
        time.sleep(.01)
    return com.get(op, 8, kind=kind)


def _sessions(com):
    name = "Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager"
    iid = _guid("2050c4ee-11a0-57de-aed7-c97c70338245")
    string, factory = P(), P()
    _check(rt.WindowsCreateString(name, len(name), ref(string)))
    try:
        _check(rt.RoGetActivationFactory(string, ref(iid), ref(factory)))
    finally:
        rt.WindowsDeleteString(string)
    manager = _await_result(com, com.get(com.own(factory), 6))
    view = com.get(manager, 7)  # GetSessions
    for i in range(com.get(view, 7, kind=I)):
        yield com.get(view, 6, I(i))


def _status(session):
    with _Com() as com:
        return com.get(com.get(session, 9), 7, kind=I)  # PlaybackInfo.PlaybackStatus


def _command(com, session, slot):
    return _await_result(com, com.get(session, slot), c.c_ubyte)


class _Media:
    """Keep the actual session interfaces in their original worker apartment."""
    def __init__(self):
        self.ready = threading.Event()
        self.finish = threading.Event()
        self.thread = threading.Thread(target=self.run, daemon=True)

    def run(self):
        held = []
        try:
            with _Com() as com:
                try:
                    for session in _sessions(com):
                        if self.finish.is_set():
                            break
                        try:
                            if _status(session) == 4 and _command(com, session, 11):
                                held.append(session)  # Playing and TryPauseAsync succeeded
                        except OSError:
                            continue
                except OSError:
                    pass
                self.ready.set()
                if not held:
                    return
                # Allow the transport to publish its new state. Relinquish
                # ownership once the user changes playback during dictation.
                time.sleep(.25)
                while held and not self.finish.is_set():
                    for session in held.copy():
                        try:
                            if _status(session) == 5:  # Paused
                                continue
                        except OSError:
                            pass
                        held.remove(session)
                    self.finish.wait(.25)
                for session in held:
                    try:
                        if _status(session) == 5:
                            _command(com, session, 10)  # TryPlayAsync
                    except OSError:
                        continue
        except OSError:
            pass
        finally:
            self.ready.set()


def pause():
    """Return a single-use token. Pass it to resume even on cancellation."""
    try:
        token = _Media()
        token.thread.start()
        if token.ready.wait(3):
            return token
        token.finish.set()
    except (OSError, RuntimeError):
        pass
    return None


def resume(token):
    if isinstance(token, _Media):
        token.finish.set()
        token.thread.join(3)
