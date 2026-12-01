"""Draws every window into PNG files without showing anything on screen
(Qt's offscreen platform), so the look can be checked while the PC is in use.

    .venv\\Scripts\\python tests\\render_ui.py <out folder> [video.mp4]
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ.setdefault("QT_QPA_FONTDIR", os.path.join(os.environ.get("WINDIR") or "C:/Windows", "Fonts"))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


from PySide6.QtGui import QColor, QImage, QPainter, QPixmap  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from panecord import ffmpeg as F  # noqa: E402
from panecord.done import DoneWindow  # noqa: E402
from panecord.overlay import ControlBar  # noqa: E402
from panecord.picker import PickOverlay  # noqa: E402
from panecord.settings import Settings  # noqa: E402
from panecord.settings_ui import SettingsWindow  # noqa: E402
from panecord.winapi import Rect  # noqa: E402


def backdrop(w: int, h: int) -> QImage:
    img = QImage(w, h, QImage.Format.Format_RGB32)
    p = QPainter(img)
    for i in range(0, h, 40):
        p.fillRect(0, i, w, 40, QColor.fromHsv((i // 2) % 360, 120, 120 + (i % 80)))
    p.end()
    return img


def save(widget, out: Path, name: str):
    if hasattr(widget, "update_look"):
        widget.update_look(force=True)
    widget.grab().save(str(out / f"{name}.png"))
    print("wrote", name)


def main():
    out = Path(sys.argv[1])
    out.mkdir(parents=True, exist_ok=True)
    app = QApplication([])
    __import__("panecord.app")  # import check: the app module loads

    shot = backdrop(1920, 1080)
    for mode, extra in (("ready", {}), ("recording", {"elapsed": 83, "levels": {"mic": 0.6, "system": 0.3}}),
                        ("paused", {"elapsed": 125}), ("starting", {})):
        state = {"mode": mode, "mic": True, "system": True, "highlight": mode == "recording", "fmt": "mp4",
                 "elapsed": 0, "levels": {}, **extra}
        bar = ControlBar(Rect(400, 200, 900, 500), shot, state)
        bar.relayout()
        save(bar, out, f"bar-{mode}")

    screen = app.primaryScreen()
    pm = QPixmap.fromImage(backdrop(screen.geometry().width(), screen.geometry().height()))
    overlay = PickOverlay(screen, pm, lambda *a: None, lambda *a: None)
    overlay.native = Rect(0, 0, overlay.width(), overlay.height())
    overlay.sel = Rect(300, 200, 640, 360)
    overlay.waiting = True
    save(overlay, out, "picker")

    win = SettingsWindow(Settings.load(), "nvenc")
    save(win, out, "settings")

    if len(sys.argv) > 2:
        ff = F.find_ffmpeg()
        done = DoneWindow(ff, Path(sys.argv[2]), "nvenc")
        app.processEvents()
        import time
        for _ in range(40):
            app.processEvents()
            time.sleep(0.05)
        save(done, out, "done")


if __name__ == "__main__":
    main()

