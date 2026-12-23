"""A compact, non-activating pill and a click-through voice glow."""
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor, QCursor, QPainter, QPen, QRegion
from PySide6.QtWidgets import (QApplication, QFrame, QHBoxLayout, QLabel,
                               QPushButton, QVBoxLayout, QWidget)

import writing
from desktop import integration
from desktop.options import COLORS, ICONS

FLAGS = Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.WindowDoesNotAcceptFocus


class Wave(QWidget):
    def __init__(self):
        super().__init__()
        self.bars = [0.] * 17
        self.setFixedSize(85, 27)
        self.color = QColor("#70f6a2")

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(self.color, 3, Qt.SolidLine, Qt.RoundCap))
        for i, bar in enumerate(self.bars):
            h = 1 + round(bar * 10)
            p.drawLine(3 + i * 5, 13 - h, 3 + i * 5, 13 + h)
        p.end()


class Float(QWidget):
    def __init__(self):
        super().__init__(None, FLAGS)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        layout = QVBoxLayout(self)
        layout.setSpacing(6)
        layout.setContentsMargins(0, 0, 0, 0)
        self.setStyleSheet("""
            QWidget { background: transparent; color: #edfff5; font-size: 14px; }
            QFrame#panel { background: #06120c; border: 1px solid #368252; border-radius: 19px; }
            QPushButton { padding: 5px 8px; border: none; border-radius: 11px; }
            QPushButton:hover { background: #1c422d; }
            QPushButton:checked { background: #25643f; }
            QPushButton:disabled { color: #799185; }
        """)

    def panel(self, *items):
        panel = QFrame(objectName="panel")
        layout = QHBoxLayout(panel)
        layout.setContentsMargins(10, 5, 10, 5)
        layout.setSpacing(3)
        for item in items:
            layout.addWidget(item)
        self.layout().addWidget(panel, 0, Qt.AlignHCenter)
        return panel

    def place(self, screen):
        self.adjustSize()
        rect = screen.availableGeometry()
        self.move(rect.center().x() - self.width() // 2, rect.bottom() - self.height() - 16)
        self.show()


def action(label, callback, tooltip=""):
    b = QPushButton(label)
    b.setFocusPolicy(Qt.NoFocus)
    b.clicked.connect(callback)
    b.setToolTip(tooltip)
    return b


class Overlay(QWidget):
    def __init__(self, owner):
        super().__init__(None, FLAGS | Qt.WindowTransparentForInput)
        self.owner = owner
        self.monitor = QApplication.primaryScreen()
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.value = 0.
        self.pill = Float()
        self.caption = QLabel()
        self.caption.setTextFormat(Qt.PlainText)
        self.caption.setFixedWidth(380)
        self.caption.setWordWrap(True)
        self.caption_box = self.pill.panel(self.caption)
        self.caption_box.setMinimumHeight(62)
        self.options = []
        self.buttons = {}
        for field, values in (("tone", writing.TONES), ("emojis", writing.EMOJIS)):
            buttons = []
            for name in values:
                btn = action(name, lambda _, key=field, value=name: owner.choose(key, value))
                btn.setCheckable(True)
                buttons.append(btn)
                self.buttons[field, name] = btn
            self.options.append(self.pill.panel(QLabel("Tone" if field == "tone" else "Emoji"), *buttons))
        self.target = QLabel()
        self.target.setTextFormat(Qt.PlainText)
        self.options.append(self.pill.panel(self.target))
        self.wave = Wave()
        self.label = QLabel()
        self.label.setMinimumWidth(100)
        self.tone = action("", lambda: self.menu(not self.options[0].isVisible()))
        self.stop = action("■", lambda: owner.stop(), "Finish")
        self.cancel = action("×", lambda: owner.stop(True), "Cancel")
        self.base = self.pill.panel(self.wave, self.tone, self.label, self.stop, self.cancel)

    def menu(self, show):
        for panel in self.options:
            panel.setVisible(show)
        self.pill.place(self.monitor)

    def style_changed(self):
        style = self.owner.style
        for (field, value), button in self.buttons.items():
            button.setChecked(style[field] == value)
        tone = style["tone"]
        self.tone.setText("Edit" if self.owner.editing else ICONS[tone] + "⌄")
        self.tone.setToolTip(f"{tone}  ·  Emoji level {style['emojis']}")
        _, place = integration.scope(self.owner.info)
        self.target.setText("Saving for " + place if place and self.owner.pref("remember", False)
                            else "This recording only")
        self.tone.setEnabled(self.owner.pref("clean") and not self.owner.editing)
        self.pill.place(self.monitor)

    def begin(self):
        self.monitor = QApplication.screenAt(QCursor.pos()) or QApplication.primaryScreen()
        self.setGeometry(self.monitor.geometry())
        self.damage = QRegion(self.rect()) - QRegion(self.rect().adjusted(30, 30, -30, -30))
        self.value = 0.
        self.wave.bars = [0.] * 17
        self.shimmer = self.owner.pref("shimmer")
        self.wave.color = QColor(COLORS.get(self.owner.settings.value("accent"), "#70f6a2"))
        self.caption_box.hide()
        self.stop.show()
        self.cancel.show()
        self.tone.show()
        self.label.setText("0:00")
        if self.owner.pref("border"):
            self.show()
        self.menu(False)
        self.style_changed()

    def thinking(self):
        for item in (self.stop, self.cancel, self.tone):
            item.hide()
        self.display("Transcribing…")
        self.menu(False)

    def display(self, label, level=0., caption=""):
        self.label.setText(label)
        self.value = max(level, .84 * self.value)
        self.wave.bars = self.wave.bars[1:] + [self.value]
        self.wave.update()
        alpha = int(105 + 145 * self.value) if self.shimmer else 165
        c = self.wave.color
        self.base.setStyleSheet(f"QFrame#panel {{border-color: rgba({c.red()},{c.green()},{c.blue()},{alpha});}}")
        if caption[-115:] != self.caption.text() or self.caption_box.isVisible() != bool(caption):
            self.caption.setText(caption[-115:])
            self.caption_box.setVisible(bool(caption))
            self.pill.place(self.monitor)
        if self.shimmer:
            self.update(self.damage)

    def hide(self):
        self.pill.hide()
        super().hide()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        c = QColor(self.wave.color)
        for inset in range(12):
            c.setAlpha(int((24 + 90 * (self.value if self.shimmer else .4)) * (1 - inset / 12) ** 2))
            p.setPen(QPen(c, 2))
            p.drawRoundedRect(self.rect().adjusted(inset, inset, -inset, -inset), 14, 14)
        p.end()


class Actions(Float):
    def __init__(self, owner):
        super().__init__()
        self.owner = owner
        self.monitor = QApplication.primaryScreen()
        self.timer = QTimer(self, singleShot=True)
        self.timer.timeout.connect(owner.dismiss)
        self.undo = action("Undo", lambda: owner.rewrite("undo"))
        self.raw = action("Full transcript", lambda: owner.rewrite("raw"))
        self.edit = action("Voice edit", lambda: owner.toggle(True, edit=True))
        self.panel(self.undo, self.raw, self.edit, action("Copy", owner.copy_recent),
                   action("×", owner.dismiss, "Dismiss"))

    def start(self):
        item = self.owner.recent
        self.undo.setText("Redo" if item["undone"] else "Undo")
        self.raw.setText("Cleaned text" if item["show_raw"] else "Full transcript")
        self.raw.setVisible(item["raw"] != item["text"] and not item["undone"])
        self.edit.setText("Try again" if item["undone"] else "Voice edit")
        self.place(self.owner.overlay.monitor)
        self.timer.start(15000)


class Review(Float):
    """A pending result stays visible without taking the destination's focus."""
    def __init__(self, owner):
        super().__init__()
        self.text = QLabel()
        self.text.setFixedWidth(405)
        self.text.setTextFormat(Qt.PlainText)
        self.text.setWordWrap(True)
        self.panel(self.text)
        self.insert = action("Insert", lambda: owner.review_action("insert"))
        self.raw = action("Copy transcript", lambda: owner.review_action("raw"))
        self.panel(self.insert, action("Copy", lambda: owner.review_action("copy")),
                   self.raw, action("Editor", lambda: owner.review_action("editor")),
                   action("Discard", lambda: owner.review_action("discard")))

    def start(self, monitor, text, raw):
        self.text.setText(text[:170] + ("…" if len(text) > 170 else ""))
        self.raw.setVisible(raw != text)
        self.insert.setEnabled(True)
        self.place(monitor)
