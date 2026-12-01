"""Choosing the area: every screen freezes and dims, the user drags a
rectangle on any of them (or clicks for the whole screen), then ✓ keeps it and
✗ chooses again.

The area is tracked in physical pixels straight from GetCursorPos, so it is
exact on any monitor at any scaling, and its width and height are kept even
(H.264 needs that) so the video is exactly the size shown.
"""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QWidget

from panecord import winapi
from panecord.theme import INK, INK_2, INK_3, LINE, RED_FILL, RED_HOVER, number_font, ui_font
from panecord.winapi import Rect

MIN_SIZE = 32


class PickOverlay(QWidget):
    BUTTON = 44   # ✓ and ✗ share one size
    GLYPH = 16

    def __init__(self, screen, shot: QPixmap, done, started):
        super().__init__(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
                         | Qt.WindowType.Tool)
        self.screen_, self.shot, self.done, self.started = screen, shot, done, started
        self.native = Rect(0, 0, 1, 1)      # this monitor in physical pixels
        self.ratio = 1.0                    # physical pixels per logical pixel
        self.anchor: tuple[int, int] | None = None
        self.sel: Rect | None = None        # physical
        self.waiting = False
        self.hover_pos: QPointF | None = None
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.setMouseTracking(True)
        self.setGeometry(screen.geometry())

    def showEvent(self, event):
        super().showEvent(event)
        self._measure()

    def _measure(self):
        self.native = winapi.window_rect(int(self.winId()))
        self.ratio = self.native.w / max(1, self.width())

    # coordinates

    def to_local(self, r: Rect) -> QRectF:
        k, n = self.ratio, self.native
        return QRectF((r.x - n.x) / k, (r.y - n.y) / k, r.w / k, r.h / k)

    def _selection(self, a: tuple[int, int], b: tuple[int, int]) -> Rect:
        n = self.native
        x0, x1 = sorted((a[0], b[0]))
        y0, y1 = sorted((a[1], b[1]))
        x0, y0 = max(n.x, x0), max(n.y, y0)
        x1, y1 = min(n.right, x1 + 1), min(n.bottom, y1 + 1)   # include the pixel under the cursor
        w, h = (x1 - x0) & ~1, (y1 - y0) & ~1
        return Rect(x0, y0, max(0, w), max(0, h))

    def whole(self) -> Rect:
        n = self.native
        return Rect(n.x, n.y, n.w & ~1, n.h & ~1)

    # state

    def reset(self):
        self.anchor = self.sel = None
        self.waiting = False
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.update()

    def _buttons(self) -> tuple[QRectF, QRectF]:
        d, gap = self.BUTTON, 12
        r = self.to_local(self.sel) if self.sel else QRectF(self.rect())
        y = r.bottom() + gap
        if y + d > self.height():
            y = r.top() - gap - d
        if y < 0:
            y = r.bottom() - gap - d
        right = min(max(r.right(), 2 * d + gap + 8), self.width() - 8)
        return QRectF(right - d, y, d, d), QRectF(right - 2 * d - gap, y, d, d)

    # painting

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.drawPixmap(self.rect(), self.shot)
        dim = QPainterPath()
        dim.addRect(QRectF(self.rect()))
        r = self.to_local(self.sel) if self.sel and self.sel.w and self.sel.h else QRectF()
        if not r.isEmpty():
            hole = QPainterPath()
            hole.addRect(r)
            dim = dim.subtracted(hole)
        p.fillPath(dim, QColor(11, 13, 18, 150))
        if r.isEmpty() and self.hover_pos is not None and not self.waiting:
            self._guides(p, self.hover_pos)
        if not r.isEmpty():
            self._frame(p, r)
            above = r.top() - 36 >= 0
            self._pill(p, self.sel.text(), QPointF(r.left(), r.top() - 34 if above else r.top() + 8),
                       numbers=True)
        if self.waiting:
            self._choice(p)
            hint = [("Enter", "record this area"), ("Esc", "choose again")]
        else:
            hint = [("Drag", "choose an area"), ("Click", "whole screen"), ("Esc", "cancel")]
        self._hint(p, hint)
        p.end()

    def _guides(self, p: QPainter, pos: QPointF):
        """Crosshair lines across the screen, for lining up an edge."""
        p.setPen(QPen(QColor(236, 238, 243, 70), 1, Qt.PenStyle.DashLine))
        p.drawLine(QPointF(0, pos.y() + 0.5), QPointF(self.width(), pos.y() + 0.5))
        p.drawLine(QPointF(pos.x() + 0.5, 0), QPointF(pos.x() + 0.5, self.height()))

    def _frame(self, p: QPainter, r: QRectF):
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor(0, 0, 0, 110), 1))
        p.drawRect(r.adjusted(-1.5, -1.5, 1.5, 1.5))
        p.setPen(QPen(INK, 1))
        p.drawRect(r.adjusted(-0.5, -0.5, 0.5, 0.5))
        # corner and edge handles
        p.setPen(QPen(QColor(0, 0, 0, 120), 1))
        p.setBrush(INK)
        for x in (r.left(), r.center().x(), r.right()):
            for y in (r.top(), r.center().y(), r.bottom()):
                if (x, y) == (r.center().x(), r.center().y()):
                    continue
                if r.width() < 80 and x == r.center().x() or r.height() < 80 and y == r.center().y():
                    continue
                p.drawRoundedRect(QRectF(x - 3.5, y - 3.5, 7, 7), 2, 2)

    def _glass_pill(self, p: QPainter, box: QRectF):
        p.setPen(QPen(LINE, 1))
        p.setBrush(QColor(14, 16, 21, 228))
        p.drawRoundedRect(box, box.height() / 2, box.height() / 2)

    def _choice(self, p: QPainter):
        """✗ and ✓ as a matched pair: the same circle, ring and shadow; only the
        fill tells them apart (glass for "choose again", record red for "record")."""
        ok, no = self._buttons()
        hover = self.hover_pos or QPointF(-1, -1)
        for box, fill, lit in ((no, QColor(26, 29, 36, 245), QColor(40, 44, 54, 250)),
                               (ok, RED_FILL, RED_HOVER)):
            c, r = box.center(), box.width() / 2
            for grow, dy, a in ((0, 2, 70), (3, 5, 26)):          # contact + ambient shadow
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(0, 0, 0, a))
                p.drawEllipse(QPointF(c.x(), c.y() + dy), r + grow, r + grow)
            p.setBrush(lit if box.contains(hover) else fill)
            p.drawEllipse(c, r, r)
            p.setPen(QPen(QColor(255, 255, 255, 46), 1))            # the same light ring on both
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(c, r - 0.5, r - 0.5)
        # glyphs drawn in the same 16 px box with the same stroke, so they weigh the same
        pen = QPen(QColor("white"), 2.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        g = self.GLYPH / 2
        c = ok.center()
        tick = QPainterPath(QPointF(c.x() - g, c.y() + 0.5))
        tick.lineTo(c.x() - g * 0.3, c.y() + g * 0.72)
        tick.lineTo(c.x() + g, c.y() - g * 0.62)
        p.drawPath(tick)
        c, k = no.center(), g * 0.7
        p.drawLine(QPointF(c.x() - k, c.y() - k), QPointF(c.x() + k, c.y() + k))
        p.drawLine(QPointF(c.x() - k, c.y() + k), QPointF(c.x() + k, c.y() - k))

    def _pill(self, p: QPainter, text: str, at: QPointF, centred: bool = False, numbers: bool = False):
        p.setFont(number_font(13) if numbers else ui_font(13, bold=True))
        width = p.fontMetrics().horizontalAdvance(text) + 24
        x = at.x() - width / 2 if centred else at.x()
        box = QRectF(x, at.y(), width, 26)
        self._glass_pill(p, box)
        p.setPen(INK)
        p.drawText(box, Qt.AlignmentFlag.AlignCenter, text)

    def _hint(self, p: QPainter, parts: list[tuple[str, str]]):
        """Keycaps and labels in one glass pill at the top: [Enter] record this area · [Esc] ..."""
        key_font, text_font = ui_font(11, bold=True), ui_font(13)
        pieces = []
        for key, label in parts:
            p.setFont(key_font)
            kw = p.fontMetrics().horizontalAdvance(key) + 14
            p.setFont(text_font)
            tw = p.fontMetrics().horizontalAdvance(label)
            pieces.append((key, kw, label, tw))
        width = sum(kw + 7 + tw for _, kw, _, tw in pieces) + 22 * (len(pieces) - 1) + 28
        box = QRectF(self.width() / 2 - width / 2, 22, width, 36)
        self._glass_pill(p, box)
        x = box.left() + 14
        for i, (key, kw, label, tw) in enumerate(pieces):
            cap = QRectF(x, box.center().y() - 10, kw, 20)
            p.setPen(QPen(QColor(183, 191, 217, 50), 1))
            p.setBrush(QColor(255, 255, 255, 16))
            p.drawRoundedRect(cap, 5, 5)
            p.setFont(key_font)
            p.setPen(INK)
            p.drawText(cap, Qt.AlignmentFlag.AlignCenter, key)
            p.setFont(text_font)
            p.setPen(INK_2)
            p.drawText(QRectF(cap.right() + 7, box.top(), tw + 2, box.height()), Qt.AlignmentFlag.AlignVCenter, label)
            x = cap.right() + 7 + tw + 22
            if i < len(pieces) - 1:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(INK_3)
                p.drawEllipse(QPointF(x - 11, box.center().y()), 1.5, 1.5)

    # input

    def _keep(self):
        self.done(self, self.sel or self.whole())

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.RightButton:
            self.done(None, None)
            return
        if self.waiting:
            ok, no = self._buttons()
            if ok.contains(e.position()):
                self._keep()
                return
            if no.contains(e.position()):
                self.reset()
                return
            self.reset()
        self.started(self)
        self.anchor = winapi.cursor_pos()
        self.sel = self._selection(self.anchor, self.anchor)
        self.update()

    def mouseMoveEvent(self, e):
        self.hover_pos = e.position()
        if self.anchor is None or self.waiting:
            self.update()
        if self.waiting:
            ok, no = self._buttons()
            over = ok.contains(e.position()) or no.contains(e.position())
            self.setCursor(Qt.CursorShape.PointingHandCursor if over else Qt.CursorShape.CrossCursor)
        elif self.anchor is not None:
            self.sel = self._selection(self.anchor, winapi.cursor_pos())
            self.update()

    def mouseReleaseEvent(self, e):
        if self.anchor is None or self.waiting or e.button() != Qt.MouseButton.LeftButton:
            return
        sel = self._selection(self.anchor, winapi.cursor_pos())
        self.sel = sel if sel.w >= MIN_SIZE and sel.h >= MIN_SIZE else None  # a click: whole screen
        if self.sel is None:
            self.sel = self.whole()
        self.waiting = True
        self.update()

    def keyPressEvent(self, e):
        if e.key() == Qt.Key.Key_Escape:
            if self.waiting:
                self.reset()
            else:
                self.done(None, None)
        elif e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self._keep()


class Picker:
    """Freezes all screens at once and calls deliver(rect, screen, shot) or
    deliver(None, None, None) when cancelled."""

    def __init__(self, deliver):
        self.deliver = deliver
        self.overlays: list[PickOverlay] = []

    def active(self) -> bool:
        return bool(self.overlays)

    def start(self, initial: Rect | None = None):
        if self.overlays:
            return
        shots = [(screen, screen.grabWindow(0)) for screen in QGuiApplication.screens()]
        cursor = QGuiApplication.screenAt(QGuiApplication.primaryScreen().geometry().center())
        try:
            from PySide6.QtGui import QCursor
            cursor = QGuiApplication.screenAt(QCursor.pos()) or cursor
        except Exception:
            pass
        for screen, shot in shots:
            overlay = PickOverlay(screen, shot, self._done, self._started)
            overlay.show()
            self.overlays.append(overlay)
            if initial is not None and overlay.native.contains(initial):
                overlay.sel, overlay.waiting = initial, True
        for overlay in self.overlays:
            if overlay.screen_ is cursor or len(self.overlays) == 1:
                overlay.activateWindow()
                overlay.setFocus()

    def _started(self, overlay):
        for o in self.overlays:
            if o is not overlay and (o.waiting or o.anchor is not None):
                o.reset()

    def _done(self, overlay, rect):
        screen = overlay.screen_ if overlay else None
        shot = overlay.shot if overlay else None
        for o in self.overlays:
            o.close()
            o.deleteLater()
        self.overlays = []
        QTimer.singleShot(80, lambda: self.deliver(rect, screen, shot))
