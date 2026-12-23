"""Cadence desktop preview for Windows and macOS."""
import os
from pathlib import Path
import sys
from threading import Event, Thread
import time

from PySide6.QtCore import (QEvent, QLockFile, QProcess, QSettings, QStandardPaths, Qt, QTimer, Signal)
from PySide6.QtGui import QIcon, QShortcut, QKeySequence
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QHBoxLayout, QLabel,
                               QLineEdit, QMenu, QMessageBox, QPlainTextEdit, QPushButton,
                               QSystemTrayIcon, QVBoxLayout, QWidget)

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
    names = ("engine.py", "writing.py", "websites.py", "antigravity_acp.py", "gemini.py",
             "desktop/integration.py", "desktop/models.py", "desktop/options.py", "desktop/floating.py",
             "desktop/turns.py", "desktop/mac_bridge.py", "desktop/windows_bridge.py")
    updates.unpack({name: files[name] for name in names}, ROOT)


load_components()
import gemini
import gemini_live
import hotkeys
from desktop import native, speech


from desktop.options import Options, combine
from desktop.floating import Actions, Overlay, Review
from desktop.turns import Turns


STYLE = """
QWidget {background:#030604;color:#f2fff6;font-size:14px;}
QLabel#title {font-size:27px;font-weight:700;}
QLabel#detail {color:#a3b7aa;}
QLabel#status {color:#78f9ac;}
QPushButton,QComboBox,QLineEdit,QPlainTextEdit,QMenu {
 background:#0e1912;border:1px solid #284333;border-radius:10px;padding:10px;}
QPlainTextEdit {font-size:17px;padding:14px;selection-background-color:#227846;}
QPushButton:hover,QMenu::item:selected {background:#203e2a;}
QPushButton#primary {background:#72f5a2;color:#03170a;font-weight:bold;}
QPushButton:disabled,QComboBox:disabled {color:#63816b;}
QMenu::item {padding:6px 15px;}
QCheckBox {spacing:9px;}
QCheckBox::indicator {width:15px; height:15px; background:#07100b; border:1px solid #648472; border-radius:5px;}
QCheckBox::indicator:checked {background:#70f6a2; border:1px solid #70f6a2;}
QTabWidget::pane {border:1px solid #213929; border-radius:12px;}
QTabBar::tab {background:#030604; padding:12px; color:#adc4b6;}
QTabBar::tab:selected {color:#70f6a2; border-bottom:2px solid #70f6a2;}
QProgressBar {background:#14271b; border-radius:4px; max-height:8px;}
QProgressBar::chunk {background:#70f6a2; border-radius:4px;}
QPushButton#tool {padding:6px 9px; color:#daede0; font-size:13px;}
QPlainTextEdit:focus {border-color:#559970;}
"""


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
        self.setText("Press keys…" if active else "Record keys")
        if active:
            self.setFocus()

    def focusOutEvent(self, event):
        self.setChecked(False)
        super().focusOutEvent(event)

    def event(self, event):
        if self.isChecked() and event.type() in (QEvent.ShortcutOverride, QEvent.KeyPress):
            event.accept()
            if event.type() == QEvent.ShortcutOverride or event.isAutoRepeat():
                return True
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
    pressed = Signal()
    released = Signal()
    processed = Signal(object)
    context_ready = Signal(object)
    caption_ready = Signal(object)
    escape = Signal()
    quick_key = Signal()
    authorized = Signal(str)
    checked = Signal(str)

    def __init__(self):
        super().__init__()
        self.setWindowTitle("Cadence")
        self.resize(600, 690)
        self.settings = QSettings("Cadence", "Desktop")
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
        layout.setContentsMargins(26, 22, 26, 24)
        layout.setSpacing(14)
        top = QHBoxLayout()
        logo = QLabel()
        logo.setPixmap(app.windowIcon().pixmap(44, 44))
        top.addWidget(logo)
        top.addWidget(QLabel("Cadence", objectName="title"))
        top.addStretch()
        self.settings_button = QPushButton("Settings")
        self.settings_button.clicked.connect(self.open_settings)
        top.addWidget(self.settings_button)
        layout.addLayout(top)
        keys = QHBoxLayout()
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
        keys.addWidget(QLabel("Shortcut"))
        keys.addWidget(self.key, 1)
        keys.addWidget(self.capture_key)
        keys.addWidget(self.apply_key)
        layout.addLayout(keys)
        self.hint = QLabel(objectName="detail")
        self.hint.setWordWrap(True)
        layout.addWidget(self.hint)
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
        self.tools = QWidget()
        tools = QHBoxLayout(self.tools)
        tools.setContentsMargins(0, 0, 0, 0)
        self.draft = QPlainTextEdit()
        for name, fn in (("Voice edit", lambda: self.toggle(edit=True)),
                         ("Polish", lambda: self.polish("")),
                         ("Shorten", lambda: self.polish("Make it shorter without losing important details.")),
                         ("List", lambda: self.polish("Format the draft as a bulleted list.")),
                         ("Undo", self.draft.undo), ("Redo", self.draft.redo)):
            btn = QPushButton(name, objectName="tool")
            btn.clicked.connect(fn)
            tools.addWidget(btn)
        layout.addWidget(self.tools)
        for key, fn in (("Ctrl+Space", self.toggle), ("Ctrl+E", lambda: self.toggle(edit=True)),
                        ("Ctrl+Shift+C", self.copy), ("Esc", self.escape_turn),
                        ("Ctrl+,", self.open_settings)):
            QShortcut(QKeySequence(key), self, activated=fn)
        self.draft.setPlaceholderText("Dictate a new paragraph or paste a draft to edit…")
        self.draft.setMinimumHeight(125)
        layout.addWidget(self.draft, 1)
        row = QHBoxLayout()
        self.button = QPushButton("Record", objectName="primary")
        self.button.clicked.connect(self.toggle)
        row.addWidget(self.button, 1)
        self.cancel = QPushButton("Cancel")
        self.cancel.clicked.connect(lambda: self.stop(True))
        self.cancel.hide()
        row.addWidget(self.cancel)
        copy = QPushButton("Copy text")
        copy.clicked.connect(self.copy)
        row.addWidget(copy)
        layout.addLayout(row)
        self.paste = QCheckBox("Paste shortcut dictation into the active field")
        self.paste.setChecked(self.settings.value("paste", True, type=bool))
        self.paste.toggled.connect(lambda checked: self.settings.setValue("paste", checked))
        layout.addWidget(self.paste)
        self.provider = QComboBox()
        for name, value in (("On device   ·   Whisper", "local"), ("Gemini Live   ·   Google Cloud", "live"),
                            ("Antigravity   ·   Google sign-in", "antigravity"), ("Gemini API   ·   API key", "gemini")):
            self.provider.addItem(name, value)
        layout.addWidget(self.provider)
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
        auth.addWidget(self.project, 1)
        auth.addWidget(self.region)
        auth.addWidget(self.login)
        cloud.addLayout(auth)
        layout.addWidget(self.cloud)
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
        layout.addWidget(self.api)
        self.agy = QLabel("Sends audio through the Antigravity CLI. Install agy and run agy login first.",
                          objectName="detail")
        self.agy.setWordWrap(True)
        layout.addWidget(self.agy)
        self.status = QLabel("Ready", objectName="status")
        self.status.setTextFormat(Qt.PlainText)
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        provider = self.settings.value("provider", "live" if self.pref("live", False) else "local")
        self.provider.setCurrentIndex(max(0, self.provider.findData(provider)))
        self.provider.currentIndexChanged.connect(self.provider_changed)
        self.provider_changed()
        self.tray = QSystemTrayIcon(app.windowIcon(), self)
        self.tray.setToolTip("Cadence")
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
        layout.addLayout(controls)
        self.schedule = QTimer(self)
        self.schedule.timeout.connect(self.check_updates)
        self.init_turns()
        self.options = Options(self)
        self.auth_done("Ready")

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
            return
        self.active_key = value
        self.key.setCurrentText(value)
        self.settings.setValue("hotkey", value)
        self.hint.setText("Shortcut off. Use Record below." if value == "Off" else
                          f"Hold {value} to talk, or tap once to start and again to stop.")

    def open_settings(self):
        if self.recording or self.busy:
            return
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
        self.cloud.setVisible(mode == "live")
        self.api.setVisible(mode == "gemini")
        self.agy.setVisible(mode == "antigravity")
        self.settings.setValue("provider", mode)
        self.settings.setValue("live", mode == "live")

    def authorize(self):
        self.lock(True)
        disconnect = gemini_live.ADC.is_file()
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
        self.status.setText(message)

    def present(self):
        self.showNormal()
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

    def press(self):
        if self.capture_key.isChecked():
            self.capture_key.setChecked(False)
            self.select_key(self.active_key)
            return
        action = self.gesture.press(bool(self.recording))
        if action:
            self.toggle(True)

    def release(self):
        if self.gesture.release() and self.recording:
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
    if not lock.tryLock(0):
        QMessageBox.information(None, "Cadence", "Cadence is already open. Use its tray or menu bar icon.")
        return
    window = Cadence()
    if not window.settings.value("resumeHidden", False, type=bool) or not window.tray.isVisible():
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
