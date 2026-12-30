"""Global dictation shortcut and the foreground destination for paste."""
import ctypes as ct
from ctypes import wintypes
import sys
import time
from threading import Event, Thread

import hotkeys

from PySide6.QtCore import QAbstractNativeEventFilter, QTimer


def show_editor(hwnd):
    api = ct.windll.user32
    window = wintypes.HWND(hwnd)
    if not api.IsWindowVisible(window):
        api.ShowWindow(window, 5)  # SW_SHOW


class RightAlt:
    """Windows cannot register a side-specific modifier with RegisterHotKey.

    Only run the hook for this binding. Keep its message loop off the UI
    thread so a slow foreground accessibility query cannot time it out.
    """
    def __init__(self, pressed, released):
        self.pressed, self.released = pressed, released
        self.down = False
        self.ready = Event()
        self.handle = None
        self.thread = Thread(target=self.run, daemon=True, name="Cadence Right Alt")

    def consume(self, vk, up, api):
        if vk != hotkeys.VK_RMENU:
            return False
        if up:
            if not self.down:
                return False
            self.down = False
            self.released.emit(time.monotonic())
        elif not self.down:
            # AltGr layouts synthesize Ctrl before Right Alt. Leave those and
            # chords started with another modifier to Windows.
            if any(api.GetAsyncKeyState(k) & 0x8000 for k in (16, 17, 0xA4, 91, 92)):
                return False
            self.down = True
            # Measure taps here, before the GUI thread starts the microphone.
            self.pressed.emit(time.monotonic())
        return True

    def run(self):
        try:
            self.listen()
        finally:
            self.ready.set()  # Always unblock bind(), even if API setup fails.

    def listen(self):
        api = ct.WinDLL("user32")
        proc = ct.WINFUNCTYPE(ct.c_ssize_t, ct.c_int, wintypes.WPARAM, wintypes.LPARAM)
        api.SetWindowsHookExW.restype = wintypes.HANDLE
        api.SetWindowsHookExW.argtypes = [ct.c_int, proc, wintypes.HINSTANCE, wintypes.DWORD]
        api.CallNextHookEx.restype = ct.c_ssize_t
        api.CallNextHookEx.argtypes = [wintypes.HANDLE, ct.c_int, wintypes.WPARAM, wintypes.LPARAM]
        api.UnhookWindowsHookEx.argtypes = [wintypes.HANDLE]

        @proc
        def dispatch(code, message, address):
            if code == 0 and message in (0x100, 0x101, 0x104, 0x105):
                vk = wintypes.DWORD.from_address(address).value
                if self.consume(vk, message in (0x101, 0x105), api):
                    return 1
            return api.CallNextHookEx(None, code, message, address)

        msg = wintypes.MSG()
        api.PeekMessageW(ct.byref(msg), None, 0, 0, 0)  # create the thread queue
        self.handle = api.SetWindowsHookExW(13, dispatch, None, 0)  # WH_KEYBOARD_LL
        self.ready.set()
        if self.handle:
            try:
                while api.GetMessageW(ct.byref(msg), None, 0, 0) > 0:
                    api.DispatchMessageW(ct.byref(msg))
            finally:
                api.UnhookWindowsHookEx(self.handle)

    def start(self):
        try:
            self.thread.start()
        except RuntimeError:
            return False
        self.ready.wait()
        return bool(self.handle)

    def stop(self):
        ct.windll.user32.PostThreadMessageW(self.thread.native_id, 0x12, 0, 0)  # WM_QUIT
        self.thread.join(1)


class Windows(QAbstractNativeEventFilter):
    ID = 0x4344
    registered = False

    def __init__(self, app, pressed, released):
        super().__init__()
        self.extra = {}
        self.right_alt = None
        self.api = ct.windll.user32
        self.api.GetForegroundWindow.restype = wintypes.HWND
        self.pressed = pressed
        self.released = released
        self.timer = QTimer(app)
        self.timer.timeout.connect(self.check_release)
        app.installNativeEventFilter(self)
        app.aboutToQuit.connect(self.unregister)

    def unregister(self):
        self.timer.stop()
        if self.right_alt:
            self.right_alt.stop()
            self.right_alt = None
        if self.registered:
            self.api.UnregisterHotKey(None, self.ID)
            self.registered = False

    def bind(self, value):
        # Reserve the replacement first. A collision leaves the old key usable.
        if value == "Off":
            self.unregister()
            return True
        key, mask = hotkeys.windows(value)
        if key == hotkeys.VK_RMENU:
            if self.right_alt:
                return True
            hook = RightAlt(self.pressed, self.released)
            if not hook.start():
                return False
            self.unregister()
            self.right_alt = hook
            return True
        new_id = self.ID ^ 1
        if not self.api.RegisterHotKey(None, new_id, mask, key):
            return False
        self.unregister()
        self.ID, self.key, self.registered = new_id, key, True
        return True

    def nativeEventFilter(self, kind, address):
        msg = wintypes.MSG.from_address(int(address))
        if msg.message == 0x312 and msg.wParam in self.extra:
            self.extra[msg.wParam].emit()
            return True, 0
        if self.registered and msg.message == 0x312 and msg.wParam == self.ID:  # WM_HOTKEY
            self.timer.start(15)
            self.pressed.emit(time.monotonic())
            return True, 0
        return False, 0

    def ancillary(self, kind, signal):
        ident, mask, code = (0x4348, 0x4000, 27) if kind == "escape" else (0x4349, 0x400a, 32)
        if ident in self.extra:
            if signal is None:
                self.api.UnregisterHotKey(None, ident)
                del self.extra[ident]
            return True
        if signal is None:
            return True
        if self.api.RegisterHotKey(None, ident, mask, code):
            self.extra[ident] = signal
            return True
        return False

    def modifiers_down(self):
        return any(self.api.GetAsyncKeyState(k) & 0x8000 for k in (16, 17, 18, 91, 92))

    def select_previous(self, count):
        if self.modifiers_down():
            return False
        self.api.keybd_event(16, 0, 0, 0)
        for _ in range(count):
            self.api.keybd_event(37, 0, 1, 0)
            self.api.keybd_event(37, 0, 3, 0)
        self.api.keybd_event(16, 0, 2, 0)
        return True

    def erase(self):
        self.api.keybd_event(8, 0, 0, 0)
        self.api.keybd_event(8, 0, 2, 0)
        return True

    def check_release(self):
        if not self.api.GetAsyncKeyState(self.key) & 0x8000:
            self.timer.stop()
            self.released.emit(time.monotonic())

    def focus(self, target):
        pid, hwnd = target
        owner = wintypes.DWORD()
        self.api.GetWindowThreadProcessId(wintypes.HWND(hwnd), ct.byref(owner))
        if owner.value == pid:
            if self.api.IsIconic(wintypes.HWND(hwnd)):
                self.api.ShowWindowAsync(wintypes.HWND(hwnd), 9)  # SW_RESTORE
            self.api.SetForegroundWindow(wintypes.HWND(hwnd))

    def target(self):
        hwnd = self.api.GetForegroundWindow()
        if hwnd:
            pid = wintypes.DWORD()
            self.api.GetWindowThreadProcessId(wintypes.HWND(hwnd), ct.byref(pid))
            return pid.value, hwnd

    def clipboard_version(self):
        return self.api.GetClipboardSequenceNumber()

    def paste(self):
        if self.modifiers_down():
            return False
        for key, flags in ((17, 0), (86, 0), (86, 2), (17, 2)):
            self.api.keybd_event(key, 0, flags, 0)
        return True


class Pair(ct.Structure):
    _fields_ = [('first', ct.c_uint32), ('second', ct.c_uint32)]


class RightOption:
    """Carbon hotkeys need a non-modifier key. Read only modifier state."""
    RIGHT = 0x40  # NX_DEVICERALTKEYMASK
    LEFT = 0x20
    CHORD = LEFT | (1 << 17) | (1 << 18) | (1 << 20) | (1 << 23)  # Shift, Ctrl, Cmd, Fn

    def __init__(self, cg, pressed, released):
        self.cg = cg
        self.pressed, self.released = pressed, released
        self.timer = QTimer()
        self.timer.timeout.connect(self.poll)
        self.down = self.active = False

    def flags(self):
        cg = self.cg
        state = cg.kCGEventSourceStateCombinedSessionState
        flags = int(cg.CGEventSourceFlagsState(state))
        # Some keyboards provide only the generic Option bit.
        if flags & cg.kCGEventFlagMaskAlternate and not flags & (self.LEFT | self.RIGHT):
            if cg.CGEventSourceKeyState(state, hotkeys.VK_RIGHT_OPTION):
                flags |= self.RIGHT
        return flags

    def start(self):
        # Ignore a key already down when a binding is applied.
        self.down = bool(self.flags() & self.RIGHT)
        self.active = False
        self.timer.start(15)

    def stop(self):
        self.timer.stop()
        if self.active:
            self.released.emit(time.monotonic())
        self.active = self.down = False

    def poll(self):
        flags = self.flags()
        down = bool(flags & self.RIGHT)
        if down == self.down:
            return
        self.down = down
        if down and not flags & self.CHORD:
            self.active = True
            self.pressed.emit(time.monotonic())
        elif not down and self.active:
            self.active = False
            self.released.emit(time.monotonic())


class Mac:
    def __init__(self, app, pressed, released):
        import AppKit
        import Quartz
        self.workspace = AppKit.NSWorkspace.sharedWorkspace()
        self.cg = Quartz
        self.option = RightOption(Quartz, pressed, released)
        self.access = ct.CDLL('/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices')
        # Carbon delivers hot key events on the Qt application event loop.
        carbon = ct.CDLL('/System/Library/Frameworks/Carbon.framework/Carbon')
        ptr = ct.c_void_p
        carbon.GetApplicationEventTarget.restype = ptr
        carbon.GetEventKind.argtypes = [ptr]
        target = ptr(carbon.GetApplicationEventTarget())
        callback = ct.CFUNCTYPE(ct.c_int32, ptr, ptr, ptr)
        carbon.InstallEventHandler.argtypes = [ptr, callback, ct.c_uint32, ct.POINTER(Pair),
                                               ptr, ct.POINTER(ptr)]
        carbon.RegisterEventHotKey.argtypes = [ct.c_uint32, ct.c_uint32, Pair, ptr,
                                              ct.c_uint32, ct.POINTER(ptr)]

        self.extra = {}
        carbon.GetEventParameter.argtypes = [ptr, ct.c_uint32, ct.c_uint32, ptr, ct.c_uint32, ptr, ct.POINTER(Pair)]
        def handle(_next, event, _data):
            ident = Pair()
            if carbon.GetEventParameter(event, 0x2d2d2d2d, 0x686b6964, None,
                                        ct.sizeof(ident), None, ct.byref(ident)):
                return -9874
            if ident.first != 0x43414445:
                return -9874
            if ident.second in self.extra:
                if carbon.GetEventKind(event) == 5:
                    self.extra[ident.second][1].emit()
                return 0
            if ident.second != self.active_id:
                return -9874
            (pressed if carbon.GetEventKind(event) == 5 else released).emit(time.monotonic())
            return 0

        self.handler = callback(handle)
        self.ref, self.key = ptr(), ptr()
        keyboard = int.from_bytes(b'keyb', 'big')
        events = (Pair * 2)(Pair(keyboard, 5), Pair(keyboard, 6))
        self.carbon = carbon
        self.event_target = target
        self.registered = False
        self.identifier = self.active_id = 0
        self.available = not carbon.InstallEventHandler(target, self.handler, 2, events, None, ct.byref(self.ref))
        app.aboutToQuit.connect(self.unregister)
        if self.available:
            app.aboutToQuit.connect(lambda: carbon.RemoveEventHandler(self.ref))

    def unregister(self):
        self.option.stop()
        self._release_carbon()

    def _release_carbon(self):
        if self.registered:
            self.carbon.UnregisterEventHotKey(self.key)
            self.registered = False
            self.active_id = 0

    def bind(self, value):
        if value == "Off":
            self.unregister()
            return True
        if value == hotkeys.RIGHT_OPTION:
            try:
                self.option.start()
            except (AttributeError, TypeError, OSError):
                return False
            self._release_carbon()
            return True
        if not self.available:
            return False
        code, mask = hotkeys.mac(value)
        new_key = ct.c_void_p()
        self.identifier += 1
        if self.carbon.RegisterEventHotKey(code, mask, Pair(0x43414445, self.identifier),
                                           self.event_target, 0, ct.byref(new_key)):
            return False
        self.unregister()
        self.active_id = self.identifier
        self.key, self.registered = new_key, True
        return True

    def ancillary(self, kind, signal):
        ident, key, mask = (0x10000, 53, 0) if kind == "escape" else (0x10001, 49, 4352)
        if ident in self.extra:
            if signal is None:
                self.carbon.UnregisterEventHotKey(self.extra.pop(ident)[0])
            return True
        if signal is None:
            return True
        ref = ct.c_void_p()
        if not self.available or self.carbon.RegisterEventHotKey(
                key, mask, Pair(0x43414445, ident), self.event_target, 0, ct.byref(ref)):
            return False
        self.extra[ident] = (ref, signal)
        return True

    def send_key(self, key, flags=0):
        if not self.access.AXIsProcessTrusted():
            return False
        for down in (True, False):
            event = self.cg.CGEventCreateKeyboardEvent(None, key, down)
            self.cg.CGEventSetFlags(event, flags)
            self.cg.CGEventPost(self.cg.kCGHIDEventTap, event)
        return True

    def select_previous(self, count):
        return all(self.send_key(123, self.cg.kCGEventFlagMaskShift) for _ in range(count))

    def erase(self):
        return self.send_key(51)

    def focus(self, target):
        import AppKit
        app = AppKit.NSRunningApplication.runningApplicationWithProcessIdentifier_(target[0])
        if app:
            from desktop import mac_bridge
            app.activateWithOptions_(AppKit.NSApplicationActivateIgnoringOtherApps)
            mac_bridge.raise_window(target)

    def target(self):
        app = self.workspace.frontmostApplication()
        if app:
            pid = app.processIdentifier()
            cg = self.cg
            windows = cg.CGWindowListCopyWindowInfo(
                cg.kCGWindowListOptionOnScreenOnly | cg.kCGWindowListExcludeDesktopElements, 0)
            for win in windows or ():
                if win.get(cg.kCGWindowOwnerPID) == pid and win.get(cg.kCGWindowLayer) == 0:
                    return pid, win[cg.kCGWindowNumber]

    def clipboard_version(self):
        import AppKit
        return AppKit.NSPasteboard.generalPasteboard().changeCount()

    def paste(self):
        cg = self.cg
        if not self.access.AXIsProcessTrusted():
            return False
        for down in (True, False):
            event = cg.CGEventCreateKeyboardEvent(None, 9, down)
            cg.CGEventSetFlags(event, cg.kCGEventFlagMaskCommand)
            cg.CGEventPost(cg.kCGHIDEventTap, event)
        return True


def register(app, pressed, released):
    if sys.platform == "win32":
        return Windows(app, pressed, released)
    if sys.platform == "darwin":
        return Mac(app, pressed, released)
