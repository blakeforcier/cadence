"""Register only F10 with the OS. Remember the foreground destination for paste."""
import ctypes as ct
from ctypes import wintypes
import sys

from PySide6.QtCore import QAbstractNativeEventFilter, QTimer


class Windows(QAbstractNativeEventFilter):
    F10 = 0x79
    ID = 0x4344

    def __init__(self, app, pressed, released):
        super().__init__()
        self.api = ct.windll.user32
        self.api.GetForegroundWindow.restype = wintypes.HWND
        self.pressed = pressed
        self.released = released
        self.timer = QTimer(app)
        self.timer.timeout.connect(self.check_release)
        self.registered = bool(self.api.RegisterHotKey(None, self.ID, 0x4000, self.F10))
        if self.registered:
            app.installNativeEventFilter(self)
            app.aboutToQuit.connect(lambda: self.api.UnregisterHotKey(None, self.ID))

    def nativeEventFilter(self, kind, address):
        msg = wintypes.MSG.from_address(int(address))
        if msg.message == 0x312 and msg.wParam == self.ID:  # WM_HOTKEY
            self.timer.start(15)
            self.pressed.emit()
            return True, 0
        return False, 0

    def check_release(self):
        if not self.api.GetAsyncKeyState(self.F10) & 0x8000:
            self.timer.stop()
            self.released.emit()

    def target(self):
        hwnd = self.api.GetForegroundWindow()
        if hwnd:
            pid = wintypes.DWORD()
            self.api.GetWindowThreadProcessId(wintypes.HWND(hwnd), ct.byref(pid))
            return pid.value, hwnd

    def paste(self):
        if any(self.api.GetAsyncKeyState(k) & 0x8000 for k in (16, 17, 18, 91, 92)):
            return False
        for key, flags in ((17, 0), (86, 0), (86, 2), (17, 2)):
            self.api.keybd_event(key, 0, flags, 0)
        return True


class Pair(ct.Structure):
    _fields_ = [('first', ct.c_uint32), ('second', ct.c_uint32)]


class Mac:
    def __init__(self, app, pressed, released):
        import AppKit
        import Quartz
        self.workspace = AppKit.NSWorkspace.sharedWorkspace()
        self.cg = Quartz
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

        def handle(_next, event, _data):
            (pressed if carbon.GetEventKind(event) == 5 else released).emit()
            return 0

        self.handler = callback(handle)
        self.ref, self.key = ptr(), ptr()
        keyboard = int.from_bytes(b'keyb', 'big')
        events = (Pair * 2)(Pair(keyboard, 5), Pair(keyboard, 6))
        self.registered = False
        if carbon.InstallEventHandler(target, self.handler, 2, events, None, ct.byref(self.ref)):
            return
        app.aboutToQuit.connect(lambda: carbon.RemoveEventHandler(self.ref))
        if not carbon.RegisterEventHotKey(109, 0, Pair(0x43414445, 1), target, 0, ct.byref(self.key)):
            self.registered = True
            app.aboutToQuit.connect(lambda: carbon.UnregisterEventHotKey(self.key))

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
