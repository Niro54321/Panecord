"""On-screen check (shows windows for about 15 seconds on one monitor; ask first).

1. A grey test card opens; the area to record is its top part. The real
   border and control bar open around that area, as in the app.
2. While recording, the card flashes white 6 times; at the same instant a short
   beep plays on the chosen output device (and is recorded through loopback).
   The A/V offset is the time between each flash in the picture and its beep
   in the sound.
3. A full-monitor Desktop Duplication frame is taken while the bar and border
   are up: where they sit on screen, the frame must show only the grey card.

    .venv\\Scripts\\python tests\\live_check.py <out folder> <monitor 0|1> [output device name part]
"""

from __future__ import annotations

import ctypes
import math
import struct
import subprocess
import sys
import threading
import time
from pathlib import Path

ctypes.windll.shcore.SetProcessDpiAwareness(2)
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np  # noqa: E402  (test-only)
from PySide6.QtCore import QObject, Qt, Signal  # noqa: E402
from PySide6.QtGui import QColor, QPainter  # noqa: E402
from PySide6.QtWidgets import QApplication, QWidget  # noqa: E402

from panecord import audio, ffmpeg as F  # noqa: E402
from panecord.overlay import ControlBar, RegionBorder, to_logical  # noqa: E402
from panecord.recorder import Options, Session  # noqa: E402
from panecord.winapi import Rect, monitors, output_for  # noqa: E402

GREY = 90


class Card(QWidget):
    def __init__(self):
        super().__init__(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
                         | Qt.WindowType.Tool)
        self.flash = False

    def paintEvent(self, e):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(GREY, GREY, GREY))
        if self.flash:
            p.fillRect(self.rect().adjusted(60, 40, -60, -self.height() + 300), QColor("white"))
        p.end()


class Beeper:
    """Plays short beeps on one output device through WASAPI (shared mode)."""

    def __init__(self, name_part: str):
        audio._ensure_com()
        enum = audio._enumerator()
        dev = None
        for d in audio.list_devices("system"):
            if name_part and name_part.lower() in d.name.lower():
                dev = enum.GetDevice(d.id)
                self.name = d.name
                break
        if dev is None:
            dev = enum.GetDefaultAudioEndpoint(audio.E_RENDER, audio.E_CONSOLE)
            self.name = "default"
        self.device_id = dev.GetId()
        self.queue: list[float] = []
        self.stop = threading.Event()
        self.played = 0
        self.failed = ""
        threading.Thread(target=self._guarded, daemon=True).start()

    def _guarded(self):
        try:
            self._run()
        except Exception:  # report it instead of dying quietly
            import traceback
            self.failed = traceback.format_exc()

    def _run(self):
        import comtypes
        from ctypes import POINTER, byref, c_uint32, cast, c_ubyte
        from comtypes import COMMETHOD, GUID, HRESULT, IUnknown

        class IAudioRenderClient(IUnknown):
            _iid_ = GUID("{F294ACFC-3146-4483-A7BF-ADDCA7C260E2}")
            _methods_ = [COMMETHOD([], HRESULT, "GetBuffer", (["in"], c_uint32, "frames"),
                                   (["out"], POINTER(POINTER(c_ubyte)), "data")),
                         COMMETHOD([], HRESULT, "ReleaseBuffer", (["in"], c_uint32, "frames"),
                                   (["in"], ctypes.c_ulong, "flags"))]

        comtypes.CoInitializeEx(comtypes.COINIT_MULTITHREADED)
        dev = audio._enumerator().GetDevice(self.device_id)
        client = dev.Activate(byref(audio.IAudioClient._iid_), audio.CLSCTX_ALL, None).QueryInterface(
            audio.IAudioClient)
        client.Initialize(0, audio.AUTOCONVERT, 400_000, 0,
                          cast(ctypes.pointer(audio.STEREO_FLOAT), POINTER(audio.WAVEFORMATEX)), None)
        render = client.GetService(byref(IAudioRenderClient._iid_)).QueryInterface(IAudioRenderClient)
        size = client.GetBufferSize()
        client.Start()
        rate, beep_left = 48000, 0
        keep = 480  # stay about 10 ms ahead of the sound card, so a beep plays when it is asked for
        while not self.stop.is_set():
            free = min(size, keep) - client.GetCurrentPadding()
            if free > 0:
                now = time.perf_counter()
                if self.queue and now >= self.queue[0]:
                    self.queue.pop(0)
                    beep_left = int(0.06 * rate)
                    self.played += 1
                frames = []
                for i in range(free):
                    if beep_left > 0:
                        v = 0.5 * math.sin(2 * math.pi * 1000 * (beep_left / rate))
                        beep_left -= 1
                    else:
                        v = 0.0
                    frames.append(v)
                buf = render.GetBuffer(free)
                data = b"".join(struct.pack("<ff", v, v) for v in frames)
                ctypes.memmove(buf, data, len(data))
                render.ReleaseBuffer(free, 0)
            time.sleep(0.001)
        client.Stop()


class Ui(QObject):
    call = Signal(object)

    def __init__(self):
        super().__init__()
        self.call.connect(lambda fn: fn())


def onsets(signal: np.ndarray, rate: float, threshold: float, gap: float) -> list[float]:
    out, last = [], -1e9
    idx = np.nonzero(signal > threshold)[0]
    for i in idx:
        t = i / rate
        if t - last > gap:
            out.append(t)
        last = t
    return out


def main():
    out = Path(sys.argv[1])
    out.mkdir(parents=True, exist_ok=True)
    mon = monitors()[int(sys.argv[2])].rect
    device = sys.argv[3] if len(sys.argv) > 3 else ""
    ff = F.find_ffmpeg()
    app = QApplication([])
    ui = Ui()

    card_rect = Rect(mon.x + 200, mon.y + 150, 900, 640)
    region = Rect(card_rect.x + 80, card_rect.y + 40, 640, 360)
    card = Card()
    card.setGeometry(to_logical(card_rect).toAlignedRect())
    card.show()
    border = RegionBorder(region)
    border.show()
    bar = ControlBar(region, None, {"mode": "ready", "mic": False, "system": True, "highlight": False,
                                    "fmt": "mp4", "elapsed": 0, "levels": {}})
    bar.show()
    beeper = Beeper(device)
    print("beeps on:", beeper.name, "| border excluded:", border.excluded, "| bar excluded:", bar.excluded)

    session = Session(ff, region, Options(fps=60, encoder="nvenc", system=True, system_device=beeper.device_id,
                                          mic=False, draw_mouse=False, folder=out))
    original_cleanup = session.cleanup

    def report_then_cleanup():
        import array
        for seg in session.segments:
            for t in seg.captures:
                a = array.array("f")
                try:
                    a.frombytes(Path(t.path).read_bytes())
                except OSError:
                    pass
                print("track", t.kind, "frames", t.written, "error", t.error, "start-launch",
                      round(t.start - seg.launched, 3), "first frame-launch", round(seg.first_frame - seg.launched, 3),
                      "raw peak", round(max((abs(x) for x in a), default=0), 3))
        original_cleanup()

    session.cleanup = report_then_cleanup
    flashes: list[float] = []
    result = {}

    def run():
        time.sleep(1.0)
        session.start()
        bar.state["mode"] = "recording"
        ui.call.emit(bar.relayout)
        time.sleep(1.0)
        # full-monitor frame while the bar and border are up
        o = output_for(region)
        grab = subprocess.run([str(ff), "-v", "error", "-filter_complex",
                               f"ddagrab=output_idx={o.index}:framerate=10:draw_mouse=0,hwdownload,format=bgra",
                               "-frames:v", "1", "-f", "rawvideo", "-"], capture_output=True)
        result["full"] = np.frombuffer(grab.stdout, np.uint8)[: o.rect.w * o.rect.h * 4].reshape(
            o.rect.h, o.rect.w, 4)
        result["out_rect"] = o.rect
        for i in range(6):
            t = time.perf_counter() + 0.05
            beeper.queue.append(t)
            while time.perf_counter() < t:
                time.sleep(0.0005)
            ui.call.emit(lambda: (setattr(card, "flash", True), card.repaint()))
            flashes.append(t)
            time.sleep(0.15)
            ui.call.emit(lambda: (setattr(card, "flash", False), card.repaint()))
            time.sleep(0.65)
        time.sleep(0.5)
        result["path"] = session.stop("live-check")
        beeper.stop.set()
        ui.call.emit(app.quit)

    threading.Thread(target=run, daemon=True).start()
    app.exec()
    for w in (bar, border, card):
        w.close()

    # 1. bar and border not in the full-monitor frame
    full, o = result["full"], result["out_rect"]
    bad = 0
    for name, w in (("bar", bar), ("border", border)):
        g = w.geometry()
        x0, y0 = g.x() - o.x + 8, g.y() - o.y + 8
        x1, y1 = g.right() - o.x - 8, g.bottom() - o.y - 8
        patch = full[max(0, y0):max(0, y1), max(0, x0):max(0, x1), :3].astype(int)
        if name == "border":  # only the frame line, not the area inside
            patch = np.concatenate([full[y0 - 6:y0 + 2, x0:x1, :3], full[y1 - 2:y1 + 6, x0:x1, :3]]).astype(int)
        off = np.abs(patch - GREY).max(axis=2) > 12
        print(f"{name}: {off.mean() * 100:.2f}% of its pixels differ from the grey card in the capture")
        bad += off.mean() > 0.01

    # 2. A/V offset
    path = result["path"]
    info = F.probe(ff, path)
    print("file:", path.name, info)
    raw = subprocess.run([str(ff), "-v", "error", "-i", str(path), "-vf",
                          "crop=200:120:100:60,scale=8:8,format=gray", "-f", "rawvideo", "-"], capture_output=True).stdout
    luma = np.frombuffer(raw, np.uint8).reshape(-1, 64).mean(axis=1)
    fps = info["fps"] or 60
    pcm = subprocess.run([str(ff), "-v", "error", "-i", str(path), "-ac", "1", "-ar", "48000", "-f", "f32le", "-"],
                         capture_output=True).stdout
    snd = np.abs(np.frombuffer(pcm, np.float32))
    v_on = onsets(luma, fps, (luma.max() + luma.min()) / 2, 0.4)
    a_on = onsets(snd, 48000, 0.1, 0.4)
    print("flashes in video at", [round(t, 3) for t in v_on])
    print("beeps in audio at  ", [round(t, 3) for t in a_on])
    pairs = [(a - v) * 1000 for v, a in zip(v_on, a_on)]
    if pairs:
        print(f"audio minus video: {', '.join(f'{d:+.0f}' for d in pairs)} ms; mean {np.mean(pairs):+.1f} ms")
    print("beeps played:", beeper.played, beeper.failed or "")
    print("RESULT:", "excluded OK" if not bad else "bar/border VISIBLE in capture", "|",
          f"sync mean {np.mean(pairs):+.1f} ms" if pairs else "no flashes found")


if __name__ == "__main__":
    main()
