"""Recording one screen area.

Picture: FFmpeg's ddagrab (Desktop Duplication) crops the area on the GPU and
hands it to the encoder; with NVENC the frames never leave the graphics card.
Sound: audio.Capture (WASAPI) for the microphone and for what the PC plays.

Both sides use the PC's performance counter. The first video frame's time is
printed by FFmpeg the moment it is captured, and each sound file knows the
time of its first sample, so muxing lines them up to the millisecond.

Pause ends a segment; resume starts the next one. Stop muxes every segment
and joins them into one MP4 (or GIF).
"""

from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from panecord import audio
from panecord.ffmpeg import (BELOW_NORMAL_PRIORITY_CLASS, CREATE_NO_WINDOW, gif_args, probe, run,
                             video_plan)
from panecord.winapi import Rect, output_for

MARK = re.compile(r"^\[Eval @ [0-9A-Fa-fx]+\]\s+(-?[0-9.]+)\s*$")


@dataclass
class Options:
    fps: int = 60
    quality: str = "high"
    encoder: str = "nvenc"
    draw_mouse: bool = True
    mic: bool = False
    mic_device: str = ""
    system: bool = True
    system_device: str = ""
    fmt: str = "mp4"          # mp4 or gif
    folder: Path = field(default_factory=Path.home)


class RecordError(Exception):
    pass


class Segment:
    """One stretch between Record/Resume and Pause/Stop."""

    def __init__(self, ffmpeg: Path, region: Rect, opts: Options, work: Path, index: int, encoder: str,
                 devices: list[audio.Capture] | None = None):
        self.ffmpeg, self.region, self.opts, self.work, self.index = ffmpeg, region, opts, work, index
        self.devices = devices or []
        self.encoder = encoder
        self.video = work / f"seg{index:03d}.mkv"
        self.launched = 0.0
        self.first_frame: float | None = None   # perf_counter time of the first frame
        self.stopped_at: float | None = None
        self.frames = 0
        self.log: list[str] = []
        self.captures: list[audio.Track] = []   # sound of this segment, one per device
        self.proc: subprocess.Popen | None = None
        self._first = threading.Event()

    def command(self) -> list[str]:
        out = output_for(self.region)
        if out is None:
            raise RecordError("The chosen area is not on a monitor any more.")
        r = self.region
        plan = video_plan(self.encoder, self.opts.quality, self.opts.fps, r.w, r.h)
        self.encoder = plan.encoder
        graph = (f"ddagrab=output_idx={out.index}:framerate={self.opts.fps}:draw_mouse={int(self.opts.draw_mouse)}"
                 f":offset_x={r.x - out.rect.x}:offset_y={r.y - out.rect.y}:video_size={r.w}x{r.h}")
        if plan.filters:
            graph += "," + plan.filters
        # print the first frame's timestamp (microseconds) as it passes
        graph += r",setpts=PTS+0*if(eq(N\,0)\,print(PTS*TB*1000000\,24))"
        device = []
        if out.adapter:
            device = ["-init_hw_device", f"d3d11va=grab:{out.adapter}", "-filter_hw_device", "grab"]
        return [str(self.ffmpeg), "-hide_banner", "-nostats", "-loglevel", "warning", *device, "-y", "-filter_complex", graph,
                *plan.args, "-fps_mode", "cfr", str(self.video)]

    def start(self) -> None:
        cmd = self.command()
        flags = CREATE_NO_WINDOW | (BELOW_NORMAL_PRIORITY_CLASS if self.encoder == "x264" else 0)
        self.launched = time.perf_counter()
        self._pairs = [(dev, dev.begin(self.work / f"seg{self.index:03d}-{dev.kind}.raw", self.launched))
                       for dev in self.devices if dev.error is None]
        self.captures = [track for _, track in self._pairs]
        self.proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                                     stderr=subprocess.PIPE, creationflags=flags)
        threading.Thread(target=self._read_log, daemon=True).start()

    def _read_log(self) -> None:
        assert self.proc and self.proc.stderr
        for raw in iter(self.proc.stderr.readline, b""):
            now = time.perf_counter()
            line = raw.decode("utf-8", "replace").rstrip()
            m = MARK.match(line)
            if m and self.first_frame is None:
                self.first_frame = now - float(m.group(1)) / 1e6
                self._first.set()
                continue
            if line:
                self.log.append(line)
                del self.log[:-40]

    def wait_started(self, timeout: float = 10.0) -> bool:
        """True once the first frame is in; False if FFmpeg gave up."""
        end = time.perf_counter() + timeout
        while time.perf_counter() < end:
            if self._first.wait(0.05):
                return True
            if self.proc and self.proc.poll() is not None:
                return False
        return False

    def alive(self) -> bool:
        return bool(self.proc and self.proc.poll() is None)

    def stop(self) -> None:
        self.stopped_at = time.perf_counter()
        if self.proc and self.proc.poll() is None:
            try:
                self.proc.stdin.write(b"q")
                self.proc.stdin.flush()
                self.proc.stdin.close()
            except OSError:
                pass
            try:
                self.proc.wait(15)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait(5)
        for dev, track in getattr(self, "_pairs", []):
            dev.end(track, self.stopped_at)

    def recorded(self) -> float:
        if self.first_frame is None:
            return 0.0
        end = self.stopped_at if self.stopped_at is not None else time.perf_counter()
        return max(0.0, end - self.first_frame)

    def error_text(self) -> str:
        return "\n".join(self.log[-8:]) or "FFmpeg stopped."


class Session:
    """Record / pause / resume / stop for one area. Thread-safe enough for a UI
    that calls these from its own thread and polls `state`."""

    def __init__(self, ffmpeg: Path, region: Rect, opts: Options):
        self.ffmpeg, self.region, self.opts = ffmpeg, region, opts
        self.work = Path(tempfile.mkdtemp(prefix="panecord-"))
        self.segments: list[Segment] = []
        self.state = "idle"     # idle, starting, recording, paused, finishing, done, error
        self.error = ""
        self.result: Path | None = None
        self.encoder = opts.encoder
        self.devices: dict[str, audio.Capture] = {}
        self._lock = threading.Lock()

    # ---------------------------------------------------------- control

    def warm(self) -> None:
        """Open the sound devices the options ask for, in the background, so they
        are awake by the time Record is pressed (a wireless headset can take
        ten seconds). Devices no longer wanted stay open but are not recorded."""
        wanted = {"system": (self.opts.system, self.opts.system_device), "mic": (self.opts.mic, self.opts.mic_device)}
        for kind, (on, device) in wanted.items():
            dev = self.devices.get(kind)
            if on and (dev is None or dev.device_id != (device or None)):
                if dev is not None:
                    dev.close()
                dev = audio.Capture(kind, device or None)
                dev.open()
                self.devices[kind] = dev

    def _active_devices(self) -> list[audio.Capture]:
        self.warm()
        return [d for k, d in self.devices.items() if (self.opts.system if k == "system" else self.opts.mic)]

    def _new_segment(self) -> None:
        devices = self._active_devices()
        seg = Segment(self.ffmpeg, self.region, self.opts, self.work, len(self.segments), self.encoder, devices)
        seg.start()
        if not seg.wait_started():
            seg.stop()
            if seg.encoder != "x264":  # the GPU encoder failed: try the CPU once
                self.encoder = "x264"
                seg = Segment(self.ffmpeg, self.region, self.opts, self.work, len(self.segments), "x264", devices)
                seg.start()
                if not seg.wait_started():
                    seg.stop()
                    raise RecordError(seg.error_text())
            else:
                raise RecordError(seg.error_text())
        self.segments.append(seg)

    def start(self) -> None:
        """Start (or resume) recording. Blocks until the first frame, about half a second."""
        with self._lock:
            if self.state not in ("idle", "paused"):
                return
            self.state = "starting"
            try:
                self._new_segment()
            except Exception as exc:
                self.state, self.error = "error", str(exc)
                return
            self.state = "recording"

    def pause(self) -> None:
        with self._lock:
            if self.state != "recording":
                return
            self.segments[-1].stop()
            self.state = "paused"

    def elapsed(self) -> float:
        return sum(s.recorded() for s in self.segments)

    def levels(self) -> dict[str, float]:
        if self.state != "recording" or not self.segments:
            return {}
        return {d.kind: d.read_peak() for d in self.segments[-1].devices}

    def broken(self) -> bool:
        """FFmpeg quit on its own while recording (screen locked, driver reset...)."""
        return self.state == "recording" and bool(self.segments) and not self.segments[-1].alive()

    def stop(self, name: str | None = None) -> Path | None:
        """Stop and write the final file. Blocks while muxing (a second or two)."""
        with self._lock:
            if self.state == "recording":
                self.segments[-1].stop()
            if not self.segments:
                self.state = "idle"
                self.cleanup()
                return None
            self.state = "finishing"
        try:
            self.result = self._finish(name)
            self.state = "done"
        except Exception as exc:
            self.state, self.error = "error", str(exc)
        finally:
            self.cleanup()
        return self.result

    def cancel(self) -> None:
        with self._lock:
            if self.state == "recording":
                self.segments[-1].stop()
            self.state = "idle"
        self.cleanup()

    def cleanup(self) -> None:
        for dev in self.devices.values():
            dev.close()
        self.devices.clear()
        shutil.rmtree(self.work, ignore_errors=True)

    # ---------------------------------------------------------- muxing

    def _mux_segment(self, seg: Segment, dest: Path, need_audio: bool) -> None:
        info = probe(self.ffmpeg, seg.video)
        duration = info["duration"]
        if not duration or not info["width"]:
            raise RecordError("The recording came out empty.")
        # FFmpeg notices the stop key a little late; end the picture when Stop was pressed.
        if seg.stopped_at is not None and seg.first_frame is not None:
            duration = max(0.05, min(duration, seg.stopped_at - seg.first_frame))
        args = [str(self.ffmpeg), "-hide_banner", "-loglevel", "error", "-y", "-i", str(seg.video)]
        chains, labels = [], []
        for i, cap in enumerate(c for c in seg.captures if c.written > 0 and c.error is None):
            d = cap.describe()
            args += ["-f", d["format"], "-ar", str(d["rate"]), "-ac", str(d["channels"]), "-i", d["path"]]
            offset = seg.first_frame - d["start"]  # > 0: sound began before the picture
            if offset >= 0:
                align = f"atrim=start={offset:.6f},asetpts=PTS-STARTPTS"
            else:
                align = f"adelay=delays={-offset * 1000:.3f}:all=1"
            chains.append(f"[{i + 1}:a]{align},aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo[a{i}]")
            labels.append(f"[a{i}]")
        if need_audio and not labels:
            # this part had sound switched off but others have it: a silent track keeps the parts joinable
            args += ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo"]
            chains.append("[1:a]aformat=sample_fmts=fltp:channel_layouts=stereo[a0]")
            labels.append("[a0]")
        if labels:
            mix = (f"{''.join(labels)}amix=inputs={len(labels)}:duration=longest:normalize=0"
                   if len(labels) > 1 else f"{labels[0]}anull")
            chains.append(f"{mix},apad=whole_dur={duration:.6f},atrim=end={duration:.6f}[aout]")
            args += ["-filter_complex", ";".join(chains), "-map", "0:v", "-map", "[aout]",
                     "-c:a", "aac", "-b:a", "192k"]
        else:
            args += ["-map", "0:v"]
        args += ["-t", f"{duration:.6f}", "-c:v", "copy", "-movflags", "+faststart", str(dest)]
        out = run(args, timeout=600)
        if out.returncode != 0:
            raise RecordError(out.stderr.strip()[-500:] or "Muxing failed.")

    def _finish(self, name: str | None) -> Path:
        folder = Path(self.opts.folder)
        folder.mkdir(parents=True, exist_ok=True)
        stem = name or datetime.now().strftime("Panecord %Y-%m-%d %H-%M-%S")
        segments = [s for s in self.segments if s.first_frame is not None and s.video.exists()]
        need_audio = any(c.written > 0 and c.error is None for s in segments for c in s.captures)
        parts = []
        for seg in segments:
            part = self.work / f"part{seg.index:03d}.mp4"
            self._mux_segment(seg, part, need_audio)
            parts.append(part)
        if not parts:
            raise RecordError("Nothing was recorded.")
        mp4 = self.work / "joined.mp4"
        if len(parts) == 1:
            shutil.move(str(parts[0]), mp4)
        else:
            listing = self.work / "parts.txt"
            listing.write_text("".join(f"file '{p.as_posix()}'\n" for p in parts), encoding="utf-8")
            if len({s.encoder for s in segments}) == 1:
                codec = ["-c", "copy"]
            else:  # the GPU encoder gave up halfway: parts differ, so encode them as one
                codec = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p",
                         "-c:a", "aac", "-b:a", "192k"]
            out = run([str(self.ffmpeg), "-hide_banner", "-loglevel", "error", "-y", "-f", "concat", "-safe", "0",
                       "-i", str(listing), *codec, "-movflags", "+faststart", str(mp4)], timeout=3600)
            if out.returncode != 0:
                raise RecordError(out.stderr.strip()[-500:] or "Joining the parts failed.")
        if self.opts.fmt == "gif":
            dest = unique(folder / f"{stem}.gif")
            out = run([str(self.ffmpeg), *gif_args(mp4, dest, fps=min(self.opts.fps, 20))], timeout=1800)
            if out.returncode != 0:
                raise RecordError(out.stderr.strip()[-500:] or "Making the GIF failed.")
            return dest
        dest = unique(folder / f"{stem}.mp4")
        shutil.move(str(mp4), dest)
        return dest


def unique(path: Path) -> Path:
    if not path.exists():
        return path
    for i in range(2, 1000):
        candidate = path.with_name(f"{path.stem} ({i}){path.suffix}")
        if not candidate.exists():
            return candidate
    return path
