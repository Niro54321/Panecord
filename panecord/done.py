"""The small window after Stop: preview, Open, Show in folder, Copy file, and a quick trim."""

from __future__ import annotations

import os
import subprocess
import threading
from pathlib import Path

from PySide6.QtCore import QMimeData, QObject, QPointF, QRectF, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QGuiApplication, QImage, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from panecord.ffmpeg import CREATE_NO_WINDOW, gif_args, probe, run
from panecord.glassui import GlassWindow, heading
from panecord.recorder import unique
from panecord.theme import INK

PREVIEW_W = 440


def fmt_time(t: float, precise: bool = True) -> str:
    t = max(0.0, t)
    m, s = divmod(t, 60)
    return f"{int(m)}:{s:04.1f}" if precise else f"{int(m)}:{int(s):02d}"


def fmt_size(n: int) -> str:
    for unit in ("bytes", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "bytes" else f"{n:.1f} {unit}"
        n /= 1024
    return ""


def grab_frame(ffmpeg: Path, path: Path, t: float, width: int = PREVIEW_W) -> QImage:
    out = subprocess.run([str(ffmpeg), "-v", "error", "-ss", f"{max(0.0, t):.3f}", "-i", str(path), "-frames:v", "1",
                          "-vf", f"scale='min({width * 2},iw)':-2", "-f", "image2pipe", "-c:v", "png", "-"],
                         capture_output=True, creationflags=CREATE_NO_WINDOW, timeout=30)
    image = QImage()
    image.loadFromData(out.stdout, "PNG")
    return image


class Preview(QWidget):
    """A frame of the video, fitted and with rounded corners."""

    def __init__(self):
        super().__init__()
        self.image = QImage()
        self.setFixedHeight(round(PREVIEW_W * 9 / 16))

    def set_image(self, image: QImage):
        self.image = image
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        box = QRectF(self.rect())
        clip = QPainterPath()
        clip.addRoundedRect(box, 12, 12)
        p.setClipPath(clip)
        p.fillRect(box, QColor(0, 0, 0, 90))
        if not self.image.isNull():
            iw, ih = self.image.width(), self.image.height()
            k = min(box.width() / iw, box.height() / ih)
            w, h = iw * k, ih * k
            target = QRectF(box.center().x() - w / 2, box.center().y() - h / 2, w, h)
            inner = QPainterPath()
            inner.addRoundedRect(target, 10, 10)
            p.setClipPath(inner)
            p.drawImage(target, self.image)
        p.end()


class RangeBar(QWidget):
    """A timeline with a start and an end handle."""

    changed = Signal(str)   # "start" or "end" while dragging

    def __init__(self, duration: float):
        super().__init__()
        self.duration = max(0.01, duration)
        self.start, self.end = 0.0, self.duration
        self.drag = ""
        self.setMinimumHeight(34)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.dark = True

    def _x(self, t: float) -> float:
        return 10 + (self.width() - 20) * t / self.duration

    def _t(self, x: float) -> float:
        return min(self.duration, max(0.0, (x - 10) / max(1, self.width() - 20) * self.duration))

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        y = self.height() / 2
        x0, x1 = self._x(self.start), self._x(self.end)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(255, 255, 255, 22))                 # the parts that will be cut
        p.drawRoundedRect(QRectF(10, y - 3, self.width() - 20, 6), 3, 3)
        p.setBrush(INK)                                       # the part that is kept
        p.drawRoundedRect(QRectF(x0, y - 3, x1 - x0, 6), 3, 3)
        for t in (self.start, self.end):
            x = self._x(t)
            p.setPen(QPen(QColor(0, 0, 0, 120), 1))
            p.setBrush(INK)
            p.drawRoundedRect(QRectF(x - 5, y - 12, 10, 24), 4, 4)
            p.setPen(QPen(QColor(11, 13, 18, 160), 1.2))
            p.drawLine(QPointF(x, y - 5), QPointF(x, y + 5))
        p.end()

    def mousePressEvent(self, e):
        x = e.position().x()
        self.drag = "start" if abs(x - self._x(self.start)) <= abs(x - self._x(self.end)) else "end"
        self.mouseMoveEvent(e)

    def mouseMoveEvent(self, e):
        if not self.drag:
            return
        t = self._t(e.position().x())
        gap = min(0.2, self.duration / 2)
        if self.drag == "start":
            self.start = min(t, self.end - gap)
        else:
            self.end = max(t, self.start + gap)
        self.update()
        self.changed.emit(self.drag)

    def mouseReleaseEvent(self, e):
        self.drag = ""


class _Bridge(QObject):
    frame = Signal(object, int)
    saved = Signal(object, str)


class DoneWindow(GlassWindow):
    def __init__(self, ffmpeg: Path, path: Path, trim_encoder: str = "x264"):
        super().__init__("Recording saved", None, Qt.WindowType.Window | Qt.WindowType.WindowStaysOnTopHint)
        self.ffmpeg, self.path, self.trim_encoder = ffmpeg, path, trim_encoder
        self.info = probe(ffmpeg, path)
        self.bridge = _Bridge()
        self.bridge.frame.connect(self._show_frame)
        self.bridge.saved.connect(self._saved)
        self._ticket = 0
        self._busy = False

        lay = QVBoxLayout(self.body)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.preview = Preview()
        lay.addWidget(self.preview)
        lay.addSpacing(14)
        self.name = QLabel()
        self.name.setStyleSheet("font-family: 'Segoe UI Variable Display', 'Segoe UI'; font-weight: 600; "
                                "font-size: 15px;")
        self.meta = QLabel()
        self.meta.setProperty("muted", True)
        lay.addWidget(self.name)
        lay.addSpacing(3)
        lay.addWidget(self.meta)
        lay.addSpacing(14)

        row = QHBoxLayout()
        row.setSpacing(8)
        for text, slot in (("Open", self.open_file), ("Show in folder", self.show_in_folder),
                           ("Copy file", self.copy_file)):
            b = QPushButton(text)
            b.clicked.connect(slot)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            if text == "Open":
                b.setProperty("primary", True)
            row.addWidget(b, 1 if text != "Open" else 0)
        row.insertStretch(1, 0)
        lay.addLayout(row)
        lay.addSpacing(16)

        card = QWidget()
        card.setProperty("card", True)
        card.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        inner = QVBoxLayout(card)
        inner.setContentsMargins(14, 12, 14, 12)
        inner.setSpacing(6)
        top = QHBoxLayout()
        top.addWidget(heading("Quick trim"))
        top.addStretch(1)
        self.t_len = QLabel()
        self.t_len.setProperty("muted", True)
        top.addWidget(self.t_len)
        inner.addLayout(top)
        self.range = RangeBar(self.info["duration"])
        self.range.changed.connect(self._range_changed)
        inner.addWidget(self.range)
        times = QHBoxLayout()
        self.t_start = QLabel()
        self.t_start.setProperty("faint", True)
        self.t_end = QLabel()
        self.t_end.setProperty("faint", True)
        self.t_end.setAlignment(Qt.AlignmentFlag.AlignRight)
        times.addWidget(self.t_start)
        times.addStretch(1)
        times.addWidget(self.t_end)
        inner.addLayout(times)
        trim_row = QHBoxLayout()
        self.status = QLabel("Drag the handles to keep only part of the recording.")
        self.status.setProperty("faint", True)
        self.status.setWordWrap(True)
        self.trim_btn = QPushButton("Save trimmed copy")
        self.trim_btn.clicked.connect(self.save_trim)
        trim_row.addWidget(self.status, 1)
        trim_row.addWidget(self.trim_btn)
        inner.addSpacing(4)
        inner.addLayout(trim_row)
        lay.addWidget(card)

        self._debounce = QTimer(self)
        self._debounce.setSingleShot(True)
        self._debounce.setInterval(90)
        self._debounce.timeout.connect(self._fetch_preview)
        self._preview_at = 0.0
        self._refresh_labels()
        self.fit(PREVIEW_W)
        self._fetch(min(0.5, self.info["duration"] / 2))

    # file actions

    def open_file(self):
        os.startfile(self.path)  # noqa: S606 (the user's own recording, in their default player)

    def show_in_folder(self):
        subprocess.Popen(["explorer.exe", "/select,", str(self.path)])

    def copy_file(self):
        data = QMimeData()
        data.setUrls([QUrl.fromLocalFile(str(self.path))])
        data.setData("Preferred DropEffect", b"\x01\x00\x00\x00")  # copy, not move
        QGuiApplication.clipboard().setMimeData(data)
        self.status.setText("Copied: paste it in a chat, an email or a folder.")

    # labels and preview

    def _refresh_labels(self):
        self.name.setText(self.path.name)
        i = self.info
        size = self.path.stat().st_size if self.path.exists() else 0
        sound = "with sound" if i.get("audio") else "no sound"
        fps = f"{round(i['fps'])} fps • " if i.get("fps") and self.path.suffix.lower() == ".mp4" else ""
        self.meta.setText(f"{i['width']} × {i['height']} • {fmt_time(i['duration'], False)} • {fps}"
                          f"{fmt_size(size)} • {sound if self.path.suffix.lower() == '.mp4' else 'GIF'}")
        r = self.range
        self.t_start.setText(f"Start {fmt_time(r.start)}")
        self.t_end.setText(f"End {fmt_time(r.end)}")
        whole = r.start <= 0.0 and r.end >= r.duration
        self.t_len.setText("whole recording" if whole else f"{fmt_time(r.end - r.start)} kept")
        self.trim_btn.setEnabled(not whole and not self._busy)

    def _range_changed(self, which: str):
        self._preview_at = self.range.start if which == "start" else self.range.end
        self._refresh_labels()
        self._debounce.start()

    def _fetch_preview(self):
        self._fetch(self._preview_at)

    def _fetch(self, t: float):
        self._ticket += 1
        ticket = self._ticket
        threading.Thread(target=lambda: self.bridge.frame.emit(grab_frame(self.ffmpeg, self.path, t), ticket),
                         daemon=True).start()

    def _show_frame(self, image: QImage, ticket: int):
        if ticket != self._ticket or image.isNull():
            return
        self.preview.set_image(image)

    # trim

    def save_trim(self):
        if self._busy:
            return
        self._busy = True
        self.trim_btn.setEnabled(False)
        self.status.setText("Trimming…")
        start, end = self.range.start, self.range.end
        threading.Thread(target=self._trim_worker, args=(start, end), daemon=True).start()

    def _trim_worker(self, start: float, end: float):
        src = self.path
        dest = unique(src.with_name(f"{src.stem} (trim){src.suffix}"))
        if src.suffix.lower() == ".gif":
            out = run([str(self.ffmpeg), *gif_args(src, dest, start, end)], timeout=1800)
        else:
            if self.trim_encoder == "nvenc":
                video = ["-c:v", "h264_nvenc", "-preset", "p5", "-rc", "vbr", "-cq", "19", "-b:v", "0"]
            else:
                video = ["-c:v", "libx264", "-preset", "fast", "-crf", "18"]
            out = run([str(self.ffmpeg), "-hide_banner", "-loglevel", "error", "-y", "-ss", f"{start:.3f}",
                       "-to", f"{end:.3f}", "-i", str(src), *video, "-pix_fmt", "yuv420p", "-c:a", "aac",
                       "-b:a", "192k", "-movflags", "+faststart", str(dest)], timeout=3600)
        ok = out.returncode == 0 and dest.exists()
        self.bridge.saved.emit(dest if ok else None, out.stderr.strip()[-200:])

    def _saved(self, dest, error: str):
        self._busy = False
        if dest is None:
            self.status.setText("Trim failed: " + (error or "unknown error"))
            self._refresh_labels()
            return
        self.path = Path(dest)
        self.info = probe(self.ffmpeg, self.path)
        self.range.duration = max(0.01, self.info["duration"])
        self.range.start, self.range.end = 0.0, self.range.duration
        self.range.update()
        self.status.setText("Saved the trimmed copy. Buttons above now use it.")
        self._refresh_labels()
        self._fetch(min(0.5, self.info["duration"] / 2))

    def look_changed(self):
        self.range.dark = self.look.text.lightness() > 128
        self.range.update()
