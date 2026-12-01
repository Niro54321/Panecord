"""Makes the README pictures in docs/ offscreen, from made-up content only
(a generated test video, placeholder device names), so nothing personal lands
in the repository.

    .venv\\Scripts\\python tests\\docs_images.py
"""

from __future__ import annotations

import os
import sys
import tempfile
import time
from pathlib import Path

os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ.setdefault("QT_QPA_FONTDIR", os.path.join(os.environ.get("WINDIR") or "C:/Windows", "Fonts"))
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PySide6.QtCore import QPointF, QRectF, Qt  # noqa: E402
from PySide6.QtGui import QColor, QImage, QLinearGradient, QPainter, QPixmap, QRadialGradient  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from panecord import audio, ffmpeg as F  # noqa: E402
from panecord.done import DoneWindow  # noqa: E402
from panecord.overlay import ControlBar  # noqa: E402
from panecord.picker import PickOverlay  # noqa: E402
from panecord.settings import Settings  # noqa: E402
from panecord.settings_ui import SettingsWindow  # noqa: E402
from panecord.winapi import Rect  # noqa: E402

DOCS = ROOT / "docs"


def wallpaper(w: int, h: int) -> QImage:
    img = QImage(w, h, QImage.Format.Format_RGB32)
    p = QPainter(img)
    g = QLinearGradient(0, 0, w, h)
    g.setColorAt(0, QColor("#1B1F3B"))
    g.setColorAt(0.5, QColor("#3B2C64"))
    g.setColorAt(1, QColor("#0E4D64"))
    p.fillRect(0, 0, w, h, g)
    for cx, cy, r, c in ((0.25, 0.3, 0.35, "#7C5CFF"), (0.8, 0.7, 0.4, "#22D3EE"), (0.6, 0.2, 0.25, "#FF3B5C")):
        rg = QRadialGradient(QPointF(cx * w, cy * h), r * w)
        col = QColor(c)
        col.setAlpha(90)
        rg.setColorAt(0, col)
        col.setAlpha(0)
        rg.setColorAt(1, col)
        p.fillRect(0, 0, w, h, rg)
    # a pretend app window to record
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(250, 250, 252))
    p.drawRoundedRect(QRectF(w * 0.18, h * 0.18, w * 0.5, h * 0.52), 14, 14)
    p.setBrush(QColor(230, 232, 240))
    p.drawRoundedRect(QRectF(w * 0.18, h * 0.18, w * 0.5, 44), 14, 14)
    for i, c in enumerate(("#FF5F57", "#FEBC2E", "#28C840")):
        p.setBrush(QColor(c))
        p.drawEllipse(QPointF(w * 0.18 + 24 + i * 22, h * 0.18 + 22), 7, 7)
    p.setBrush(QColor(124, 92, 255, 60))
    for i in range(5):
        p.drawRoundedRect(QRectF(w * 0.21, h * 0.27 + i * 52, w * (0.42 - i * 0.05), 30), 8, 8)
    p.end()
    return img


def main():
    DOCS.mkdir(exist_ok=True)
    audio.list_devices = lambda kind: [audio.Device("a", "Headset"), audio.Device("b", "Speakers")]
    audio.default_device = lambda kind: audio.Device("a", "Headset")
    app = QApplication([])
    W, H = 1600, 900
    wall = wallpaper(W, H)

    # picker with a chosen area
    screen = app.primaryScreen()
    overlay = PickOverlay(screen, QPixmap.fromImage(wall), lambda *a: None, lambda *a: None)
    overlay.resize(W, H)
    overlay.native = Rect(0, 0, W, H)
    overlay.sel = Rect(288, 162, 800, 468)
    overlay.waiting = True
    overlay.grab().save(str(DOCS / "pick.png"))

    # recording: frame + bar over the wallpaper
    shot = QImage(wall)
    region = Rect(288, 162, 800, 468)
    bar = ControlBar(region, wall, {"mode": "recording", "mic": True, "system": True, "highlight": False,
                                    "fmt": "mp4", "elapsed": 74, "levels": {"mic": 0.5, "system": 0.8}})
    bar.relayout()
    p = QPainter(shot)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(QColor("#FF3B5C"))
    pen = p.pen()
    pen.setWidth(2)
    p.setPen(pen)
    p.drawRect(region.x - 2, region.y - 2, region.w + 3, region.h + 3)
    bar_img = bar.grab().toImage()
    p.drawImage(int(region.x + region.w / 2 - bar_img.width() / 2), region.bottom + 6 - bar.PAD, bar_img)
    p.end()
    shot.save(str(DOCS / "recording.png"))
    bar.grab().save(str(DOCS / "bar.png"))

    from panecord.app import MainWindow

    class Stub:  # just enough of the app for the main window
        ffmpeg, ffmpeg_checked = Path("ffmpeg.exe"), True
        hotkeys = type("H", (), {"text": staticmethod(lambda n: "Ctrl+Alt+R" if n == "record" else "Ctrl+Alt+P")})()

        def __getattr__(self, name):
            return lambda *a: None

    main_win = MainWindow(Stub())
    main_win.update_look(force=True)
    main_win.grab().save(str(DOCS / "main.png"))

    win = SettingsWindow(Settings(), "nvenc")
    win.folder.setText(r"C:\Users\you\Videos\Panecord")
    win.update_look(force=True)
    win.grab().save(str(DOCS / "settings.png"))

    ff = F.find_ffmpeg()
    clip = Path(tempfile.mkdtemp()) / "Panecord 2026-12-01 10-24-05.mp4"
    F.run([str(ff), "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=1280x720:r=60:d=6", "-f", "lavfi",
           "-i", "sine=f=440:d=6", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(clip)])
    done = DoneWindow(ff, clip, "x264")
    done.range.start, done.range.end = 1.2, 4.8
    done._refresh_labels()
    done.update_look(force=True)
    for _ in range(40):
        app.processEvents()
        time.sleep(0.05)
    done.grab().save(str(DOCS / "done.png"))
    print("docs images written to", DOCS)


if __name__ == "__main__":
    main()
