"""Cadence desktop preview for Windows and macOS."""
import math
import os
from pathlib import Path
import sys
from threading import Event, Thread
import time

from PySide6.QtCore import (QEvent, QLockFile, QProcess, QSettings, QStandardPaths, Qt, QTimer, Signal)
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QShortcut, QKeySequence
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QFrame, QHBoxLayout, QLabel,
                               QLineEdit, QMenu, QMessageBox, QPlainTextEdit, QPushButton,
                               QScrollArea, QSystemTrayIcon, QVBoxLayout, QWidget)

ROOT = Path(__file__).resolve().parents[1]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))  # The native launchers use isolated Python (-I).

import updates


def load_components():
    # Preview 2 only extracts its original six files. Expand the matching,
    # already verified packet into its private temporary launch directory.
    if ROOT == updates.ROOT or (ROOT / "desktop/turns.py").is_file():
        return
    data = Path(QStandardPaths.writableLocation(QStandardPaths.AppLocalDataLocation))
    _, files = updates.verify((data / "updates/current.bin").read_bytes())
    if files["desktop/app.py"] != Path(__file__).read_bytes():
        raise ImportError("Cadence update changed during launch")
    names = ("engine.py", "editor_server.py", "writing.py", "websites.py", "antigravity_acp.py", "gemini.py",
             "desktop/integration.py", "desktop/models.py", "desktop/options.py", "desktop/floating.py",
             "desktop/turns.py", "desktop/mac_bridge.py", "desktop/windows_bridge.py")
    names += tuple(name for name in files if name.startswith("extension/") and
                   name.endswith((".svg", ".png")))
    updates.unpack({name: files[name] for name in names}, ROOT)


load_components()
import gemini
import gemini_live
import hotkeys
from desktop import integration, native, speech


from desktop.options import Options, THEMES, combine
from desktop.floating import Actions, Overlay, Review
from desktop.turns import Turns


def build_style(accent="Emerald", match_accent=True):
    theme = THEMES.get(accent if match_accent else "Emerald", THEMES["Emerald"])
    return f"""
QWidget {{background:#000;color:#f4f8f5;font-size:14px;}}
QLabel {{background:transparent;}}
QLabel#title {{font-size:19px;font-weight:700;}}
QLabel#detail {{color:#adb6b0;font-size:13px;}}
QLabel#status {{color:{theme['text']};}}
QLabel#clock {{font-family:Consolas,monospace;color:#bdcfc3;font-size:15px;}}
QFrame#hero {{border:1px solid {theme['border']};border-radius:21px;
 background:qradialgradient(cx:0.33,cy:0,radius:0.88,fx:0.33,fy:0,stop:0 {theme['surface']},stop:0.6 {theme['surface2']},stop:1 #070a08);}}
QFrame#paper {{border:1px solid #282d2a;border-radius:20px;}}
QFrame#history_drawer {{background:#0d0f0e;border:1px solid #282d2a;border-radius:16px;}}
QFrame#history_item {{background:#141715;border-radius:11px;}}
QFrame#history_item:hover {{background:#1a1f1c;}}
QLabel#history_text {{color:#f4f8f5;font-size:13px;}}
QLabel#history_meta {{color:#adb6b0;font-size:11px;}}
QLabel#history_badge {{background:{theme['muted']};color:{theme['text']};border-radius:6px;padding:2px 6px;font-size:11px;font-weight:600;}}
QFrame#line {{background:#282d2a;}}
QScrollArea {{border:none;background:transparent;}}
QScrollArea > QWidget > QWidget {{background:transparent;}}
QPushButton,QComboBox,QLineEdit,QPlainTextEdit,QMenu {{
 background:#121715;border:1px solid #303933;border-radius:10px;padding:9px;}}
QPlainTextEdit {{font-size:16px;selection-background-color:{theme['select']};}}
QPlainTextEdit#draft {{font-size:18px;background:transparent;border:none;padding:0;}}
QPushButton {{background:#212522;border:1px solid transparent;padding:9px 14px;font-weight:500;}}
QPushButton:hover,QMenu::item:selected {{background:#2e3531;}}
QPushButton#primary {{background:{theme['accent']};color:{theme['ink']};font-size:16px;font-weight:700;border-radius:23px;padding:12px 24px;}}
QPushButton#primary:hover {{background:{theme['hover']};}}
QPushButton#primary:checked {{background:#ff9d9f;color:#341619;}}
QPushButton#accent {{background:{theme['muted']};color:{theme['text']};}}
QPushButton#accent:hover {{background:{theme['muted_hover']};}}
QPushButton#flat {{background:transparent;color:#c3d3c8;padding:7px 9px;}}
QPushButton#flat:hover {{background:#212522;}}
QPushButton#flat:checked {{background:{theme['muted']};color:{theme['text']};}}
QPushButton#history_flat {{background:transparent;color:#c3d3c8;padding:4px 8px;font-size:12px;border-radius:8px;}}
QPushButton#history_flat:hover {{background:#212522;}}
QPushButton#history_accent {{background:{theme['muted']};color:{theme['text']};padding:4px 8px;font-size:12px;border-radius:8px;}}
QPushButton#history_accent:hover {{background:{theme['muted_hover']};}}
QPushButton:disabled,QPushButton#accent:disabled,QPushButton#flat:disabled,QComboBox:disabled {{color:#718076;}}
QPushButton:focus {{outline:none;border:1px solid {theme['accent']};}}
QLineEdit:focus,QComboBox:focus {{border:1px solid {theme['accent']};}}
QMenu::item {{padding:6px 15px;}}
QCheckBox {{spacing:9px;}}
QCheckBox::indicator {{width:15px; height:15px; background:#07100b; border:1px solid {theme['check_border']}; border-radius:5px;}}
QCheckBox::indicator:checked {{background:{theme['soft']}; border:1px solid {theme['soft']};}}
QListWidget {{border:none;outline:none;}}
QListWidget#settings_nav {{background:#070a08;border-right:1px solid #282d2a;padding:8px 6px;border-radius:12px;}}
QListWidget::item {{padding:11px 10px;border-radius:10px;color:#ccd5cf;}}
QListWidget::item:selected {{background:{theme['muted']};color:{theme['text']};}}
QListWidget::item:hover:!selected {{background:#151a17;}}
QProgressBar {{background:{theme['bar_bg']}; border-radius:4px; max-height:8px;}}
QProgressBar::chunk {{background:{theme['soft']}; border-radius:4px;}}
"""


STYLE = build_style()


class Meter(QWidget):
    """Same idle envelope and scrolling input levels as the GTK editor."""
    def __init__(self):
        super().__init__()
        self.setMinimumHeight(70)
        self.setMaximumHeight(90)
        self.levels = []
        self.accent = QColor(THEMES["Emerald"]["accent"])
        self.idle = []
        for i in range(101):
            envelope = sum(a * math.exp(-((i / 100 - b) / c) ** 2) for a, b, c in
                           [(.42, .22, .064), (.96, .40, .082), (.66, .59, .075), (.36, .76, .056)])
            self.idle.append(envelope * (.64 + .27 * math.sin(i * 1.87) + .1 * math.cos(i * 3.15)))

    def set_accent(self, color):
        self.accent = QColor(color)
        self.update()

    def sample(self, level=None):
        self.levels = [] if level is None else (self.levels + [level])[-101:]
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        values = [0.] * (101 - len(self.levels)) + self.levels if self.levels else self.idle
        mid = self.height() // 2
        r, g, b, _ = self.accent.getRgbF()
        for i, level in enumerate(values):
            t = i / 100
            color = QColor.fromRgbF(min(1., r * (.7 + .45 * t)),
                                    min(1., g * (.85 + .22 * t)),
                                    min(1., b * (.75 + .35 * t)), min(1., .22 + 5 * t))
            painter.setPen(QPen(color, min(4., self.width()/160), Qt.SolidLine, Qt.RoundCap))
            x = 2 + round((self.width()-4) * t)
            h = max(1, round(level * (mid-5)))
            painter.drawLine(x, mid-h, x, mid+h)
        painter.end()


class CaptureButton(QPushButton):
    """Only listen while this button has focus. No background keyboard hook."""
    captured = Signal(str)
    invalid = Signal(str)

    def __init__(self):
        super().__init__("Record keys")
        self.setCheckable(True)
        self.toggled.connect(self.listen)
        self.setFocusPolicy(Qt.StrongFocus)

    def listen(self, active):
        self.side_key = None
        self.setText("Press keys…" if active else "Record keys")
        if active:
            self.setFocus()

    def focusOutEvent(self, event):
        self.setChecked(False)
        super().focusOutEvent(event)

    def event(self, event):
        if self.isChecked() and event.type() == QEvent.KeyRelease and self.side_key:
            if event.key() == Qt.Key_Alt and not event.isAutoRepeat():
                key = self.side_key
                self.setChecked(False)
                self.captured.emit(key)
                return True
        if self.isChecked() and event.type() in (QEvent.ShortcutOverride, QEvent.KeyPress):
            event.accept()
            if event.type() == QEvent.ShortcutOverride or event.isAutoRepeat():
                return True
            self.side_key = None
            if event.key() == Qt.Key_Alt and not (event.modifiers() & ~Qt.AltModifier):
                if sys.platform == "win32" and (event.nativeVirtualKey() == hotkeys.VK_RMENU
                                                 or event.nativeScanCode() == 0x138):
                    self.side_key = hotkeys.RIGHT_ALT
                elif sys.platform == "darwin" and event.nativeVirtualKey() == hotkeys.VK_RIGHT_OPTION:
                    self.side_key = hotkeys.RIGHT_OPTION
            if event.key() in (Qt.Key_Shift, Qt.Key_Control, Qt.Key_Alt, Qt.Key_Meta, Qt.Key_AltGr):
                return True
            self.setChecked(False)
            mods = event.modifiers()
            if event.key() == Qt.Key_Escape and not mods:
                return True
            # Qt maps Command to ControlModifier and Control to MetaModifier on Mac.
            mac = sys.platform == "darwin"
            pairs = ((Qt.ControlModifier, "Cmd" if mac else "Ctrl"),
                     (Qt.MetaModifier, "Ctrl" if mac else "Win"),
                     (Qt.AltModifier, "Option" if mac else "Alt"), (Qt.ShiftModifier, "Shift"))
            names = [name for flag, name in pairs if mods & flag]
            try:
                if sys.platform in ("darwin", "win32"):
                    value = hotkeys.from_native(event.nativeVirtualKey(), names, sys.platform)
                else:
                    key = QKeySequence(event.key()).toString()
                    value = hotkeys.normalize("+".join([*names, key]), sys.platform)
                self.captured.emit(value)
            except ValueError as exc:
                self.invalid.emit(str(exc))
            return True
        return super().event(event)


class Cadence(Turns, QWidget):
    pressed = Signal(float)
    released = Signal(float)
    processed = Signal(object)
    styling = Signal(object)
    context_ready = Signal(object)
    caption_ready = Signal(object)
    escape = Signal()
    quick_key = Signal()
    authorized = Signal(str)
    checked = Signal(str)

    def __init__(self):
        super().__init__()
        self.setWindowTitle("Cadence")
        self.resize(650, 640)
        self.settings = QSettings("Cadence", "Desktop")
        ini = self.settings.fileName()
        self.history_file = Path(ini).parent / "history.json" if ini.lower().endswith(".ini") else None
        self.model = speech.Transcriber()
        self.gesture = speech.Gesture()
        self.overlay = Overlay(self)
        self.actions = Actions(self)
        self.review = Review(self)
        self.pending = None
        self.recording = self.destination = None
        self.busy = False
        self.cancel_login = Event()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.pressed.connect(self.press, Qt.QueuedConnection)
        self.released.connect(self.release, Qt.QueuedConnection)
        self.authorized.connect(self.auth_done)
        app = QApplication.instance()
        self.native = native.register(app, self.pressed, self.released)
        app.aboutToQuit.connect(self.shutdown)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 12, 22, 22)
        layout.setSpacing(14)
        top = QHBoxLayout()
        logo = QLabel()
        logo.setPixmap(app.windowIcon().pixmap(32, 32))
        top.addWidget(logo)
        top.addWidget(QLabel("Cadence", objectName="title"))
        top.addStretch()
        self.provider_badge = QPushButton(objectName="accent")
        self.provider_badge.clicked.connect(lambda: self.open_settings("Processing"))
        top.addWidget(self.provider_badge)
        self.settings_button = QPushButton("Settings", objectName="flat")
        self.settings_button.clicked.connect(self.open_settings)
        top.addWidget(self.settings_button)
        layout.addLayout(top)
        hero = QFrame(objectName="hero")
        panel = QVBoxLayout(hero)
        panel.setContentsMargins(19, 15, 19, 15)
        panel.setSpacing(9)
        self.status = QLabel("Ready to dictate", objectName="status")
        self.status.setTextFormat(Qt.PlainText)
        self.status.setWordWrap(True)
        self.clock = QLabel("00:00", objectName="clock")
        state = QHBoxLayout()
        state.addWidget(self.status, 1)
        state.addWidget(self.clock)
        panel.addLayout(state)
        self.meter = Meter()
        panel.addWidget(self.meter)
        self.button = QPushButton("Start dictation", objectName="primary")
        self.button.setToolTip("Start or finish dictation (Ctrl+Space)")
        self.button.setCheckable(True)
        self.button.clicked.connect(self.record_clicked)
        self.cancel = QPushButton("Cancel")
        self.cancel.clicked.connect(lambda: self.stop(True))
        self.cancel.hide()
        actions = combine(self.button, self.cancel)
        actions.setAlignment(Qt.AlignCenter)
        panel.addLayout(actions)
        self.shortcut_badge = QPushButton(objectName="flat")
        self.shortcut_badge.clicked.connect(lambda: self.open_settings("Shortcuts"))
        panel.addWidget(self.shortcut_badge, 0, Qt.AlignCenter)
        layout.addWidget(hero)
        self.shortcut_row = QHBoxLayout()
        self.key = QComboBox()
        self.key.setEditable(True)
        self.key.setInsertPolicy(QComboBox.NoInsert)
        self.key.setCompleter(None)
        self.key.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.key.setMinimumContentsLength(14)
        self.key.addItems(hotkeys.choices(sys.platform))
        self.key.setToolTip("Type a shortcut like Ctrl+Alt+K, or click Record keys.")
        self.capture_key = CaptureButton()
        self.capture_key.captured.connect(self.select_key)
        self.apply_key = QPushButton("Apply")
        self.apply_key.setToolTip("Save this shortcut on this computer")
        self.apply_key.clicked.connect(self.change_key)
        self.shortcut_row.addWidget(self.key, 1)
        self.shortcut_row.addWidget(self.capture_key)
        self.shortcut_row.addWidget(self.apply_key)
        self.hint = QLabel(objectName="detail")
        self.hint.setWordWrap(True)
        saved = self.settings.value("hotkey", "F10")
        self.capture_key.invalid.connect(self.hint.setText)
        self.key.lineEdit().returnPressed.connect(self.change_key)
        try:
            saved = hotkeys.normalize(saved, sys.platform)
        except ValueError:
            saved = "Off"
        self.active_key = "Off"
        self.select_key(saved)
        self.change_key(startup=True)
        paper = QFrame(objectName="paper")
        sheet = QVBoxLayout(paper)
        sheet.setContentsMargins(18, 13, 18, 16)
        sheet.setSpacing(12)
        self.draft = QPlainTextEdit(objectName="draft")
        self.draft.setPlaceholderText("Your words will appear here.\nYou can also paste a draft and edit it by voice.")
        self.draft.setMinimumHeight(98)
        self.count = QLabel(objectName="detail")
        header = combine(QLabel("Draft", objectName="title"), self.count)
        header.addStretch()
        self.history_toggle = QPushButton("Recent", objectName="flat")
        self.history_toggle.setCheckable(True)
        self.history_toggle.setToolTip("Recent dictations")
        self.history_toggle.toggled.connect(self.toggle_history)
        header.addWidget(self.history_toggle)
        self.undo = QPushButton("Undo", objectName="flat")
        self.redo = QPushButton("Redo", objectName="flat")
        self.clear = QPushButton("Clear", objectName="flat")
        self.copy_btn = QPushButton("Copy", objectName="accent")
        for btn, fn in ((self.undo, self.draft.undo), (self.redo, self.draft.redo),
                        (self.clear, self.clear_draft), (self.copy_btn, self.copy)):
            btn.clicked.connect(fn)
            header.addWidget(btn)
        sheet.addLayout(header)
        line = QFrame(objectName="line")
        line.setFixedHeight(1)
        sheet.addWidget(line)
        sheet.addWidget(self.draft, 1)
        self.tools = QWidget()
        tools = QHBoxLayout(self.tools)
        tools.setContentsMargins(0, 0, 0, 0)
        for name, fn in (("Voice edit", lambda: self.toggle(edit=True)),
                         ("Polish", lambda: self.polish("")),
                         ("Shorten", lambda: self.polish("Make it shorter without losing important details.")),
                         ("List", lambda: self.polish("Format the draft as a bulleted list."))):
            btn = QPushButton(name, objectName="accent" if name == "Voice edit" else "tool")
            btn.clicked.connect(fn)
            tools.addWidget(btn)
        tools.addStretch()
        sheet.addWidget(self.tools)
        layout.addWidget(paper, 1)
        self.history_card = self.build_history()
        layout.addWidget(self.history_card)
        self.draft.textChanged.connect(self.refresh_tools)
        self.draft.undoAvailable.connect(self.refresh_tools)
        self.draft.redoAvailable.connect(self.refresh_tools)
        self.refresh_tools()
        for key, fn in (("Ctrl+Space", self.toggle), ("Ctrl+E", lambda: self.toggle(edit=True)),
                        ("Ctrl+Shift+C", self.copy), ("Esc", self.escape_turn),
                        ("Ctrl+,", self.open_settings)):
            QShortcut(QKeySequence(key), self, activated=fn)
        self.paste = QCheckBox("Paste shortcut dictation into the active field")
        self.paste.setChecked(self.settings.value("paste", True, type=bool))
        self.paste.toggled.connect(lambda checked: self.settings.setValue("paste", checked))
        self.provider = QComboBox()
        for name, value in (("On device   ·   Whisper", "local"), ("Gemini Live   ·   Google Cloud", "live"),
                            ("Antigravity   ·   Google sign-in", "antigravity"), ("Gemini API   ·   API key", "gemini")):
            self.provider.addItem(name, value)
        self.cloud = QWidget()
        cloud = QVBoxLayout(self.cloud)
        cloud.setContentsMargins(0, 0, 0, 0)
        notice = QLabel("Streams audio to Google using your Cloud project. Charges may apply.",
                        objectName="detail")
        notice.setWordWrap(True)
        cloud.addWidget(notice)
        auth = QHBoxLayout()
        self.project = QLineEdit(self.settings.value("project", ""))
        self.project.setPlaceholderText("Cloud project ID")
        self.project.textChanged.connect(lambda value: self.settings.setValue("project", value))
        self.region = QComboBox()
        self.region.addItems(["US", "EU"])
        self.region.setCurrentText(self.settings.value("region", "US"))
        self.region.currentTextChanged.connect(lambda value: self.settings.setValue("region", value))
        self.login = QPushButton()
        self.login.clicked.connect(self.authorize)
        self.reconnect = QPushButton("Reconnect")
        self.reconnect.clicked.connect(lambda: self.authorize(reconnect=True))
        auth.addWidget(self.project, 1)
        auth.addWidget(self.region)
        auth.addWidget(self.login)
        auth.addWidget(self.reconnect)
        cloud.addLayout(auth)
        self.api = QWidget()
        api_layout = QVBoxLayout(self.api)
        api_layout.setContentsMargins(0, 0, 0, 0)
        api_layout.addWidget(QLabel("Sends audio to Google. API charges may apply.", objectName="detail"))
        self.api_key = QLineEdit()
        self.api_key.setEchoMode(QLineEdit.Password)
        self.api_key.setPlaceholderText("Gemini API key")
        store = QPushButton("Save key")
        store.clicked.connect(lambda: self.manage_key("store"))
        remove = QPushButton("Remove")
        remove.clicked.connect(lambda: self.manage_key("remove"))
        api_layout.addLayout(combine(self.api_key, store, remove))
        self.agy = QLabel("Sends audio through the Antigravity CLI. Install agy and run agy login first.",
                          objectName="detail")
        self.agy.setWordWrap(True)
        provider = self.settings.value("provider", "live" if self.pref("live", False) else "local")
        self.provider.setCurrentIndex(max(0, self.provider.findData(provider)))
        if provider == "live":
            gemini_live.prewarm_token()
        self.provider.currentIndexChanged.connect(self.provider_changed)
        self.tray = QSystemTrayIcon(app.windowIcon(), self)
        self.tray.setToolTip(f"Cadence · {self.shortcut_badge.text()}")
        self.menu = QMenu(self)
        self.menu.addAction("Open Cadence", self.present)
        self.menu.addAction("Settings…", self.open_settings)
        self.menu.addSeparator()
        self.start_action = self.menu.addAction("Start dictation", lambda: QTimer.singleShot(220, lambda: self.toggle(True)))
        self.finish_action = self.menu.addAction("Finish", lambda: self.stop())
        self.cancel_action = self.menu.addAction("Cancel", lambda: self.stop(True))
        self.menu.addSeparator()
        self.menu.addAction("Quit", app.quit)
        self.tray.setContextMenu(self.menu)
        self.tray.activated.connect(lambda reason: self.present()
                                    if reason == QSystemTrayIcon.Trigger else None)
        if QSystemTrayIcon.isSystemTrayAvailable():
            self.tray.show()

        self.update_waiting = self.relaunch = False
        self.stop_updates = Event()
        self.auto_updates = QCheckBox("Automatic updates")
        self.auto_updates.setChecked(self.settings.value("updates", True, type=bool))
        self.auto_updates.toggled.connect(self.update_preference)
        self.check = QPushButton("Check now")
        self.check.clicked.connect(self.check_or_restart)
        self.checked.connect(self.update_complete)
        controls = QHBoxLayout()
        controls.addWidget(self.auto_updates)
        controls.addStretch()
        controls.addWidget(self.check)
        self.update_row = controls
        self.schedule = QTimer(self)
        self.schedule.timeout.connect(self.check_updates)
        self.init_turns()
        self.options = Options(self)
        self.clean_button_focus(self)
        self.clean_button_focus(self.options)
        self.apply_theme()
        self.refresh_history()
        self.provider_changed()
        self.auth_done("Ready to dictate")
        self.draft.setFocus()

    @staticmethod
    def clean_button_focus(root):
        """Keep buttons reachable by Tab without leaving a focus ring after mouse clicks."""
        for btn in root.findChildren(QPushButton):
            if not isinstance(btn, CaptureButton):
                btn.setFocusPolicy(Qt.TabFocus)

    def apply_theme(self):
        accent = self.settings.value("accent", "Emerald")
        match = self.pref("matchAccent", True)
        theme = THEMES.get(accent if match else "Emerald", THEMES["Emerald"])
        css = build_style(accent, match)
        app = QApplication.instance()
        if app and app.styleSheet() != css:
            app.setStyleSheet(css)
        self.meter.set_accent(theme["accent"])

    def build_history(self):
        card = QFrame(objectName="history_drawer")
        card.hide()
        box = QVBoxLayout(card)
        box.setContentsMargins(15, 11, 15, 12)
        box.setSpacing(8)
        self.history_count = QLabel("Recent", objectName="title")
        self.history_clear = QPushButton("Clear", objectName="history_flat")
        self.history_clear.setToolTip("Clear recent dictations")
        self.history_clear.clicked.connect(self.clear_history)
        top = QHBoxLayout()
        top.addWidget(self.history_count)
        top.addStretch()
        top.addWidget(self.history_clear)
        box.addLayout(top)
        sep = QFrame(objectName="line")
        sep.setFixedHeight(1)
        box.addWidget(sep)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setMaximumHeight(190)
        holder = QWidget()
        self.history_list = QVBoxLayout(holder)
        self.history_list.setContentsMargins(0, 0, 0, 0)
        self.history_list.setSpacing(6)
        scroll.setWidget(holder)
        box.addWidget(scroll)
        return card

    def toggle_history(self, show):
        if show:
            self.refresh_history()
        self.history_card.setVisible(show)

    def record_history(self, text, kind="dictate"):
        integration.append_history(text, kind, self.history_file)
        self.refresh_history()

    def clear_history(self):
        integration.clear_history(self.history_file)
        self.refresh_history()

    def copy_history(self, text):
        QApplication.clipboard().setText(text)
        self.status.setText("Copied from history")

    def insert_history(self, text):
        if self.busy or self.recording:
            return
        cursor = self.draft.textCursor()
        cursor.insertText(text)
        self.draft.setTextCursor(cursor)
        self.draft.setFocus()

    def refresh_history(self):
        while self.history_list.count():
            item = self.history_list.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        items = integration.load_history(self.history_file)
        self.history_count.setText(f"Recent ({len(items)})" if items else "Recent")
        self.history_clear.setEnabled(bool(items))
        if not items:
            empty = QLabel("Completed dictations appear here.", objectName="detail")
            self.history_list.addWidget(empty)
            return
        labels = {"cursor": "Shortcut", "quick": "Quick", "dictate": "Editor"}
        for entry in items:
            text = entry["text"]
            stamp = entry.get("time")
            when = (time.strftime("%I:%M %p", time.localtime(stamp)).lstrip("0")
                    if isinstance(stamp, (int, float)) else "")
            row = QFrame(objectName="history_item")
            row_layout = QHBoxLayout(row)
            row_layout.setContentsMargins(10, 8, 10, 8)
            row_layout.setSpacing(10)
            info = QVBoxLayout()
            info.setSpacing(4)
            compact = " ".join(text.split())
            preview = QLabel(compact[:140] + ("…" if len(compact) > 140 else ""),
                             objectName="history_text")
            preview.setTextFormat(Qt.PlainText)
            preview.setWordWrap(True)
            badge = QLabel(labels.get(entry.get("kind"), "Dictation"), objectName="history_badge")
            meta = QHBoxLayout()
            meta.setSpacing(7)
            meta.addWidget(badge)
            meta.addWidget(QLabel(when, objectName="history_meta"))
            meta.addStretch()
            info.addWidget(preview)
            info.addLayout(meta)
            copy_btn = QPushButton("Copy", objectName="history_flat")
            copy_btn.setFocusPolicy(Qt.TabFocus)
            copy_btn.setToolTip("Copy to clipboard")
            copy_btn.clicked.connect(lambda _=False, t=text: self.copy_history(t))
            insert_btn = QPushButton("Insert", objectName="history_accent")
            insert_btn.setFocusPolicy(Qt.TabFocus)
            insert_btn.setToolTip("Insert into draft")
            insert_btn.clicked.connect(lambda _=False, t=text: self.insert_history(t))
            row_layout.addLayout(info, 1)
            row_layout.addWidget(copy_btn)
            row_layout.addWidget(insert_btn)
            self.history_list.addWidget(row)
        self.history_list.addStretch()

    def record_clicked(self):
        self.toggle()
        self.button.setChecked(bool(self.recording))

    def clear_draft(self):
        self.draft.selectAll()
        self.draft.textCursor().removeSelectedText()

    def refresh_tools(self):
        text = self.draft.toPlainText()
        n = len(text.split())
        self.count.setText(f"{n} word" if n == 1 else f"{n} words")
        idle = not self.busy and not self.recording
        self.undo.setEnabled(idle and self.draft.document().isUndoAvailable())
        self.redo.setEnabled(idle and self.draft.document().isRedoAvailable())
        self.clear.setEnabled(idle and bool(text))
        self.tools.setEnabled(idle and bool(n))
        self.copy_btn.setEnabled(idle and bool(n))

    def start_updates(self):
        self.schedule.start(30 * 60 * 1000)
        QTimer.singleShot(5000, self.check_updates)

    def update_preference(self, enabled):
        self.settings.setValue("updates", enabled)
        if not enabled:
            self.stop_updates.set()

    def check_or_restart(self):
        if not self.update_waiting:
            self.check_updates(True)
        elif self.busy or self.recording or self.gesture.down is not None or self.options.downloading or self.test or self.pending:
            self.status.setText("Finish recording, review, or setup before restarting.")
        elif self.draft.toPlainText():
            self.status.setText("Save and clear your draft to restart Cadence.")
        else:
            self.relaunch = True
            QApplication.quit()

    def check_updates(self, manual=False):
        if not manual and not self.auto_updates.isChecked():
            return
        if not self.check.isEnabled() or self.update_waiting:
            return
        self.check.setEnabled(False)
        self.check.setText("Checking…")
        self.stop_updates = cancel = Event()
        folder = Path(QStandardPaths.writableLocation(QStandardPaths.AppLocalDataLocation)) / "updates"

        def work():
            try:
                changed = updates.stage_desktop(folder, ROOT, lambda: not cancel.is_set())
                message = "Ready to update" if changed else "Up to date"
            except Exception:
                message = "Check failed"
            if not cancel.is_set():
                self.checked.emit(message)
            else:
                self.checked.emit("Check now")
        Thread(target=work, daemon=True).start()

    def update_complete(self, message):
        self.check.setEnabled(True)
        self.check.setText(message)
        if message == "Ready to update":
            self.update_waiting = True
            self.check.setText("Restart to update")
            self.apply_when_idle()
        else:
            QTimer.singleShot(8000, self.reset_check)

    def reset_check(self):
        if self.check.isEnabled() and not self.update_waiting:
            self.check.setText("Check now")

    def apply_when_idle(self):
        # Never interrupt a turn, account authorization, or a nonempty editor.
        if self.busy or self.recording or self.gesture.down is not None or self.options.downloading or self.test or self.pending:
            QTimer.singleShot(2000, self.apply_when_idle)
        elif not self.draft.toPlainText() and not self.isVisible() and not self.options.isVisible() and not self.recent:
            self.relaunch = True
            self.settings.setValue("resumeHidden", True)
            self.settings.sync()
            QApplication.quit()
        else:
            QTimer.singleShot(30000, self.apply_when_idle)

    def select_key(self, value):
        self.key.setCurrentText(value)
        self.hint.setText("Click Apply to use this shortcut. Choose Off to disable it.")

    def change_key(self, _checked=False, *, startup=False):
        try:
            value = hotkeys.normalize(self.key.currentText(), sys.platform)
        except ValueError as exc:
            self.hint.setText(str(exc))
            return
        if not startup and value != self.active_key and hotkeys.typing_key(value):
            if QMessageBox.question(self, "Use a typing key?",
                    f"{value} will trigger dictation instead of typing in other apps. Use it anyway?",
                    QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
                self.key.setCurrentText(self.active_key)
                return
        quick = "Ctrl+Cmd+Space" if sys.platform == "darwin" else "Ctrl+Win+Space"
        if value != self.active_key and (not self.native or
                (value == quick and self.pref("quick", False)) or not self.native.bind(value)):
            self.key.setCurrentText(self.active_key)
            self.hint.setText(f"{value} unavailable. Current shortcut: {self.active_key}. Choose another.")
            if startup:
                self.shortcut_badge.setText(f"{value} unavailable. Click to change shortcut.")
            return
        self.active_key = value
        self.key.setCurrentText(value)
        self.settings.setValue("hotkey", value)
        self.shortcut_hint()

    def shortcut_hint(self):
        key = self.active_key
        if key == "Off":
            hint = "Shortcut off. Click to choose a key."
        elif self.pref("holdOnly", False):
            hint = f"Hold {key} to talk. Release to finish."
        elif self.pref("tapOnly", False):
            hint = f"Tap {key} once to start and again to stop."
        else:
            hint = f"Hold {key} to talk, or tap once to start and again to stop."
        self.hint.setText(hint)
        self.shortcut_badge.setText(hint)
        if hasattr(self, "tray"):
            self.tray.setToolTip(f"Cadence · {hint}")

    def open_settings(self, page="Dictation"):
        if self.recording or self.busy:
            return
        self.options.select(page if isinstance(page, str) else "Dictation")
        self.options.refresh(self.options.scope.currentData())
        self.options.show()
        self.options.raise_()
        self.options.activateWindow()

    def manage_key(self, action):
        try:
            gemini.keyring(action, self.api_key.text().strip())
            self.status.setText("Key saved in system credentials." if action == "store" else "Key removed.")
        except gemini.GeminiError as exc:
            self.status.setText(str(exc))
        finally:
            self.api_key.clear()

    def provider_changed(self):
        mode = self.provider.currentData()
        self.provider_badge.setText(self.provider.currentText().split("·")[0].strip())
        self.cloud.setVisible(mode == "live")
        self.api.setVisible(mode == "gemini")
        self.agy.setVisible(mode == "antigravity")
        self.settings.setValue("provider", mode)
        self.settings.setValue("live", mode == "live")

    def authorize(self, *, reconnect=False):
        self.lock(True)
        disconnect = not reconnect and gemini_live.ADC.is_file()
        self.status.setText("Signing out…" if disconnect else "Continue in your browser…")

        def work():
            try:
                if disconnect:
                    gemini_live.disconnect()
                    self.authorized.emit("Signed out")
                else:
                    gemini_live.authorize(self.cancel_login)
                    self.authorized.emit("Signed in")
            except gemini_live.LiveError as exc:
                self.authorized.emit(str(exc))
            except Exception:
                self.authorized.emit("Could not update Google sign-in.")
        Thread(target=work, daemon=True).start()

    def auth_done(self, message):
        self.lock(False)
        self.login.setText("Sign out" if gemini_live.ADC.is_file() else "Sign in")
        self.reconnect.setVisible(gemini_live.ADC.is_file())
        self.status.setText(message)

    def present(self):
        self.showNormal()
        # STARTF_USESHOWWINDOW can suppress the first show after a hidden
        # sign-in launch even though Qt already considers the editor visible.
        if sys.platform == "win32" and QApplication.platformName() == "windows":
            native.show_editor(int(self.winId()))
        self.raise_()
        self.activateWindow()

    def closeEvent(self, event):
        if self.tray.isVisible():
            event.ignore()
            self.hide()
        else:
            QApplication.quit()

    def shutdown(self):
        self.cancel_login.set()
        self.stop_updates.set()
        if self.recording:
            self.stop(True)
        for job in self.jobs:
            job.recording.close_editor()
        self.end_test()
        self.dismiss()
        self.review.hide()
        if self.native:
            self.native.ancillary("quick", None)
        self.tray.hide()

    def copy(self):
        text = self.draft.toPlainText()
        if text:
            QApplication.clipboard().setText(text)
            self.status.setText("Copied")

    def press(self, when=None):
        if self.capture_key.isChecked():
            self.capture_key.setChecked(False)
            self.select_key(self.active_key)
            return
        action = self.gesture.press(bool(self.recording), when)
        if action:
            self.toggle(True)

    def release(self, when=None):
        held = self.gesture.down is not None
        finish = self.gesture.release(when)
        if self.recording and held and (self.pref("holdOnly", False) or
                                       (finish and not self.pref("tapOnly", False))):
            self.stop()


def main(app=None):
    app = app or QApplication(sys.argv)
    app.setApplicationName("Cadence")
    app.setWindowIcon(QIcon(str(ROOT / "cadence.svg")))
    app.setStyle("Fusion")
    app.setStyleSheet(STYLE)
    app.setQuitOnLastWindowClosed(False)
    data = Path(QStandardPaths.writableLocation(QStandardPaths.AppLocalDataLocation))
    data.mkdir(parents=True, exist_ok=True)
    lock = QLockFile(str(data / "cadence.lock"))
    hidden = integration.tray_launch()
    if not lock.tryLock(0):
        if hidden:
            return
        if sys.platform == "win32":
            from PySide6.QtNetwork import QLocalSocket
            pid, *_ = lock.getLockInfo()
            if pid > 0:
                client = QLocalSocket()
                client.connectToServer(f"Cadence-open-{pid}")
                if client.waitForConnected(800):
                    client.disconnectFromServer()
                    return
        QMessageBox.information(None, "Cadence", "Cadence is already open. Use its tray or menu bar icon.")
        return
    window = Cadence()
    if sys.platform == "win32":
        from PySide6.QtNetwork import QLocalServer
        server = QLocalServer(window)
        server.setSocketOptions(QLocalServer.UserAccessOption)
        def reopen():
            while server.hasPendingConnections():
                server.nextPendingConnection().deleteLater()
            if not window.recording:
                window.present()
        server.newConnection.connect(reopen)
        server.listen(f"Cadence-open-{os.getpid()}")
    hidden = hidden or window.settings.value("resumeHidden", False, type=bool)
    if not hidden or not window.tray.isVisible() or window.active_key != window.settings.value("hotkey"):
        window.show()
    window.settings.remove("resumeHidden")
    if sys.platform in ("win32", "darwin"):
        window.start_updates()
    result = app.exec()
    lock.unlock()
    if window.relaunch:
        QProcess.startDetached(sys.executable, [])
    return result


if __name__ == "__main__":
    sys.exit(main())
