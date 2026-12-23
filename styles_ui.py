"""Writing styles for new dictation. The example uses only the local editor."""
from threading import Thread

from gi.repository import Gio, GLib, Gtk, Pango

import engine
import websites
import writing
from widgets import box, button, label


SUGGESTED_SITES = {"mail.google.com": "Gmail", "messages.google.com": "Google Messages"}


def selector(title, values):
    control = Gtk.DropDown.new_from_strings(list(values))
    control.update_property([Gtk.AccessibleProperty.LABEL], [title])
    control.set_hexpand(True)
    return control


class WritingStyles(Gtk.Box):
    def __init__(self, window):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        self.window = window
        self.loading = False
        self.preview_version = 0
        self.preview_busy = False
        self.apps = {app.get_id(): app for app in Gio.AppInfo.get_all()
                     if app.get_id() and app.should_show()}
        self.app_id = self.site = ""
        self.append(box(window.toggle_row(
            "carried_style", "Remember tone and emojis across apps",
            "Start with the selected style. Change it from the recording pill."),
            Gtk.Separator(), window.toggle_row(
            "remember_tones", "Remember separately for each app or website",
            "Save tone and emoji choices for each app or Chrome website."),
            vertical=True, css="settings-card"))
        self.scope = selector("Style for", [])
        self.scope.connect("notify::selected", self.select_scope)
        # Keep long application names from widening the entire window.
        factory = Gtk.SignalListItemFactory()
        factory.connect("setup", lambda _, item: item.set_child(
            label("", xalign=0, ellipsize=Pango.EllipsizeMode.END, max_width_chars=16)))
        factory.connect("bind", lambda _, item: item.get_child().set_text(item.get_item().get_string()))
        self.scope.set_factory(factory)
        self.scope_icon = Gtk.Image(pixel_size=22)
        self.remove = button("Remove rule", self.remove_rule,
                             icon="user-trash", css="soft")
        self.add = Gtk.MenuButton(label="Add app")
        self.add_site = Gtk.MenuButton(label="Add site")
        self.add_site.add_css_class("add-site")
        self.add_site.set_create_popup_func(self.site_picker)
        self.add.set_create_popup_func(self.app_picker)
        self.hint = label("", "setting-detail", xalign=0, wrap=True, wrap_mode=Pango.WrapMode.WORD_CHAR)
        self.append(box(box(self.scope_icon, self.scope, self.remove, self.add, self.add_site, space=8),
                        self.hint, vertical=True, css="style-scope", space=10))

        self.tone = selector("Tone", writing.TONES)
        self.emojis = selector("Emoji level", writing.EMOJIS)
        self.emoji_hint = label("", "setting-detail", xalign=0, wrap=True)
        self.emojis.connect("notify::selected", self.describe_level)
        self.describe_level()
        self.note = Gtk.Entry(placeholder_text="Use contractions, short sentences and no exclamation points",
                              max_length=writing.NOTE_LIMIT, width_chars=15)
        self.note.update_property([Gtk.AccessibleProperty.LABEL], ["Personal instructions"])
        self.tone.connect("notify::selected", self.changed)
        self.emojis.connect("notify::selected", self.changed)
        self.note.connect("changed", self.changed)
        tone = box(label("Tone", "row-title", xalign=0), self.tone, vertical=True)
        level = box(label("Emoji level", "row-title", xalign=0), self.emojis, vertical=True)
        self.append(box(box(tone, level, homogeneous=True, space=14),
                        self.emoji_hint,
                        box(label("Personal instructions", "row-title", xalign=0),
                            label("Optional", "setting-detail")), self.note,
                        vertical=True, css="style-controls", space=11))

        self.sample = Gtk.Entry(text="Thanks for helping out. Can you send the photos by Friday?",
                                hexpand=True, width_chars=15, max_length=500)
        self.sample.update_property([Gtk.AccessibleProperty.LABEL], ["Sample message"])
        self.sample.connect("changed", self.clear_preview)
        self.sample.connect("activate", lambda *_: self.try_style())
        self.try_button = button("Preview locally", self.try_style, title="Try style", css="primary")
        self.output = label("", "style-result", xalign=0, wrap=True, wrap_mode=Pango.WrapMode.WORD_CHAR,
                            selectable=True, visible=False)
        self.append(box(label("Try a message", "section-name", xalign=0),
                        box(self.sample, self.try_button), self.output,
                        label("Preview runs on this device. Style applies after transcription and leaves voice edits alone.",
                              "setting-detail", xalign=0, wrap=True), vertical=True, space=10))
        self.cleanup_hint = button("Open dictation settings", lambda: window.select("dictation"),
                                   title="Styles paused · Turn on Clean up dictation", css="soft")
        self.prepend(self.cleanup_hint)
        self.cleanup_hint.set_visible(not window.owner.settings["clean"])
        self.refresh_scopes("")

    def describe_level(self, *_):
        level = self.emojis.get_selected_item().get_string()
        hints = {"As spoken": "Keeps dictated emojis. Choose a level to add them automatically.",
                 "None": "Removes emojis from new dictation.", **writing.EMOJI_GUIDES}
        self.emoji_hint.set_text(hints[level])

    def app_name(self, key):
        app = self.apps.get(key)
        return app.get_display_name() if app else key.removesuffix(".desktop")

    def refresh_scopes(self, current="", site=""):
        self.loading = True
        names = {key: self.app_name(key) for key in self.window.owner.settings["app_styles"]}
        sites = self.window.owner.settings["site_styles"]
        apps = sorted(names, key=lambda key: names[key].casefold())
        self.keys = [("", "")] + [(key, "") for key in apps] + [("", host) for host in sorted(sites)]
        titles = ["Default style"] + [names[key] for key in apps]
        titles.extend(SUGGESTED_SITES.get(host, host) for host in sorted(sites))
        self.scope.set_model(Gtk.StringList.new(titles))
        target = (current, site)
        self.scope.set_selected(self.keys.index(target) if target in self.keys else 0)
        self.loading = False
        self.select_scope()

    def select_scope(self, *_):
        if self.loading:
            return
        self.loading = True
        self.app_id, self.site = self.keys[self.scope.get_selected()]
        app = self.apps.get(self.app_id)
        if self.site:
            self.scope_icon.set_from_icon_name("web-browser-symbolic")
        elif app and app.get_icon():
            self.scope_icon.set_from_gicon(app.get_icon())
        else:
            self.scope_icon.set_from_icon_name("view-grid-symbolic")
        self.remove.set_visible(bool(self.app_id or self.site))
        self.remove.set_tooltip_text("Remove website rule" if self.site else "Remove app rule")
        if self.site:
            self.hint.set_text(f"Applies to {self.site} in Chrome, overriding the app style.")
        elif self.app_id:
            self.hint.set_text("Applies to this app unless a website has its own style.")
        else:
            self.hint.set_text("Used everywhere unless an app or website has its own style.")
        style = writing.resolve(self.window.owner.settings, self.app_id, self.site)
        self.tone.set_selected(list(writing.TONES).index(style["tone"]))
        self.emojis.set_selected(writing.EMOJIS.index(style["emojis"]))
        self.note.set_text(style["note"])
        self.clear_preview()
        self.loading = False

    def site_picker(self, menu):
        entry = Gtk.Entry(placeholder_text="Paste a URL or type a domain", width_chars=24)
        entry.update_property([Gtk.AccessibleProperty.LABEL], ["Website address"])
        error = label("", "error", xalign=0, visible=False)
        popup = Gtk.Popover()
        panel = box(label("Website in Chrome", "row-title", xalign=0), vertical=True,
                    css="app-picker", width_request=310, space=10)

        def choose(value):
            host = websites.hostname(value)
            if not host or ("." not in host and host != "localhost"):
                error.set_text("Enter a website like mail.google.com.")
                error.show()
                return
            if self.save_site(host):
                popup.popdown()

        for host, name in SUGGESTED_SITES.items():
            shortcut = Gtk.Button(tooltip_text=host)
            shortcut.set_child(box(label(name, xalign=0, hexpand=True), label(host, "setting-detail")))
            shortcut.connect("clicked", lambda _, key=host: choose(key))
            panel.append(shortcut)
        entry.connect("activate", lambda *_: choose(entry.get_text()))
        add = button("Add website", lambda: choose(entry.get_text()), title="Add", css="primary")
        panel.append(box(entry, add))
        panel.append(error)
        panel.append(label("Only the exact hostname is saved. All accounts on that site share one style.",
                           "setting-detail", xalign=0, wrap=True, max_width_chars=40))
        popup.set_child(panel)
        popup.connect("show", lambda *_: entry.grab_focus())
        popup.connect("closed", lambda *_: (entry.set_text(""), error.hide()))
        menu.set_popover(popup)

    def save_site(self, host):
        settings = self.window.owner.settings
        sites = settings["site_styles"]
        if host not in sites:
            initial = writing.resolve(settings, "google-chrome.desktop")
            if not self.window.save(site_styles={**sites, host: initial}):
                return False
        self.refresh_scopes(site=host)
        return True

    def app_picker(self, menu):
        search = Gtk.SearchEntry(placeholder_text="Search installed apps")
        listing = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        for key, app in sorted(self.apps.items(), key=lambda item: item[1].get_display_name().casefold()):
            image = Gtk.Image(pixel_size=22)
            if app.get_icon():
                image.set_from_gicon(app.get_icon())
            title = label(app.get_display_name(), xalign=0, ellipsize=Pango.EllipsizeMode.END)
            item = Gtk.ListBoxRow(child=box(image, title, space=10), tooltip_text=key)
            item.app_id = key
            item.search_text = (app.get_display_name() + " " + key).casefold()
            listing.append(item)
        listing.set_placeholder(label("No matching apps", "setting-detail"))
        listing.set_filter_func(lambda item: search.get_text().strip().casefold() in item.search_text)
        search.connect("search-changed", lambda *_: listing.invalidate_filter())
        scroll = Gtk.ScrolledWindow(child=listing, min_content_height=236,
                                    hscrollbar_policy=Gtk.PolicyType.NEVER)
        popup = Gtk.Popover(child=box(search, scroll, vertical=True, width_request=280, css="app-picker"))
        popup.connect("show", lambda *_: search.grab_focus())
        popup.connect("closed", lambda *_: search.set_text(""))

        def choose(_, item):
            popup.popdown()
            self.add_app(item.app_id)
        listing.connect("row-activated", choose)
        menu.set_popover(popup)

    def add_app(self, key):
        settings = self.window.owner.settings
        apps = settings["app_styles"]
        if key in apps or self.window.save(app_styles={**apps, key: dict(settings["style"])}):
            self.refresh_scopes(key)

    def remove_rule(self):
        key = "site_styles" if self.site else "app_styles"
        rules = dict(self.window.owner.settings[key])
        rules.pop(self.site or self.app_id, None)
        if self.window.save(**{key: rules}):
            self.refresh_scopes("")

    def changed(self, *_):
        if self.loading:
            return
        self.clear_preview()
        style = {"tone": self.tone.get_selected_item().get_string(),
                 "emojis": self.emojis.get_selected_item().get_string(), "note": self.note.get_text()}
        changes = {"style": style}
        if self.site:
            changes = {"site_styles": {**self.window.owner.settings["site_styles"], self.site: style}}
        elif self.app_id:
            changes = {"app_styles": {**self.window.owner.settings["app_styles"], self.app_id: style}}
        if not self.window.save(**changes):
            self.select_scope()

    def clear_preview(self, *_):
        self.preview_version += 1
        self.output.hide()
        self.try_button.set_sensitive(not self.preview_busy and bool(self.sample.get_text().strip()))

    def try_style(self):
        if not self.try_button.get_sensitive():
            return
        self.preview_busy = True
        self.try_button.set_sensitive(False)
        self.output.set_text("Writing on this device…")
        self.output.show()
        version = self.preview_version
        text = self.sample.get_text().strip()
        settings = self.window.owner.settings
        style = writing.resolve(settings, self.app_id, self.site)

        def done(result):
            self.preview_busy = False
            self.try_button.set_sensitive(bool(self.sample.get_text().strip()))
            if version == self.preview_version:
                self.output.set_text(result)
            return False

        def preview():
            try:
                if settings["provider"] == "live" and settings["fast_light"] and writing.quick_light(style):
                    result = writing.apply_emojis(text, "Light")
                else:
                    result = engine.apply_style(text, style, settings["words"], local_cleanup=True)
            except engine.EngineError as exc:
                result = str(exc)
            GLib.idle_add(done, result)

        Thread(target=preview, daemon=True).start()
