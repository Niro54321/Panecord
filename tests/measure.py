"""Measurements on the real screens, without showing anything:

1. pixel check: a frame of the video against a GDI screenshot of the same
   area taken at the same moment (on a still part of the screen the two match);
2. fps, size and CPU use of a longer recording on each monitor.

    .venv\\Scripts\\python tests\\measure.py <out folder> [seconds]
"""

from __future__ import annotations

import ctypes
import subprocess
import sys
import time
from pathlib import Path

ctypes.windll.shcore.SetProcessDpiAwareness(2)
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np  # noqa: E402  (test-only)
import psutil  # noqa: E402  (test-only)

from panecord import ffmpeg as F  # noqa: E402
from panecord.recorder import Options, Session  # noqa: E402
from panecord.winapi import Rect, monitors  # noqa: E402


def gdi_grab(r: Rect) -> np.ndarray:
    user32, gdi32 = ctypes.windll.user32, ctypes.windll.gdi32
    user32.GetDC.restype = ctypes.c_void_p
    gdi32.CreateCompatibleDC.restype = ctypes.c_void_p
    gdi32.CreateCompatibleBitmap.restype = ctypes.c_void_p
    for f in (gdi32.CreateCompatibleDC, gdi32.CreateCompatibleBitmap, gdi32.SelectObject, gdi32.BitBlt,
              gdi32.GetDIBits, gdi32.DeleteObject, gdi32.DeleteDC, user32.ReleaseDC):
        f.argtypes = None
    screen = user32.GetDC(None)
    mem = gdi32.CreateCompatibleDC(ctypes.c_void_p(screen))
    bmp = gdi32.CreateCompatibleBitmap(ctypes.c_void_p(screen), r.w, r.h)
    gdi32.SelectObject(ctypes.c_void_p(mem), ctypes.c_void_p(bmp))
    gdi32.BitBlt(ctypes.c_void_p(mem), 0, 0, r.w, r.h, ctypes.c_void_p(screen), r.x, r.y, 0x00CC0020)
    header = (ctypes.c_int32 * 10)(40, r.w, -r.h, 1 | (32 << 16), 0, 0, 0, 0, 0, 0)
    buf = ctypes.create_string_buffer(r.w * r.h * 4)
    gdi32.GetDIBits(ctypes.c_void_p(mem), ctypes.c_void_p(bmp), 0, r.h, buf, header, 0)
    gdi32.DeleteObject(ctypes.c_void_p(bmp))
    gdi32.DeleteDC(ctypes.c_void_p(mem))
    user32.ReleaseDC(None, ctypes.c_void_p(screen))
    return np.frombuffer(buf.raw, np.uint8).reshape(r.h, r.w, 4)[:, :, 2::-1].astype(int)  # BGRA -> RGB


def video_frame(ff: Path, video: Path, t: float, w: int, h: int, matrix: str) -> np.ndarray:
    out = subprocess.run([str(ff), "-v", "error", "-ss", f"{t:.3f}", "-i", str(video), "-frames:v", "1",
                          "-vf", f"scale=in_color_matrix={matrix}:in_range=tv:flags=neighbor+full_chroma_int",
                          "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True)
    return np.frombuffer(out.stdout, np.uint8)[: w * h * 3].reshape(h, w, 3).astype(int)


def pixel_check(ff: Path, out: Path) -> None:
    for i, mon in enumerate(monitors()):
        m = mon.rect
        r = Rect(m.x + 40, m.bottom - 140, 600, 140)  # bottom strip: taskbar and edge, usually still
        s = Session(ff, r, Options(fps=30, encoder="nvenc", system=False, mic=False, folder=out))
        s.start()
        time.sleep(0.6)
        shot = gdi_grab(r)
        took = s.elapsed()
        time.sleep(0.6)
        res = s.stop(f"pixel-{i}")
        info = F.probe(ff, res)
        for matrix in ("bt601", "bt709"):
            frame = video_frame(ff, res, took, r.w, r.h, matrix)
            diff = np.abs(frame - shot)
            print(f"monitor {i} {r}: file {info['width']}x{info['height']}  decode {matrix}: "
                  f"mean |diff| {diff.mean():.2f}, 99th pct {np.percentile(diff, 99):.0f}, "
                  f"pixels off by >24: {(diff.max(axis=2) > 24).mean() * 100:.2f}%")


def load_test(ff: Path, out: Path, seconds: float) -> None:
    me = psutil.Process()
    for i, mon in enumerate(monitors()):
        m = mon.rect
        for fps in (60, 30):
            r = Rect(m.x, m.y, m.w, m.h)  # the whole monitor: the heaviest case
            s = Session(ff, r, Options(fps=fps, encoder="nvenc", system=True, mic=True, folder=out))
            s.start()
            procs = [me] + [psutil.Process(seg.proc.pid) for seg in s.segments]
            for p in procs:
                p.cpu_percent(None)
            psutil.cpu_percent(None)
            time.sleep(seconds)
            ours = sum(p.cpu_percent(None) for p in procs) / psutil.cpu_count()
            total = psutil.cpu_percent(None)
            res = s.stop(f"load-{i}-{fps}")
            info = F.probe(ff, res)
            print(f"monitor {i} full {r.w}x{r.h} @{fps}: file {info['width']}x{info['height']}, "
                  f"{info['frames']} frames / {info['duration']:.2f}s = {info['frames'] / info['duration']:.2f} fps; "
                  f"Panecord+FFmpeg CPU {ours:.1f}% of the PC (whole PC {total:.1f}%)")


if __name__ == "__main__":
    out = Path(sys.argv[1])
    out.mkdir(parents=True, exist_ok=True)
    ff = F.find_ffmpeg()
    pixel_check(ff, out)
    load_test(ff, out, float(sys.argv[2]) if len(sys.argv) > 2 else 8)
