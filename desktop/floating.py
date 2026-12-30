"""A compact, non-activating pill and a click-through voice glow."""
from pathlib import Path
import sys

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import (QColor, QCursor, QFontMetricsF, QIcon, QLinearGradient, QPainter,
                           QPen, QPixmap, QRegion, QTextLayout, QTextOption)
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (QApplication, QFrame, QGridLayout, QHBoxLayout, QLabel,
                               QPushButton, QVBoxLayout, QWidget)

import writing
from desktop import integration
from desktop.options import COLORS

FLAGS = Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.WindowDoesNotAcceptFocus


ASSETS = Path(__file__).resolve().parents[1] / "extension"


def symbol(path, color="#f4f8f5", width=2.4):
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">'
           f'<path d="{path}" stroke="{color}" stroke-width="{width}" fill="none" '
           'stroke-linecap="round" stroke-linejoin="round"/></svg>')
    pixmap = QPixmap(72, 72)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    QSvgRenderer(svg.encode()).render(painter)
    painter.end()
    return QIcon(pixmap)


def tone_icon(name):
    return QIcon(str(ASSETS / ("tone-" + name.lower().replace(" ", "-") + ".svg")))


class Caption(QWidget):
    """Wrap by rendered width, keeping complete lines at the end of the preview."""
    def __init__(self):
        super().__init__()
        self.setStyleSheet("font-size:15px;")
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.text = ""
        self.hide()

    def fit(self, text, width, limit):
        self.text = text
        self.setAccessibleName(text)
        if not text.strip():
            self.hide()
            return
        # Flatten paragraph breaks only in the preview. QTextLayout understands
        # grapheme clusters, bidirectional text and long words without spaces.
        message = " ".join(text.split())
        font = self.font()
        content = max(1, min(width - 34, int(QFontMetricsF(font).horizontalAdvance(message)) + 2))
        self.lines = QTextLayout(message, font)
        opts = QTextOption()
        opts.setWrapMode(QTextOption.WrapAtWordBoundaryOrAnywhere)
        self.lines.setTextOption(opts)
        self.lines.beginLayout()
        y = 0
        while (line := self.lines.createLine()).isValid():
            line.setLineWidth(content)
            line.setPosition(QPointF(0, y))
            y += line.height() + 2
        self.lines.endLayout()
        self.first = max(0, self.lines.lineCount() - limit)
        self.offset = self.lines.lineAt(self.first).y() if self.first else 0
        self.setFixedSize(content + 34, int(y - self.offset) + 20)
        self.show()
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QColor("#2e5c40"))
        p.setBrush(QColor("#000000"))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(.5, .5, -.5, -.5), 17, 17)
        p.setPen(QColor("#f4f8f5"))
        for i in range(self.first, self.lines.lineCount()):
            self.lines.lineAt(i).draw(p, QPointF(17, 11 - self.offset))
        p.end()


class RecordingBar(QWidget):
    """Keep the hit targets still. Only the background responds to speech."""
    def __init__(self, *items):
        super().__init__()
        self.light = 0.
        self.accent = QColor(COLORS["Emerald"])
        self.setFixedHeight(82)
        row = QHBoxLayout(self)
        row.setContentsMargins(29, 16, 29, 16)
        row.setSpacing(12)
        for widget in items:
            row.addWidget(widget, 0, Qt.AlignCenter)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        light = self.light
        pad = 16.5 - 4 * light
        rect = QRectF(self.rect()).adjusted(pad, pad, -pad, -pad)
        c = QColor(self.accent)
        p.setPen(Qt.NoPen)
        for i in range(12, 0, -1):
            c.setAlpha(round(16 * light * (1 - i / 13)))
            p.setBrush(c)
            p.drawRoundedRect(rect.adjusted(-i, -i, i, i), 40, 40)
        p.setBrush(QColor("#000000"))
        p.setPen(QPen(self.accent, 1))
        p.drawRoundedRect(rect, 32, 32)
        if light:
            gradient = QLinearGradient(0, rect.top(), 0, rect.bottom())
            gradient.setColorAt(0, self.accent.darker(175))
            gradient.setColorAt(1, self.accent.darker(600))
            p.setOpacity(light)
            p.setPen(QPen(self.accent.lighter(135), 1))
            p.setBrush(gradient)
            p.drawRoundedRect(rect, 32, 32)
            p.setOpacity(.45 * light)
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(rect.adjusted(3, 3, -3, -3), 28, 28)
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
        self.pill.layout().setSpacing(0)
        self.pill.setStyleSheet("""
            QWidget {background:transparent;color:#f4f8f5;font-size:14px;}
            QFrame#chooser {background:#060907;border:1px solid #38463d;border-radius:20px;}
            QFrame#chooser QLabel {color:#bbcabf;font-weight:600;font-size:13px;padding:4px 8px;}
            QPushButton {background:#171b19;border:none;border-radius:11px;padding:9px;}
            QPushButton:hover {background:#2a332e;}
            QPushButton:checked {background:#114429;color:#93f8b8;}
            QPushButton#choice {text-align:left;padding:10px;}
            QPushButton#emoji {padding:8px;font-size:13px;}
            QPushButton#memory {text-align:left;font-size:13px;padding:7px 10px;}
            QPushButton#done {color:#93f8b8;background:#102e1d;padding:7px 13px;}
            QPushButton#done:hover {background:#19452c;}
            QPushButton#cancel {border-radius:16px;background:#212522;padding:0;}
            QPushButton#cancel:hover {background:#39433e;}
            QPushButton#finish {border-radius:16px;background:#54e68e;padding:0;}
            QPushButton#finish:hover {background:#82f3ac;}
            QPushButton#tone {border-radius:16px;background:#182b21;padding:0;}
            QPushButton#tone:hover {background:#29593c;}
            QLabel#elapsed {font-size:16px;font-weight:500;}
        """)
        self.caption = Caption()
        self.pill.layout().addWidget(self.caption, 0, Qt.AlignHCenter)
        self.buttons = {}
        self.chooser = QFrame(objectName="chooser")
        self.chooser.hide()
        menu = QVBoxLayout(self.chooser)
        menu.setContentsMargins(11, 11, 11, 11)
        menu.setSpacing(5)
        self.target = QLabel()
        self.target.setTextFormat(Qt.PlainText)
        menu.addWidget(self.target)
        for field, values in (("tone", writing.TONES), ("emojis", writing.EMOJIS)):
            grid = QGridLayout()
            grid.setSpacing(5)
            if field == "emojis":
                menu.addWidget(QLabel("Emoji level"))
            for i, name in enumerate(values):
                btn = action(name, lambda _, key=field, value=name: owner.choose(key, value))
                btn.setCheckable(True)
                btn.setAccessibleName(name if field == "tone" else "Emoji level, " + name)
                if field == "tone":
                    btn.setObjectName("choice")
                    btn.setIcon(tone_icon(name))
                    btn.setIconSize(QSize(18, 18))
                    grid.addWidget(btn, i // 2, i % 2)
                else:
                    btn.setObjectName("emoji")
                    grid.addWidget(btn, 0, i)
                self.buttons[field, name] = btn
            menu.addLayout(grid)
        footer = QHBoxLayout()
        self.memory = action("Remember across apps", owner.remember_across,
                             "Use this tone and emoji level on future dictations. Personal instructions stay separate.")
        self.memory.setObjectName("memory")
        self.memory.setCheckable(True)
        self.memory_icons = (symbol("M12 3a9 9 0 1 0 0 18 9 9 0 1 0 0-18", "#a5b5ab", 2),
                             symbol("M4 12l5 5L20 6", "#93f8b8", 3))
        self.done = action("Done", lambda: self.menu(False), "Close choices and keep recording")
        self.done.setObjectName("done")
        footer.addWidget(self.memory, 1)
        footer.addWidget(self.done)
        menu.addLayout(footer)
        self.pill.layout().addWidget(self.chooser, 0, Qt.AlignHCenter)

        self.provider = QLabel()
        self.provider.setFixedSize(24, 24)
        self.providers = {
            "live": ("Gemini Live", QIcon(str(ASSETS / "gemini-live.svg"))),
            "antigravity": ("Antigravity", QIcon(str(ASSETS / "antigravity.png"))),
            "gemini": ("Gemini API", symbol("M12 2 Q13 11 22 12 Q13 13 12 22 Q11 13 2 12 Q11 11 12 2Z")),
            "local": ("On device", symbol("M9 5a3 3 0 0 1 6 0v6a3 3 0 0 1-6 0zM5 10v1a7 7 0 0 0 14 0v-1M12 18v4M9 22h6")),
        }
        self.destination = QLabel()
        self.destination.setFixedSize(20, 20)
        self.destination.setScaledContents(True)
        self.label = QLabel(objectName="elapsed")
        self.label.setAlignment(Qt.AlignCenter)
        self.tone = action("", lambda: self.menu(not self.chooser.isVisible()))
        self.tone.setObjectName("tone")
        self.tone.setFixedSize(48, 32)
        self.tone_icon = QLabel(self.tone)
        self.tone_icon.setGeometry(8, 7, 18, 18)
        self.arrow = QLabel(self.tone)
        self.arrow.setGeometry(28, 10, 12, 12)
        self.arrows = [symbol(path, "#a1f5c0", 3) for path in ("M6 15l6-6 6 6", "M6 9l6 6 6-6")]
        for child in (self.tone_icon, self.arrow):
            child.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.stop = action("", lambda: owner.stop(), "Finish recording")
        self.cancel = action("", lambda: owner.stop(True), "Cancel recording")
        for button, name, icon in ((self.cancel, "cancel", symbol("M6 6l12 12M6 18L18 6", width=3)),
                                   (self.stop, "finish", symbol("M4 12l5 5L20 6", "#021b0d", 3))):
            button.setObjectName(name)
            button.setFixedSize(38, 32)
            button.setAccessibleName(button.toolTip())
            button.setIcon(icon)
            button.setIconSize(QSize(17, 17))
        self.base = RecordingBar(self.cancel, self.destination, self.provider, self.tone, self.label, self.stop)
        self.pill.layout().addWidget(self.base, 0, Qt.AlignHCenter)

    def menu(self, show):
        self.chooser.setVisible(show)
        self.arrow.setPixmap(self.arrows[show].pixmap(12, 12))
        self.fit_caption(self.caption.text)

    def fit_caption(self, text):
        rect = self.monitor.availableGeometry()
        available = rect.height() - self.base.height() - 50
        if not self.chooser.isHidden():
            available -= self.chooser.sizeHint().height() + 10
        limit = min(self.line_limit, max(1, available // 26))
        self.caption.fit(text, min(474, rect.width() - 32), limit)
        self.pill.layout().setSpacing(10 if not self.chooser.isHidden() and text else 0)
        self.pill.place(self.monitor)

    def style_changed(self):
        style = self.owner.style
        for (field, value), button in self.buttons.items():
            button.setChecked(style[field] == value)
        tone = style["tone"]
        self.tone_icon.setPixmap(tone_icon(tone).pixmap(18, 18))
        self.tone.setToolTip(f"{tone}  ·  Emoji level {style['emojis']}")
        self.tone.setAccessibleName(f"Change tone, currently {tone}")
        kind, place = integration.scope(self.owner.info)
        across = self.owner.pref("rememberAcross", False)
        self.memory.setChecked(across)
        self.memory.setIcon(self.memory_icons[across])
        title = "Save style for this website" if kind == "site_styles" else "Save style for this app"
        if across:
            self.target.setText("Tone for this and future dictations")
        else:
            self.target.setText(title if place and self.owner.pref("remember", False) else "Style for this recording")
        self.tone.setVisible(not self.owner.editing)
        self.tone.setEnabled(self.owner.pref("clean"))
        self.arrow.setVisible(self.tone.isEnabled())
        if self.owner.editing or not self.tone.isEnabled():
            self.chooser.hide()
        self.pill.place(self.monitor)

    def begin(self):
        self.monitor = QApplication.screenAt(QCursor.pos()) or QApplication.primaryScreen()
        self.setGeometry(self.monitor.geometry())
        self.damage = QRegion(self.rect()) - QRegion(self.rect().adjusted(30, 30, -30, -30))
        self.value = self.base.light = 0.
        self.shimmer = self.owner.pref("shimmer")
        self.base.accent = QColor(COLORS.get(self.owner.settings.value("accent"), COLORS["Emerald"]))
        self.base.update()
        self.line_limit = max(2, min(10, self.owner.settings.value("captionLines", 6, type=int)))
        self.caption.fit("", 0, 0)
        self.chooser.hide()
        self.pill.layout().setSpacing(0)
        self.arrow.setPixmap(self.arrows[0].pixmap(12, 12))
        name, icon = self.providers[self.owner.turn_data["provider"]]
        self.provider.setPixmap(icon.pixmap(24, 24))
        self.provider.setAccessibleName(name)
        self.provider.setToolTip(name)
        self.set_destination(self.owner.destination)
        self.stop.show()
        self.cancel.show()
        self.label.setText("Edit · 0:00" if self.owner.editing else "0:00")
        if self.owner.pref("border"):
            self.show()
        self.style_changed()

    def set_destination(self, target):
        self.destination.hide()
        if sys.platform in ("win32", "darwin") and target and integration.bridge:
            image = integration.bridge.window_icon(target)
            if image is not None and not image.isNull():
                self.destination.setPixmap(QPixmap.fromImage(image))
                self.destination.setToolTip("Dictation destination")
                self.destination.show()

    def thinking(self):
        for item in (self.stop, self.cancel, self.tone, self.chooser):
            item.hide()
        self.base.light = 0.
        self.base.accent = QColor("#ffbf63")
        self.base.update()
        self.caption.fit("", 0, 0)
        self.label.setText("Editing…" if self.owner.editing else "Finalizing…")
        self.update(self.damage)
        self.pill.place(self.monitor)

    def display(self, label, level=0., caption=""):
        label = "Edit · " + label if self.owner.editing else label
        if self.label.text() != label:
            self.label.setText(label)
            self.pill.place(self.monitor)
        self.value = max(level, .84 * self.value)
        if caption != self.caption.text:
            self.fit_caption(caption)
        if self.shimmer:
            self.base.light += (level - self.base.light) * (.42 if level > self.base.light else .19)
            self.base.update()
            self.update(self.damage)

    def hide(self):
        self.pill.hide()
        super().hide()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        c = QColor(self.base.accent)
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
        self.reason = QLabel()
        self.reason.setFixedWidth(405)
        self.reason.setTextFormat(Qt.PlainText)
        self.reason.setWordWrap(True)
        self.reason.setStyleSheet("color:#98edbb;")
        self.panel(self.reason)
        self.text = QLabel()
        self.text.setFixedWidth(405)
        self.text.setTextFormat(Qt.PlainText)
        self.text.setWordWrap(True)
        self.panel(self.text)
        self.insert = action("Insert", lambda: owner.review_action("insert"))
        self.here = action("Insert here", lambda: owner.review_action("here"))
        self.raw = action("Copy transcript", lambda: owner.review_action("raw"))
        self.panel(self.here, self.insert, action("Copy", lambda: owner.review_action("copy")),
                   self.raw, action("Editor", lambda: owner.review_action("editor")),
                   action("Discard", lambda: owner.review_action("discard")))

    def start(self, monitor, text, raw, reason, here=False):
        self.reason.setText(reason)
        self.text.setText(text[:170] + ("…" if len(text) > 170 else ""))
        self.raw.setVisible(raw != text)
        self.insert.setEnabled(True)
        self.here.setVisible(here)
        self.here.setEnabled(True)
        self.insert.setText("Original" if here else "Insert")
        self.place(monitor)
