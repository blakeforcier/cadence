import Clutter from 'gi://Clutter';
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import Meta from 'gi://Meta';
import Shell from 'gi://Shell';
import St from 'gi://St';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import {CadencePanel} from './panel.js';
import {Glow, ResultBar} from './glow.js';

const HOTKEY = 'cadence-dictate';
const CANCEL = 'cadence-cancel';
const CLIP = St.ClipboardType.CLIPBOARD;
const FOCUS_SETTLE_MS = 250;

// Preserve a portable representation in GNOME memory, never in the worker,
// logs or a temporary file. Leave cut operations and ambiguous data alone.
function saveClipboard(cb, selection, type, done) {
    const types = cb.get_mimetypes(CLIP) ?? [];
    const files = types.includes('text/uri-list');
    const image = types.some(t => t.startsWith('image/'));
    if (types.some(t => /gnome-copied-files|cutselection|portal\.filetransfer/i.test(t)) ||
        (files && image)) {
        done(null);
        return;
    }
    if (!files && !image) {
        cb.get_text(CLIP, (_, old) => {
            done(old === null && types.length ? null : () => cb.set_text(CLIP, old ?? ''));
        });
        return;
    }
    const mime = files ? 'text/uri-list' :
        ['image/png', 'image/jpeg', 'image/webp', 'image/gif', 'image/bmp'].find(t => types.includes(t));
    if (!mime) {
        done(null);
        return;
    }

    // Read one extra byte to distinguish a complete snapshot from truncation.
    const limit = 32 * 1024 * 1024;
    const output = Gio.MemoryOutputStream.new_resizable();
    const cancel = new Gio.Cancellable();
    const timer = GLib.timeout_add(GLib.PRIORITY_DEFAULT, 1500, () => {
        cancel.cancel();
        done(null);
        return GLib.SOURCE_REMOVE;
    });
    selection.transfer_async(type, mime, limit + 1, output, cancel, (source, result) => {
        if (cancel.is_cancelled())
            return;
        GLib.source_remove(timer);
        let bytes = null;
        try {
            if (source.transfer_finish(result) && output.close(null) &&
                output.get_data_size() > 0 && output.get_data_size() <= limit)
                bytes = output.steal_as_bytes();
        } catch {
            // An application can withdraw its clipboard offer during transfer.
        }
        done(bytes ? () => cb.set_content(CLIP, mime, bytes) : null);
    });
}

// Mutter reports character offsets, not UTF-16 indices. Retain only the
// selection and a short boundary on each side for checking the destination.
function field() {
    const im = Main.inputMethod;
    if (!im.currentFocus || privateInput() || im.content_purpose === Clutter.InputContentPurpose.TERMINAL)
        return null;
    const [text, cursor, anchor] = im.getSurroundingText();
    if (typeof text !== 'string' || !Number.isInteger(cursor) || !Number.isInteger(anchor))
        return null;
    const chars = Array.from(text);
    const start = Math.min(cursor, anchor);
    const end = Math.max(cursor, anchor);
    if (start < 0 || end > chars.length)
        return null;
    return {focus: im.currentFocus, start, selected: chars.slice(start, end).join(''),
        left: chars.slice(Math.max(0, start - 48), start).join(''),
        right: chars.slice(end, end + 48).join('')};
}

function sameField(a, b) {
    return a && b && a.focus === b.focus && a.start === b.start &&
        a.left === b.left && a.right === b.right && a.selected === b.selected;
}

// T3's Wayland editor can leave Shell's surrounding text missing or stale
// after an input-method reset. Ask Mutter to republish the current snapshot
// before reading either endpoint, including before deciding to edit a selection.
function refreshPrompt(win, anyApp = false) {
    const im = Main.inputMethod;
    if ((!anyApp && win.get_wm_class() !== 'com.t3tools.T3Code') || !im.currentFocus ||
        privateInput() || im.content_purpose === Clutter.InputContentPurpose.TERMINAL)
        return null;
    im.request_surrounding();
    // Two empty editors can share the same Wayland focus and text. Use the
    // caret location, when Shell exposes it, only to veto a changed target.
    const caret = im._cursorRect;
    return {focus: im.currentFocus, caret: caret?.height > 0 ? {x: caret.x, y: caret.y} : null};
}

function terminalWindow(win) {
    return /terminal|kitty|alacritty|wezterm|ghostty|tilix|konsole|kgx|ptyxis/i
        .test(win.get_wm_class() ?? '');
}

// XWayland cannot supply Mutter's surrounding text. Keep focus probes out of
// Shell's main loop and let a fresh client check each endpoint.
async function chatPrompt(win) {
    let timer = 0;
    try {
        const pid = win.get_pid();
        if (pid <= 0)
            return null;
        const path = Gio.File.new_for_uri(import.meta.url).get_parent().get_child('prompt_check.py').get_path();
        const app = win.get_wm_class().toLowerCase();
        const child = Gio.Subprocess.new(['/usr/bin/python3', '-I', path, String(pid), app],
            Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_SILENCE);
        timer = GLib.timeout_add(GLib.PRIORITY_DEFAULT, 700, () => {
            timer = 0;
            child.force_exit();
            return GLib.SOURCE_REMOVE;
        });
        return await new Promise(resolve => {
            child.communicate_utf8_async(null, null, (source, result) => {
                try {
                    const [, output] = source.communicate_utf8_finish(result);
                    resolve(source.get_successful() ? output.trim() || null : null);
                } catch {
                    resolve(null);
                }
            });
        });
    } catch {
        return null;
    } finally {
        if (timer)
            GLib.source_remove(timer);
    }
}

function samePrompt(a, b) {
    return a?.caret && b?.caret && a.focus === b.focus &&
        a.caret.x === b.caret.x && a.caret.y === b.caret.y;
}

// No global Ctrl+Z. Replacements require the exact inserted text and cursor.
function matches(item) {
    const im = Main.inputMethod;
    const now = field();
    if (!now || now.focus !== item.base.focus || now.selected || now.right !== item.base.right)
        return false;
    const [text, cursor] = im.getSurroundingText();
    return cursor === item.base.start + Array.from(item.value).length &&
        Array.from(text).slice(0, cursor).join('').endsWith(item.base.left + item.value);
}

function privateInput() {
    const im = Main.inputMethod;
    const hints = Clutter.InputContentHintFlags;
    return im.currentFocus && (im.content_purpose === Clutter.InputContentPurpose.PASSWORD ||
        (im.content_hints & (hints.SENSITIVE_DATA | hints.HIDDEN_TEXT)));
}

export default class Dictation {
    get busy() {
        return Boolean(this._panel?.button.menu.isOpen || this._panelStart || this._selecting || this._active || this._jobs.size || this._cards.length ||
            this._deliveries.length || this._inserting || this._flash);
    }

    enable(settings) {
        this._settings = settings;
        this._jobs = new Map();
        this._cards = [];
        this._deliveries = [];
        this._seq = 0;
        this._enabled = true;
        this._keyboard = global.stage.context.get_backend().get_default_seat()
            .create_virtual_device(Clutter.InputDeviceType.KEYBOARD_DEVICE);
        this._focus = global.display.connect('notify::focus-window', () => {
            if (this._recent && this._recent.window !== global.display.focus_window)
                this._dismiss();
            for (const job of this._jobs.values()) {
                if (job.window !== global.display.focus_window) {
                    job.moved = true;
                    if (this._active === job.id) {
                        this._glow?.preview.hide();
                        this._glow?.closeTones();
                    }
                }
            }
            this._followApp(this._jobs.get(this._active));
        });
        const flags = Meta.KeyBindingFlags.IGNORE_AUTOREPEAT | Meta.KeyBindingFlags.TRIGGER_RELEASE;
        Main.wm.addKeybinding(HOTKEY, this._settings, flags, Shell.ActionMode.NORMAL,
            (_display, _window, event) => this._key(event));
        // Adding bindings during the press would reset Mutter's pending release.
        Main.wm.addKeybinding(CANCEL, this._settings, Meta.KeyBindingFlags.IGNORE_AUTOREPEAT,
            Shell.ActionMode.NONE, () => {
                if (!this._glow?.closeTones())
                    this._finish(true);
            });
        // Mutter tracks both built-in bindings and grabs owned by other apps.
        this._shortcuts = Gio.DBusExportedObject.wrapJSObject(
            `<node><interface name="io.github.Cadence.Shortcuts">
                <method name="Available"><arg type="s" direction="in"/><arg type="b" direction="out"/></method>
            </interface></node>`, {
                Available(binding) {
                    if (!binding || binding.length > 128)
                        return false;
                    const action = global.display.grab_accelerator(binding, Meta.KeyBindingFlags.NONE);
                    if (!action)
                        return false;
                    global.display.ungrab_accelerator(action);
                    return true;
                },
            });
        this._shortcuts.export(Gio.DBus.session, '/io/github/Cadence/Shortcuts');
        this._panel = new CadencePanel(settings, HOTKEY, () => this._startFromPanel(),
            discard => this._finish(discard));
        this._launch();
    }

    _startFromPanel() {
        // Wait for the menu to release its keyboard grab and restore the text field.
        const target = global.display.focus_window;
        if (this._panelStart)
            return;
        this._panelStart = GLib.idle_add(GLib.PRIORITY_DEFAULT_IDLE, () => {
            this._panelStart = 0;
            if (this._active)
                return GLib.SOURCE_REMOVE;
            if (Main.actionMode === Shell.ActionMode.NORMAL && target === global.display.focus_window)
                this._begin(false);
            else
                Main.notify('Cadence', 'Focus a text field and try again.');
            return GLib.SOURCE_REMOVE;
        });
    }

    _launch() {
        const path = Gio.File.new_for_uri(import.meta.url).get_parent().get_child('worker.py').get_path();
        const flags = Gio.SubprocessFlags.STDIN_PIPE | Gio.SubprocessFlags.STDOUT_PIPE;
        const child = Gio.Subprocess.new(['/usr/bin/python3', path], flags);
        this._child = child;
        const reader = new Gio.DataInputStream({base_stream: child.get_stdout_pipe()});
        const read = () => reader.read_line_async(GLib.PRIORITY_DEFAULT, null, (source, result) => {
            if (child !== this._child)
                return;
            try {
                const [line] = source.read_line_finish_utf8(result);
                if (line === null)
                    throw new Error('Cadence worker stopped');
                this._message(JSON.parse(line));
                read();
            } catch (e) {
                console.error(e);
                this._failed();
            }
        });
        read();
    }

    _failed() {
        this._child?.force_exit();
        this._child = null;
        this._jobs.clear();
        this._endCapture();
        this._error('Dictation stopped. Check the Cadence installation.');
    }

    _send(action, id, context = null) {
        try {
            if (!this._child)
                this._launch();
            const extra = context !== null ? ' ' + JSON.stringify(context) : '';
            this._child.get_stdin_pipe().write_all(new TextEncoder().encode(`${action} ${id}${extra}\n`), null);
        } catch (e) {
            console.error(e);
            this._failed();
        }
    }

    _key(event) {
        if (event.type() === Clutter.EventType.KEY_RELEASE) {
            if (this._active)
                this._releaseKey(this._jobs.get(this._active), GLib.get_monotonic_time() - this._pressed);
            return;
        }
        if (this._active) {
            this._finish();
            return;
        }
        this._begin(false);
    }

    _releaseKey(job, duration) {
        // A tap can finish before the worker sends this recording's mode.
        if (!job.appearance) {
            job.releaseDuration = duration;
            return;
        }
        const mode = job.appearance.recordingMode;
        if (mode === 'hold' || (mode !== 'tap' && duration >= 320000))
            this._finish();
    }

    _begin(forceEdit) {
        if (this._selecting)
            return;
        const win = global.display.focus_window;
        if (!win || this._private()) {
            Main.notify('Cadence', 'Focus a non-password text field first.');
            return;
        }
        if (this._jobs.size >= 6) {
            Main.notify('Cadence', 'Finish processing the previous recordings first.');
            return;
        }
        // The worker reports the destination preference asynchronously. Capture
        // the start position now, before the user can switch to a reference.
        const origin = this._destination();
        const prompt = win.get_wm_class() === 'com.t3tools.T3Code'
            ? (origin?.prompt ?? refreshPrompt(win)) : null;
        const base = origin?.base ?? field();
        const previous = this._recent;
        const prior = previous?.base && previous.window === win && !previous.undone &&
            previous.value.length <= 512 && !/[\r\n]/.test(previous.value) &&
            matches(previous) ? previous : null;
        if (forceEdit && !prior) {
            this._stale();
            return;
        }
        const edit = forceEdit || Boolean(base?.selected);
        const draft = base?.selected || prior?.value || '';
        const app = Shell.WindowTracker.get_default().get_window_app(win);
        const appId = app?.get_id() ?? '';
        const context = {appId, pid: win.get_pid()};
        if (draft)
            Object.assign(context, {text: draft, edit});
        if (new TextEncoder().encode(JSON.stringify(context)).length > 7000) {
            Main.notify('Cadence', 'Select a shorter passage to edit.');
            return;
        }
        this._dismiss();
        this._pressed = GLib.get_monotonic_time();
        this._active = ++this._seq;
        this._jobs.set(this._active, {window: win, moved: false, id: this._active,
            base, prior, edit, app, prompt, origin, styleWindow: win});
        Main.wm.allowKeybinding(CANCEL, Shell.ActionMode.NORMAL);
        this._refresh(true);
        this._send('start', this._active, context);
    }

    _private() {
        return privateInput();
    }

    _followApp(job, finalWindow = null) {
        if (job?.appearance?.destination !== 'follow' || job.edit)
            return null;
        const win = finalWindow ?? global.display.focus_window;
        if (!win || (!finalWindow && win === job.styleWindow))
            return null;
        job.styleWindow = win;
        job.app = Shell.WindowTracker.get_default().get_window_app(win);
        this._glow?.closeTones();
        this._glow?.setApp(job.app);
        // Only local routing metadata crosses this boundary. The stop message
        // carries its own snapshot even if the focus signal hasn't fired yet.
        const context = {appId: job.app?.get_id() ?? '', pid: win.get_pid()};
        if (!finalWindow)
            this._send('focus', job.id, context);
        return context;
    }

    _destination() {
        const window = global.display.focus_window;
        if (!window || !this._safe({window}) || terminalWindow(window))
            return null;
        if (!Main.inputMethod.currentFocus && ['chatgpt', 'unrealeditor'].includes(window.get_wm_class()?.toLowerCase()))
            return {window, base: null, prompt: null, chatCheck: chatPrompt(window)};
        if (Main.inputMethod.content_purpose !== Clutter.InputContentPurpose.NORMAL)
            return null;
        const prompt = refreshPrompt(window, true);
        if (!prompt?.caret)
            return null;
        const base = field();
        return base && !base.selected ? {window, prompt, base} : null;
    }

    _finish(discard = false) {
        const id = this._active;
        if (!id)
            return;
        // Pin the destination at stop, never when a delayed result arrives.
        const job = this._jobs.get(id);
        if (!discard && !job.edit) {
            const mode = job.appearance?.destination;
            if (mode === 'follow')
                job.target = this._destination();
            else if (mode === 'review' && !job.moved && job.origin?.chatCheck)
                job.target = job.origin;
            else if (mode === 'original' && job.origin && job.window.get_compositor_private()) {
                job.target = job.origin;
                // Switch on the user's stop gesture. A slow transcript must
                // never pull them back again after they have moved on.
                if (global.display.focus_window !== job.window &&
                    Main.actionMode === Shell.ActionMode.NORMAL && !this._private()) {
                    Main.activateWindow(job.window);
                    job.focusReady = GLib.get_monotonic_time() + FOCUS_SETTLE_MS * 1000;
                }
            }
        }
        const destination = job.target ? this._followApp(job, job.target.window) : null;
        job.origin = null;
        this._endCapture();
        if (discard)
            this._jobs.delete(id);
        this._send(discard ? 'cancel' : 'stop', id, destination);
        this._refresh();
    }

    _endCapture() {
        if (this._active)
            Main.wm.allowKeybinding(CANCEL, Shell.ActionMode.NONE);
        this._active = null;
    }

    _message(msg) {
        const job = this._jobs.get(msg.id);
        if (!job)
            return;
        if (msg.kind === 'notice') {
            Main.notify('Cadence', msg.message);
            return;
        }
        if (msg.kind === 'fallback') {
            const now = GLib.get_monotonic_time();
            if (!this._lastFallback || now - this._lastFallback > 300000000) {
                this._lastFallback = now;
                Main.notify('Cadence · Local transcription', msg.message);
            }
            return;
        }
        if (msg.kind === 'cloud') {
            job.provider = msg.provider;
            job.appearance = msg.appearance;
            if (job.id === this._active)
                this._followApp(job);
            if (job.id === this._active && job.releaseDuration !== undefined) {
                const duration = job.releaseDuration;
                delete job.releaseDuration;
                this._releaseKey(job, duration);
            }
            this._refresh();
            return;
        }
        if (msg.kind === 'preview') {
            if (this._active === msg.id && !job.moved && this._safe(job))
                this._glow.showPreview(msg.text);
            return;
        }
        if (msg.kind === 'level') {
            if (this._active === msg.id)
                this._glow.measure(msg.value);
            return;
        }
        if (this._active === msg.id)
            this._endCapture();
        if (msg.kind === 'styling')
            job.styling = true;
        else if (msg.kind !== 'working')
            this._jobs.delete(msg.id);
        if (msg.kind === 'error') {
            this._error(msg.message);
            return;
        }
        if (msg.kind === 'result') {
            this._deliveries.push({...job, text: msg.text, warning: msg.warning,
                edit: msg.edit, raw: msg.transcript});
            this._next();
        }
        this._refresh();
    }

    _refresh(reset = false) {
        this._panel?.update(Boolean(this._active), this._jobs.size > 0);
        if (this._flash) {
            GLib.source_remove(this._flash);
            this._flash = 0;
        }
        if (reset || !this._jobs.size) {
            this._glow?.destroy();
            this._glow = null;
        }
        if (this._jobs.size) {
            const current = this._jobs.get(this._active) ?? this._jobs.values().next().value;
            this._glow ??= new Glow(Main.layoutManager.focusMonitor, cancel => this._finish(cancel), current.edit,
                (field, value) => this._send(field, current.id, value), current.app);
            const state = this._active ? 'listening' : current.styling ? 'styling' : 'working';
            this._glow.show(state, current.provider, current.appearance);
        }
    }

    _error(message) {
        Main.notify('Cadence', message);
        this._refresh();
        if (!this._active) {
            this._glow ??= new Glow(Main.layoutManager.focusMonitor);
            this._glow.show('error');
            this._flash = GLib.timeout_add(GLib.PRIORITY_DEFAULT, 800, () => {
                this._flash = 0;
                this._refresh();
                return GLib.SOURCE_REMOVE;
            });
        }
    }

    _safe(job) {
        return this._enabled && Main.actionMode === Shell.ActionMode.NORMAL &&
            global.display.focus_window === job.window && !this._private();
    }

    _next() {
        if (this._selecting || this._inserting || !this._deliveries.length || this._cards.length)
            return;
        const job = this._deliveries.shift();
        // Follow-up commands can turn into edits only after transcription.
        if (job.target && !job.edit && !job.warning) {
            if (job.window !== job.target.window || !sameField(job.base, job.target.base) ||
                (job.prompt && !samePrompt(job.prompt, job.target.prompt)))
                job.prior = null;
            Object.assign(job, job.target, {pinned: true});
        } else if (!job.edit && !job.target && job.appearance?.destination === 'original') {
            job.warning ||= 'Cadence could not verify the original text field.';
        } else if (job.appearance?.destination === 'follow' && !job.edit && !job.target) {
            // Two prompts can share one window. Without a stop-time snapshot,
            // falling back to the original window could paste into either one.
            job.warning ||= 'Cadence could not verify the field focused when recording stopped.';
        }
        job.target = null;
        // Fast results can arrive before Wayland restores the input context.
        const remaining = (job.focusReady ?? 0) - GLib.get_monotonic_time();
        if (remaining > 0 && !job.warning)
            return this._afterFocus(job, Math.ceil(remaining / 1000));
        if (job.warning || !this._safe(job)) {
            job.warning ||= global.display.focus_window !== job.window
                ? 'Another window is focused. Check the destination before inserting.'
                : 'The original field is protected or unavailable.';
            this._review(job);
            return;
        }
        this._insert(job);
    }

    _afterFocus(job, delay) {
        this._inserting = job;
        GLib.timeout_add(GLib.PRIORITY_DEFAULT, delay, () => {
            if (this._inserting === job) {
                this._inserting = null;
                this._insert(job);
            }
            return GLib.SOURCE_REMOVE;
        });
    }

    _insert(job) {
        if (!this._safe(job)) {
            job.warning = 'The original window is no longer focused or the field is protected.';
            this._review(job);
            return;
        }
        const terminal = terminalWindow(job.window);
        // An XWayland chat has no Wayland prompt to compare. The paste path
        // checks the focused editor again immediately before writing.
        const chat = job.chatCheck && !job.edit && !terminal && !Main.inputMethod.currentFocus;
        const prompt = refreshPrompt(job.window, job.pinned);
        const before = job.prompt?.caret;
        const after = prompt?.caret;
        const moved = before && after && (before.x !== after.x || before.y !== after.y);
        if (!job.confirmed && (job.prompt?.focus !== prompt?.focus || moved)) {
            job.warning = 'The prompt or cursor moved. Check the destination before inserting.';
            this._review(job);
            return;
        }
        const now = field();
        // GNOME reports a focus change even when the user comes back before
        // transcription finishes. Only resume plain dictation in a positively
        // matched prompt. Never rely on window identity alone after a switch.
        if ((job.moved || job.pinned) && !job.confirmed && !chat && (job.edit || !samePrompt(job.prompt, prompt) ||
            !sameField(job.base, now) || now.selected || terminal ||
            Main.inputMethod.content_purpose !== Clutter.InputContentPurpose.NORMAL)) {
            job.warning = 'Focus changed and Cadence could not verify the destination.';
            this._review(job);
            return;
        }
        // GTK text views may expose NORMAL with no MULTILINE hint. A native
        // text commit supplies the entire string without generating Enter.
        const im = Main.inputMethod;
        const textField = im.content_purpose === Clutter.InputContentPurpose.NORMAL ||
            (im.content_hints & Clutter.InputContentHintFlags.MULTILINE);
        // Apps without surrounding text (XWayland or Electron text-input-v3)
        // return null for both job.base and now. When the same non-terminal
        // window stayed focused with a normal/multiline purpose, commit() and
        // Ctrl+V both insert newlines literally without sending Enter.
        const noSurrounding = !job.base && !now;
        const safePurpose = !im.currentFocus || textField;
        if (!job.confirmed && /[\r\n]/.test(job.text) &&
            (terminal || !safePurpose || (!noSurrounding && !sameField(job.base, now)))) {
            console.log(`Cadence multiline review: class=${job.window.get_wm_class() ?? ''} ` +
                `focus=${Boolean(im.currentFocus)} base=${Boolean(job.base)} now=${Boolean(now)} ` +
                `purpose=${im.content_purpose} hints=${im.content_hints} same=${Boolean(sameField(job.base, now))}`);
            job.warning = 'Multiple lines. Cadence could not confirm the same editable field.';
            this._review(job);
            return;
        }
        const replacing = job.edit && job.prior;
        const selection = job.base?.selected;
        if ((replacing && !matches(job.prior)) ||
            (selection && !sameField(job.base, now)) ||
            (now?.selected && !selection)) {
            job.warning = 'The selection or cursor changed. Copy the result to keep it.';
            job.copyOnly = true;
            this._review(job);
            return;
        }
        if (Main.inputMethod.currentFocus) {
            const prefix = job.prior && matches(job.prior) && !job.edit &&
                !/\s$/.test(job.prior.value) && !/^[\s.,!?;:]/.test(job.text) ? ' ' : '';
            const gap = replacing && job.prior.value.startsWith(' ') ? ' ' : prefix;
            const value = gap + job.text;
            if (replacing) {
                this._replace(job.prior, value, ok => {
                    if (ok)
                        this._offer(job, job.prior.base, job.prior.value, value, '');
                    else {
                        job.copyOnly = true;
                        job.warning = 'Could not verify the previous text. Copy your revision instead.';
                        this._review(job);
                    }
                });
                return;
            }
            Main.inputMethod.commit(value);
            this._offer(job, now, selection || '', value, prefix);
            this._next();
            return;
        }
        // XWayland and clients without text-input support require a paste.
        if (this._modifiersHeld()) {
            this._waitForRelease(job);
            return;
        }
        this._paste(job, terminal);
    }

    _paste(job, terminal) {
        this._inserting = job;
        const cb = St.Clipboard.get_default();
        const selection = global.display.get_selection();
        const type = Meta.SelectionType.SELECTION_CLIPBOARD;
        // Track ownership during both reads and writes. Comparing text alone
        // can overwrite a newer copy with the same text or a different format.
        let changes = 0;
        const watch = selection.connect('owner-changed', (_selection, kind) => {
            if (kind === type)
                changes++;
        });
        saveClipboard(cb, selection, type, async restore => {
            let promptWarning = null;
            let unavailable = false;
            if (restore && job.chatCheck && job === this._inserting) {
                const before = await job.chatCheck;
                const current = this._safe(job) && await chatPrompt(job.window);
                unavailable = current === 'unavailable';
                if (unavailable)
                    promptWarning = 'Reopen the workshop with Cadence Focus enabled to paste into Unreal Assistant.';
                else if (!current || (!job.confirmed && before !== current))
                    promptWarning = job.window.get_wm_class()?.toLowerCase() === 'unrealeditor'
                        ? 'Click in the Unreal Assistant message box, then choose Insert.'
                        : 'Click in the ChatGPT message box, then choose Insert.';
            }
            if (job !== this._inserting) {
                selection.disconnect(watch);
                return;
            }
            if (!restore || changes || promptWarning || !this._safe(job) || Main.inputMethod.currentFocus) {
                selection.disconnect(watch);
                this._inserting = null;
                job.warning = !restore ? 'Cadence could not preserve your clipboard. Copy to replace it.' :
                    promptWarning ? promptWarning :
                    changes ? 'The clipboard changed before paste.' : 'Focus changed before paste.';
                job.copyOnly = !restore || unavailable;
                this._review(job);
                return;
            }
            if (this._modifiersHeld()) {
                selection.disconnect(watch);
                this._waitForRelease(job);
                return;
            }
            cb.set_text(CLIP, job.text);
            // set_text should have taken ownership exactly once. Don't risk
            // pasting an old screenshot or a different application's copy.
            if (changes !== 1) {
                selection.disconnect(watch);
                this._inserting = null;
                job.warning = 'Clipboard unavailable. Try inserting again.';
                this._review(job);
                return;
            }
            const keys = terminal
                ? [Clutter.KEY_Control_L, Clutter.KEY_Shift_L, Clutter.KEY_v]
                : [Clutter.KEY_Control_L, Clutter.KEY_v];
            for (const key of keys)
                this._keyboard.notify_keyval(GLib.get_monotonic_time(), key, Clutter.KeyState.PRESSED);
            for (const key of keys.reverse())
                this._keyboard.notify_keyval(GLib.get_monotonic_time(), key, Clutter.KeyState.RELEASED);
            GLib.timeout_add(GLib.PRIORITY_DEFAULT, 450, () => {
                selection.disconnect(watch);
                if (changes === 1)
                    restore();
                if (this._inserting === job) {
                    this._offer(job, null, '', job.text, '');
                    this._inserting = null;
                    this._next();
                }
                return GLib.SOURCE_REMOVE;
            });
        });
    }

    _modifiersHeld() {
        const m = Clutter.ModifierType;
        return global.get_pointer()[2] & (m.CONTROL_MASK | m.ALT_MASK | m.SUPER_MASK | m.SHIFT_MASK);
    }

    _waitForRelease(job) {
        // Never replay a paste. Only defer before touching the clipboard.
        this._inserting = job;
        job.releaseDeadline ??= GLib.get_monotonic_time() + 400000;
        GLib.timeout_add(GLib.PRIORITY_DEFAULT, 25, () => {
            if (this._inserting !== job)
                return GLib.SOURCE_REMOVE;
            if (this._safe(job) && this._modifiersHeld() &&
                GLib.get_monotonic_time() < job.releaseDeadline)
                return GLib.SOURCE_CONTINUE;
            this._inserting = null;
            if (this._modifiersHeld()) {
                job.warning = 'Release the shortcut keys before inserting.';
                this._review(job);
            } else {
                this._insert(job);
            }
            return GLib.SOURCE_REMOVE;
        });
    }

    _dismiss() {
        if (this._expire)
            GLib.source_remove(this._expire);
        this._expire = 0;
        this._bar?.destroy();
        this._bar = this._recent = null;
    }

    _stale() {
        this._dismiss();
        Main.notify('Cadence', 'The text or cursor changed. Nothing was replaced.');
    }

    _offer(job, base, original, value, prefix) {
        this._dismiss();
        if (this._jobs.size || this._deliveries.length || !this._safe(job))
            return;
        this._recent = {base, window: job.window, original, value, clean: value,
            raw: !job.edit && job.raw && job.raw !== job.text ? prefix + job.raw : null};
        this._showActions();
    }

    _showActions() {
        const item = this._recent;
        this._bar?.destroy();
        const actions = [];
        const copy = text => {
            St.Clipboard.get_default().set_text(CLIP, text);
            this._dismiss();
        };
        if (item.base && item.value.length <= 512 && item.original.length <= 512 &&
            !/[\r\n]/.test(item.value + item.original)) {
            actions.push([item.undone ? 'Redo' : 'Undo', null,
                () => this._change(item.undone ? item.restore : item.original, !item.undone)]);
            if (!item.undone && item.raw) {
                const full = item.value === item.raw;
                if (item.raw.length > 512 || /[\r\n]/.test(item.raw))
                    actions.push(['Copy transcript', null, () => copy(item.raw)]);
                else
                    actions.push([full ? 'Cleaned text' : 'Full transcript', null,
                        () => this._change(full ? item.clean : item.raw, false)]);
            }
            if (!item.undone || !item.original)
                actions.push([item.undone ? 'Retry' : 'Voice edit', 'audio-input-microphone-symbolic',
                    () => this._begin(!item.undone), true]);
        } else {
            actions.push(['Copy text', null, () => copy(item.value)]);
            if (item.raw)
                actions.push(['Copy transcript', null, () => copy(item.raw)]);
        }
        actions.push(['Dismiss', 'window-close-symbolic', () => this._dismiss()]);
        this._bar = new ResultBar(Main.layoutManager.focusMonitor, actions);
        if (this._expire)
            GLib.source_remove(this._expire);
        this._expire = GLib.timeout_add_seconds(GLib.PRIORITY_DEFAULT, 15, () => {
            this._expire = 0;
            this._dismiss();
            return GLib.SOURCE_REMOVE;
        });
    }

    _replace(item, value, done) {
        // Some clients cache an old caret position. Select the preceding text
        // and wait for the app to report the exact range before changing it.
        if (this._selecting)
            return;
        const modifiers = Clutter.ModifierType;
        if (!item || !this._safe(item) || !matches(item) ||
            (global.get_pointer()[2] & (modifiers.CONTROL_MASK | modifiers.ALT_MASK |
                modifiers.SHIFT_MASK | modifiers.SUPER_MASK))) {
            done(false);
            this._next();
            return;
        }
        if (!item.value) {
            Main.inputMethod.commit(value);
            done(true);
            this._next();
            return;
        }
        const count = Array.from(new Intl.Segmenter().segment(item.value)).length;
        if (count > 512) {
            done(false);
            this._next();
            return;
        }
        const press = (key, down) => this._keyboard.notify_keyval(GLib.get_monotonic_time(), key,
            down ? Clutter.KeyState.PRESSED : Clutter.KeyState.RELEASED);
        press(Clutter.KEY_Shift_L, true);
        try {
            for (let i = 0; i < count; i++) {
                press(Clutter.KEY_Left, true);
                press(Clutter.KEY_Left, false);
            }
        } finally {
            press(Clutter.KEY_Shift_L, false);
        }
        const expected = {...item.base, selected: item.value};
        let tries = 0;
        this._selecting = GLib.timeout_add(GLib.PRIORITY_DEFAULT, 40, () => {
            const safe = this._safe(item);
            const ok = safe && sameField(expected, field());
            if (safe && !ok && ++tries < 7)
                return GLib.SOURCE_CONTINUE;
            this._selecting = 0;
            if (ok)
                Main.inputMethod.commit(value);
            done(ok);
            this._next();
            return GLib.SOURCE_REMOVE;
        });
    }

    _change(value, undone) {
        const item = this._recent;
        this._replace(item, value, ok => {
            if (this._recent !== item)
                return;
            if (!ok) {
                this._stale();
                return;
            }
            if (undone)
                item.restore = item.value;
            item.value = value;
            item.undone = undone;
            this._showActions();
        });
    }

    _review(job) {
        this._cards.push(job);
        if (this._card)
            return;
        const monitor = Main.layoutManager.monitors[job.window.get_monitor()] ??
            Main.layoutManager.primaryMonitor;
        const card = new St.BoxLayout({orientation: Clutter.Orientation.VERTICAL,
            style_class: 'cadence-card', reactive: true});
        this._card = card;
        const app = job.window.get_wm_class() ?? 'original app';
        console.log(`Cadence review (${app}): ${job.warning ?? 'none'}`);
        card.add_child(new St.Label({text: `Dictation for ${app}`, style_class: 'cadence-card-title'}));
        if (job.warning) {
            const notice = new St.Label({text: job.warning});
            notice.clutter_text.line_wrap = true;
            notice.clutter_text.ellipsize = 0;
            card.add_child(notice);
        }
        const preview = new St.Label({text: job.text.length > 320
            ? job.text.slice(0, 320) + '…' : job.text});
        preview.clutter_text.line_wrap = true;
        preview.clutter_text.ellipsize = 0;
        card.add_child(preview);
        const actions = new St.BoxLayout({style_class: 'cadence-actions'});
        const add = (name, callback, primary = false) => {
            const btn = new St.Button({label: name, style_class:
                primary ? 'cadence-action cadence-primary' : 'cadence-action'});
            btn.connect('clicked', () => {
                this._card.destroy();
                this._card = null;
                this._cards.shift();
                callback();
            });
            actions.add_child(btn);
        };
        // A click is consent for this specific field only. Recheck the snapshot
        // on click, without activating another window.
        const here = !job.copyOnly && !job.edit && !job.base?.selected &&
            global.display.focus_window !== job.window && this._destination();
        if (here) {
            add('Insert here', () => this._insert({...job, ...here, prior: null,
                pinned: true, confirmed: false}), true);
        }
        if (!job.copyOnly && job.window.get_compositor_private()) {
            add(here ? 'Original' : 'Insert', () => {
                job.confirmed = true;
                Main.activateWindow(job.window);
                this._afterFocus(job, FOCUS_SETTLE_MS);
            }, !here);
        }
        add('Copy', () => {
            St.Clipboard.get_default().set_text(CLIP, job.text);
            this._next();
        });
        add('Discard', () => this._next());
        card.add_child(actions);
        card.set_position(monitor.x + monitor.width - 470, monitor.y + 58);
        Main.layoutManager.addTopChrome(card);
    }

    disable() {
        this._enabled = false;
        if (this._panelStart)
            GLib.source_remove(this._panelStart);
        this._panelStart = 0;
        this._shortcuts?.unexport();
        this._shortcuts = null;
        this._panel?.destroy();
        this._panel = null;
        if (this._selecting)
            GLib.source_remove(this._selecting);
        this._selecting = 0;
        this._dismiss();
        this._endCapture();
        Main.wm.removeKeybinding(HOTKEY);
        Main.wm.removeKeybinding(CANCEL);
        global.display.disconnect(this._focus);
        this._child?.get_stdin_pipe().close(null);
        this._child = null;
        this._inserting = null;
        this._card?.destroy();
        this._card = null;
        this._cards = [];
        this._deliveries = [];
        this._jobs.clear();
        this._refresh();
        this._keyboard = null;
        this._settings = null;
    }
}
