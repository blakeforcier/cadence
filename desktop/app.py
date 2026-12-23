"""Cadence desktop preview for Windows and macOS."""
import os
from pathlib import Path
import sys
from threading import Event, Thread
import time

from PySide6.QtCore import (QLockFile, QProcess, QSettings, QStandardPaths, Qt, QTimer, Signal)
from PySide6.QtGui import QColor, QCursor, QIcon, QPainter, QPen, QRegion
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QHBoxLayout, QLabel,
                               QLineEdit, QMenu, QMessageBox, QPlainTextEdit, QPushButton,
                               QSystemTrayIcon, QVBoxLayout, QWidget)

ROOT = Path(__file__).resolve().parents[1]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))  # The native launchers use isolated Python (-I).

import gemini_live
import hotkeys
import updates
from desktop import native, speech


class Overlay(QWidget):
    def __init__(self):
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint |
                         Qt.WindowTransparentForInput | Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.value = 0.
        self.label = ""
        self.bars = [0.] * 17

    def begin(self):
        screen = QApplication.screenAt(QCursor.pos()) or QApplication.primaryScreen()
        self.setGeometry(screen.geometry())
        self.bottom = screen.availableGeometry().bottom() - screen.geometry().y() - 56
        self.damage = QRegion(self.rect()) - QRegion(self.rect().adjusted(30, 30, -30, -30))
        self.damage |= QRegion(self.width() // 2 - 115, self.bottom - 2, 230, 48)
        self.bars = [0.] * 17
        self.value = 0.
        self.show()

    def display(self, label, level=0.):
        self.label = label
        self.value = max(level, .84 * self.value)
        self.bars = self.bars[1:] + [self.value]
        self.update(self.damage)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        for inset in range(12):
            alpha = int((24 + 90 * self.value) * (1 - inset / 12) ** 2)
            painter.setPen(QPen(QColor(66, 247, 137, alpha), 2))
            painter.drawRoundedRect(self.rect().adjusted(inset, inset, -inset, -inset), 14, 14)
        x, y = self.width() // 2 - 109, self.bottom
        painter.setBrush(QColor("#07150e"))
        painter.setPen(QColor(99, 255, 159, int(110 + 145 * self.value)))
        painter.drawRoundedRect(x, y, 218, 42, 21, 21)
        painter.setPen(QPen(QColor("#70f6a2"), 3, Qt.SolidLine, Qt.RoundCap))
        for i, bar in enumerate(self.bars):
            height = 1 + round(bar * 10)
            painter.drawLine(x + 18 + i * 5, y + 21 - height, x + 18 + i * 5, y + 21 + height)
        painter.setPen(QColor("#f2fff5"))
        painter.drawText(x + 105, y, 108, 42, Qt.AlignVCenter, self.label)
        painter.end()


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
"""


class Cadence(QWidget):
    pressed = Signal()
    released = Signal()
    finished = Signal(str, str)
    authorized = Signal(str)
    checked = Signal(str)

    def __init__(self):
        super().__init__()
        self.setWindowTitle("Cadence")
        self.resize(510, 510)
        self.settings = QSettings("Cadence", "Desktop")
        self.model = speech.Transcriber()
        self.gesture = speech.Gesture()
        self.overlay = Overlay()
        self.recording = self.destination = None
        self.busy = False
        self.cancel_login = Event()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.pressed.connect(self.press, Qt.QueuedConnection)
        self.released.connect(self.release, Qt.QueuedConnection)
        self.finished.connect(self.result)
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
        top.addWidget(QLabel("DESKTOP   /   PREVIEW", objectName="detail"))
        layout.addLayout(top)
        keys = QHBoxLayout()
        self.mods = QComboBox()
        self.mods.addItems(["Function key", *hotkeys.combinations(sys.platform), "Off"])
        self.key = QComboBox()
        self.apply_key = QPushButton("Apply")
        self.apply_key.setToolTip("Save this shortcut on this computer")
        self.mods.currentIndexChanged.connect(self.key_options)
        self.apply_key.clicked.connect(self.change_key)
        keys.addWidget(QLabel("Shortcut"))
        keys.addWidget(self.mods, 2)
        keys.addWidget(self.key, 1)
        keys.addWidget(self.apply_key)
        layout.addLayout(keys)
        self.hint = QLabel(objectName="detail")
        self.hint.setWordWrap(True)
        layout.addWidget(self.hint)
        saved = self.settings.value("hotkey", "F10")
        if saved not in hotkeys.choices(sys.platform):
            saved = "F10"
        self.active_key = "Off"
        self.select_key(saved)
        self.change_key()
        self.draft = QPlainTextEdit()
        self.draft.setPlaceholderText("Your latest dictation will appear here.")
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
        self.paste = QCheckBox("Paste after shortcut dictation and leave the text on the clipboard")
        self.paste.setChecked(self.settings.value("paste", True, type=bool))
        self.paste.toggled.connect(lambda checked: self.settings.setValue("paste", checked))
        layout.addWidget(self.paste)
        self.provider = QComboBox()
        self.provider.addItems(["On device   ·   English", "Gemini Live   ·   Google Cloud"])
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
        self.status = QLabel("Ready", objectName="status")
        self.status.setTextFormat(Qt.PlainText)
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.provider.setCurrentIndex(int(self.settings.value("live", False, type=bool)))
        self.provider.currentIndexChanged.connect(self.provider_changed)
        self.provider_changed()
        self.auth_done("Ready")
        self.tray = QSystemTrayIcon(app.windowIcon(), self)
        self.tray.setToolTip("Cadence")
        self.menu = QMenu(self)
        self.menu.addAction("Open Cadence", self.present)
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
        elif self.busy or self.recording or self.gesture.down is not None:
            self.status.setText("Finish dictation or sign-in before restarting.")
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
        if self.busy or self.recording or self.gesture.down is not None:
            QTimer.singleShot(2000, self.apply_when_idle)
        elif not self.draft.toPlainText() and not self.isVisible():
            self.relaunch = True
            self.settings.setValue("resumeHidden", True)
            self.settings.sync()
            QApplication.quit()
        else:
            QTimer.singleShot(30000, self.apply_when_idle)

    def key_options(self):
        previous = self.key.currentText()
        self.key.clear()
        if self.mods.currentText() == "Off":
            self.key.hide()
            return
        self.key.show()
        if self.mods.currentIndex() == 0:
            self.key.addItems([k for k in hotkeys.FUNCTIONS if k in hotkeys.choices(sys.platform)])
        else:
            self.key.addItems(hotkeys.KEYS)
        self.key.setCurrentText(previous)

    def select_key(self, value):
        mods, _, key = value.rpartition("+")
        self.mods.setCurrentText("Off" if value == "Off" else mods or "Function key")
        self.key_options()
        self.key.setCurrentText(key)

    def change_key(self):
        mods = self.mods.currentText()
        key = self.key.currentText()
        value = "Off" if mods == "Off" else (key if not self.mods.currentIndex() else f"{mods}+{key}")
        if value != self.active_key and (not self.native or not self.native.bind(value)):
            self.hint.setText(f"{value} unavailable. Current shortcut: {self.active_key}. Choose another.")
            self.select_key(self.active_key)
            return
        self.active_key = value
        self.settings.setValue("hotkey", value)
        self.hint.setText("Shortcut off. Use Record below." if value == "Off" else
                          f"Hold {value} to talk, or tap once to start and again to stop.")

    def provider_changed(self):
        live = self.provider.currentIndex() == 1
        self.cloud.setVisible(live)
        self.settings.setValue("live", live)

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
        self.tray.hide()

    def copy(self):
        text = self.draft.toPlainText()
        if text:
            QApplication.clipboard().setText(text)
            self.status.setText("Copied")

    def press(self):
        action = self.gesture.press(bool(self.recording))
        if action and not self.busy:
            self.toggle(True)

    def release(self):
        if self.gesture.release() and self.recording:
            self.stop()

    def toggle(self, hotkey=False):
        if self.busy:
            return
        if self.recording:
            self.stop()
            return
        settings = None
        try:
            if self.provider.currentIndex():
                if not gemini_live.ADC.is_file():
                    raise gemini_live.LiveError("Sign in to Google Cloud or choose On device.")
                settings = dict(live_project=gemini_live.project_id(self.project.text().strip()),
                                live_region=self.region.currentText().lower(),
                                clean=True, auto=False, words="")
            self.destination = self.native.target() if hotkey and self.paste.isChecked() else None
            self.recording = speech.Recording(settings)
        except Exception as exc:
            self.status.setText(str(exc) if isinstance(exc, gemini_live.LiveError) else
                                "Could not start recording. Check your microphone and permissions.")
            self.present()
            return
        self.started = time.monotonic()
        self.lock(False)
        self.button.setText("Stop")
        self.cancel.show()
        self.status.setText("Listening…")
        self.overlay.begin()
        self.timer.start(40)

    def lock(self, busy):
        self.busy = busy
        self.button.setEnabled(not busy)
        for control in (self.paste, self.provider, self.cloud, self.mods, self.key, self.apply_key):
            control.setEnabled(not busy and not self.recording)

    def tick(self):
        elapsed = int(time.monotonic() - self.started)
        level = self.recording.drain()
        mode = "Live" if self.recording.live else "Local"
        self.overlay.display(f"{mode}   {elapsed // 60}:{elapsed % 60:02}", level)
        if elapsed >= speech.LIMIT or not self.recording.stream.active:
            self.stop()

    def stop(self, cancel=False):
        self.timer.stop()
        rec, self.recording = self.recording, None
        self.cancel.hide()
        self.button.setText("Record")
        if not rec.stop(cancel):
            self.result("", "Canceled" if cancel else "No speech detected")
            return
        self.lock(True)
        self.status.setText("Transcribing…")
        self.overlay.display("Transcribing…")

        def work():
            try:
                text, status = self.model.run(rec)
            except Exception:
                text, status = "", "Transcription failed. Check the app files and try again."
            self.finished.emit(text, status)
        Thread(target=work, daemon=True).start()

    def result(self, text, status):
        self.overlay.hide()
        self.lock(False)
        self.status.setText(status)
        if not text:
            if status == "On device":
                self.status.setText("No speech detected")
            if status != "Canceled":
                self.present()
            return
        self.draft.setPlainText(text)
        if self.destination and self.destination[0] != os.getpid():
            if self.native.target() == self.destination:
                QApplication.clipboard().setText(text)
                if self.native.paste():
                    return
                self.status.setText("Copied. Check paste permissions or paste manually.")
            else:
                self.status.setText("Window changed. Kept your text here.")
                self.tray.showMessage("Cadence", self.status.text())
                return
        self.present()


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
