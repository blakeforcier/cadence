"""Device-local settings and writing rules shared by the editor and recording pill."""
import sys
from threading import Thread

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QCheckBox, QComboBox, QCompleter, QDialog, QHBoxLayout, QLabel,
                               QLineEdit, QPlainTextEdit, QProgressBar, QPushButton,
                               QListWidget, QStackedWidget, QVBoxLayout, QWidget)

import engine
import websites
import writing
from desktop import integration, models, speech

COLORS = {"Emerald": "#54e68e", "Mint": "#73dec0", "Blue": "#80adf5",
          "Lilac": "#c0a2ff", "Rose": "#ff9eb6", "Amber": "#ffca77"}

THEMES = {
    "Emerald": dict(accent="#54e68e", hover="#82f3ac", ink="#021b0d", muted="#102e1d",
                    muted_hover="#19452c", text="#93f8b8", border="#20432e", surface="#103622",
                    surface2="#081a10", select="#19623b", soft="#70f6a2", check_border="#648472",
                    bar_bg="#14271b"),
    "Blue":    dict(accent="#80adf5", hover="#a6c7fb", ink="#08172f", muted="#12243f",
                    muted_hover="#1d355a", text="#adcaff", border="#243f66", surface="#122949",
                    surface2="#081322", select="#254f8f", soft="#9bc0fa", check_border="#5376ab",
                    bar_bg="#122038"),
    "Lilac":   dict(accent="#c0a2ff", hover="#d6c3ff", ink="#1e1036", muted="#261a3f",
                    muted_hover="#362657", text="#d7c4ff", border="#433066", surface="#2d1f4c",
                    surface2="#130c21", select="#5a3c96", soft="#cfb8ff", check_border="#7b60b5",
                    bar_bg="#211538"),
    "Mint":    dict(accent="#73dec0", hover="#9eead5", ink="#05211a", muted="#0e2d25",
                    muted_hover="#184237", text="#9fead5", border="#1e4b40", surface="#103a30",
                    surface2="#071c17", select="#1f6e5c", soft="#8ce5cb", check_border="#4f8f7e",
                    bar_bg="#102b24"),
    "Rose":    dict(accent="#ff9eb6", hover="#ffbfd0", ink="#34101a", muted="#351621",
                    muted_hover="#4a2030", text="#ffc2d1", border="#5a2839", surface="#401a28",
                    surface2="#1c0b12", select="#843650", soft="#ffb3c6", check_border="#9e576f",
                    bar_bg="#2e131d"),
    "Amber":   dict(accent="#ffca77", hover="#ffdea8", ink="#2b1a02", muted="#33240d",
                    muted_hover="#473214", text="#ffda9c", border="#573d17", surface="#3d2a0d",
                    surface2="#1a1206", select="#825b1d", soft="#ffd694", check_border="#9c773b",
                    bar_bg="#2b1e0a"),
}


def combine(*items):
    row = QHBoxLayout()
    for item in items:
        row.addWidget(item)
    return row


def note(value):
    label = QLabel(value, objectName="detail")
    label.setTextFormat(Qt.PlainText)
    label.setWordWrap(True)
    return label


class Options(QDialog):
    progress = Signal(str)
    completed = Signal(str)
    sample = Signal(str)
    def __init__(self, owner):
        super().__init__(owner)
        self.owner = owner
        self.store = owner.settings
        self.setWindowTitle("Cadence settings")
        self.resize(760, 620)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        self.nav = QListWidget(objectName="settings_nav")
        self.nav.setFixedWidth(158)
        self.tabs = QStackedWidget()
        layout.addLayout(combine(self.nav, self.tabs), 1)
        self.downloading = False
        self.notice = note("")
        layout.addWidget(self.notice)
        self.general()
        self.writing_page()
        self.processing_page()
        self.overlay_page()
        self.shortcuts_page()
        self.vocabulary_page()
        self.model_page()
        updates = self.page("Updates")
        updates.addLayout(owner.update_row)
        updates.addWidget(note("Cadence checks for signed updates on launch and every 30 minutes. Save your draft before restarting."))
        updates.addStretch()
        self.nav.currentRowChanged.connect(self.tabs.setCurrentIndex)
        self.nav.setCurrentRow(0)
        self.tabs.currentChanged.connect(lambda _: owner.end_test())
        self.progress.connect(self.notice.setText)
        self.completed.connect(self.done_download)
        self.sample.connect(self.show_sample)

    def page(self, name):
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(16, 18, 16, 18)
        layout.setSpacing(12)
        self.nav.addItem(name)
        self.tabs.addWidget(widget)
        layout.addWidget(QLabel(name, objectName="title"))
        return layout

    def select(self, name):
        items = self.nav.findItems(name, Qt.MatchExactly)
        if items:
            self.nav.setCurrentItem(items[0])

    def processing_page(self):
        page = self.page("Processing")
        page.addWidget(note("Choose how Cadence transcribes your voice. On device keeps audio on this computer."))
        for item in (self.owner.provider, self.owner.cloud, self.owner.api, self.owner.agy):
            page.addWidget(item)
        page.addStretch()

    def shortcuts_page(self):
        page = self.page("Shortcuts")
        page.addWidget(note("Choose a preset, type a shortcut or record the keys. Click Apply to save it on this computer."))
        page.addLayout(self.owner.shortcut_row)
        page.addWidget(self.owner.hint)
        self.gesture = QComboBox()
        self.gesture.addItems(["Tap or hold", "Tap to start and stop", "Hold to talk only"])
        self.gesture.setCurrentIndex(2 if self.owner.pref("holdOnly", False) else
                                     1 if self.owner.pref("tapOnly", False) else 0)
        self.gesture.currentIndexChanged.connect(self.change_gesture)
        page.addLayout(combine(QLabel("Recording mode"), self.gesture))
        self.destination = QComboBox()
        for value, label in (("review", "Review on switch"), ("follow", "Follow cursor"),
                             ("original", "Original window")):
            self.destination.addItem(label, value)
        self.destination.setCurrentIndex(max(0, self.destination.findData(self.store.value("destination", "review"))))
        self.destination.currentIndexChanged.connect(
            lambda _: self.store.setValue("destination", self.destination.currentData()))
        page.addLayout(combine(QLabel("Insert dictation"), self.destination))
        page.addWidget(note("Follow cursor uses the field and writing style where you stop. Original window returns to where you started."))
        if sys.platform == "win32":
            page.addWidget(note("Right Alt is dedicated to dictation when selected. Use Left Alt for menus and shortcuts. If your keyboard uses AltGr, choose another key."))
        elif sys.platform == "darwin":
            page.addWidget(note("Right Option (⌥) can trigger dictation on its own. Release it in other dictation apps first. Use Left Option for shortcuts and special characters."))
        modifier = "Command" if sys.platform == "darwin" else "Win"
        page.addWidget(self.check("quick", f"Copy-only shortcut  ·  Ctrl + {modifier} + Space", False))
        page.addWidget(QLabel("In the editor", objectName="status"))
        key = "Cmd" if sys.platform == "darwin" else "Ctrl"
        for chord, action in (("Space", "Start or finish"), ("E", "Voice edit"),
                              ("Shift + C", "Copy draft"), (",", "Settings")):
            page.addLayout(combine(QLabel(action), note(f"{key} + {chord}")))
        page.addLayout(combine(QLabel("Cancel recording"), note("Esc")))
        page.addStretch()

    def change_gesture(self, mode):
        self.store.setValue("holdOnly", mode == 2)
        self.store.setValue("tapOnly", mode == 1)
        self.owner.shortcut_hint()

    def check(self, key, title, default=True):
        box = QCheckBox(title)
        box.setChecked(self.store.value(key, default, type=bool))
        box.toggled.connect(lambda value: self.store.setValue(key, value))
        return box

    def change_login(self, enabled=None):
        try:
            actual = integration.login_item(enabled)
        except OSError:
            actual = False
        if enabled is not None and actual != enabled:
            self.notice.setText("Could not change login behavior. Check system settings.")
        self.login.setChecked(actual)

    def general(self):
        page = self.page("Dictation")
        page.addWidget(self.check("clean", "Clean up speech and apply writing styles"))
        self.fast_light = self.check("fastLight", "Quick Light emojis in Gemini Live")
        page.addWidget(self.fast_light)
        page.addWidget(note("With As spoken and no personal instructions, add Light emojis using simple cues. Turn off for a full rewrite."))
        page.addWidget(self.check("prepareStyle", "Prepare richer styles while speaking in Gemini Live"))
        page.addWidget(self.check("auto", "Detect spoken language", False))
        page.addWidget(note("Language detection uses the larger model from Models. Leave it off for faster English dictation."))
        if sys.platform in ("darwin", "win32"):
            self.login = QCheckBox("Start Cadence in the tray at sign-in" if sys.platform == "win32"
                                   else "Start Cadence in the menu bar at sign-in")
            self.change_login()
            self.login.clicked.connect(self.change_login)
            page.addWidget(self.login)
        page.addWidget(self.check("pause", "Pause supported media while recording"))
        page.addWidget(self.owner.paste)
        page.addWidget(self.check("restore", "Restore clipboard after pasting"))
        page.addWidget(self.check("selection", "Edit selected text by voice in supported apps"))
        page.addStretch()
        mic = QPushButton("Test mic")
        self.meter = QProgressBar()
        self.meter.setRange(0, 100)
        self.meter.setTextVisible(False)
        mic.clicked.connect(lambda: self.owner.test_mic(mic))
        page.addLayout(combine(mic, self.meter))

    def vocabulary_page(self):
        page = self.page("Vocabulary")
        page.addWidget(note("Add names and preferred spellings, one per line. Cadence uses the first 800 characters."))
        self.words = QPlainTextEdit()
        self.words.setPlainText(self.store.value("words", ""))
        self.words.textChanged.connect(lambda: self.store.setValue("words", self.words.toPlainText()[:800]))
        page.addWidget(self.words, 1)

    def writing_page(self):
        page = self.page("Writing styles")
        self.rules = integration.rules(self.store)
        self.scope = QComboBox()
        self.remove = QPushButton("Remove")
        self.remove.clicked.connect(self.remove_rule)
        page.addLayout(combine(self.scope, self.remove))
        self.kind = QComboBox()
        self.kind.addItems(["Website", "Application"])
        self.place = QLineEdit()
        self.suggestions = QCompleter(["mail.google.com", "messages.google.com"], self)
        self.suggestions.setCaseSensitivity(Qt.CaseInsensitive)
        self.suggestions.setFilterMode(Qt.MatchContains)
        self.place.setCompleter(self.suggestions)
        self.kind.currentIndexChanged.connect(self.place_hint)
        self.place_hint()
        add = QPushButton("Add")
        add.clicked.connect(self.add_rule)
        page.addLayout(combine(self.kind, self.place, add))
        page.addWidget(note("Match the exact Chrome hostname. Apps and sites used for dictation can also be saved from the pill."))
        self.tone, self.emojis = QComboBox(), QComboBox()
        self.tone.addItems(list(writing.TONES))
        self.emojis.addItems(writing.EMOJIS)
        page.addLayout(combine(QLabel("Tone"), self.tone, QLabel("Emoji level"), self.emojis))
        self.instructions = QLineEdit()
        self.instructions.setMaxLength(writing.NOTE_LIMIT)
        self.instructions.setPlaceholderText("Personal instructions, e.g. Keep my contractions")
        page.addWidget(self.instructions)
        self.across = self.check("rememberAcross", "Remember tone and emojis across apps", False)
        self.across.setToolTip("Start with the selected style. Changes in the recording pill carry over until you turn this off.")
        self.remember = self.check("remember", "Remember choices separately for each app or Chrome site", False)
        self.across.toggled.connect(self.across_changed)
        self.remember.toggled.connect(lambda enabled: self.across.setChecked(False) if enabled else None)
        page.addWidget(self.across)
        page.addWidget(self.remember)
        self.example = QPlainTextEdit()
        self.example.setPlaceholderText("Type a sample message to preview locally")
        self.example.setMaximumHeight(80)
        page.addWidget(self.example)
        self.try_button = QPushButton("Try style")
        self.try_button.clicked.connect(self.try_style)
        page.addWidget(self.try_button)
        self.preview = note("")
        page.addWidget(self.preview, 1)
        self.scope.currentIndexChanged.connect(self.display_rule)
        self.tone.currentTextChanged.connect(self.save_rule)
        self.emojis.currentTextChanged.connect(self.save_rule)
        self.instructions.textEdited.connect(self.save_rule)
        self.refresh()
        self.memory_label()

    def memory_label(self):
        text = "Remember tone and emojis across apps"
        if self.across.isChecked() and self.store.contains("carriedStyle"):
            pair = writing.normalize(self.store.value("carriedStyle"))
            text += f"  ·  {pair['tone']} / {pair['emojis']}"
        self.across.setText(text)

    def across_changed(self, enabled):
        if enabled:
            self.remember.setChecked(False)
            if not self.owner.recording:
                self.store.setValue("carriedStyle", dict(tone=self.tone.currentText(),
                                                        emojis=self.emojis.currentText()))
        else:
            self.store.remove("carriedStyle")
        self.memory_label()

    def place_hint(self):
        names = sorted(set(integration.applications())) if self.kind.currentIndex() else ["mail.google.com", "messages.google.com"]
        self.suggestions.model().setStringList(names)
        self.place.clear()
        self.place.setPlaceholderText("mail.google.com" if not self.kind.currentIndex() else
                                      ("com.apple.Notes" if sys.platform == "darwin" else "notepad.exe"))

    def refresh(self, current=None):
        self.rules = integration.rules(self.store)
        self.scope.blockSignals(True)
        self.scope.clear()
        self.scope.addItem("Default style", ("style", ""))
        self.scope.addItem("Cadence editor", ("app_styles", writing.EDITOR_ID))
        for kind, label in [("app_styles", "App"), ("site_styles", "Website")]:
            for place in sorted(self.rules[kind]):
                if place != writing.EDITOR_ID:
                    self.scope.addItem(f"{label}  ·  {place}", (kind, place))
        self.scope.blockSignals(False)
        for i in range(self.scope.count()):
            if self.scope.itemData(i) == current:
                self.scope.setCurrentIndex(i)
        self.display_rule()

    def display_rule(self):
        kind, place = self.scope.currentData()
        style = self.rules[kind].get(place, self.rules["style"]) if place else self.rules["style"]
        style = writing.normalize(style)
        self.loading = True
        self.tone.setCurrentText(style["tone"])
        self.emojis.setCurrentText(style["emojis"])
        self.instructions.setText(style["note"])
        self.remove.setEnabled(bool(place and place in self.rules[kind]))
        self.loading = False

    def save_rule(self):
        if self.loading:
            return
        kind, place = self.scope.currentData()
        value = dict(tone=self.tone.currentText(), emojis=self.emojis.currentText(),
                     note=self.instructions.text())
        if place:
            self.rules[kind][place] = value
            self.remove.setEnabled(True)
        else:
            self.rules["style"] = value
        integration.save(self.store, self.rules)

    def add_rule(self):
        place = self.place.text().strip()
        kind = "app_styles" if self.kind.currentIndex() else "site_styles"
        if kind == "site_styles":
            place = websites.hostname(place)
        elif sys.platform == "win32":
            place = place.lower()
        if not place or "/" in place or "\\" in place:
            self.notice.setText("Enter a hostname or an application identifier.")
            return
        self.notice.clear()
        self.rules[kind].setdefault(place, writing.normalize(self.rules["style"]))
        integration.save(self.store, self.rules)
        self.refresh((kind, place))
        self.place.clear()

    def remove_rule(self):
        kind, place = self.scope.currentData()
        if place:
            self.rules[kind].pop(place, None)
            integration.save(self.store, self.rules)
            self.refresh()

    def try_style(self):
        text = self.example.toPlainText().strip()
        if not text:
            return
        style = dict(tone=self.tone.currentText(), emojis=self.emojis.currentText(),
                     note=self.instructions.text())
        quick = speech.quick_light(style, dict(fast_light=self.fast_light.isChecked(),
                                               provider=self.owner.provider.currentData(), clean=True))
        self.try_button.setEnabled(False)
        self.preview.setText("Previewing on device…")
        def run():
            try:
                if quick or (not models.ready() and style["tone"] == "As spoken" and not style["note"]):
                    result = writing.apply_emojis(text, style["emojis"])
                else:
                    result = engine.apply_style(text, style)
            except Exception as exc:
                result = str(exc) if isinstance(exc, engine.EngineError) else "Could not preview this message."
            self.sample.emit(result)
        Thread(target=run, daemon=True).start()

    def show_sample(self, value):
        self.try_button.setEnabled(True)
        self.preview.setText(value[:280])

    def overlay_page(self):
        page = self.page("Overlay")
        self.accent = QComboBox()
        self.accent.addItems(list(COLORS))
        self.accent.setCurrentText(self.store.value("accent", "Emerald"))
        self.accent.currentTextChanged.connect(self.accent_changed)
        page.addLayout(combine(QLabel("Recording color"), self.accent))
        self.match_accent = self.check("matchAccent", "Match app accent", True)
        self.match_accent.toggled.connect(lambda _: self.owner.apply_theme())
        page.addWidget(self.match_accent)
        page.addWidget(note("Use the chosen accent color across Cadence windows."))
        for name, title in (("border", "Screen border"), ("shimmer", "Voice shimmer"),
                            ("preview", "Live transcript"), ("toolbar", "Show actions for 15 seconds after pasting")):
            page.addWidget(self.check(name, title))
        self.lines = QComboBox()
        for count in (2, 4, 6, 10):
            self.lines.addItem(f"Up to {count} lines", count)
        self.lines.setCurrentIndex(self.lines.findData(self.store.value("captionLines", 6, type=int)))
        self.lines.currentIndexChanged.connect(lambda: self.store.setValue("captionLines", self.lines.currentData()))
        page.addLayout(combine(QLabel("Live transcript size"), self.lines))
        page.addWidget(note("The preview grows upward, then follows your latest words. This limit only affects the preview."))
        if sys.platform == "win32":
            page.addWidget(self.check("large_previews", "Local multilingual captions (can slow transcription)", False))
        page.addWidget(note("Use the tone icon beside the timer to change the writing style during a recording."))
        page.addStretch()

    def accent_changed(self, name):
        self.store.setValue("accent", name)
        self.owner.apply_theme()

    def model_page(self):
        page = self.page("Models")
        page.addWidget(note("Optional downloads stay on this computer. The included English model works without a download."))
        self.downloads = {}
        for kind, title, detail in [
                ("editor", "Writing model  ·  2.5 GB", "Qwen3 4B Instruct for cleanup, tone, personal instructions and voice edits."),
                ("speech", "Multilingual speech  ·  574 MB", "Whisper large v3 turbo for local language detection and recognition.")]:
            page.addWidget(QLabel(title, objectName="status"))
            page.addWidget(note(detail))
            button = QPushButton()
            button.clicked.connect(lambda _, name=kind: self.install(name))
            self.downloads[kind] = button
            page.addWidget(button)
        page.addStretch()
        self.done_download("")

    def install(self, kind):
        self.downloading = True
        for btn in self.downloads.values():
            btn.setEnabled(False)
        self.notice.setText("Starting download…")
        def run():
            try:
                models.install(kind, lambda mb: self.progress.emit(f"Downloading  ·  {mb} MB"))
                self.completed.emit("Verified and installed.")
            except Exception:
                self.completed.emit("Download failed. Check your connection and disk space, then retry.")
        Thread(target=run, daemon=True).start()

    def done_download(self, message):
        self.notice.setText(message)
        self.downloading = False
        for kind, btn in self.downloads.items():
            ready = models.ready() if kind == "editor" else models.WHISPER.is_file()
            btn.setText("Installed" if ready else "Download")
            btn.setEnabled(not ready)

    def hideEvent(self, event):
        self.owner.end_test()
        self.owner.apply_quick()
        super().hideEvent(event)
