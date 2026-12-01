"""Self-test of the packaged app (panecord-selftest.exe, not installed).

Records a small area of the first monitor for two seconds (nothing is shown
on screen), with PC sound, then checks the file: size, frame rate, sound,
pause/resume joining, GIF, trim. Then draws every window offscreen.
"""

from __future__ import annotations

import ctypes
import os
import sys
import tempfile
import time
from pathlib import Path


def check(ok: bool, text: str) -> None:
    print(("ok   " if ok else "FAIL ") + text, flush=True)
    if not ok:
        raise SystemExit(1)


def main() -> None:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
    from panecord import audio, ffmpeg as F
    from panecord.recorder import Options, Session
    from panecord.winapi import Rect, dxgi_outputs, monitors

    work = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(tempfile.mkdtemp(prefix="panecord-selftest-"))
    work.mkdir(parents=True, exist_ok=True)
    ff = F.find_ffmpeg()
    check(ff is not None, f"FFmpeg with ddagrab: {ff}")
    check(bool(monitors()) and bool(dxgi_outputs()), f"{len(monitors())} monitors, {len(dxgi_outputs())} outputs")
    enc = F.best_encoder(ff)
    check(True, f"encoder: {F.ENCODER_NAMES[enc]}")
    check(bool(audio.list_devices("system")), f"{len(audio.list_devices('system'))} output devices")

    m = monitors()[0].rect
    region = Rect(m.x + 64, m.y + 64, 480, 270)
    s = Session(ff, region, Options(fps=60, encoder=enc, system=True, mic=False, folder=work))
    s.warm()  # as the app does when an area is chosen; a wireless headset may take ~10 s to wake
    for dev in s.devices.values():
        dev.ready.wait(20)
    s.start()
    check(s.state == "recording", f"recording started ({s.error or s.encoder})")
    time.sleep(1.2)
    s.pause()
    s.start()
    time.sleep(1.0)
    path = s.stop("selftest")
    check(path is not None and path.exists(), f"saved {path} {s.error}")
    info = F.probe(ff, path)
    check((info["width"], info["height"]) == (480, 270), f"size {info['width']}x{info['height']}")
    check(55 <= info["fps"] <= 65, f"{info['fps']:.2f} fps")
    check(1.8 <= info["duration"] <= 2.8, f"duration {info['duration']:.2f}s")
    check(info["audio"], "has a sound track")

    gif = work / "selftest.gif"
    out = F.run([str(ff), *F.gif_args(path, gif, 0.2, 1.2)], timeout=120)
    check(out.returncode == 0 and gif.stat().st_size > 1000, f"GIF {gif.stat().st_size if gif.exists() else 0} bytes")
    trim = work / "selftest-trim.mp4"
    out = F.run([str(ff), "-v", "error", "-y", "-ss", "0.5", "-to", "1.5", "-i", str(path), "-c:v", "libx264",
                 "-pix_fmt", "yuv420p", "-c:a", "aac", str(trim)], timeout=120)
    check(out.returncode == 0 and abs(F.probe(ff, trim)["duration"] - 1.0) < 0.15, "trim")

    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    from PySide6.QtWidgets import QApplication

    from panecord.done import DoneWindow
    from panecord.overlay import ControlBar
    from panecord.settings import Settings
    from panecord.settings_ui import SettingsWindow

    app = QApplication([])
    bar = ControlBar(region, None, {"mode": "recording", "mic": True, "system": True, "highlight": True,
                                    "fmt": "mp4", "elapsed": 12, "levels": {}})
    check(not bar.grab().isNull(), "control bar draws")
    check(not SettingsWindow(Settings.load(), enc).grab().isNull(), "settings window draws")
    check(not DoneWindow(ff, path, enc).grab().isNull(), "done window draws")
    app.quit()
    print("ALL OK", flush=True)


if __name__ == "__main__":
    main()
