"""Finding FFmpeg, picking the H.264 encoder, and the command lines Panecord runs."""

from __future__ import annotations

import glob
import json
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

CREATE_NO_WINDOW = 0x08000000
BELOW_NORMAL_PRIORITY_CLASS = 0x00004000


def run(args: list[str], timeout: float | None = None, **kw) -> subprocess.CompletedProcess:
    return subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace",
                          creationflags=CREATE_NO_WINDOW, timeout=timeout, **kw)


def _candidates() -> list[Path]:
    found = []
    here = Path(sys.executable).parent
    found += [here / "ffmpeg.exe", here / "ffmpeg" / "ffmpeg.exe"]
    which = shutil.which("ffmpeg")
    if which:
        found.append(Path(which))
    local = Path(os.environ.get("LOCALAPPDATA", ""))
    found.append(local / "Microsoft" / "WinGet" / "Links" / "ffmpeg.exe")
    for pattern in ("Gyan.FFmpeg*/**/bin/ffmpeg.exe", "*FFmpeg*/**/bin/ffmpeg.exe"):
        found += [Path(p) for p in sorted(glob.glob(str(local / "Microsoft" / "WinGet" / "Packages" / pattern),
                                                    recursive=True), reverse=True)]
    for root in (os.environ.get("ProgramFiles", ""), "C:\\ffmpeg"):
        if root:
            found += [Path(root) / "ffmpeg" / "bin" / "ffmpeg.exe", Path(root) / "bin" / "ffmpeg.exe"]
    return found


_cache: dict[str, object] = {}


def find_ffmpeg(preferred: str = "") -> Path | None:
    """An ffmpeg.exe that can grab the screen with Desktop Duplication (FFmpeg 6+)."""
    key = f"ffmpeg:{preferred}"
    if key in _cache:
        return _cache[key]  # type: ignore[return-value]
    result = None
    seen = set()
    for path in ([Path(preferred)] if preferred else []) + _candidates():
        try:
            real = path.resolve()
        except OSError:
            continue
        if real in seen or not real.is_file():
            continue
        seen.add(real)
        try:
            out = run([str(real), "-hide_banner", "-h", "filter=ddagrab"], timeout=15)
        except (OSError, subprocess.TimeoutExpired):
            continue
        if "ddagrab AVOptions" in out.stdout + out.stderr:
            result = real
            break
    _cache[key] = result
    return result


def ffprobe_for(ffmpeg: Path) -> Path:
    probe = ffmpeg.with_name("ffprobe.exe")
    return probe if probe.is_file() else Path(shutil.which("ffprobe") or "ffprobe")


# ------------------------------------------------------------------ encoders

QUALITY = {  # (NVENC cq, x264 crf, QSV global_quality, AMF qp)
    "high": (19, 20, 20, 20),
    "balanced": (24, 24, 25, 25),
    "small": (29, 28, 30, 30),
}
ENCODERS = ["nvenc", "amf", "qsv", "x264"]
ENCODER_NAMES = {"nvenc": "NVIDIA (NVENC)", "amf": "AMD (AMF)", "qsv": "Intel (Quick Sync)", "x264": "CPU (x264)"}
# NVENC refuses frames smaller than this; tiny areas go to the CPU, which is cheap at that size.
NVENC_MIN = (146, 50)


@dataclass
class VideoPlan:
    encoder: str        # nvenc / amf / qsv / x264
    filters: str        # after ddagrab
    args: list[str]     # encoder options


def video_plan(encoder: str, quality: str, fps: int, width: int, height: int) -> VideoPlan:
    cq, crf, gq, qp = QUALITY.get(quality, QUALITY["high"])
    gop = ["-g", str(fps * 2)]
    if encoder == "nvenc" and (width < NVENC_MIN[0] or height < NVENC_MIN[1]):
        encoder = "x264"
    if encoder == "nvenc":
        # Zero copy: the GPU texture goes straight to NVENC, which turns BGRA into
        # BT.601 limited-range YUV 4:2:0 (measured); the tags say exactly that, so
        # players show the colours the screen had.
        return VideoPlan("nvenc", "setparams=colorspace=bt470bg:range=tv:color_primaries=bt709:color_trc=iec61966-2-1",
                         ["-c:v", "h264_nvenc", "-preset", "p4", "-tune", "hq", "-rc", "vbr",
                          "-cq", str(cq), "-b:v", "0", "-profile:v", "high", *gop])
    to_yuv = ("hwdownload,format=bgra,scale=out_color_matrix=bt709:out_range=tv:flags=neighbor,format=nv12,"
              "setparams=colorspace=bt709:range=tv:color_primaries=bt709:color_trc=iec61966-2-1")
    tags: list[str] = []
    if encoder == "amf":
        return VideoPlan("amf", to_yuv, ["-c:v", "h264_amf", "-quality", "balanced", "-rc", "cqp",
                                         "-qp_i", str(qp), "-qp_p", str(qp + 2), *gop, *tags])
    if encoder == "qsv":
        return VideoPlan("qsv", to_yuv, ["-c:v", "h264_qsv", "-preset", "faster", "-global_quality", str(gq),
                                         *gop, *tags])
    to_420 = to_yuv.replace("format=nv12", "format=yuv420p")
    return VideoPlan("x264", to_420, ["-c:v", "libx264", "-preset", "veryfast", "-crf", str(crf),
                                      "-threads", str(max(2, min(8, (os.cpu_count() or 4) // 2))), *gop, *tags])


def probe_encoder(ffmpeg: Path, encoder: str, output_idx: int = 0) -> bool:
    """Whether this encoder works with a real Desktop Duplication grab on this PC."""
    plan = video_plan(encoder, "balanced", 30, 320, 240)
    graph = f"ddagrab=output_idx={output_idx}:framerate=30:video_size=320x240:draw_mouse=0"
    if plan.filters:
        graph += "," + plan.filters
    try:
        out = run([str(ffmpeg), "-hide_banner", "-loglevel", "error", "-filter_complex", graph,
                   "-frames:v", "3", *plan.args, "-f", "null", "-"], timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return out.returncode == 0


def best_encoder(ffmpeg: Path) -> str:
    for name in ENCODERS[:-1]:
        if probe_encoder(ffmpeg, name):
            return name
    return "x264"


# ------------------------------------------------------------------ files

def probe(ffmpeg: Path, path: Path) -> dict:
    """Width, height, duration, frame count and fps of a video file."""
    out = run([str(ffprobe_for(ffmpeg)), "-v", "error", "-print_format", "json", "-show_format",
               "-show_streams", str(path)], timeout=60)
    try:
        data = json.loads(out.stdout or "{}")
    except json.JSONDecodeError:
        data = {}
    info = {"width": 0, "height": 0, "duration": 0.0, "fps": 0.0, "audio": False}
    for s in data.get("streams", []):
        if s.get("codec_type") == "video" and not info["width"]:
            info["width"], info["height"] = s.get("width", 0), s.get("height", 0)
            num, _, den = (s.get("avg_frame_rate") or "0/1").partition("/")
            info["fps"] = float(num) / float(den or 1) if float(den or 1) else 0.0
            info["frames"] = int(s.get("nb_frames") or 0)
        if s.get("codec_type") == "audio":
            info["audio"] = True
    try:
        info["duration"] = float(data.get("format", {}).get("duration") or 0)
    except ValueError:
        pass
    return info


def gif_args(src: Path, dest: Path, start: float | None = None, end: float | None = None,
             fps: int = 15, max_width: int = 960) -> list[str]:
    cut = []
    if start:
        cut += ["-ss", f"{start:.3f}"]
    if end:
        cut += ["-to", f"{end:.3f}"]
    graph = (f"fps={fps},scale='min({max_width},iw)':-2:flags=lanczos,split[a][b];"
             "[a]palettegen=stats_mode=diff[p];[b][p]paletteuse=dither=bayer:bayer_scale=5:diff_mode=rectangle")
    return ["-hide_banner", "-loglevel", "error", "-y", *cut, "-i", str(src), "-filter_complex", graph,
            "-loop", "0", str(dest)]
