"""Small drawn pieces shared by the windows: the frame illustration on the
main window, keycaps, and segmented choices."""

from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QButtonGroup, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from panecord.theme import AMBER, GREEN, INK, INK_2, LINE, RED, css, number_font, rgba


class FrameArt(QWidget):
    """The brand idea as a picture: a dotted desktop, one framed area lit
    up, its size, and a live record dot that breathes."""

    def __init__(self, height: int = 132):
        super().__init__()
        self.setFixedHeight(height)
        self.phase = 0.0
        self._timer = QTimer(self)
        self._timer.setInterval(60)
        self._timer.timeout.connect(self._tick)

    def showEvent(self, e):
        self._timer.start()
        super().showEvent(e)

    def hideEvent(self, e):
        self._timer.stop()   # never animate off screen
        super().hideEvent(e)

    def _tick(self):
        self.phase = (self.phase + 0.06 / 1.8) % 1.0
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        box = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        clip = QPainterPath()
        clip.addRoundedRect(box, 12, 12)
        p.setClipPath(clip)
        p.fillRect(box, QColor(255, 255, 255, 8))
        # dot grid
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(183, 191, 217, 34))
        step = 14
        for y in range(7, int(box.height()), step):
            for x in range(7, int(box.width()), step):
                p.drawEllipse(QPointF(x, y), 0.9, 0.9)
        # pretend windows
        p.setBrush(QColor(255, 255, 255, 10))
        p.drawRoundedRect(QRectF(box.width() * 0.06, 18, box.width() * 0.34, 70), 6, 6)
        p.drawRoundedRect(QRectF(box.width() * 0.66, 40, box.width() * 0.28, 76), 6, 6)
        # the framed area
        area = QRectF(box.width() * 0.3, 26, box.width() * 0.42, 78)
        p.setBrush(QColor(255, 255, 255, 18))
        p.drawRect(area)
        for i in range(3):
            p.setBrush(QColor(236, 238, 243, 40 - i * 8))
            p.drawRoundedRect(QRectF(area.left() + 12, area.top() + 14 + i * 16, area.width() * (0.7 - i * 0.16), 7),
                              3.5, 3.5)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(rgba(INK, 210), 1))
        p.drawRect(area)
        p.setPen(QPen(INK, 2.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.SquareCap))
        k = 11
        for x, y, dx, dy in ((area.left(), area.top(), 1, 1), (area.right(), area.top(), -1, 1),
                             (area.left(), area.bottom(), 1, -1), (area.right(), area.bottom(), -1, -1)):
            p.drawLine(QPointF(x, y), QPointF(x + dx * k, y))
            p.drawLine(QPointF(x, y), QPointF(x, y + dy * k))
        # size pill and live dot
        p.setFont(number_font(11))
        text = "1280 × 720"
        w = p.fontMetrics().horizontalAdvance(text) + 30
        pill = QRectF(area.left(), area.bottom() + 7, w, 20)
        p.setPen(QPen(LINE, 1))
        p.setBrush(QColor(14, 16, 21, 230))
        p.drawRoundedRect(pill, 10, 10)
        glow = 0.5 + 0.5 * math.cos(self.phase * 2 * math.pi)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(rgba(RED, int(120 + 135 * glow)))
        p.drawEllipse(QPointF(pill.left() + 11, pill.center().y()), 3.5, 3.5)
        p.setPen(INK_2)
        p.drawText(pill.adjusted(19, 0, -4, 0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, text)
        p.setClipping(False)
        p.setPen(QPen(LINE, 1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(box, 12, 12)
        p.end()


def keycaps(keys: str) -> list[QLabel]:
    """'Ctrl+Alt+R' as three small keycaps."""
    caps = []
    for part in keys.split("+"):
        cap = QLabel(part)
        cap.setProperty("keycap", True)
        caps.append(cap)
    return caps


def shortcut_row(pairs: list[tuple[str, str]]) -> QWidget:
    box = QWidget()
    row = QHBoxLayout(box)
    row.setContentsMargins(0, 0, 0, 0)
    row.setSpacing(4)
    for i, (keys, label) in enumerate(pairs):
        if i:
            row.addSpacing(14)
        for cap in keycaps(keys):
            row.addWidget(cap)
        text = QLabel(label)
        text.setProperty("faint", True)
        row.addSpacing(4)
        row.addWidget(text)
    row.addStretch(1)
    return box


def segments(options: list[tuple[str, object]], current, on_pick) -> QWidget:
    """A segmented control: one track, the chosen option raised."""
    box = QWidget()
    box.setProperty("segments", True)
    box.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
    row = QHBoxLayout(box)
    row.setContentsMargins(3, 3, 3, 3)
    row.setSpacing(2)
    group = QButtonGroup(box)
    for text, value in options:
        b = QPushButton(text)
        b.setCheckable(True)
        b.setProperty("segment", True)
        b.setChecked(value == current)
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        b.clicked.connect(lambda _=False, v=value: on_pick(v))
        group.addButton(b)
        row.addWidget(b)
    wrap = QWidget()
    outer = QHBoxLayout(wrap)
    outer.setContentsMargins(0, 0, 0, 0)
    outer.addWidget(box)
    outer.addStretch(1)
    return wrap





class UpdateBanner(QWidget):
    """The notice at the bottom of the main window when a newer Panecord is
    out: what's new is one click away, and Update downloads and installs it."""

    def __init__(self, on_update, on_notes):
        super().__init__()
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 14, 0, 0)   # the gap above it goes away with it
        card = QWidget()
        card.setProperty("card", True)
        card.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        outer.addWidget(card)
        row = QHBoxLayout(card)
        row.setContentsMargins(14, 11, 11, 11)
        row.setSpacing(12)
        self.dot = QLabel()
        self.dot.setFixedSize(8, 8)
        self.dot.setStyleSheet(f"background: {css(RED)}; border-radius: 4px;")
        row.addWidget(self.dot, 0, Qt.AlignmentFlag.AlignVCenter)
        text = QVBoxLayout()
        text.setSpacing(1)
        self.title = QLabel()
        self.title.setStyleSheet(f"color: {css(INK)}; font-size: 13px; font-weight: 600;")
        self.sub = QLabel()
        self.sub.setProperty("muted", True)
        self.sub.setWordWrap(True)
        text.addWidget(self.title)
        text.addWidget(self.sub)
        row.addLayout(text, 1)
        self.notes = QPushButton("What's new")
        self.notes.setCursor(Qt.CursorShape.PointingHandCursor)
        self.notes.clicked.connect(on_notes)
        self.button = QPushButton("Update")
        self.button.setProperty("primary", True)
        self.button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.button.clicked.connect(on_update)
        row.addWidget(self.notes, 0, Qt.AlignmentFlag.AlignVCenter)
        row.addWidget(self.button, 0, Qt.AlignmentFlag.AlignVCenter)
        self.state = ""
        self.hide()

    def _show(self, dot, title: str, sub: str, button: str | None, enabled: bool = True, notes: bool = True):
        self.state = "updated" if button is None else "offer"
        self.dot.setStyleSheet(f"background: {css(dot)}; border-radius: 4px;")
        self.title.setText(title)
        self.sub.setText(sub)
        self.button.setVisible(button is not None)
        if button is not None:
            self.button.setText(button)
            self.button.setEnabled(enabled)
        self.notes.setVisible(notes)
        self.show()

    def available(self, version: str):
        self._show(RED, f"Panecord {version} is out", "Keeps your settings.", "Update")

    def downloading(self, version: str, fraction: float):
        self._show(RED, f"Downloading Panecord {version}…", f"{int(fraction * 100)}% downloaded",
                   "Updating…", enabled=False, notes=False)

    def installing(self, version: str):
        self._show(RED, f"Installing Panecord {version}…", "Panecord opens again in a moment.",
                   "Updating…", enabled=False, notes=False)

    def failed(self, version: str, why: str):
        self._show(AMBER, f"Couldn't update to {version}", why, "Try again")

    def updated(self, version: str):
        self._show(GREEN, f"Updated to Panecord {version}", "You're on the newest version.", None, notes=False)
