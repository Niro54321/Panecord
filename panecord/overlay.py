"""What floats on screen while recording: the thin border around the area,
the control bar, and the optional cursor highlight.

The border and the bar are kept out of every screen capture with
SetWindowDisplayAffinity(WDA_EXCLUDEFROMCAPTURE), and the border is drawn just
outside the area anyway, so neither can end up in the video. The cursor
highlight is meant to be seen, so it is captured.
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass, field

from PySide6.QtCore import QEasingCurve, QPointF, QPropertyAnimation, QRect, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QGuiApplication, QImage, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QToolTip, QWidget

from panecord import glass, winapi
from panecord.glassui import paint_glass
from panecord.theme import (AMBER, DUR_BASE, GLYPH, GREEN, INK, INK_2, INK_3, LINE, ON_DARK, RED, RED_FILL,
                            RED_HOVER, display_font, icon_font, number_font, rgba, ui_font)
from panecord.winapi import Rect

# ------------------------------------------------------------------ coordinates

_maps: tuple[float, list] = (0.0, [])


def _screen_maps() -> list:
    """(QScreen, native Rect) pairs, refreshed at most every two seconds."""
    global _maps
    stamp, maps = _maps
    if time.monotonic() - stamp > 2.0 or not maps:
        mons = {m.handle: m.rect for m in winapi.monitors()}
        maps = []
        for s in QGuiApplication.screens():
            try:
                native = mons.get(int(s.nativeInterface().handle()))
            except Exception:
                native = None
            if native is not None:
                maps.append((s, native))
        _maps = (time.monotonic(), maps)
    return maps


def screen_for(rect: Rect):
    """The QScreen showing a physical rectangle, and its native rect."""
    best = None
    for s, native in _screen_maps():
        if native.contains(rect):
            return s, native
        if best is None and native.x <= rect.x < native.right and native.y <= rect.y < native.bottom:
            best = (s, native)
    if best is None:
        s = QGuiApplication.primaryScreen()
        g = s.geometry()
        best = (s, Rect(g.x(), g.y(), g.width(), g.height()))
    return best


def to_logical(rect: Rect) -> QRectF:
    screen, native = screen_for(rect)
    k = screen.devicePixelRatio() or 1.0
    o = screen.geometry().topLeft()
    return QRectF(o.x() + (rect.x - native.x) / k, o.y() + (rect.y - native.y) / k, rect.w / k, rect.h / k)


def logical_monitor(rect: Rect) -> QRect:
    screen, _ = screen_for(rect)
    return screen.geometry()


def exclude(widget: QWidget) -> bool:
    return winapi.exclude_from_capture(int(widget.winId()))


OVERLAY_FLAGS = (Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.Tool
                 | Qt.WindowType.WindowDoesNotAcceptFocus)


# ------------------------------------------------------------------ border

class RegionBorder(QWidget):
    """A thin line just outside the area, with corner ticks. Clicks go through it."""

    PAD = 5

    def __init__(self, region: Rect):
        super().__init__(None, OVERLAY_FLAGS | Qt.WindowType.WindowTransparentForInput)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.color = INK
        self.excluded = False
        self.place(region)

    def place(self, region: Rect):
        self.region = region
        r = to_logical(region)
        self.inner = r
        self.setGeometry(r.toAlignedRect().adjusted(-self.PAD, -self.PAD, self.PAD, self.PAD))

    def set_color(self, color: QColor):
        self.color = color
        self.update()

    def showEvent(self, event):
        super().showEvent(event)
        self.excluded = exclude(self)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        inner = QRectF(self.PAD, self.PAD, self.inner.width(), self.inner.height())
        line = inner.adjusted(-2, -2, 1, 1)        # one pixel clear of the area
        # a dark hairline outside the light one keeps the frame readable on white pages
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor(0, 0, 0, 90), 1))
        p.drawRect(line.adjusted(-1, -1, 1, 1))
        p.setPen(QPen(rgba(self.color, 230), 1))
        p.drawRect(line)
        p.setPen(QPen(self.color, 3))
        k = min(16.0, inner.width() / 4, inner.height() / 4)
        o = inner.adjusted(-3, -3, 2, 2)
        for x, y, dx, dy in ((o.left(), o.top(), 1, 1), (o.right(), o.top(), -1, 1),
                             (o.left(), o.bottom(), 1, -1), (o.right(), o.bottom(), -1, -1)):
            p.drawLine(QPointF(x, y), QPointF(x + dx * k, y))
            p.drawLine(QPointF(x, y), QPointF(x, y + dy * k))
        p.end()


# ------------------------------------------------------------------ cursor highlight

class CursorHighlight(QWidget):
    """A soft halo that follows the cursor and ripples on clicks.
    This one is captured on purpose."""

    SIZE = 72
    HALO = QColor(255, 204, 0)

    def __init__(self):
        super().__init__(None, OVERLAY_FLAGS | Qt.WindowType.WindowTransparentForInput)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.resize(self.SIZE, self.SIZE)
        self.down = False
        self.pulse = 0.0
        self.last = None
        self.timer = QTimer(self)
        self.timer.setInterval(8)
        self.timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.timer.timeout.connect(self.follow)

    def start(self):
        self.follow()
        self.show()
        self.timer.start()

    def stop(self):
        self.timer.stop()
        self.hide()

    def follow(self):
        x, y = winapi.cursor_pos()
        down = winapi.mouse_down()
        if down and not self.down:
            self.pulse = 1.0
        self.down = down
        if self.pulse > 0:
            self.pulse = max(0.0, self.pulse - 0.045)
        pos = to_logical(Rect(x, y, 1, 1))
        key = (round(pos.x()), round(pos.y()), down, round(self.pulse, 2))
        if key != self.last:
            self.last = key
            self.move(round(pos.x() - self.SIZE / 2), round(pos.y() - self.SIZE / 2))
            self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        c = QPointF(self.SIZE / 2, self.SIZE / 2)
        p.setPen(QPen(rgba(self.HALO, 200), 1.5))
        p.setBrush(rgba(self.HALO, 105 if self.down else 70))
        p.drawEllipse(c, 16 if self.down else 18, 16 if self.down else 18)
        if self.pulse > 0:
            t = 1 - self.pulse                      # ease-out ripple
            r = 18 + (1 - (1 - t) ** 3) * 16
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(rgba(self.HALO, int(230 * self.pulse)), 2.5))
            p.drawEllipse(c, r, r)
        p.end()


# ------------------------------------------------------------------ control bar

@dataclass
class Item:
    key: str
    width: int
    tip: str = ""
    rect: QRectF = field(default_factory=QRectF)


class ControlBar(QWidget):
    """Record / pause / stop, the timer, sound and cursor toggles."""

    clicked = Signal(str)
    HEIGHT = 50
    PAD = 14   # room for the shadow
    BTN = 36

    def __init__(self, region: Rect, shot: QImage | None, state: dict):
        super().__init__(None, OVERLAY_FLAGS)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setMouseTracking(True)
        self.region = region
        self.state = state          # mode, mic, system, highlight, fmt, elapsed, levels
        self.hover = ""
        self.pressed = ""
        self.press_pos = None
        self.excluded = False
        self.backdrop = None
        self.look = ON_DARK
        self.phase = 0.0
        self._breath = QTimer(self)     # the live dot breathes (ambient, 1.6 s)
        self._breath.setInterval(50)
        self._breath.timeout.connect(self._tick)
        self._breath.start()
        self._fade = QPropertyAnimation(self, b"windowOpacity", self)
        self._fade.setDuration(DUR_BASE)
        self._fade.setEasingCurve(QEasingCurve.Type.OutQuint)
        self._rise = QPropertyAnimation(self, b"pos", self)
        self._rise.setDuration(DUR_BASE)
        self._rise.setEasingCurve(QEasingCurve.Type.OutQuint)
        if shot is not None:
            try:
                _, native = screen_for(region)
                self.backdrop = glass.Backdrop(glass.Snapshot(shot, (native.x, native.y, native.w, native.h)))
            except Exception:
                self.backdrop = None
        self.items: list[Item] = []
        self.relayout()
        self.place()

    # layout

    def relayout(self):
        mode = self.state["mode"]
        live = mode in ("recording", "starting", "finishing")
        b = self.BTN
        items: list[Item] = []
        if mode == "ready":
            items.append(Item("record", 104, "Start recording"))
        elif mode in ("starting", "finishing"):
            items.append(Item(mode, 112))
        else:
            items.append(Item("stop", b, "Stop and save"))
            items.append(Item("pause", b, "Pause" if mode == "recording" else "Resume"))
        items.append(Item("timer", 96 if mode == "ready" else 78))
        items.append(Item("sep", 11))
        lock = " (pause to change)" if live else ""
        items.append(Item("mic", b, ("Microphone on" if self.state["mic"] else "Microphone off") + lock))
        items.append(Item("system", b, ("PC sound on" if self.state["system"] else "PC sound off") + lock))
        items.append(Item("highlight", b, "Highlight the cursor and clicks (shows in the video)"))
        items.append(Item("fmt", 46, "Save as MP4 or GIF"))
        items.append(Item("sep", 11))
        if mode == "ready":
            items.append(Item("redo", b, "Choose another area"))
        items.append(Item("settings", b, "Settings"))
        items.append(Item("cancel", b, "Discard this recording" if mode != "ready" else "Close"))
        x = 7.0
        top = self.PAD + (self.HEIGHT - b) / 2
        for it in items:
            h = b
            it.rect = QRectF(self.PAD + x, top + (b - h) / 2, it.width, h)
            x += it.width + 2
        self.items = items
        width = int(x + 5 + 2 * self.PAD)
        if width != self.width():
            self.resize(width, self.HEIGHT + 2 * self.PAD)
            if self.isVisible():
                self.place(animate=False)
        self.update()

    def target_pos(self) -> QPointF:
        """Under the area if there is room on its monitor, else above, else inside it."""
        area = to_logical(self.region)
        mon = QRectF(logical_monitor(self.region))
        w, h, gap = self.width(), self.height(), 2
        x = area.center().x() - w / 2
        if area.bottom() + gap + h - self.PAD <= mon.bottom():
            y = area.bottom() + gap - self.PAD + 6
        elif area.top() - gap - h + self.PAD >= mon.top():
            y = area.top() - gap - h + self.PAD - 6
        else:
            y = area.bottom() - h - 12
        x = min(max(x, mon.left() + 4), mon.right() - w - 4)
        y = min(max(y, mon.top() + 4), mon.bottom() - h - 4)
        return QPointF(round(x), round(y))

    def place(self, animate: bool = False):
        self.move(self.target_pos().toPoint())

    def show_animated(self):
        """Fade in and rise 8 px (ease-out)."""
        end = self.target_pos().toPoint()
        self.move(end.x(), end.y() + 8)
        self.setWindowOpacity(0.0)
        self.show()
        for anim, a, b in ((self._fade, 0.0, 1.0), (self._rise, self.pos(), end)):
            anim.stop()
            anim.setStartValue(a)
            anim.setEndValue(b)
            anim.start()

    def showEvent(self, event):
        super().showEvent(event)
        self.excluded = exclude(self)

    def _tick(self):
        self.phase = (self.phase + 0.05 / 1.6) % 1.0
        if self.state["mode"] in ("recording", "starting", "finishing", "paused"):
            self.update()

    # painting

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        card = QRectF(self.rect()).adjusted(self.PAD, self.PAD, -self.PAD, -self.PAD)
        radius = card.height() / 2
        for grow, dy, a in ((0, 2, 60), (4, 6, 26), (9, 12, 12)):   # contact + ambient shadow
            sh = QPainterPath()
            sh.addRoundedRect(card.adjusted(-grow, -grow + dy, grow, grow + dy), radius + grow, radius + grow)
            p.fillPath(sh, QColor(0, 0, 0, a))
        paint_glass(p, self, card, radius, self.backdrop)
        for it in self.items:
            self._paint_item(p, it)
        p.end()

    def _bg(self, p: QPainter, r: QRectF, color: QColor | None):
        if color is None:
            return
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(color)
        p.drawRoundedRect(r, r.height() / 2, r.height() / 2)

    def _glyph(self, p: QPainter, r: QRectF, glyph: str, color: QColor, px: int = 15):
        p.setFont(icon_font(px))
        p.setPen(color)
        p.drawText(r, Qt.AlignmentFlag.AlignCenter, glyph)

    def _hover_fill(self, key: str) -> QColor | None:
        if key == self.pressed:
            return QColor(255, 255, 255, 14)
        return QColor(255, 255, 255, 22) if key == self.hover else None

    def _breathing(self) -> int:
        return int(150 + 105 * (0.5 + 0.5 * math.cos(self.phase * 2 * math.pi)))

    def _paint_item(self, p: QPainter, it: Item):
        r, st, key = it.rect, self.state, it.key
        mode = st["mode"]
        if key == "sep":
            p.setPen(QPen(LINE, 1))
            p.drawLine(QPointF(r.center().x(), r.top() + 9), QPointF(r.center().x(), r.bottom() - 9))
            return
        if key == "record":
            self._bg(p, r, RED_HOVER if self.hover == key else RED_FILL)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor("white"))
            p.drawEllipse(QPointF(r.left() + 19, r.center().y()), 5, 5)
            p.setFont(display_font(14))
            p.setPen(QColor("white"))
            p.drawText(r.adjusted(31, 0, -6, 0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, "Record")
            return
        if key in ("starting", "finishing"):
            self._bg(p, r, QColor(255, 255, 255, 16))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(rgba(RED, self._breathing()))
            p.drawEllipse(QPointF(r.left() + 18, r.center().y()), 4.5, 4.5)
            p.setFont(ui_font(13, bold=True))
            p.setPen(INK_2)
            p.drawText(r.adjusted(30, 0, -6, 0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                       "Starting…" if key == "starting" else "Saving…")
            return
        if key == "stop":
            self._bg(p, r, RED_HOVER if self.hover == key else RED_FILL)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor("white"))
            c = r.center()
            p.drawRoundedRect(QRectF(c.x() - 5.5, c.y() - 5.5, 11, 11), 2.5, 2.5)
            return
        if key == "timer":
            if mode == "ready":
                p.setFont(number_font(13))
                p.setPen(INK_2)
                p.drawText(r.adjusted(6, 0, 0, 0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                           self.region.text())
                return
            secs = int(st.get("elapsed", 0))
            h, m, s = secs // 3600, secs // 60 % 60, secs % 60
            text = f"{h}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"
            dot = rgba(RED, self._breathing()) if mode == "recording" else (
                rgba(AMBER, self._breathing()) if mode == "paused" else INK_3)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(dot)
            p.drawEllipse(QPointF(r.left() + 11, r.center().y()), 4, 4)
            p.setFont(number_font(15))
            p.setPen(INK if mode != "paused" else INK_2)
            p.drawText(r.adjusted(21, 0, 0, 0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, text)
            return
        if key == "fmt":
            self._bg(p, r.adjusted(4, 5, -4, -5), QColor(255, 255, 255, 26 if self.hover == key else 12))
            p.setFont(ui_font(11, bold=True))
            p.setPen(INK)
            p.drawText(r, Qt.AlignmentFlag.AlignCenter, st["fmt"].upper())
            return
        if key in ("mic", "system", "highlight"):
            on = st[key]
            fill = QColor(255, 255, 255, 34 if self.hover == key else 24) if on else self._hover_fill(key)
            self._bg(p, r, fill)
            color = INK if on else INK_3
            if key == "highlight":
                self._pointer(p, r, color, on)
            else:
                glyph = GLYPH[key if on else f"{key}_off"] if key == "mic" else \
                    GLYPH["speaker" if on else "speaker_off"]
                self._glyph(p, r, glyph, color)
            level = st.get("levels", {}).get(key) if on else None
            if level:
                h = max(2.0, min(1.0, level * 1.6) * 12)
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(GREEN)
                p.drawRoundedRect(QRectF(r.right() - 9, r.center().y() + 6 - h, 2.5, h), 1.2, 1.2)
            return
        self._bg(p, r, self._hover_fill(key))
        glyph = {"pause": GLYPH["play"] if mode == "paused" else GLYPH["pause"], "redo": GLYPH["redo"],
                 "settings": GLYPH["settings"], "cancel": GLYPH["close"]}.get(key, "")
        color = INK if key in ("pause",) or self.hover == key else INK_2
        self._glyph(p, r, glyph, color, 14 if key != "cancel" else 12)

    def _pointer(self, p: QPainter, r: QRectF, color: QColor, on: bool):
        """A mouse pointer inside a halo."""
        c = r.center()
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(255, 204, 0, 150) if on else rgba(color, 45))
        p.drawEllipse(QPointF(c.x() - 2, c.y() - 2), 7, 7)
        x0, y0 = c.x() - 2, c.y() - 6
        arrow = QPainterPath(QPointF(x0, y0))
        for dx, dy in ((0, 11.5), (2.8, 8.8), (4.8, 13), (6.6, 12.2), (4.7, 8.2), (8.6, 8.2)):
            arrow.lineTo(x0 + dx, y0 + dy)
        arrow.closeSubpath()
        p.setPen(QPen(QColor(0, 0, 0, 140), 1))
        p.setBrush(color)
        p.drawPath(arrow)

    # input

    def _item_at(self, pos) -> Item | None:
        return next((it for it in self.items if it.rect.contains(pos) and it.key != "sep"), None)

    def mouseMoveEvent(self, e):
        if self.press_pos is not None and e.buttons() & Qt.MouseButton.LeftButton:
            self.windowHandle().startSystemMove()
            self.press_pos = None
            return
        it = self._item_at(e.position())
        key = it.key if it and it.key not in ("timer", "starting", "finishing") else ""
        if key != self.hover:
            self.hover = key
            self.setCursor(Qt.CursorShape.PointingHandCursor if key else Qt.CursorShape.ArrowCursor)
            if it and it.tip:
                QToolTip.showText(e.globalPosition().toPoint(), it.tip, self)
            else:
                QToolTip.hideText()
            self.update()

    def leaveEvent(self, e):
        self.hover = ""
        self.update()

    def mousePressEvent(self, e):
        if e.button() != Qt.MouseButton.LeftButton:
            return
        it = self._item_at(e.position())
        if it is None or it.key in ("timer", "starting", "finishing"):
            self.press_pos = e.position()  # drag the bar from its empty parts
            return
        self.pressed = it.key
        self.update()

    def mouseReleaseEvent(self, e):
        self.press_pos = None
        key, self.pressed = self.pressed, ""
        self.update()
        it = self._item_at(e.position())
        if key and it is not None and it.key == key:
            self.clicked.emit(key)

    def moveEvent(self, e):
        super().moveEvent(e)
        self.update()
