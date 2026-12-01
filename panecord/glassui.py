"""Glass windows: a frameless card over a frosted snapshot of the screen
behind it, a dense blue-black tint so it reads on any wallpaper, a lit top
edge and a hairline ring; plus the style sheet for the controls on it."""

from __future__ import annotations

from PIL import Image, ImageChops, ImageDraw, ImageFilter
from PySide6.QtCore import QEasingCurve, QPointF, QPropertyAnimation, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QImage, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QLabel, QPushButton, QWidget

from panecord import glass
from panecord.settings import app_data_dir
from panecord.theme import (BASE, DUR_FAST, INK, INK_2, INK_3, LINE, ON_DARK, RED_FILL, RED_HOVER, SURFACE_2,
                            css, display_font, draw_mark)

MARGIN = 28      # room around the card for its shadow
RADIUS = 20
HEADER = 58
PAD = 22         # inside the card


def _icons() -> dict[str, str]:
    """Small images the style sheet needs (check mark, drop-down arrow), drawn once."""
    folder = app_data_dir() / "ui-2"
    folder.mkdir(exist_ok=True)
    paths = {}
    for name, color, points in [
            ("check", "#0B0D12", [(8, 17), (14, 23), (25, 10)]),
            ("arrow", "#9BA1AE", [(10, 13), (16, 19), (22, 13)])]:
        path = folder / f"{name}.png"
        if not path.exists():
            img = QImage(32, 32, QImage.Format.Format_ARGB32_Premultiplied)
            img.fill(Qt.GlobalColor.transparent)
            p = QPainter(img)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setPen(QPen(QColor(color), 3.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                          Qt.PenJoinStyle.RoundJoin))
            p.drawPolyline([QPointF(x, y) for x, y in points])
            p.end()
            img.save(str(path))
        paths[name] = path.as_posix()
    return paths


def style_sheet(look=ON_DARK) -> str:
    icons = _icons()
    ink, ink2, ink3, line = css(INK), css(INK_2), css(INK_3), css(LINE)
    fill, hover, press = "rgba(255,255,255,0.06)", "rgba(255,255,255,0.11)", "rgba(255,255,255,0.03)"
    font = "'Segoe UI Variable Text', 'Segoe UI'"
    return f"""
        * {{ font-family: {font}; }}
        QLabel, QCheckBox {{ color: {ink}; background: transparent; font-size: 13px; }}
        QLabel[muted="true"] {{ color: {ink2}; font-size: 12px; }}
        QLabel[faint="true"] {{ color: {ink3}; font-size: 12px; }}
        QLabel[heading="true"] {{ color: {ink3}; font-size: 11px; font-weight: 600; }}
        QLabel[title="true"] {{ font-family: 'Segoe UI Variable Display', 'Segoe UI'; font-size: 20px;
                                font-weight: 600; }}
        QLabel[keycap="true"] {{ color: {ink2}; background: rgba(255,255,255,0.06); border: 1px solid {line};
                                 border-bottom: 2px solid rgba(183,191,217,0.18); border-radius: 6px;
                                 padding: 1px 7px; font-size: 11px; font-weight: 600; }}
        QPushButton {{ color: {ink}; background: {fill}; border: 1px solid {line}; border-radius: 10px;
                       padding: 0 16px; min-height: 34px; font-weight: 600; font-size: 13px; }}
        QPushButton:hover {{ background: {hover}; }}
        QPushButton:pressed {{ background: {press}; }}
        QPushButton:focus {{ border: 1px solid rgba(236,238,243,0.55); }}
        QPushButton:disabled {{ color: {ink3}; background: rgba(255,255,255,0.03); }}
        QPushButton[primary="true"] {{ color: {css(BASE)}; background: {ink}; border: 1px solid {ink}; }}
        QPushButton[primary="true"]:hover {{ background: #FFFFFF; }}
        QPushButton[primary="true"]:disabled {{ color: {ink3}; background: rgba(255,255,255,0.08);
                                                 border: 1px solid {line}; }}
        QPushButton[record="true"] {{ color: white; background: {css(RED_FILL)}; border: 1px solid rgba(255,255,255,0.10);
                                      font-size: 15px; min-height: 46px; border-radius: 12px; }}
        QPushButton[record="true"]:hover {{ background: {css(RED_HOVER)}; }}
        QPushButton[record="true"]:pressed {{ background: #C42E3E; }}
        QPushButton[round="true"] {{ padding: 0; min-height: 0; border-radius: 15px; background: transparent;
                                     border: 1px solid transparent; color: {ink2}; font-size: 12px; }}
        QPushButton[round="true"]:hover {{ background: {hover}; color: {ink}; }}
        QPushButton[segment="true"] {{ color: {ink2}; background: transparent; border: 1px solid transparent;
                                       border-radius: 8px; padding: 0 12px; min-height: 28px; }}
        QPushButton[segment="true"]:hover {{ color: {ink}; background: rgba(255,255,255,0.05); }}
        QPushButton[segment="true"]:checked {{ color: {ink}; background: rgba(255,255,255,0.12);
                                               border: 1px solid {line}; }}
        QWidget[segments="true"] {{ background: rgba(255,255,255,0.04); border: 1px solid {line};
                                    border-radius: 10px; }}
        QPushButton[hotkey="true"] {{ min-width: 150px; max-width: 220px; min-height: 30px; }}
        QPushButton[hotkey="true"]:checked {{ border: 1px solid {ink}; background: rgba(255,255,255,0.12); }}
        QLineEdit, QComboBox {{ color: {ink}; background: rgba(255,255,255,0.05); border: 1px solid {line};
                                border-radius: 8px; padding: 0 10px; min-height: 30px; font-size: 13px;
                                selection-background-color: rgba(255,255,255,0.2); }}
        QLineEdit:hover, QComboBox:hover {{ background: rgba(255,255,255,0.08); }}
        QComboBox:focus {{ border: 1px solid rgba(236,238,243,0.55); }}
        QComboBox::drop-down {{ border: none; width: 26px; }}
        QComboBox::down-arrow {{ image: url({icons["arrow"]}); width: 12px; height: 12px; }}
        QComboBox QAbstractItemView {{ color: {ink}; background: {css(SURFACE_2)}; outline: none;
                                       border: 1px solid {line}; padding: 4px;
                                       selection-background-color: rgba(255,255,255,0.08); }}
        QCheckBox {{ spacing: 10px; }}
        QCheckBox::indicator {{ width: 16px; height: 16px; border-radius: 5px;
                                border: 1px solid rgba(183,191,217,0.35); background: rgba(255,255,255,0.04); }}
        QCheckBox::indicator:hover {{ border: 1px solid rgba(236,238,243,0.6); }}
        QCheckBox::indicator:checked {{ background: {ink}; border-color: {ink}; image: url({icons["check"]}); }}
        QToolTip {{ color: {ink}; background: {css(SURFACE_2)}; border: 1px solid {line}; padding: 4px 6px; }}
        QWidget[card="true"] {{ background: rgba(255,255,255,0.03); border: 1px solid {line}; border-radius: 14px; }}
        QScrollArea, QScrollArea > QWidget > QWidget {{ background: transparent; border: none; }}
        QScrollBar:vertical {{ width: 8px; background: transparent; margin: 2px; }}
        QScrollBar::handle:vertical {{ background: rgba(255,255,255,0.14); border-radius: 4px; min-height: 30px; }}
        QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
    """


def _shadow_image(width: int, height: int) -> QImage:
    """Two shadows: a tight contact one and a wide ambient one."""
    w, h = max(1, width), max(1, height)
    out = Image.new("L", (w, h), 0)
    for offset, blur, alpha, grow in ((3, 5, 70, 0), (14, 18, 80, 2)):
        mask = Image.new("L", (w, h), 0)
        ImageDraw.Draw(mask).rounded_rectangle(
            (MARGIN - grow, MARGIN - 8 + offset, max(MARGIN + 1, w - MARGIN + grow),
             max(MARGIN + offset, h - MARGIN - 8 + offset)), RADIUS + grow, fill=alpha)
        out = ImageChops.add(out, mask.filter(ImageFilter.GaussianBlur(blur)))
    rgba = Image.merge("RGBA", (Image.new("L", out.size, 4), Image.new("L", out.size, 6),
                                Image.new("L", out.size, 12), out))
    return QImage(rgba.tobytes(), w, h, w * 4, QImage.Format.Format_RGBA8888).copy()


def paint_glass(p: QPainter, widget: QWidget, card: QRectF, radius: float, backdrop) -> None:
    """Frosted backdrop + blue-black tint + lit top edge + hairline ring."""
    shape = QPainterPath()
    shape.addRoundedRect(card, radius, radius)
    p.save()
    p.setClipPath(shape)
    src = backdrop.source(glass.window_rect(widget)) if backdrop else None
    if src is not None:
        p.drawImage(QRectF(widget.rect()), backdrop.image, src)
        p.fillPath(shape, QColor(11, 13, 18, 205))
    else:
        p.fillPath(shape, QColor(14, 16, 21, 246))
    # a faint light from the top
    sheen = QLinearGradient(card.topLeft(), QPointF(card.left(), card.top() + min(160.0, card.height())))
    sheen.setColorAt(0.0, QColor(183, 191, 217, 18))
    sheen.setColorAt(1.0, QColor(183, 191, 217, 0))
    p.fillPath(shape, sheen)
    p.restore()
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(LINE, 1))
    p.drawRoundedRect(card.adjusted(0.5, 0.5, -0.5, -0.5), radius, radius)
    edge = QLinearGradient(card.topLeft(), card.topRight())
    edge.setColorAt(0.0, QColor(255, 255, 255, 0))
    edge.setColorAt(0.5, QColor(255, 255, 255, 46))
    edge.setColorAt(1.0, QColor(255, 255, 255, 0))
    p.setPen(QPen(edge, 1))
    p.drawLine(QPointF(card.left() + radius, card.top() + 0.5), QPointF(card.right() - radius, card.top() + 0.5))


class GlassWindow(QWidget):
    """A frameless glass card with a title, a close button and a draggable header.
    Put the content in self.body (a QWidget inside the card)."""

    def __init__(self, title: str, parent=None, flags=Qt.WindowType.Window):
        super().__init__(parent, flags | Qt.WindowType.FramelessWindowHint)
        self.title = title
        self.backdrop: glass.Backdrop | None = None
        self.look = ON_DARK
        self._shadow: QImage | None = None
        self._fit_width = 0
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setWindowTitle(title)
        self.setStyleSheet(style_sheet())
        self.close_btn = QPushButton("", self)
        self.close_btn.setFixedSize(30, 30)
        self.close_btn.setProperty("round", True)
        self.close_btn.setStyleSheet("font-family: 'Segoe Fluent Icons'; font-size: 11px;")
        self.close_btn.setToolTip("Close")
        self.close_btn.clicked.connect(self.close)
        self.body = QWidget(self)
        self.body.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self._fade = QPropertyAnimation(self, b"windowOpacity", self)
        self._fade.setDuration(DUR_FAST + 40)
        self._fade.setEasingCurve(QEasingCurve.Type.OutQuint)

    # geometry

    def card(self) -> QRectF:
        return QRectF(self.rect()).adjusted(MARGIN, MARGIN - 8, -MARGIN, -MARGIN - 8)

    def resizeEvent(self, event):
        self._shadow = None
        c = self.card()
        self.close_btn.move(int(c.right() - 44), int(c.top() + 14))
        self.body.setGeometry(int(c.left() + PAD), int(c.top() + HEADER), int(c.width() - 2 * PAD),
                              int(c.height() - HEADER - PAD))
        super().resizeEvent(event)

    def fit(self, width: int) -> None:
        """Size the window around its body's layout (width = the body's width)."""
        self._fit_width = width
        for child in self.body.findChildren(QWidget):
            child.ensurePolished()
        layout = self.body.layout()
        if layout is not None:
            layout.activate()
            h = layout.heightForWidth(width) if layout.hasHeightForWidth() else layout.sizeHint().height()
        else:
            h = self.body.sizeHint().height()
        self.resize(width + 2 * PAD + 2 * MARGIN, h + HEADER + PAD + 2 * MARGIN)

    def moveEvent(self, event):
        self.update()
        super().moveEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and event.position().y() < MARGIN + HEADER:
            self.windowHandle().startSystemMove()
            return
        super().mousePressEvent(event)

    # showing

    def show_glass(self) -> None:
        """Snapshot what is behind (while hidden), then fade in."""
        appearing = not self.isVisible()
        if appearing:
            self.winId()
            self.refresh_backdrop()
            self.setWindowOpacity(0.0)
        self.show()
        self.raise_()
        self.activateWindow()
        if appearing:
            self._fade.stop()
            self._fade.setStartValue(0.0)
            self._fade.setEndValue(1.0)
            self._fade.start()

    def show_centered(self, area) -> None:
        """Show in the middle of a screen area (QRect, logical)."""
        def centre():
            self.move(area.center().x() - self.width() // 2, area.center().y() - self.height() // 2)
        appearing = not self.isVisible()
        if appearing:
            centre()
        self.show_glass()
        if appearing:
            QTimer.singleShot(0, centre)

    def refresh_backdrop(self, snapshot: "glass.Snapshot | None" = None) -> None:
        try:
            snap = snapshot or glass.snapshot_for(self)
            self.backdrop = glass.Backdrop(snap) if snap else None
        except Exception:
            self.backdrop = None
        self.update_look(force=True)

    def update_look(self, force: bool = False) -> None:
        self.look_changed()
        if self._fit_width:
            self.fit(self._fit_width)
        self.update()

    def look_changed(self) -> None:
        """Override to restyle custom-painted parts."""

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        if self._shadow is None:
            self._shadow = _shadow_image(self.width(), self.height())
        p.drawImage(0, 0, self._shadow)
        card = self.card()
        paint_glass(p, self, card, RADIUS, self.backdrop)
        draw_mark(p, QRectF(card.left() + PAD - 2, card.top() + 18, 22, 22))
        p.setFont(display_font(15))
        p.setPen(INK)
        p.drawText(QRectF(card.left() + PAD + 28, card.top() + 14, card.width() - 120, 30),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, self.title)
        p.end()


def heading(text: str) -> QLabel:
    label = QLabel(text.upper())
    label.setProperty("heading", True)
    return label
