#!/usr/bin/python3
"""Cadence — native, local dictation for Ubuntu."""
import sys
import threading
import time

import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, Gio, GLib, Gtk, Pango

import engine
import gemini_live
import preferences
import writing
from settings_ui import SettingsWindow, provider_icon, PROVIDERS
from widgets import Wave, box, button, label
from audio import METER_MS, Recorder

ID = "io.github.cadence.Dictation"


class Window(Gtk.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title="Cadence", default_width=650, default_height=645)
        self.add_css_class("cadence")
        self.recorder = Recorder()
        self.editor = None
        self.phase = "idle"
        self.mode = "dictate"
        self.tick_id = self.notice_id = 0
        self.closed = False
        self.settings = preferences.load()
        self.apply_accent()
        if self.settings["provider"] == "live":
            gemini_live.prewarm_token()
        self.build_header()
        try:
            # A fresh profile has no directory for Gio to watch until the first save.
            preferences.CONFIG.parent.mkdir(parents=True, exist_ok=True)
            config = Gio.File.new_for_path(str(preferences.CONFIG))
            self.monitor = config.monitor_file(Gio.FileMonitorFlags.NONE, None)
            self.monitor.connect("changed", self.sync_rules)
        except (GLib.Error, OSError):
            self.monitor = None
        try:
            hist = Gio.File.new_for_path(str(preferences.HISTORY))
            self.history_monitor = hist.monitor_file(Gio.FileMonitorFlags.NONE, None)
            self.history_monitor.connect("changed", lambda *_: self.refresh_history())
        except (GLib.Error, OSError):
            self.history_monitor = None
        self.state = label("Ready to dictate", "state", xalign=0, hexpand=True)
        self.timer = label("00:00", "timer")
        self.wave = Wave()
        self.record = button("Start or finish dictation (Ctrl+Space)", self.toggle, css="record")
        self.stop_cancel = button("Discard recording (Esc)", self.cancel, title="Cancel", css="flat")
        self.spinner = Gtk.Spinner()
        hero = box(box(self.spinner, self.state, self.timer), self.wave,
                   box(self.record, self.stop_cancel, halign=Gtk.Align.CENTER),
                   vertical=True, css="hero", space=10)
        self.notice = label("", "notice", visible=False, wrap=True)
        self.set_child(box(hero, self.notice, self.build_draft(), self.build_history(),
                           vertical=True, space=12, css="body"))
        self.refresh_history()
        self.refresh()
        self.connect("close-request", self.close_window)
        self.add_key("record", "<Control>space", self.toggle)
        self.add_key("cancel", "Escape", self.cancel)
        self.add_key("voice", "<Control>e", self.voice_edit)
        self.add_key("settings", "<Control>comma", self.show_settings)
        self.add_key("copy", "<Control><Shift>c", self.copy)

    def add_key(self, name, key, callback):
        action = Gio.SimpleAction.new(name, None)
        action.connect("activate", lambda *_: callback())
        self.add_action(action)
        self.get_application().set_accels_for_action("win." + name, [key])

    def build_header(self):
        header = Gtk.HeaderBar()
        header.set_title_widget(Gtk.Box())
        logo = Gtk.Image.new_from_file(str(engine.ROOT / "cadence.svg"))
        logo.set_pixel_size(32)
        header.pack_start(box(logo, label("Cadence", "brand")))
        self.prefs = button("Settings (Ctrl+,)", self.show_settings, "preferences-system")
        header.pack_end(self.prefs)
        self.provider_badge = button("Choose how to process recordings", self.show_processing)
        header.pack_end(self.provider_badge)
        self.set_titlebar(header)
        self.settings_window = None
        self.update_provider()

    def update_provider(self):
        provider = self.settings["provider"]
        self.provider_label = label(PROVIDERS[provider])
        self.provider_badge.set_child(box(provider_icon(provider, 18), self.provider_label,
                                          css="local" if provider == "local" else "cloud", space=6))

    def show_processing(self):
        self.show_settings("processing")

    def apply_accent(self):
        for name in ("blue", "lilac", "mint", "rose", "amber"):
            self.remove_css_class("theme-" + name)
        accent = self.settings.get("accent", preferences.DEFAULT_ACCENT)
        if self.settings.get("match_accent", True) and accent != "green":
            self.add_css_class("theme-" + accent)
        if getattr(self, "settings_window", None):
            self.settings_window.apply_accent()

    def sync_rules(self, *_, latest=None):
        # The F10 worker can save a tone while the editor is already open.
        if latest is None:
            try:
                latest = preferences.load(strict=True)
            except OSError:
                return
        keys = ("app_styles", "site_styles", "carried_style", "remember_tones", "accent", "match_accent")
        if any(self.settings[key] != latest[key] for key in keys):
            self.settings.update({key: latest[key] for key in keys})
            self.apply_accent()
            if self.settings_window:
                page = self.settings_window.styles
                page.refresh_scopes(page.app_id, page.site)
                self.settings_window.sync_memory()
                self.settings_window.refresh_overlay()

    def show_settings(self, page="dictation"):
        if self.phase != "idle":
            return
        self.sync_rules()
        if self.settings_window is None:
            self.settings_window = SettingsWindow(self)
        self.settings_window.select(page)
        self.settings_window.present()

    def build_draft(self):
        self.view = Gtk.TextView(wrap_mode=Gtk.WrapMode.WORD_CHAR, vexpand=True,
                                 pixels_below_lines=5)
        self.buf = self.view.get_buffer()
        self.buf.set_enable_undo(True)
        self.buf.connect("changed", lambda *_: self.refresh_tools())
        self.buf.connect("notify::can-undo", lambda *_: self.refresh_tools())
        self.count = label("0 words", "count", xalign=0, hexpand=True)
        self.history_toggle = Gtk.ToggleButton(tooltip_text="Recent dictations")
        self.history_toggle.set_child(Gtk.Image.new_from_icon_name("document-open-recent-symbolic"))
        self.history_toggle.add_css_class("flat")
        self.history_toggle.connect("toggled", self.toggle_history)
        self.undo = button("Undo (Ctrl+Z)", self.buf.undo, "edit-undo", css="flat")
        self.clear = button("Clear draft", lambda: self.replace("", 0, self.buf.get_char_count()),
                            "user-trash", css="flat")
        self.copy_btn = button("Copy draft (Ctrl+Shift+C)", self.copy, "edit-copy", "Copy", "accent")
        tools = box(label("Draft", "heading"), self.count, self.history_toggle, self.undo, self.clear, self.copy_btn, space=8)
        scroll = Gtk.ScrolledWindow(child=self.view, min_content_height=120, vexpand=True)
        overlay = Gtk.Overlay(child=scroll)
        self.placeholder = box(label("Your words will appear here.", xalign=0),
                               label("You can also paste a draft and edit it by voice.", "hint", xalign=0),
                               vertical=True, css="placeholder", valign=Gtk.Align.START, can_target=False)
        overlay.add_overlay(self.placeholder)
        self.voice = button("Speak an edit, like “Make this more formal” (Ctrl+E)",
                            self.voice_edit, "audio-input-microphone", "Voice edit", "accent")
        self.polish = button("Fix grammar and punctuation", lambda: self.edit(""), title="Polish")
        self.shorten = button("Make more concise", lambda: self.edit("Make this more concise."),
                              title="Shorten")
        self.bullets = button("Format as a bulleted list",
                              lambda: self.edit("Format as a list with • before each item. No heading."),
                              "view-list-bullet", "List")
        return box(tools, Gtk.Separator(), overlay,
                   box(self.voice, self.polish, self.shorten, self.bullets),
                   vertical=True, space=14, css="draft", vexpand=True)

    def build_history(self):
        self.history_count = label("Recent", "heading", xalign=0, hexpand=True)
        self.history_clear = button("Clear recent dictations", self.clear_history, title="Clear", css="flat")
        self.history_clear.add_css_class("history-action")
        self.history_list = box(vertical=True, space=6)
        scroll = Gtk.ScrolledWindow(child=self.history_list, max_content_height=190,
                                    propagate_natural_height=True, hscrollbar_policy=Gtk.PolicyType.NEVER)
        card = box(box(self.history_count, self.history_clear, space=8),
                   Gtk.Separator(), scroll, vertical=True, space=8, css="history-drawer")
        self.history_revealer = Gtk.Revealer(child=card, reveal_child=False,
                                             transition_type=Gtk.RevealerTransitionType.SLIDE_UP,
                                             transition_duration=180)
        return self.history_revealer

    def toggle_history(self, toggle):
        show = toggle.get_active()
        if show:
            self.refresh_history()
        self.history_revealer.set_reveal_child(show)

    def clear_history(self):
        preferences.clear_history()
        self.refresh_history()

    def copy_history(self, text):
        self.get_clipboard().set(text)
        self.tell("Copied from history")

    def insert_history(self, text):
        if self.phase != "idle":
            return
        start, end = self.target()
        self.replace(text, start, end)
        self.view.grab_focus()

    def refresh_history(self):
        if self.closed:
            return False
        child = self.history_list.get_first_child()
        while child:
            nxt = child.get_next_sibling()
            self.history_list.remove(child)
            child = nxt
        items = preferences.load_history()
        self.history_count.set_text(f"Recent ({len(items)})" if items else "Recent")
        self.history_clear.set_sensitive(bool(items))
        if not items:
            self.history_list.append(label("Completed dictations appear here.", "history-empty", xalign=0))
            return False
        kind_labels = {"cursor": "F10", "quick": "Quick", "dictate": "Editor"}
        for item in items:
            text = item["text"]
            stamp = item.get("time")
            when = time.strftime("%I:%M %p", time.localtime(stamp)).lstrip("0") if isinstance(stamp, (int, float)) else ""
            preview = label(" ".join(text.split()), "history-text", xalign=0, hexpand=True)
            preview.set_ellipsize(Pango.EllipsizeMode.END)
            preview.set_lines(2)
            preview.set_wrap(True)
            preview.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
            badge = label(kind_labels.get(item.get("kind"), "Dictation"), "history-badge")
            meta = box(badge, label(when, "history-meta", xalign=0, hexpand=True), space=7)
            copy_btn = button("Copy to clipboard", lambda t=text: self.copy_history(t),
                              title="Copy", css="flat")
            copy_btn.add_css_class("history-action")
            insert_btn = button("Insert into draft", lambda t=text: self.insert_history(t),
                                title="Insert", css="accent")
            insert_btn.add_css_class("history-action")
            actions = box(copy_btn, insert_btn, space=6, valign=Gtk.Align.CENTER)
            self.history_list.append(box(box(preview, meta, vertical=True, space=4, hexpand=True),
                                         actions, css="history-item", space=10))
        return False

    def text(self):
        return self.buf.get_text(*self.buf.get_bounds(), True)

    def target(self):
        bounds = self.buf.get_selection_bounds() or self.buf.get_bounds()
        return tuple(it.get_offset() for it in bounds)

    def replace(self, text, start, end):
        self.buf.begin_user_action()
        try:
            self.buf.delete(self.buf.get_iter_at_offset(start), self.buf.get_iter_at_offset(end))
            self.buf.insert(self.buf.get_iter_at_offset(start), text)
            self.buf.place_cursor(self.buf.get_iter_at_offset(start+len(text)))
        finally:
            self.buf.end_user_action()
        self.view.scroll_mark_onscreen(self.buf.get_insert())

    def tell(self, text="", error=False):
        if self.notice_id:
            GLib.source_remove(self.notice_id)
            self.notice_id = 0
        self.notice.set_visible(bool(text))
        self.notice.set_text(text)
        self.notice.set_css_classes(["notice", "error"] if error else ["notice"])
        if text and not error:
            def hide():
                self.notice_id = 0
                self.notice.set_visible(False)
                return False
            self.notice_id = GLib.timeout_add_seconds(5, hide)

    def refresh_tools(self):
        text = self.text()
        self.placeholder.set_visible(not text)
        words = len(text.split())
        self.count.set_text(f"{words} word" + ("" if words == 1 else "s"))
        idle = self.phase == "idle"
        self.undo.set_sensitive(idle and self.buf.get_can_undo())
        self.clear.set_sensitive(idle and bool(text))
        for tool in (self.voice, self.polish, self.shorten, self.bullets, self.copy_btn):
            tool.set_sensitive(idle and bool(words))

    def refresh(self):
        live, busy = self.phase == "recording", self.phase == "working"
        self.prefs.set_sensitive(self.phase == "idle")
        self.provider_badge.set_sensitive(self.phase == "idle")
        self.view.set_editable(self.phase == "idle")
        self.view.set_sensitive(self.phase == "idle")
        self.refresh_tools()
        self.stop_cancel.set_visible(live)
        self.spinner.set_visible(busy)
        self.spinner.set_spinning(busy)
        self.record.set_sensitive(not busy)
        self.record.set_css_classes(["record", "live"] if live else ["record"])
        icon = "media-playback-stop" if live else "audio-input-microphone"
        self.record.set_child(box(Gtk.Image.new_from_icon_name(icon + "-symbolic"),
                                  label("Finish" if live else "Start dictation"),
                                  label("Ctrl + Space", "key"), space=10))
        if not live:
            self.wave.levels = []
            self.wave.queue_draw()
        if self.phase == "idle":
            self.state.set_text("Ready to dictate")
            self.timer.set_text("00:00")

    def copy(self):
        if self.phase == "idle" and self.text().strip():
            self.get_clipboard().set(self.text())
            self.tell("Draft copied")

    def voice_edit(self):
        if self.phase == "recording":
            self.finish()
        elif self.text().strip():
            self.toggle("edit")

    def toggle(self, mode="dictate"):
        if self.phase == "recording":
            self.finish()
            return
        if self.phase != "idle" or self.settings_window:
            return
        if mode == "dictate" and self.buf.get_has_selection():
            mode = "edit"
        self.mode = mode
        self.span = self.target()
        self.tell()
        try:
            self.recorder.start(self.mic_error, self.finish, pause_media=self.settings["pause_media"])
        except engine.EngineError as exc:
            self.tell(str(exc), True)
            return
        if self.settings["provider"] == "live":
            self.prepared = gemini_live.LiveSession(self.settings, mode == "edit")
        else:
            self.prepared = engine.prepare(self.settings["provider"])
        self.start_time = time.monotonic()
        self.phase = "recording"
        self.refresh()
        self.state.set_text({"edit": "Describe the edit or say the replacement…", "quick": "Listening · Finish to copy",
                             "dictate": "Listening…"}[mode])
        self.wave.levels = [0] * 101
        self.tick_id = GLib.timeout_add(METER_MS, self.tick)

    def tick(self):
        elapsed = int(time.monotonic() - self.start_time)
        if elapsed >= engine.MAX_SECONDS:
            self.tick_id = 0
            self.finish()
            return False
        self.timer.set_text(f"{elapsed//60:02}:{elapsed%60:02}")
        if self.settings["provider"] == "live":
            self.prepared.feed(self.recorder.pcm)
            if (self.mode != "edit" and len(self.recorder.pcm) >= engine.RATE * 1.2
                    and self.recorder.meter.peak >= 55):
                style = writing.effective(self.settings, writing.EDITOR_ID if self.mode == "dictate" else "")
                self.editor = engine.prepare_live_style(self.editor, self.settings, style)
            preview = self.prepared.preview[-120:]
            if self.settings["preview"] and preview and self.notice.get_text() != preview:
                self.tell(preview)
        self.wave.levels = list(self.recorder.meter.visual)
        self.wave.queue_draw()
        return True

    def stop_timer(self):
        if self.tick_id:
            GLib.source_remove(self.tick_id)
            self.tick_id = 0

    def cancel(self):
        if self.phase == "recording":
            if self.editor:
                self.editor.cancel()
                self.editor = None
            self.tell()
            self.stop_timer()
            if self.prepared:
                self.prepared.cancel()
                self.prepared = None
            self.recorder.stop()
            self.recorder.pcm.clear()
            self.phase = "idle"
            self.refresh()
            self.tell("Recording discarded")

    def mic_error(self):
        self.cancel()
        self.tell("Cannot access the microphone. Check Ubuntu Sound settings.", True)

    def finish(self):
        if self.phase != "recording":
            return
        self.stop_timer()
        prepared, self.prepared = self.prepared, None
        try:
            self.tell()
            audio = self.recorder.finish(prepared if self.settings["provider"] == "live" else None)
        except engine.NoSpeechError:
            if self.editor:
                self.editor.cancel()
                self.editor = None
            if prepared:
                prepared.cancel()
            self.phase = "idle"
            self.refresh()
            return
        except engine.EngineError as exc:
            if self.editor:
                self.editor.cancel()
                self.editor = None
            if prepared:
                prepared.cancel()
            self.phase = "idle"
            self.refresh()
            self.tell(str(exc), True)
            return
        draft = self.text()[slice(*self.span)] if self.mode == "edit" else ""
        language = "auto" if self.settings["auto"] else "en"
        mode, clean, words = self.mode, self.settings["clean"], self.settings["words"]
        provider = self.settings["provider"]
        style = writing.effective(self.settings, writing.EDITOR_ID if mode == "dictate" else "")
        editor, self.editor = self.editor, None
        def process():
            try:
                return engine.process(audio, mode, draft, language, clean, words, provider=provider,
                                      prepared=prepared, style=style, editor=editor,
                                      fast_light=self.settings["fast_light"],
                                      on_style=lambda: GLib.idle_add(self.state.set_text, "Styling…"))
            finally:
                if editor:
                    editor.cancel()
        self.work("Applying voice edit…" if mode == "edit" else "Finalizing…", process)

    def edit(self, instruction):
        if self.phase != "idle":
            return
        self.mode = "edit"
        self.span = self.target()
        draft = self.text()[slice(*self.span)]
        self.work("Editing…", lambda: (engine.revise(draft, instruction, self.settings["words"]), "", None))

    def work(self, status, fn):
        self.phase = "working"
        self.state.set_text(status)
        self.tell()
        self.refresh()

        def worker():
            try:
                result = fn()
            except engine.NoSpeechError:
                GLib.idle_add(self.done, None, "")
            except engine.EngineError as exc:
                GLib.idle_add(self.done, None, str(exc))
            except Exception:
                GLib.idle_add(self.done, None, "Processing failed. Your draft is unchanged.")
            else:
                GLib.idle_add(self.done, result, None)
        threading.Thread(target=worker, daemon=True).start()

    def done(self, result, error):
        if self.closed:
            return
        self.phase = "idle"
        self.refresh()
        if error is not None:
            if error:
                self.tell(error, True)
            return
        text, heard, warning = result
        if self.mode == "edit":
            self.replace(text, *self.span)
            self.tell("Edit applied · Ctrl+Z to undo")
        else:
            end = self.buf.get_char_count()
            prefix = "\n\n" if end and not self.text().endswith("\n") else ""
            self.replace(prefix + heard, end, end)
            if heard != text:
                self.replace(text, end + len(prefix), self.buf.get_char_count())
                self.tell("Cleaned up · Ctrl+Z to see the transcript")
            if text.strip():
                preferences.append_history(text, self.mode)
                self.refresh_history()
            if self.mode == "quick" and not warning:
                self.get_clipboard().set(text)
                self.tell("Copied · Paste with Ctrl+V")
                self.minimize()
        if warning:
            self.tell(warning, True)
        self.view.grab_focus()

    def close_window(self, *_):
        self.closed = True
        if self.monitor:
            self.monitor.cancel()
        if self.history_monitor:
            self.history_monitor.cancel()
        self.cancel()
        self.tell()
        return False


class Cadence(Gtk.Application):
    def __init__(self):
        super().__init__(application_id=ID, flags=Gio.ApplicationFlags.HANDLES_COMMAND_LINE)

    def do_startup(self):
        Gtk.Application.do_startup(self)
        Gtk.Settings.get_default().set_property("gtk-application-prefer-dark-theme", True)
        css = Gtk.CssProvider()
        css.load_from_path(str(engine.ROOT / "style.css"))
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), css,
                                                    Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

    def do_activate(self):
        window = self.get_active_window() or Window(self)
        window.present()

    def do_command_line(self, cmd):
        self.activate()
        window = self.get_active_window()
        args = cmd.get_arguments()[1:]
        if "--settings" in args:
            window.show_settings()
        elif "--dictate" in args and window.phase == "idle":
            window.toggle()
        elif "--quick" in args:
            window.toggle("quick")
        return 0


if __name__ == "__main__":
    GLib.set_application_name("Cadence")
    sys.exit(Cadence().run(sys.argv))
