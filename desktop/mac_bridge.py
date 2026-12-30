"""Noninteractive macOS services for Cadence."""
import ctypes as C
import threading
import time
from contextlib import ExitStack

import AppKit as A
import objc
from Foundation import NSURL

P, I, U = C.c_void_p, C.c_int32, C.c_uint32


def _framework(name):
    return C.CDLL(f'/System/Library/Frameworks/{name}.framework/{name}')


def _fn(lib, name, result, *args):
    f = getattr(lib, name)
    f.restype, f.argtypes = result, args
    return f


_cf = _framework('CoreFoundation')
_ax = _framework('ApplicationServices')
_sec = _framework('Security')
_ae = _framework('CoreServices')
_release = _fn(_cf, 'CFRelease', None, P)
_retain = _fn(_cf, 'CFRetain', P, P)
_equal = _fn(_cf, 'CFEqual', C.c_bool, P, P)
_type = _fn(_cf, 'CFGetTypeID', C.c_ulong, P)
_string = _fn(_cf, 'CFStringCreateWithCString', P, P, C.c_char_p, U)
_str_id = _fn(_cf, 'CFStringGetTypeID', C.c_ulong)()
_url_id = _fn(_cf, 'CFURLGetTypeID', C.c_ulong)()
_ax_id = _fn(_ax, 'AXUIElementGetTypeID', C.c_ulong)()
_value_id = _fn(_ax, 'AXValueGetTypeID', C.c_ulong)()
_value = _fn(_ax, 'AXValueGetValue', C.c_bool, P, I, P)
_array_id = _fn(_cf, 'CFArrayGetTypeID', C.c_ulong)()
_count = _fn(_cf, 'CFArrayGetCount', C.c_long, P)
_at = _fn(_cf, 'CFArrayGetValueAtIndex', P, P, C.c_long)
_perform = _fn(_ax, 'AXUIElementPerformAction', I, P, P)
_trusted = _fn(_ax, 'AXIsProcessTrusted', C.c_bool)
_create = _fn(_ax, 'AXUIElementCreateApplication', P, I)
_timeout = _fn(_ax, 'AXUIElementSetMessagingTimeout', I, P, C.c_float)
_copy = _fn(_ax, 'AXUIElementCopyAttributeValue', I, P, P, P)
_secure = _fn(_framework('Carbon'), 'IsSecureEventInputEnabled', C.c_bool)
try:
    _window = _fn(_ax, '_AXUIElementGetWindow', I, P, P)
except AttributeError:
    _window = None


class _AX(ExitStack):
    def own(self, ref):
        if ref:
            self.callback(_release, ref)
        return ref

    def attr(self, obj, name, strict=False):
        if not obj:
            return None
        key = self.own(_string(None, name.encode(), 0x08000100))
        out = P()
        err = _copy(obj, key, C.byref(out))
        if err:
            if strict and err not in (-25205, -25212):  # unsupported, no value
                raise RuntimeError
            return None
        ref = self.own(out.value)
        if not ref:
            return None
        kind = _type(ref)
        if name == 'AXWindows' and kind == _array_id:
            return [_at(ref, i) for i in range(_count(ref))]
        if name == 'AXSelectedTextRange' and kind == _value_id:
            span = (C.c_long * 2)()
            if _value(ref, 4, C.byref(span)) and span[1] == 0:  # kAXValueCFRangeType
                return span[0]
            return None
        if name in ('AXFocusedWindow', 'AXFocusedUIElement', 'AXWindow', 'AXParent'):
            if kind != _ax_id:
                raise RuntimeError
            _timeout(ref, 0.25)
            return ref
        if kind == _str_id:
            return str(objc.objc_object(c_void_p=ref))
        if kind == _url_id and name in ('AXDocument', 'AXURL'):
            return str(objc.objc_object(c_void_p=ref).absoluteString())
        if name == 'AXProtectedContent':
            return _equal(ref, P.in_dll(_cf, 'kCFBooleanTrue'))
        return None


def _matches(win, number):
    n = U()
    return bool(win and _window and not _window(win, C.byref(n)) and n.value == number)


def raise_window(target):
    """Bring back the exact window even when another window of the app is active."""
    if not _trusted() or not _window:
        return
    with objc.autorelease_pool(), _AX() as ax:
        root = ax.own(_create(target[0]))
        if not root:
            return
        _timeout(root, 0.25)
        for win in ax.attr(root, 'AXWindows') or ():
            if win and _type(win) == _ax_id and _matches(win, target[1]):
                _timeout(win, 0.25)
                _perform(win, ax.own(_string(None, b'AXRaise', 0x08000100)))
                return


# Checking an alternative destination must not invalidate the original field.
_focus_lock = threading.Lock()
_fields, _serial = {}, 0


def _field(target, obj):
    global _serial
    with _focus_lock:
        last, serial = _fields.pop(target, (None, None))
        if not last or not _equal(last, obj):
            if last:
                _release(last)
            last = _retain(obj)
            _serial += 1
            serial = str(_serial)
        _fields[target] = last, serial
        if len(_fields) > 8:
            _release(_fields.pop(next(iter(_fields)))[0])
        return serial


def _host(ax, win, obj):
    url = ax.attr(win, 'AXDocument')
    if not url:
        # Walk out of any nested frames to the top-level document.
        for _ in range(32):
            if not obj:
                return ''
            if _equal(obj, win):
                break
            if ax.attr(obj, 'AXRole') == 'AXWebArea':
                url = ax.attr(obj, 'AXURL')
            obj = ax.attr(obj, 'AXParent')
        else:
            return ''
    if isinstance(url, str) and '\\' not in url:
        u = NSURL.URLWithString_(url)
        if u and str(u.scheme()).lower() in ('https', 'http') and u.host():
            return str(u.host()).lower().rstrip('.')
    return ''


def window_icon(target):
    """Use the destination's public app icon, without capturing its window."""
    from PySide6.QtGui import QImage
    try:
        with objc.autorelease_pool():
            app = A.NSRunningApplication.runningApplicationWithProcessIdentifier_(target[0])
            icon = app.icon() if app and app.isActive() else None
            if icon:
                bitmap = A.NSBitmapImageRep.imageRepWithData_(icon.TIFFRepresentation())
                if bitmap:
                    return QImage.fromData(bytes(bitmap.representationUsingType_properties_(
                        A.NSBitmapImageFileTypePNG, {})), "PNG")
    except Exception:
        # An app can exit between shortcut activation and icon lookup.
        return None


def context(target, sites=False, selection=False, caret=False):
    result = dict(app='', host='', password=False, selected='', field='')
    try:
        with objc.autorelease_pool(), _AX() as ax:
            pid, number = target
            if not (0 < pid < 2**31 and 0 < number < 2**32):
                return result
            app = A.NSRunningApplication.runningApplicationWithProcessIdentifier_(pid)
            if not app:
                return result
            result['app'] = str(app.bundleIdentifier() or '')
            result['password'] = bool(_secure())
            if not _trusted():
                return result
            root = ax.own(_create(pid))
            if not root:
                return result
            _timeout(root, 0.25)
            win = ax.attr(root, 'AXFocusedWindow')
            if not _matches(win, number):
                return result
            obj = ax.attr(root, 'AXFocusedUIElement')
            if obj and not _matches(ax.attr(obj, 'AXWindow', True) or win, number):
                return result
            if obj:
                result['field'] = _field(target, obj)
                role = ax.attr(obj, 'AXRole')
                sub = ax.attr(obj, 'AXSubrole', True)
                if ('AXSecureTextField' in (role, sub)
                        or ax.attr(obj, 'AXProtectedContent', True)):
                    result['password'] = True
                result['text_field'] = role == 'AXTextArea' and not result['password']
                if caret and not result['password'] and role in ('AXTextArea', 'AXTextField'):
                    result['single_line'] = role == 'AXTextField'
                    result['caret'] = ax.attr(obj, 'AXSelectedTextRange')
                if selection and role and not result['password']:
                    if _secure():
                        result['password'] = True
                        return result
                    text = ax.attr(obj, 'AXSelectedText')
                    current = ax.attr(root, 'AXFocusedUIElement')
                    if not current or not _equal(current, obj):
                        result['field'] = ''
                        return result
                    if _secure():
                        result['password'] = True
                    elif isinstance(text, str):
                        result['selected'] = text
            if sites and result['app'] == 'com.google.Chrome':
                result['host'] = _host(ax, win, obj)
    except Exception:
        pass
    return result


_find = _fn(_sec, 'SecItemCopyMatching', I, P, P)
_add = _fn(_sec, 'SecItemAdd', I, P, P)
_update = _fn(_sec, 'SecItemUpdate', I, P, P)
_delete = _fn(_sec, 'SecItemDelete', I, P)


def _k(name):
    return objc.objc_object(c_void_p=P.in_dll(_sec, 'kSec' + name))


def _dict(values):
    return A.NSDictionary.dictionaryWithDictionary_({_k(k): v for k, v in values.items()})


def keyring(action, value=''):
    """Read a string (empty if unavailable), or return success for writes."""
    read = action in ('get', 'read', 'load')
    ptr = objc.pyobjc_id
    try:
        with objc.autorelease_pool():
            q = dict(Class=_k('ClassGenericPassword'), AttrService='Cadence',
                     AttrAccount='Gemini', UseAuthenticationUI=_k('UseAuthenticationUIFail'))
            if read:
                query = _dict(dict(q, ReturnData=True))
                out = P()
                if not _find(ptr(query), C.byref(out)) and out.value:
                    try:
                        return bytes(objc.objc_object(c_void_p=out)).decode()
                    finally:
                        _release(out)
                return ''
            query = _dict(q)
            if action in ('delete', 'remove', 'clear'):
                return _delete(ptr(query)) in (0, -25300)
            if action in ('set', 'store', 'save', 'write') and isinstance(value, str) and value:
                data = value.encode()
                attrs = dict(ValueData=A.NSData.dataWithBytes_length_(data, len(data)))
                changes = _dict(attrs)
                err = _update(ptr(query), ptr(changes))
                if err == -25300:
                    item = _dict({**q, **attrs})
                    err = _add(ptr(item), None)
                return err == 0
    except Exception:
        pass
    return '' if read else False


_D = A.NSAppleEventDescriptor
_make = _fn(_ae, 'AECreateDesc', I, U, P, C.c_long, P)
_free = _fn(_ae, 'AEDisposeDesc', I, P)
_allowed = _fn(_ae, 'AEDeterminePermissionToAutomateTarget', I, P, U, U, C.c_bool)
_players = {'com.apple.Music': ('hook', 'pPIS'), 'com.spotify.client': ('spty', 'ID  ')}


def _code(s):
    return int.from_bytes(s.encode('ascii'), 'big')


def _target(app):
    if app.isTerminated():
        raise RuntimeError
    pid = I(app.processIdentifier())
    desc = (P * 2)()
    if _make(_code('kpid'), C.byref(pid), C.sizeof(pid), desc):
        raise RuntimeError
    try:
        if _allowed(desc, _code('****'), _code('****'), False):
            raise PermissionError
    finally:
        _free(desc)
    return _D.descriptorWithProcessIdentifier_(pid.value)


def _prop(name, parent=None):
    d = _D.recordDescriptor()
    d.setDescriptor_forKeyword_(_D.descriptorWithTypeCode_(_code('prop')), _code('want'))
    d.setDescriptor_forKeyword_(_D.descriptorWithEnumCode_(_code('prop')), _code('form'))
    d.setDescriptor_forKeyword_(_D.descriptorWithTypeCode_(_code(name)), _code('seld'))
    d.setDescriptor_forKeyword_(parent or _D.nullDescriptor(), _code('from'))
    return d.coerceToDescriptorType_(_code('obj '))


def _send(target, group, command, param=None):
    e = _D.appleEventWithEventClass_eventID_targetDescriptor_returnID_transactionID_(
        _code(group), _code(command), target, -1, 0)
    if param is not None:
        e.setParamDescriptor_forKeyword_(param, _code('----'))
    reply, error = e.sendEventWithOptions_timeout_error_(3 | 16 | 4096, 0.6, None)
    if error or not reply:
        raise RuntimeError
    err = reply.paramDescriptorForKeyword_(_code('errn'))
    if err and err.int32Value():
        raise RuntimeError
    return reply.paramDescriptorForKeyword_(_code('----'))


def _get(target, name, parent=None):
    return _send(target, 'core', 'getd', _prop(name, parent))


def _track(target, key):
    track = _get(target, key, _prop('pTrk')).stringValue()
    pos = _get(target, 'pPos').doubleValue()
    if not track or not pos >= 0:
        raise RuntimeError
    return str(track), pos


def _state(target, state):
    return _get(target, 'pPlS').enumCodeValue() == _code(state)


class _Token:
    def __init__(self):
        self.entries = []

    def __bool__(self):
        return bool(self.entries)


def pause():
    """Return a single-use token for already authorized, running players."""
    token = _Token()
    with objc.autorelease_pool():
        for bundle, (group, key) in _players.items():
            try:
                for app in A.NSRunningApplication.runningApplicationsWithBundleIdentifier_(bundle):
                    target = _target(app)
                    if not _state(target, 'kPSP'):
                        continue
                    track, _ = _track(target, key)
                    if not _state(target, 'kPSP'):
                        continue
                    _send(target, group, 'Paus')
                    for _ in range(4):
                        if _state(target, 'kPSp'):
                            current, pos = _track(target, key)
                            if current == track:
                                token.entries.append((app, group, key, track, pos))
                            break
                        time.sleep(0.05)
            except Exception:
                continue
    return token


def resume(token):
    if not isinstance(token, _Token):
        return
    with objc.autorelease_pool():
        while token:
            try:
                app, group, key, track, pos = token.entries.pop()
                target = _target(app)
                if not _state(target, 'kPSp'):
                    continue
                current, now = _track(target, key)
                if current == track and abs(now - pos) < 0.5 and _state(target, 'kPSp'):
                    _send(target, group, 'Play')
            except Exception:
                continue
