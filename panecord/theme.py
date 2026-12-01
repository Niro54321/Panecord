"""Panecord's design tokens, the app icon and drawing helpers.

Direction: "precise, quiet, fast". A cool blue-black base with neutrals
tinted toward it, white ink, and one accent, record red, kept for the
things that record. Everything else is ink on glass.
"""

from __future__ import annotations

from dataclasses import dataclass
from io import BytesIO

from PySide6.QtCore import QBuffer, QIODevice, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPainterPath, QPen, QPixmap

# ------------------------------------------------------------------ tokens

BASE = QColor("#0B0D12")          # page / glass tint
SURFACE_1 = QColor("#121317")     # cards
SURFACE_2 = QColor("#1A1D24")     # inputs, pressed
INK = QColor("#ECEEF3")           # text, icons      15.9:1 on surface-1
INK_2 = QColor("#9BA1AE")         # secondary text    7.2:1
INK_3 = QColor("#7C8292")         # tertiary text     4.6:1
LINE = QColor(183, 191, 217, 30)  # hairlines
RED = QColor("#E5484D")           # the accent: record (5.0:1 on base)
RED_FILL = QColor("#D93545")      # accent buttons; white label 4.6:1
RED_HOVER = QColor("#E04556")
AMBER = QColor("#F5A524")         # signal: paused
GREEN = QColor("#30A46C")         # signal: level meters
VIOLET = INK                      # kept for old imports: selection is ink now
CYAN = INK_2

ICON_FONT = "Segoe Fluent Icons"
DISPLAY_FONT = ["Segoe UI Variable Display", "Segoe UI"]
TEXT_FONT = ["Segoe UI Variable Text", "Segoe UI"]

# Segoe Fluent Icons glyphs (one icon set only)
GLYPH = {"mic": "", "mic_off": "", "speaker": "", "speaker_off": "",
         "pause": "", "play": "", "stop": "", "settings": "", "close": "",
         "cursor": "", "folder": "", "open": "", "copy": "", "trim": "",
         "redo": "", "check": "", "play_file": ""}

# motion (ms); enter = ease-out, exit = ease-in
DUR_FAST, DUR_BASE, DUR_SLOW = 160, 260, 420


@dataclass(frozen=True)
class Glass:
    """How glass is drawn. Panecord keeps one dark look on every background."""
    tint: QColor
    sheen: int
    rim_top: int
    rim_bottom: int
    outline: QColor
    text: QColor
    text_shadow: QColor
    muted: QColor
    button: QColor
    button_hover: QColor


ON_DARK = Glass(tint=QColor(11, 13, 18, 196), sheen=22, rim_top=70, rim_bottom=14, outline=QColor(0, 0, 0, 90),
                text=INK, text_shadow=QColor(0, 0, 0, 0), muted=INK_2,
                button=QColor(255, 255, 255, 18), button_hover=QColor(255, 255, 255, 34))
ON_BRIGHT = ON_DARK  # one look: the tint is dense enough to read over any wallpaper


def rgba(c: QColor, alpha: int) -> QColor:
    out = QColor(c)
    out.setAlpha(alpha)
    return out


def css(c: QColor) -> str:
    return f"rgba({c.red()},{c.green()},{c.blue()},{c.alphaF():.3f})"


# ------------------------------------------------------------------ type

def _font(families: list[str], px: int, weight: QFont.Weight, tracking: float = 0.0, tabular: bool = False) -> QFont:
    font = QFont()
    font.setFamilies(families)
    font.setPixelSize(px)
    font.setWeight(weight)
    if tracking:
        font.setLetterSpacing(QFont.SpacingType.PercentageSpacing, 100 + tracking)
    if tabular:
        try:
            font.setFeature(QFont.Tag("tnum"), 1)
        except (AttributeError, TypeError):
            pass
    font.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
    return font


def display_font(px: int, weight: QFont.Weight = QFont.Weight.DemiBold) -> QFont:
    return _font(DISPLAY_FONT, px, weight, tracking=-1.5 if px >= 18 else 0)


def ui_font(px: int, bold: bool = False) -> QFont:
    return _font(TEXT_FONT, px, QFont.Weight.DemiBold if bold else QFont.Weight.Normal)


def number_font(px: int) -> QFont:
    return _font(DISPLAY_FONT, px, QFont.Weight.DemiBold, tabular=True)


def icon_font(px: int) -> QFont:
    font = QFont(ICON_FONT)
    font.setPixelSize(px)
    return font


# ------------------------------------------------------------------ mark and icons

def draw_mark(p: QPainter, rect: QRectF, ink: QColor = INK) -> None:
    """The Panecord mark: four corner brackets framing a record dot."""
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    s = min(rect.width(), rect.height())
    box = QRectF(rect.center().x() - s / 2, rect.center().y() - s / 2, s, s).adjusted(s * .1, s * .1,
                                                                                       -s * .1, -s * .1)
    p.setPen(QPen(ink, max(1.3, s * 0.085), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                  Qt.PenJoinStyle.RoundJoin))
    p.setBrush(Qt.BrushStyle.NoBrush)
    k = box.width() * 0.3
    for (x, y, dx, dy) in ((box.left(), box.top(), 1, 1), (box.right(), box.top(), -1, 1),
                           (box.left(), box.bottom(), 1, -1), (box.right(), box.bottom(), -1, -1)):
        path = QPainterPath(QPointF(x, y + dy * k))
        path.lineTo(x, y)
        path.lineTo(x + dx * k, y)
        p.drawPath(path)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(RED)
    p.drawEllipse(box.center(), box.width() * 0.19, box.width() * 0.19)
    p.restore()


def app_icon() -> QIcon:
    icon = QIcon()
    for size in (16, 20, 24, 32, 40, 48, 64, 128, 256):
        pm = QPixmap(size, size)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if size >= 32:  # a blue-black tile behind the mark, so it reads on any taskbar
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(BASE)
            p.drawRoundedRect(QRectF(0, 0, size, size), size * 0.23, size * 0.23)
            p.setPen(QPen(LINE, max(1.0, size / 64)))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(QRectF(0.5, 0.5, size - 1, size - 1), size * 0.23, size * 0.23)
            draw_mark(p, QRectF(size * .1, size * .1, size * .8, size * .8))
        else:
            draw_mark(p, QRectF(0, 0, size, size))
        p.end()
        icon.addPixmap(pm)
    return icon


def tray_icon(recording: bool = False) -> QIcon:
    icon = QIcon()
    for size in (16, 20, 24, 32, 48):
        pm = QPixmap(size, size)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if recording:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(RED)
            p.drawEllipse(QRectF(size * .16, size * .16, size * .68, size * .68))
            p.setBrush(QColor("white"))
            p.drawRoundedRect(QRectF(size * .38, size * .38, size * .24, size * .24), size * .04, size * .04)
        else:
            draw_mark(p, QRectF(0, 0, size, size))
        p.end()
        icon.addPixmap(pm)
    return icon


def save_ico(path) -> None:
    from PIL import Image

    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    app_icon().pixmap(256, 256).save(buf, "PNG")
    Image.open(BytesIO(bytes(buf.data()))).save(
        path, sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (256, 256)])


def soft_text(p: QPainter, rect: QRectF, text: str, color: QColor, shadow: QColor,
              flags=Qt.AlignmentFlag.AlignCenter) -> None:
    if shadow.alpha():
        p.setPen(shadow)
        p.drawText(rect.translated(0, 1), flags, text)
    p.setPen(color)
    p.drawText(rect, flags, text)


def thin_pen(color: QColor, width: float = 1.0) -> QPen:
    pen = QPen(color)
    pen.setWidthF(width)
    return pen
