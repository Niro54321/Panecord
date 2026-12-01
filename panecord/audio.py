"""Sound capture through WASAPI: a microphone, or what the PC plays (loopback).

Every packet Windows hands over carries the QueryPerformanceCounter time of its
first sample, the same clock as time.perf_counter() and as FFmpeg's ddagrab.
The writer places each packet in the file by that time, so the sound lines up
with the picture, and the silence a loopback device skips (it sends nothing
while nothing plays) is filled in.
"""

from __future__ import annotations

import ctypes
import threading
import time
from ctypes import POINTER, byref, c_float, c_uint32, c_uint64, c_void_p, wintypes
from dataclasses import dataclass
from pathlib import Path

import comtypes
from comtypes import COMMETHOD, GUID, HRESULT, IUnknown

# ------------------------------------------------------------------ COM interfaces

CLSID_MMDeviceEnumerator = GUID("{BCDE0395-E52F-467C-8E3D-C4579291692E}")
E_RENDER, E_CAPTURE = 0, 1
E_CONSOLE = 0
DEVICE_STATE_ACTIVE = 1
AUDCLNT_SHAREMODE_SHARED = 0
AUDCLNT_STREAMFLAGS_LOOPBACK = 0x00020000
AUDCLNT_BUFFERFLAGS_SILENT = 0x2
CLSCTX_ALL = 23
WAVE_FORMAT_PCM, WAVE_FORMAT_IEEE_FLOAT, WAVE_FORMAT_EXTENSIBLE = 1, 3, 0xFFFE
SUBTYPE_FLOAT = GUID("{00000003-0000-0010-8000-00AA00389B71}")


class PROPERTYKEY(ctypes.Structure):
    _fields_ = [("fmtid", GUID), ("pid", wintypes.DWORD)]


class PROPVARIANT(ctypes.Structure):
    _fields_ = [("vt", wintypes.USHORT), ("r1", wintypes.WORD), ("r2", wintypes.WORD), ("r3", wintypes.WORD),
                ("value", c_void_p), ("extra", c_void_p)]


PKEY_Device_FriendlyName = PROPERTYKEY(GUID("{A45C254E-DF1C-4EFD-8020-67D146A850E0}"), 14)
VT_LPWSTR = 31


class WAVEFORMATEX(ctypes.Structure):
    _pack_ = 1
    _fields_ = [("wFormatTag", wintypes.WORD), ("nChannels", wintypes.WORD), ("nSamplesPerSec", wintypes.DWORD),
                ("nAvgBytesPerSec", wintypes.DWORD), ("nBlockAlign", wintypes.WORD),
                ("wBitsPerSample", wintypes.WORD), ("cbSize", wintypes.WORD)]


class WAVEFORMATEXTENSIBLE(ctypes.Structure):
    _pack_ = 1
    _fields_ = [("Format", WAVEFORMATEX), ("wValidBitsPerSample", wintypes.WORD),
                ("dwChannelMask", wintypes.DWORD), ("SubFormat", GUID)]


class IPropertyStore(IUnknown):
    _iid_ = GUID("{886d8eeb-8cf2-4446-8d02-cdba1dbdcf99}")
    _methods_ = [
        COMMETHOD([], HRESULT, "GetCount", (["out"], POINTER(wintypes.DWORD), "count")),
        COMMETHOD([], HRESULT, "GetAt", (["in"], wintypes.DWORD, "i"), (["out"], POINTER(PROPERTYKEY), "key")),
        COMMETHOD([], HRESULT, "GetValue", (["in"], POINTER(PROPERTYKEY), "key"),
                  (["out"], POINTER(PROPVARIANT), "value")),
    ]


class IMMDevice(IUnknown):
    _iid_ = GUID("{D666063F-1587-4E43-81F1-B948E807363F}")
    _methods_ = [
        COMMETHOD([], HRESULT, "Activate", (["in"], POINTER(GUID), "iid"), (["in"], wintypes.DWORD, "ctx"),
                  (["in"], c_void_p, "params"), (["out"], POINTER(POINTER(IUnknown)), "iface")),
        COMMETHOD([], HRESULT, "OpenPropertyStore", (["in"], wintypes.DWORD, "access"),
                  (["out"], POINTER(POINTER(IPropertyStore)), "store")),
        COMMETHOD([], HRESULT, "GetId", (["out"], POINTER(wintypes.LPWSTR), "id")),
        COMMETHOD([], HRESULT, "GetState", (["out"], POINTER(wintypes.DWORD), "state")),
    ]


class IMMDeviceCollection(IUnknown):
    _iid_ = GUID("{0BD7A1BE-7A1A-44DB-8397-CC5392387B5E}")
    _methods_ = [
        COMMETHOD([], HRESULT, "GetCount", (["out"], POINTER(wintypes.UINT), "count")),
        COMMETHOD([], HRESULT, "Item", (["in"], wintypes.UINT, "i"), (["out"], POINTER(POINTER(IMMDevice)), "dev")),
    ]


class IMMDeviceEnumerator(IUnknown):
    _iid_ = GUID("{A95664D2-9614-4F35-A746-DE8DB63617E6}")
    _methods_ = [
        COMMETHOD([], HRESULT, "EnumAudioEndpoints", (["in"], wintypes.UINT, "flow"),
                  (["in"], wintypes.DWORD, "mask"), (["out"], POINTER(POINTER(IMMDeviceCollection)), "devs")),
        COMMETHOD([], HRESULT, "GetDefaultAudioEndpoint", (["in"], wintypes.UINT, "flow"),
                  (["in"], wintypes.UINT, "role"), (["out"], POINTER(POINTER(IMMDevice)), "dev")),
        COMMETHOD([], HRESULT, "GetDevice", (["in"], wintypes.LPCWSTR, "id"),
                  (["out"], POINTER(POINTER(IMMDevice)), "dev")),
    ]


class IAudioClient(IUnknown):
    _iid_ = GUID("{1CB9AD4C-DBFA-4c32-B178-C2F568A703B2}")
    _methods_ = [
        COMMETHOD([], HRESULT, "Initialize", (["in"], wintypes.UINT, "mode"), (["in"], wintypes.DWORD, "flags"),
                  (["in"], ctypes.c_longlong, "duration"), (["in"], ctypes.c_longlong, "period"),
                  (["in"], POINTER(WAVEFORMATEX), "fmt"), (["in"], c_void_p, "session")),
        COMMETHOD([], HRESULT, "GetBufferSize", (["out"], POINTER(c_uint32), "frames")),
        COMMETHOD([], HRESULT, "GetStreamLatency", (["out"], POINTER(ctypes.c_longlong), "latency")),
        COMMETHOD([], HRESULT, "GetCurrentPadding", (["out"], POINTER(c_uint32), "frames")),
        COMMETHOD([], HRESULT, "IsFormatSupported", (["in"], wintypes.UINT, "mode"),
                  (["in"], POINTER(WAVEFORMATEX), "fmt"), (["out"], POINTER(POINTER(WAVEFORMATEX)), "closest")),
        COMMETHOD([], HRESULT, "GetMixFormat", (["out"], POINTER(POINTER(WAVEFORMATEX)), "fmt")),
        COMMETHOD([], HRESULT, "GetDevicePeriod", (["out"], POINTER(ctypes.c_longlong), "default"),
                  (["out"], POINTER(ctypes.c_longlong), "minimum")),
        COMMETHOD([], HRESULT, "Start"),
        COMMETHOD([], HRESULT, "Stop"),
        COMMETHOD([], HRESULT, "Reset"),
        COMMETHOD([], HRESULT, "SetEventHandle", (["in"], wintypes.HANDLE, "event")),
        COMMETHOD([], HRESULT, "GetService", (["in"], POINTER(GUID), "iid"),
                  (["out"], POINTER(POINTER(IUnknown)), "service")),
    ]


class IAudioCaptureClient(IUnknown):
    _iid_ = GUID("{C8ADBD64-E71E-48a0-A4DE-185C395CD317}")
    _methods_ = [
        COMMETHOD([], HRESULT, "GetBuffer", (["out"], POINTER(POINTER(ctypes.c_ubyte)), "data"),
                  (["out"], POINTER(c_uint32), "frames"), (["out"], POINTER(wintypes.DWORD), "flags"),
                  (["out"], POINTER(c_uint64), "position"), (["out"], POINTER(c_uint64), "qpc")),
        COMMETHOD([], HRESULT, "ReleaseBuffer", (["in"], c_uint32, "frames")),
        COMMETHOD([], HRESULT, "GetNextPacketSize", (["out"], POINTER(c_uint32), "frames")),
    ]


ole32 = ctypes.WinDLL("ole32")
ole32.CoTaskMemFree.argtypes = [c_void_p]
ole32.PropVariantClear.argtypes = [POINTER(PROPVARIANT)]


def _enumerator():
    return comtypes.CoCreateInstance(CLSID_MMDeviceEnumerator, IMMDeviceEnumerator, CLSCTX_ALL)


def _name(device) -> str:
    try:
        store = device.OpenPropertyStore(0)
        value = store.GetValue(byref(PKEY_Device_FriendlyName))
        text = ctypes.wstring_at(value.value) if value.vt == VT_LPWSTR and value.value else ""
        ole32.PropVariantClear(byref(value))
        return text
    except Exception:
        return ""


def _id(device) -> str:
    ptr = device.GetId()
    try:
        return str(ptr)
    finally:
        pass


@dataclass(frozen=True)
class Device:
    id: str
    name: str


def _ensure_com():
    try:
        comtypes.CoInitializeEx(comtypes.COINIT_MULTITHREADED)
    except OSError:
        pass  # already initialised on this thread (maybe as STA); fine for these calls


def list_devices(kind: str) -> list[Device]:
    """'mic' for microphones, 'system' for speakers/headphones (recorded through loopback)."""
    _ensure_com()
    flow = E_CAPTURE if kind == "mic" else E_RENDER
    found = []
    try:
        devices = _enumerator().EnumAudioEndpoints(flow, DEVICE_STATE_ACTIVE)
        for i in range(devices.GetCount()):
            dev = devices.Item(i)
            found.append(Device(_id(dev), _name(dev) or f"Device {i + 1}"))
    except Exception:
        pass
    return sorted(found, key=lambda d: d.name.lower())


def default_device(kind: str) -> Device | None:
    _ensure_com()
    try:
        dev = _enumerator().GetDefaultAudioEndpoint(E_CAPTURE if kind == "mic" else E_RENDER, E_CONSOLE)
        return Device(_id(dev), _name(dev))
    except Exception:
        return None


# ------------------------------------------------------------------ capture

AUTOCONVERT = 0x80000000 | 0x08000000  # AUTOCONVERTPCM | SRC_DEFAULT_QUALITY


def _stereo_float() -> WAVEFORMATEXTENSIBLE:
    x = WAVEFORMATEXTENSIBLE()
    f = x.Format
    f.wFormatTag, f.nChannels, f.nSamplesPerSec, f.wBitsPerSample = WAVE_FORMAT_EXTENSIBLE, 2, 48000, 32
    f.nBlockAlign, f.nAvgBytesPerSec, f.cbSize = 8, 48000 * 8, 22
    x.wValidBitsPerSample, x.dwChannelMask, x.SubFormat = 32, 0x3, SUBTYPE_FLOAT
    return x


STEREO_FLOAT = _stereo_float()


def _ffmpeg_format(fmt: WAVEFORMATEX) -> str:
    tag, bits = fmt.wFormatTag, fmt.wBitsPerSample
    if tag == WAVE_FORMAT_EXTENSIBLE:
        ext = ctypes.cast(ctypes.pointer(fmt), POINTER(WAVEFORMATEXTENSIBLE)).contents
        tag = WAVE_FORMAT_IEEE_FLOAT if ext.SubFormat == SUBTYPE_FLOAT else WAVE_FORMAT_PCM
    if tag == WAVE_FORMAT_IEEE_FLOAT:
        return "f32le" if bits == 32 else "f64le"
    return {8: "u8", 16: "s16le", 24: "s24le", 32: "s32le"}.get(bits, "s16le")


class Track:
    """The sound of one device for one segment, in a raw file that starts
    exactly at `start` (perf_counter seconds)."""

    def __init__(self, kind: str, path: Path, start: float):
        self.kind, self.path, self.start = kind, path, start
        self.stop: float | None = None
        self.written = 0
        self.rate, self.channels, self.block, self.sample_format = 48000, 2, 8, "f32le"
        self.done = threading.Event()
        self.error: str | None = None

    def describe(self) -> dict:
        return {"path": str(self.path), "format": self.sample_format, "rate": self.rate,
                "channels": self.channels, "start": self.start, "frames": self.written, "error": self.error}


class Capture:
    """One sound device, opened once and kept open for a whole recording.

    Opening can be slow (a wireless headset may take ten seconds to wake), so
    open() returns at once and the device warms up in the background; call it
    as soon as an area is chosen. Each Record/Resume starts a Track (a file
    that begins at that moment) and Pause/Stop ends it. Packets are placed by
    their performance-counter time: missing sound becomes silence, and drift
    between the sound card's clock and the PC clock is corrected whenever it
    passes 15 ms.
    """

    TOLERANCE = 0.015

    def __init__(self, kind: str, device_id: str | None):
        self.kind, self.device_id = kind, device_id
        self.error: str | None = None
        self.rate, self.channels, self.block, self.sample_format = 48000, 2, 8, "f32le"
        self.peak = 0.0            # loudest sample since last read (for a level meter)
        self.ready = threading.Event()
        self._closing = threading.Event()
        self._lock = threading.Lock()
        self._track: Track | None = None
        self._thread: threading.Thread | None = None

    # control (from the UI thread)

    def open(self) -> None:
        if self._thread is None:
            self._thread = threading.Thread(target=self._run, name=f"audio-{self.kind}", daemon=True)
            self._thread.start()

    def begin(self, path: Path, start: float) -> Track:
        track = Track(self.kind, path, start)
        with self._lock:
            self._track = track
        return track

    def end(self, track: Track, stop: float) -> None:
        """Finish a track at `stop` and wait (briefly) until its file is complete."""
        track.stop = stop
        if self.error is not None:
            track.error = self.error
            track.done.set()
        elif not self.ready.is_set():
            # still waking up (a wireless headset can take ten seconds): nothing was
            # captured, so the honest track is silence of the right length
            with self._lock:
                track.done.set()
                with open(track.path, "wb") as out:
                    self._pad_to(out, track, stop)
        track.done.wait(3)

    def close(self) -> None:
        self._closing.set()
        if self._thread is not None:
            self._thread.join(3)

    def read_peak(self) -> float:
        value, self.peak = self.peak, 0.0
        return value

    # worker

    def _open_client(self):
        enum = _enumerator()
        loop = self.kind == "system"
        flow = E_RENDER if loop else E_CAPTURE
        device = enum.GetDevice(self.device_id) if self.device_id else enum.GetDefaultAudioEndpoint(flow, E_CONSOLE)
        flags = AUDCLNT_STREAMFLAGS_LOOPBACK if loop else 0
        # Ask for 48 kHz stereo float and let Windows convert: every source then
        # mixes the same way, and some virtual 7.1 headsets refuse loopback in
        # their own 8-channel format.
        client = device.Activate(byref(IAudioClient._iid_), CLSCTX_ALL, None).QueryInterface(IAudioClient)
        try:
            client.Initialize(AUDCLNT_SHAREMODE_SHARED, flags | AUTOCONVERT, 2_000_000, 0,
                              ctypes.cast(ctypes.pointer(STEREO_FLOAT), POINTER(WAVEFORMATEX)), None)
            self.rate, self.channels, self.block, self.sample_format = 48000, 2, 8, "f32le"
        except Exception:
            client = device.Activate(byref(IAudioClient._iid_), CLSCTX_ALL, None).QueryInterface(IAudioClient)
            fmt_ptr = client.GetMixFormat()
            fmt = fmt_ptr.contents
            self.rate, self.channels, self.block = fmt.nSamplesPerSec, fmt.nChannels, fmt.nBlockAlign
            self.sample_format = _ffmpeg_format(fmt)
            client.Initialize(AUDCLNT_SHAREMODE_SHARED, flags, 2_000_000, 0, fmt_ptr, None)  # 200 ms buffer
            ole32.CoTaskMemFree(ctypes.cast(fmt_ptr, c_void_p))
        capture = client.GetService(byref(IAudioCaptureClient._iid_)).QueryInterface(IAudioCaptureClient)
        return client, capture

    def _run(self):
        comtypes.CoInitializeEx(comtypes.COINIT_MULTITHREADED)
        client = capture = None
        try:
            client, capture = self._open_client()
            client.Start()
        except Exception as exc:  # no device, device busy, unplugged...
            self.error = str(exc) or exc.__class__.__name__
            self.ready.set()
            with self._lock:
                if self._track is not None:
                    self._track.error = self.error
                    self._track.done.set()
            comtypes.CoUninitialize()
            return
        self.ready.set()
        recent: list[tuple[float, bytes]] = []   # the last half second, for a track that starts "now"
        out = None
        track: Track | None = None
        try:
            while not self._closing.is_set():
                packets = []
                while capture.GetNextPacketSize():
                    data, frames, flags, _pos, qpc = capture.GetBuffer()
                    if frames:
                        nbytes = frames * self.block
                        chunk = bytes(nbytes) if flags & AUDCLNT_BUFFERFLAGS_SILENT else ctypes.string_at(data, nbytes)
                        packets.append((qpc / 1e7, chunk))
                    capture.ReleaseBuffer(frames)
                with self._lock:
                    current = self._track
                if current is not track:                 # a new track began
                    if out is not None:
                        out.close()
                    track, out = current, None
                    if track is not None and not track.done.is_set():
                        track.rate, track.channels, track.block = self.rate, self.channels, self.block
                        track.sample_format = self.sample_format
                        out = open(track.path, "wb")
                        for t, chunk in recent:
                            self._place(out, track, t, chunk)
                recent = (recent + packets)[-64:]
                if track is not None and out is not None and not track.done.is_set():
                    for t, chunk in packets:
                        self._place(out, track, t, chunk)
                    if not packets:  # a silent loopback device sends nothing: keep up with silence
                        self._pad_to(out, track, time.perf_counter() - 0.25)
                    if track.stop is not None and time.perf_counter() >= track.stop + 0.06:
                        self._pad_to(out, track, track.stop)
                        out.close()
                        out = None
                        track.done.set()
                time.sleep(0.01)
        except Exception as exc:
            self.error = str(exc) or exc.__class__.__name__
        finally:
            if out is not None:
                out.close()
            if track is not None:
                track.done.set()
            try:
                client.Stop()
            except Exception:
                pass
            del capture, client
            comtypes.CoUninitialize()

    def _pad_to(self, out, track: Track, t: float) -> None:
        missing = round((t - track.start) * track.rate) - track.written
        if missing > 0:
            out.write(bytes(missing * track.block))
            track.written += missing

    def _place(self, out, track: Track, t: float, chunk: bytes) -> None:
        block = track.block
        frames = len(chunk) // block
        if track.stop is not None and t >= track.stop:
            return
        at = round((t - track.start) * track.rate)
        if at + frames <= 0:
            return
        if at < 0:  # packet straddles the start: keep its tail
            chunk = chunk[-at * block:]
            at, frames = 0, frames + at
        if track.stop is not None:  # and nothing after the stop
            keep = round((track.stop - track.start) * track.rate) - at
            if keep < frames:
                chunk, frames = chunk[:max(0, keep) * block], max(0, keep)
        drift = at - track.written
        tolerance = int(self.TOLERANCE * track.rate)
        if drift > tolerance:  # a gap (loopback silence, or the device fell behind)
            out.write(bytes(drift * block))
            track.written += drift
        elif drift < -tolerance:  # sound card running ahead of the PC clock: drop the overlap
            skip = min(frames, -drift)
            chunk = chunk[skip * block:]
            frames -= skip
        if frames > 0:
            out.write(chunk)
            track.written += frames
            if track.sample_format == "f32le":
                self._meter(chunk)

    def _meter(self, chunk: bytes) -> None:
        n = len(chunk) // 4
        if not n:
            return
        step = max(1, n // 64)
        arr = (c_float * n).from_buffer_copy(chunk)
        self.peak = max(self.peak, max(abs(arr[i]) for i in range(0, n, step)))
