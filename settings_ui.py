"""Cadence settings. Changes are saved as they are made."""
import subprocess
import threading
import time

import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, GLib, Gtk, Pango

import antigravity_acp
import engine
import gemini
import gemini_live
import preferences
import shortcuts
import hotkeys
import updates
import writing
from styles_ui import WritingStyles
from audio import Recorder
from widgets import Wave, box, button, label

PROVIDERS = {"live": "Gemini Live", "local": "On device",
             "antigravity": "Antigravity", "gemini": "Gemini API"}
PAGES = {
    "dictation": ("Dictation", "audio-input-microphone"),
    "styles": ("Writing styles", "document-edit"),
    "processing": ("Processing", "network-server"),
    "overlay": ("Overlay", "video-display"),
    "shortcuts": ("Shortcuts", "input-keyboard"),
    "vocabulary": ("Vocabulary", "user-bookmarks"),
}
COLORS = {"green": "Emerald", "mint": "Mint", "blue": "Sky",
          "lilac": "Lavender", "rose": "Rose", "amber": "Amber"}


def icon(name, size=18):
    image = Gtk.Image.new_from_icon_name(name + "-symbolic")
    image.set_pixel_size(size)
    return image


def file_icon(name, size):
    path = engine.ROOT / name
    if not path.exists():
        path = engine.ROOT / "extension" / name
    image = Gtk.Image.new_from_file(str(path))
    image.set_pixel_size(size)
    return image


def provider_icon(name, size=24):
    if name in ("live", "antigravity"):
        return file_icon("gemini-live.svg" if name == "live" else "antigravity.png", size)
    return icon("computer" if name == "local" else "starred", size)


def detail(text):
    return label(text, "setting-detail", xalign=0, wrap=True, max_width_chars=52)


def row(title, description, control, symbol=None):
    content = box(label(title, "row-title", xalign=0), vertical=True, space=3, hexpand=True)
    if description:
        content.append(detail(description))
    items = [content, control]
    if symbol:
        image = icon(symbol)
        image.add_css_class("row-icon")
        items.insert(0, image)
    return box(*items, css="setting-row", space=14)


def group(title, *rows):
    panel = box(vertical=True, css="settings-card", space=0)
    for i, item in enumerate(rows):
        if i:
            panel.append(Gtk.Separator())
        panel.append(item)
    return box(label(title, "section-name", xalign=0), panel, vertical=True, space=9)


def keycaps(*keys):
    return box(*(label(key, "keycap", valign=Gtk.Align.CENTER) for key in keys), space=5)


class SettingsWindow(Gtk.Window):
    def __init__(self, owner):
        super().__init__(title="Cadence Settings", transient_for=owner, modal=True,
                         default_width=804, default_height=660, destroy_with_parent=True)
        self.owner = owner
        self.pending = False
        self.authorizing = None
        self.mic = None
        self.mic_timer = 0
        self.add_css_class("cadence")
        self.add_css_class("settings")
        self.apply_accent()
        self.set_titlebar(Gtk.Box(visible=False))
        self.connect("close-request", self.closing)
        self.connect("unmap", lambda *_: self.stop_test())
        controller = Gtk.EventControllerKey()
        controller.connect("key-pressed", self.key_pressed)
        self.add_controller(controller)
        self.nav = {}
        self.switches = {}
        self.title_label = label("", "page-title", xalign=0, hexpand=True)
        self.stack = Gtk.Stack(hexpand=True, vexpand=True, hhomogeneous=False, vhomogeneous=False)
        self.message = label("", "feedback", xalign=0, wrap=True, visible=False)
        sidebar = self.build_sidebar()
        header = Gtk.WindowHandle()
        header.set_child(box(self.title_label, Gtk.WindowControls(side=Gtk.PackType.END),
                             css="page-header"))
        self.body = box(sidebar, box(header, self.stack, self.message, vertical=True, space=0), space=0)
        self.cancel_login = Gtk.Button(label="Cancel sign-in", visible=False, halign=Gtk.Align.CENTER,
                                       margin_bottom=12)
        self.cancel_login.connect("clicked", lambda *_: self.authorizing.set())
        self.set_child(box(self.body, self.cancel_login, vertical=True, space=0))
        for name in PAGES:
            scroll = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER,
                                        min_content_width=430, min_content_height=315)
            page = getattr(self, name + "_page")()
            page.add_css_class("page")
            scroll.set_child(page)
            self.stack.add_named(scroll, name)
        self.refresh_provider()
        self.refresh_overlay()

    def build_sidebar(self):
        logo = Gtk.Image.new_from_file(str(engine.ROOT / "cadence.svg"))
        logo.set_pixel_size(36)
        brand = Gtk.WindowHandle()
        brand.set_child(box(logo, label("Cadence", "brand"), space=10, css="settings-brand"))
        sidebar = box(brand, label("SETTINGS", "eyebrow", xalign=0), css="settings-nav",
                      vertical=True, space=5)
        for name, (title, symbol) in PAGES.items():
            item = Gtk.ToggleButton()
            if self.nav:
                item.set_group(self.nav["dictation"])
            item.set_child(box(icon(symbol), label(title), space=12))
            item.add_css_class("nav-item")
            item.connect("toggled", self.navigate, name)
            self.nav[name] = item
            sidebar.append(item)
        sidebar.append(Gtk.Box(vexpand=True))
        sidebar.append(box(icon("object-select", 15), label("Saves automatically"),
                           css="autosave", space=7))
        return sidebar

    def select(self, name):
        self.nav[name].set_active(True)

    def navigate(self, item, name):
        if not item.get_active():
            return
        self.stop_test()
        self.capture_key.set_active(False)
        self.message.hide()
        self.password.set_text("")
        self.title_label.set_text(PAGES[name][0])
        if name == "overlay":
            self.refresh_overlay()
        self.stack.set_visible_child_name(name)

    def key_pressed(self, controller, key, code, state):
        if key == Gdk.KEY_Escape or (key == Gdk.KEY_w and state & Gdk.ModifierType.CONTROL_MASK):
            self.close()
            return True
        return False

    def closing(self, *_):
        if self.pending:
            if self.authorizing:
                self.authorizing.set()
            return True
        self.stop_test()
        self.password.set_text("")
        self.owner.settings_window = None
        return False

    def feedback(self, text, error=False):
        self.message.set_text(text)
        self.message.set_css_classes(["feedback", "error" if error else "notice"])
        self.message.set_visible(bool(text))

    def save(self, **changes):
        try:
            new = preferences.update(self.owner.settings, **changes)
        except OSError:
            self.feedback("Could not save settings. Check the configuration folder.", True)
            return False
        self.owner.settings.update(changes)
        self.owner.sync_rules(latest=new)
        self.message.hide()
        return True

    def toggle_row(self, key, title, subtitle, symbol=None):
        switch = Gtk.Switch(valign=Gtk.Align.CENTER, tooltip_text=title)
        switch.update_property([Gtk.AccessibleProperty.LABEL], [title])
        if key == "quick":
            switch.set_active(shortcuts.enabled())
            switch.set_sensitive(shortcuts.settings() is not None)
        else:
            switch.set_active(bool(self.owner.settings[key]))
        self.switches[key] = switch
        switch.connect("state-set", self.change_setting, key)
        return row(title, subtitle, switch, symbol)

    def sync_memory(self):
        self.syncing_memory = True
        try:
            for key in ("carried_style", "remember_tones"):
                self.switches[key].set_active(bool(self.owner.settings[key]))
        finally:
            self.syncing_memory = False

    def change_setting(self, switch, active, key):
        if active == switch.get_state() or getattr(self, "syncing_memory", False):
            return False
        try:
            if key == "quick":
                shortcuts.set_enabled(active)
                self.message.hide()
            elif key in ("carried_style", "remember_tones"):
                changes = {key: active}
                if key == "carried_style":
                    style = writing.resolve(self.owner.settings, self.styles.app_id, self.styles.site)
                    changes[key] = writing.pair(style) if active else None
                    if active:
                        changes["remember_tones"] = False
                elif active:
                    changes["carried_style"] = None
                if not self.save(**changes):
                    switch.set_active(switch.get_state())
                    return True
                self.sync_memory()
                self.refresh_overlay()
            elif not self.save(**{key: active}):
                switch.set_active(switch.get_state())
                return True
        except (RuntimeError, GLib.Error) as exc:
            self.feedback(str(exc), True)
            switch.set_active(switch.get_state())
            return True
        if key == "clean":
            self.styles.cleanup_hint.set_visible(not active)
        if key == "match_accent":
            self.owner.apply_accent()
        if key in ("preview", "border", "shimmer"):
            self.refresh_overlay()
        return False

    def styles_page(self):
        self.styles = WritingStyles(self)
        return self.styles

    def dictation_page(self):
        self.mic_button = Gtk.Button(label="Test mic", valign=Gtk.Align.CENTER)
        self.mic_button.add_css_class("primary")
        self.mic_button.connect("clicked", self.toggle_test)
        self.mic_detail = detail("Uses the input selected in Ubuntu Sound.")
        self.wave = Wave()
        self.wave.set_size_request(-1, 68)
        mic = box(box(box(label("Default microphone", "mic-title", xalign=0), self.mic_detail,
                          vertical=True, space=4, hexpand=True), self.mic_button),
                  self.wave, vertical=True, css="mic-card", space=10)
        self.engine_link = button("Choose a processing provider", lambda: self.select("processing"))
        self.engine_link.add_css_class("provider-link")
        self.engine_link.set_valign(Gtk.Align.CENTER)
        sound = button("Open Ubuntu Sound settings", self.sound_settings,
                       title="Sound settings", icon="preferences-system", css="soft")
        sound.set_valign(Gtk.Align.CENTER)
        auto_updates = Gtk.Switch(valign=Gtk.Align.CENTER)
        disabled = updates.CONFIG / "updates-off"
        auto_updates.set_active(not disabled.exists())

        def change_updates(switch, *_):
            try:
                if switch.get_active():
                    disabled.unlink(missing_ok=True)
                else:
                    updates.atomic(disabled, b"off")
            except OSError:
                self.feedback("Could not save the update preference.", True)
        auto_updates.connect("notify::active", change_updates)
        return box(mic, group("Speech",
                   row("Processing", "Choose where to transcribe your voice.", self.engine_link,
                       "network-server"),
                   self.toggle_row("clean", "Clean up dictation",
                                   "Fix punctuation, fillers and false starts.", "tools-check-spelling"),
                   self.toggle_row("fast_light", "Quick Light emojis in Gemini Live",
                                   "Keep cleaned wording with As spoken, Light emojis and no personal instructions."),
                   self.toggle_row("prepare_style", "Prepare richer styles while speaking in Gemini Live",
                                   "Start the local writing model early to reduce the wait after recording."),
                   self.toggle_row("auto", "Detect language",
                                   "Recognize other languages alongside English.", "preferences-desktop-locale")),
                   group("Audio",
                         self.toggle_row("pause_media", "Pause media while recording",
                                         "Resume supported players when the microphone stops.",
                                         "media-playback-pause"),
                         row("Microphone source", "Change the input device or volume.",
                             sound, "audio-input-microphone")),
                   group("Updates", row("Automatic updates",
                         "Check GitHub every 30 minutes for signed app updates.", auto_updates)),
                   vertical=True, space=22)

    def sound_settings(self):
        self.stop_test()
        try:
            subprocess.Popen(["gnome-control-center", "sound"])
        except OSError:
            self.feedback("Open Ubuntu Settings and choose Sound to change your microphone.", True)

    def toggle_test(self, *_):
        if self.mic:
            self.stop_test()
            return
        self.mic = Recorder()
        try:
            self.mic.start(self.mic_error, self.stop_test)
        except engine.EngineError:
            self.mic_error()
            return
        self.message.hide()
        self.mic_button.set_label("Stop test")
        self.mic_detail.set_text("Speak for up to 10 seconds. Audio stays on this device.")
        self.test_start = time.monotonic()
        self.mic_timer = GLib.timeout_add(35, self.test_tick)

    def test_tick(self):
        if time.monotonic() - self.test_start >= 10:
            self.mic_timer = 0
            self.stop_test()
            return False
        self.wave.levels = list(self.mic.meter.visual)
        self.wave.queue_draw()
        return True

    def mic_error(self):
        self.stop_test()
        self.feedback("Microphone unavailable. Check Ubuntu Sound settings.", True)

    def stop_test(self):
        if not self.mic:
            return
        if self.mic_timer:
            GLib.source_remove(self.mic_timer)
            self.mic_timer = 0
        self.mic.stop()
        self.mic.pcm.clear()
        self.mic = None
        self.wave.levels = []
        self.wave.queue_draw()
        self.mic_button.set_label("Test mic")
        self.mic_detail.set_text("Uses the input selected in Ubuntu Sound.")

    def live_setup(self):
        self.live_project = Gtk.Entry(placeholder_text="Google Cloud project ID", hexpand=True,
                                      text=self.owner.settings.get("live_project", ""), max_length=30)
        self.region = Gtk.DropDown.new_from_strings(["US", "EU"])
        self.region.set_selected(int(self.owner.settings.get("live_region") == "eu"))
        self.region.set_tooltip_text("Processing region")
        self.live_login = Gtk.Button()
        self.live_login.add_css_class("soft")
        self.live_login.connect("clicked", lambda *_: self.choose(
            "disconnect" if gemini_live.ADC.is_file() else "login"))
        self.live_reconnect = Gtk.Button(label="Reconnect")
        self.live_reconnect.add_css_class("soft")
        self.live_reconnect.connect("clicked", lambda *_: self.choose("login"))
        self.live_use = Gtk.Button(label="Verify & use")
        self.live_use.add_css_class("primary")
        self.live_use.connect("clicked", lambda *_: self.choose("live"))
        self.live_project.connect("activate", lambda *_: self.choose("live"))
        links = box(space=10)
        for title, path in [("Create project", "projectcreate"), ("Billing", "billing"),
                            ("Enable API", "apis/library/aiplatform.googleapis.com")]:
            link = Gtk.LinkButton.new_with_label("https://console.cloud.google.com/" + path, title)
            links.append(link)
        return box(Gtk.Separator(),
                   label("1   Connect your Google account", "row-title", xalign=0),
                   detail("Google Cloud CLI opens your browser to request Cloud Platform access."),
                   box(self.live_login, self.live_reconnect, Gtk.Box(hexpand=True)),
                   label("2   Set up Google Cloud", "row-title", xalign=0),
                   detail("Link billing and enable aiplatform.googleapis.com in the same project. Google Cloud usage charges apply."),
                   links, box(self.live_project, self.region),
                   box(detail("Verification sends no audio."), Gtk.Box(hexpand=True), self.live_use),
                   vertical=True, space=10, visible=False)

    def processing_page(self):
        self.provider_cards = {}
        self.provider_buttons = {}
        self.password = Gtk.PasswordEntry(placeholder_text="Gemini API key", show_peek_icon=True,
                                          hexpand=True)
        self.password.connect("activate", lambda *_: self.choose("gemini"))
        self.remove_btn = button("Forget the saved API key and switch to on-device processing",
                                 lambda: self.choose("remove"), title="Forget key", css="flat")
        link = Gtk.LinkButton.new_with_label("https://aistudio.google.com/apikey", "Get an API key")
        self.live_form = self.live_setup()
        descriptions = {
            "live": "Streams audio to Google while you speak. Canceling cannot retract sent audio. No API key.",
            "local": "Whisper and Qwen work offline. Audio stays on this computer.",
            "antigravity": "Uses your Google sign-in. Plan limits apply and Antigravity may keep session history.",
            "gemini": "Saved in your login keyring. Leave blank to reuse a key. API charges may apply.",
        }
        page = box(vertical=True, space=12)
        for name, title in PROVIDERS.items():
            action = Gtk.Button(valign=Gtk.Align.CENTER)
            if name == "live":
                action.connect("clicked", self.toggle_live_setup)
            else:
                action.connect("clicked", lambda _, key=name: self.choose(key))
            self.provider_buttons[name] = action
            badge = box(provider_icon(name, 25), css="provider-icon", valign=Gtk.Align.START)
            info = box(label(title, "row-title", xalign=0), detail(descriptions[name]),
                       vertical=True, space=5, hexpand=True)
            panel = box(box(badge, info, action, space=14), vertical=True, space=12)
            if name == "live":
                panel.append(self.live_form)
            if name == "gemini":
                panel.append(self.password)
                panel.append(box(link, Gtk.Box(hexpand=True), self.remove_btn))
                self.password.connect("changed", self.key_changed)
            self.provider_cards[name] = panel
            page.append(panel)
        page.append(box(icon("security-high"), detail(
            "Cloud modes send audio and preferred spellings to Google. Drafts stay on your computer."),
            css="privacy", space=10))
        return page

    def toggle_live_setup(self, *_):
        self.live_form.set_visible(not self.live_form.get_visible())
        self.refresh_action("live")

    def refresh_provider(self):
        current = self.owner.settings["provider"]
        self.engine_link.set_child(box(provider_icon(current, 19), label(PROVIDERS[current]),
                                       icon("go-next", 14), space=8))
        for name in PROVIDERS:
            active = current == name
            self.provider_cards[name].set_css_classes(["provider-panel"] + (["selected"] if active else []))
            self.refresh_action(name)
        self.demo_icon.set_child(provider_icon(current, 24) if current in ("live", "antigravity")
                                 else icon("audio-input-microphone", 24))
        self.demo_caption.set_text("Gemini · 0:08" if current == "gemini" else "0:08")

    def key_changed(self, *_):
        if self.owner.settings["provider"] == "gemini":
            self.refresh_action("gemini")

    def refresh_action(self, name):
        active = self.owner.settings["provider"] == name
        changing = active and name == "gemini" and bool(self.password.get_text().strip())
        action = self.provider_buttons[name]
        if name == "live":
            signed_in = gemini_live.ADC.is_file()
            action.set_label("Close" if self.live_form.get_visible() else ("Active · Edit" if active else "Set up"))
            action.set_css_classes(["soft"])
            self.live_login.set_label("Sign out of Live" if signed_in else "Sign in with Google")
            self.live_reconnect.set_visible(signed_in)
            self.live_use.set_sensitive(signed_in)
            return
        if active and not changing:
            action.set_child(box(icon("object-select", 16), label("Active"), space=5))
            action.set_css_classes(["current"])
            action.set_tooltip_text(None)
            action.set_sensitive(False)
        else:
            action.set_label("Save key" if changing else "Use")
            action.set_css_classes(["soft"])
            action.set_tooltip_text("Save Gemini API key" if changing else "Use " + PROVIDERS[name])
            action.set_sensitive(True)

    def choose(self, action):
        if self.pending:
            return
        if action == "local":
            self.complete(action)
            return
        project = self.live_project.get_text().strip()
        region = "eu" if self.region.get_selected() else "us"
        if action == "live":
            try:
                gemini_live.project_id(project)
            except gemini_live.LiveError as exc:
                self.feedback(str(exc), True)
                return
        if action == "login":
            self.authorizing = threading.Event()
            self.cancel_login.show()
        key = self.password.get_text().strip() if action == "gemini" else ""
        self.password.set_text("")
        self.pending = True
        self.body.set_sensitive(False)
        self.feedback({"login": "Finish signing in to Google Cloud in your browser…",
                       "live": "Verifying Gemini Live access…", "disconnect": "Signing out of Live…",
                       "antigravity": "Checking Google sign-in…"}.get(action, "Accessing login keyring…"))

        def update():
            try:
                if action == "login":
                    gemini_live.authorize(self.authorizing)
                elif action == "live":
                    gemini_live.verify(project, region)
                elif action == "disconnect":
                    gemini_live.disconnect()
                elif action == "antigravity":
                    antigravity_acp.check_login()
                elif action == "remove":
                    gemini.keyring("remove")
                elif key:
                    gemini.keyring("store", key)
                else:
                    gemini.keyring("read")
            except (gemini.GeminiError, gemini_live.LiveError, antigravity_acp.AntigravityError) as exc:
                GLib.idle_add(self.complete, action, str(exc))
            except Exception:
                GLib.idle_add(self.complete, action, "Could not verify the selected provider.")
            else:
                GLib.idle_add(self.complete, action, None, project, region)

        threading.Thread(target=update, daemon=True).start()

    def complete(self, action, message=None, project=None, region=None):
        self.pending = False
        self.cancel_login.hide()
        self.authorizing = None
        self.refresh_action("live")
        self.body.set_sensitive(True)
        if message:
            self.feedback(message, True)
            return
        if action == "login":
            self.feedback("Google sign-in complete. Choose Verify & use to check access."
                          if project else "Google sign-in complete. Enter your project ID to verify access.")
            return
        if action == "disconnect" and self.owner.settings["provider"] != "live":
            self.feedback("Signed out of Gemini Live.")
            return
        changes = {"provider": "local" if action in ("remove", "disconnect") else action}
        if action == "live":
            changes.update(live_project=project, live_region=region)
        if self.save(**changes):
            if action == "live":
                self.live_form.hide()
                self.feedback("Gemini Live is active. Audio streams to Google as you speak.")
            elif action == "disconnect":
                self.feedback("Signed out of Gemini Live. Using on-device processing.")
            self.owner.update_provider()
            self.refresh_provider()
            if action == "remove":
                self.feedback("API key removed. Using on-device processing.")

    def preference_menu(self, title, key, choices):
        items = list(choices)
        menu = Gtk.DropDown.new_from_strings(list(choices.values()))
        menu.update_property([Gtk.AccessibleProperty.LABEL], [title])
        menu.set_valign(Gtk.Align.CENTER)
        menu.set_selected(items.index(self.owner.settings[key]))

        def changed(widget, *_):
            value = items[widget.get_selected()]
            if value != self.owner.settings[key] and not self.save(**{key: value}):
                widget.set_selected(items.index(self.owner.settings[key]))

        menu.connect("notify::selected", changed)
        return menu

    def overlay_page(self):
        self.demo_icon = Gtk.Frame()
        self.demo_icon.add_css_class("demo-icon")
        self.demo_text = label("Let's meet at ten.", "demo-text", halign=Gtk.Align.CENTER)
        self.demo_tone = Gtk.Button(valign=Gtk.Align.CENTER)
        self.demo_tone.add_css_class("demo-tone")
        self.demo_tone.connect("clicked", lambda *_: self.select("styles"))
        self.demo_caption = label("0:08", "row-title")
        self.demo_pill = box(box(icon("window-close", 17), css="demo-cancel"), self.demo_icon,
                             self.demo_tone, self.demo_caption, box(icon("object-select", 17), css="demo-accept"),
                             space=12, halign=Gtk.Align.CENTER)
        self.demo = box(self.demo_text, self.demo_pill, vertical=True, space=13)
        self.swatches = {}
        palette = box(space=9)
        for name, title in COLORS.items():
            btn = Gtk.Button(tooltip_text=title, valign=Gtk.Align.CENTER)
            btn.update_property([Gtk.AccessibleProperty.LABEL], [title])
            btn.connect("clicked", self.choose_color, name)
            self.swatches[name] = btn
            palette.append(btn)
        return box(self.demo, group("Recording indicator",
                   row("Accent color", "Used while listening.", palette),
                   self.toggle_row("match_accent", "Match app accent", "Use the chosen accent color across Cadence windows."),
                   self.toggle_row("shimmer", "Voice shimmer", "Gently brighten the pill and screen border as you speak."),
                   self.toggle_row("border", "Screen border", "Light up the edges of the active display."),
                   self.toggle_row("preview", "Live transcript", "Use Gemini Live captions in Live mode and local recognition otherwise."),
                   row("Live transcript size", "Grow upward, then follow the latest words.",
                       self.preference_menu("Live transcript size", "caption_lines",
                                            {n: f"Up to {n} lines" for n in (2, 4, 6, 10)}))),
                   vertical=True, space=22)

    def apply_accent(self):
        for name in ("blue", "lilac", "mint", "rose", "amber"):
            self.remove_css_class("theme-" + name)
        accent = self.owner.settings.get("accent", preferences.DEFAULT_ACCENT)
        if self.owner.settings.get("match_accent", True) and accent != "green":
            self.add_css_class("theme-" + accent)

    def choose_color(self, button, name):
        if self.save(accent=name):
            self.owner.apply_accent()
            self.refresh_overlay()

    def refresh_overlay(self):
        settings = self.owner.settings
        tone = writing.tone_label(settings, self.styles.app_id, self.styles.site)
        self.demo_tone.set_tooltip_text(tone)
        self.demo_tone.update_property([Gtk.AccessibleProperty.LABEL], [f"Writing styles, currently {tone}"])
        if tone in writing.TONES:
            image = file_icon("tone-" + tone.lower().replace(" ", "-") + ".svg", 18)
            self.demo_tone.set_child(box(image, icon("pan-up", 12), space=2))
        else:
            self.demo_tone.set_child(icon("format-text-plaintext", 18))
        accent = settings["accent"]
        for name, btn in self.swatches.items():
            selected = name == accent
            btn.set_css_classes(["swatch", name] + (["picked"] if selected else []))
            btn.set_child(icon("object-select", 15) if selected else Gtk.Box())
        self.demo.set_css_classes(["demo", accent] + (["edged"] if settings["border"] else []))
        self.demo_pill.set_css_classes(["demo-pill", accent] + (["lit"] if settings["shimmer"] else []))
        self.demo_text.set_opacity(1 if settings["preview"] else 0)

    def shortcuts_page(self):
        self.warned_key = None
        self.keys = shortcuts.desktop_keys()
        self.key_selector = Gtk.DropDown.new_from_strings([])
        self.key_selector.set_enable_search(True)
        self.key_selector.set_tooltip_text("Dictation key")
        self.key_selector.set_valign(Gtk.Align.CENTER)
        self.key_entry = Gtk.Entry(placeholder_text="Ctrl+Alt+K or Off", hexpand=True, width_chars=13)
        self.key_entry.set_max_length(100)
        self.key_entry.connect("activate", self.apply_custom)
        self.key_entry.connect("changed", self.reset_warning)
        self.capture_key = Gtk.ToggleButton(label="Record keys")
        self.capture_key.connect("toggled", self.record_keys)
        apply_key = button("Use this shortcut", self.apply_custom, title="Apply", css="primary")
        custom = box(self.key_entry, self.capture_key, apply_key, space=8)
        if self.keys:
            self.preset_names = hotkeys.choices("linux")
            self.preset_keys = [hotkeys.gnome(name) for name in self.preset_names]
            self.sync_shortcut()
            self.key_selector.connect("notify::selected", self.change_preset)
        else:
            self.key_selector.set_sensitive(False)
            self.key_entry.set_placeholder_text("Unavailable")
            custom.set_sensitive(False)
        capture = Gtk.EventControllerKey()
        capture.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        capture.connect("key-pressed", self.capture_press)
        self.add_controller(capture)
        self.connect("notify::is-active", lambda *_: self.capture_key.set_active(False))
        self.destination = self.preference_menu("Insert dictation", "destination", {
            "follow": "Follow cursor", "original": "Original window", "review": "Review on switch"})
        descriptions = {
            "follow": "Use the field and writing style of the app or website where you stop.",
            "original": "Return to your starting window and cursor, keeping the original writing style.",
            "review": "Ask before inserting if you move to another window or prompt.",
        }
        description = detail(descriptions[self.owner.settings["destination"]])
        self.destination.connect("notify::selected", lambda *_:
                                 description.set_text(descriptions[self.owner.settings["destination"]]))
        return box(group("Across apps",
                   row("Dictate at the cursor", "Choose a global shortcut.", self.key_selector),
                   custom,
                   detail("Type a shortcut or record one, then click Apply. Press Esc to cancel capture. Global shortcuts take priority over app shortcuts."),
                   row("Recording mode", "Tap for hands-free dictation or hold to talk.",
                       self.preference_menu("Recording mode", "recording_mode",
                                            {"both": "Tap or hold", "tap": "Tap to start and stop",
                                             "hold": "Hold to talk only"})),
                   box(box(label("Insert dictation", "row-title", xalign=0), description,
                           vertical=True, space=3, hexpand=True), self.destination,
                       css="setting-row", space=14),
                   self.toggle_row("quick", "Clipboard shortcut", "Ctrl + Super + Space records into the editor and copies the result.")),
                   group("In the editor",
                         row("Start or finish dictation", "", keycaps("Ctrl", "Space")),
                         row("Edit by voice", "", keycaps("Ctrl", "E")),
                         row("Copy draft", "", keycaps("Ctrl", "Shift", "C")),
                         row("Cancel recording", "", keycaps("Esc")),
                         row("Open settings", "", keycaps("Ctrl", ","))),
                   vertical=True, space=22)

    def reset_warning(self, *_):
        self.warned_key = None

    def sync_shortcut(self):
        self.syncing_key = True
        active = (self.keys.get_strv(shortcuts.HOTKEY) or [""])[0]
        if not hasattr(self, "key_values"):
            self.key_values = self.preset_keys.copy()
            self.key_selector.set_model(Gtk.StringList.new(self.preset_names))
        model = self.key_selector.get_model()
        if active not in self.key_values:
            self.key_values.append(active)
            model.append(shortcuts.display_key(active))
        index = self.key_values.index(active)
        self.key_selector.set_selected(index)
        self.key_entry.set_text(model.get_string(index))
        self.syncing_key = False

    def change_preset(self, widget, *_):
        if self.syncing_key:
            return
        self.capture_key.set_active(False)
        self.save_shortcut(self.key_values[widget.get_selected()])

    def record_keys(self, button):
        active = button.get_active()
        button.set_label("Press keys…" if active else "Record keys")
        if active:
            self.message.hide()
            button.grab_focus()

    def capture_press(self, controller, key, code, state):
        if not self.capture_key.get_active():
            return False
        event = controller.get_current_event()
        if event.is_modifier():
            return True
        state &= Gtk.accelerator_get_default_mod_mask()
        self.capture_key.set_active(False)
        if key == Gdk.KEY_Escape and not state:
            return True
        # Use the base symbol so Shift+1 binds the physical 1 key, not Shift+!.
        ok, entries, values = self.get_display().map_keycode(code)
        if ok:
            key = next((v for e, v in zip(entries, values) if e.group == event.get_layout() and e.level == 0), key)
        self.key_entry.set_text(shortcuts.display_key(Gtk.accelerator_name(key, state)))
        return True

    def apply_custom(self, *_):
        self.capture_key.set_active(False)
        try:
            value = shortcuts.parse_accelerator(self.key_entry.get_text())
        except ValueError as exc:
            self.feedback(str(exc), True)
            return
        if value:
            _, key, mods = Gtk.accelerator_parse(value)
            if (not mods & ~Gdk.ModifierType.SHIFT_MASK and
                    (Gdk.keyval_to_unicode(key) or key in (Gdk.KEY_Delete, Gdk.KEY_BackSpace, Gdk.KEY_Tab, Gdk.KEY_Return))
                    and self.warned_key != value):
                self.warned_key = value
                self.feedback("This will take over a typing key in all apps. Click Apply again to confirm.", True)
                return
        self.save_shortcut(value)

    def save_shortcut(self, value):
        current = (self.keys.get_strv(shortcuts.HOTKEY) or [""])[0]
        try:
            if not shortcuts.same_key(value, current):
                if not shortcuts.available(value):
                    raise RuntimeError("Shortcut already in use. Your previous shortcut is unchanged.")
                if not self.keys.set_strv(shortcuts.HOTKEY, [value] if value else []):
                    raise RuntimeError("GNOME could not save this shortcut.")
            self.message.hide()
        except RuntimeError as exc:
            self.feedback(str(exc), True)
        self.sync_shortcut()

    def vocabulary_page(self):
        self.entry = Gtk.Entry(placeholder_text="Name, place or technical term", hexpand=True)
        self.entry.connect("activate", self.add_words)
        self.add_btn = button("Add spelling", self.add_words, "list-add", "Add", "primary")
        self.entry.connect("changed", lambda entry: self.add_btn.set_sensitive(bool(entry.get_text().strip())))
        self.add_btn.set_sensitive(False)
        self.word_count = label("", "setting-detail")
        self.words = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, min_children_per_line=1,
                                 max_children_per_line=5, column_spacing=6, row_spacing=6)
        self.empty = box(icon("user-bookmarks", 30), label("No saved spellings", "row-title"),
                         label("Add the words Cadence should recognize.", "setting-detail", wrap=True),
                         vertical=True, space=10, css="empty")
        self.refresh_words()
        add = box(label("Preferred spellings", "mic-title", xalign=0),
                  detail("Press Enter to add a word or paste several separated by commas."),
                  box(self.entry, self.add_btn), vertical=True, space=12, css="settings-card")
        add.add_css_class("padded")
        return box(add, box(label("Your vocabulary", "section-name", xalign=0, hexpand=True),
                            self.word_count), self.empty, self.words,
                   box(icon("security-high"), detail("Cloud providers receive these spellings with your recordings."),
                       space=10, css="privacy"), vertical=True, space=16)

    def terms(self):
        return [term.strip() for term in self.owner.settings["words"].split(",") if term.strip()]

    def refresh_words(self):
        terms = self.terms()
        self.word_count.set_text(f'{len(self.owner.settings["words"])} / 800 characters')
        self.empty.set_visible(not terms)
        self.words.set_visible(bool(terms))
        while child := self.words.get_first_child():
            self.words.remove(child)
        for index, term in enumerate(terms):
            chip = Gtk.Button(tooltip_text="Remove “" + term + "”")
            chip.set_child(box(label(term, ellipsize=Pango.EllipsizeMode.END, max_width_chars=20),
                               icon("window-close", 12), space=9, halign=Gtk.Align.CENTER))
            chip.add_css_class("term")
            chip.connect("clicked", self.remove_word, index)
            self.words.append(chip)

    def remove_word(self, button, index):
        terms = self.terms()
        del terms[index]
        if self.save(words=", ".join(terms)):
            self.refresh_words()

    def add_words(self, *_):
        terms = self.terms()
        before = len(terms)
        for term in self.entry.get_text().split(","):
            term = term.strip()
            if term and term not in terms:
                terms.append(term)
        value = ", ".join(terms)
        if len(terms) == before:
            self.feedback("Enter a new spelling to add it.", True)
        elif len(value) > 800:
            self.feedback("Your vocabulary can contain up to 800 characters.", True)
        elif self.save(words=value):
            self.entry.set_text("")
            self.refresh_words()
            self.entry.grab_focus()
