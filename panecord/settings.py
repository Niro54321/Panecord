"""Settings, kept as JSON in %APPDATA%\\Panecord\\settings.json."""

from __future__ import annotations

import json
import os
import sys
import winreg
from dataclasses import asdict, dataclass, fields
from pathlib import Path

from PySide6.QtCore import QStandardPaths

APP = "Panecord"
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
MOD_ALT, MOD_CONTROL, MOD_SHIFT, MOD_WIN = 0x1, 0x2, 0x4, 0x8


def app_data_dir() -> Path:
    folder = Path(os.environ.get("APPDATA") or Path.home()) / APP
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def default_folder() -> str:
    videos = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.MoviesLocation) or str(
        Path.home() / "Videos")
    return str(Path(videos) / APP)


@dataclass
class Settings:
    record_mods: int = MOD_CONTROL | MOD_ALT
    record_key: int = ord("R")
    pause_mods: int = MOD_CONTROL | MOD_ALT
    pause_key: int = ord("P")
    fps: int = 60
    quality: str = "high"           # high / balanced / small
    encoder: str = "auto"           # auto / nvenc / amf / qsv / x264
    detected: str = ""              # what "auto" found last time, with the FFmpeg it was found for
    fmt: str = "mp4"                # mp4 / gif
    folder: str = ""
    mic: bool = False
    mic_device: str = ""            # "" = Windows default
    system: bool = True
    system_device: str = ""
    draw_mouse: bool = True
    highlight: bool = False
    ffmpeg: str = ""                # a chosen ffmpeg.exe, "" = find it
    seen_tray_tip: bool = False
    auto_update: bool = True        # check GitHub for a new version and offer it in the window

    @property
    def path(self) -> Path:
        return app_data_dir() / "settings.json"

    @classmethod
    def load(cls) -> "Settings":
        s = cls()
        try:
            data = json.loads(s.path.read_text(encoding="utf-8"))
            names = {f.name: f.type for f in fields(cls)}
            for key, value in data.items():
                if key in names:
                    setattr(s, key, value)
        except (OSError, ValueError):
            pass
        if s.fps not in (30, 60):
            s.fps = 60
        if s.quality not in ("high", "balanced", "small"):
            s.quality = "high"
        if s.fmt not in ("mp4", "gif"):
            s.fmt = "mp4"
        if not s.folder:
            s.folder = default_folder()
        return s

    def save(self) -> None:
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(asdict(self), indent=2), encoding="utf-8")
        os.replace(tmp, self.path)


# ------------------------------------------------------------------ start with Windows

def _command() -> str:
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}" --background'
    return f'"{Path(sys.executable).with_name("pythonw.exe")}" -m panecord --background'


def starts_with_windows() -> bool:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            winreg.QueryValueEx(key, APP)
            return True
    except OSError:
        return False


def set_start_with_windows(on: bool) -> None:
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
        if on:
            winreg.SetValueEx(key, APP, 0, winreg.REG_SZ, _command())
        else:
            try:
                winreg.DeleteValue(key, APP)
            except OSError:
                pass
