"""Small Win32 helpers: monitors in physical pixels, which DXGI output shows a
monitor, keeping our own windows out of screen captures, and the cursor."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
from dataclasses import dataclass

user32 = ctypes.WinDLL("user32", use_last_error=True)
dxgi = ctypes.WinDLL("dxgi")

WDA_NONE, WDA_EXCLUDEFROMCAPTURE = 0x0, 0x11
MONITOR_DEFAULTTONEAREST = 2


class MONITORINFOEXW(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT), ("rcWork", wintypes.RECT),
                ("dwFlags", wintypes.DWORD), ("szDevice", wintypes.WCHAR * 32)]


MonitorEnumProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HMONITOR, wintypes.HDC,
                                     ctypes.POINTER(wintypes.RECT), wintypes.LPARAM)

for _f, _args, _res in [
    (user32.EnumDisplayMonitors, [wintypes.HDC, ctypes.c_void_p, MonitorEnumProc, wintypes.LPARAM], wintypes.BOOL),
    (user32.GetMonitorInfoW, [wintypes.HMONITOR, ctypes.POINTER(MONITORINFOEXW)], wintypes.BOOL),
    (user32.MonitorFromWindow, [wintypes.HWND, wintypes.DWORD], wintypes.HMONITOR),
    (user32.MonitorFromPoint, [wintypes.POINT, wintypes.DWORD], wintypes.HMONITOR),
    (user32.GetWindowRect, [wintypes.HWND, ctypes.POINTER(wintypes.RECT)], wintypes.BOOL),
    (user32.SetWindowDisplayAffinity, [wintypes.HWND, wintypes.DWORD], wintypes.BOOL),
    (user32.GetWindowDisplayAffinity, [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)], wintypes.BOOL),
    (user32.GetCursorPos, [ctypes.POINTER(wintypes.POINT)], wintypes.BOOL),
    (user32.GetAsyncKeyState, [ctypes.c_int], ctypes.c_short),
    (user32.GetSystemMetrics, [ctypes.c_int], ctypes.c_int),
]:
    _f.argtypes, _f.restype = _args, _res


@dataclass(frozen=True)
class Rect:
    """A rectangle on the desktop in physical pixels."""
    x: int
    y: int
    w: int
    h: int

    @property
    def right(self) -> int:
        return self.x + self.w

    @property
    def bottom(self) -> int:
        return self.y + self.h

    def contains(self, other: "Rect") -> bool:
        return (self.x <= other.x and self.y <= other.y and other.right <= self.right
                and other.bottom <= self.bottom)

    def text(self) -> str:
        return f"{self.w} × {self.h}"


@dataclass(frozen=True)
class Monitor:
    rect: Rect
    device: str      # \\.\DISPLAY1
    handle: int


def monitors() -> list[Monitor]:
    found: list[Monitor] = []

    def callback(hmon, _hdc, _rect, _data):
        info = MONITORINFOEXW()
        info.cbSize = ctypes.sizeof(MONITORINFOEXW)
        if user32.GetMonitorInfoW(hmon, ctypes.byref(info)):
            r = info.rcMonitor
            found.append(Monitor(Rect(r.left, r.top, r.right - r.left, r.bottom - r.top), info.szDevice,
                                 int(hmon)))
        return True

    user32.EnumDisplayMonitors(None, None, MonitorEnumProc(callback), 0)
    return found


def window_rect(hwnd: int) -> Rect:
    r = wintypes.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(r))
    return Rect(r.left, r.top, r.right - r.left, r.bottom - r.top)


def monitor_of_window(hwnd: int) -> Monitor | None:
    hmon = user32.MonitorFromWindow(hwnd, MONITOR_DEFAULTTONEAREST)
    return next((m for m in monitors() if m.handle == int(hmon or 0)), None)


def monitor_at(x: int, y: int) -> Monitor | None:
    hmon = user32.MonitorFromPoint(wintypes.POINT(x, y), MONITOR_DEFAULTTONEAREST)
    return next((m for m in monitors() if m.handle == int(hmon or 0)), None)


def cursor_pos() -> tuple[int, int]:
    p = wintypes.POINT()
    user32.GetCursorPos(ctypes.byref(p))
    return p.x, p.y


def mouse_down() -> bool:
    """Either main mouse button is held (buttons swapped or not)."""
    return bool(user32.GetAsyncKeyState(0x01) & 0x8000 or user32.GetAsyncKeyState(0x02) & 0x8000)


def exclude_from_capture(hwnd: int, exclude: bool = True) -> bool:
    """Keep a window out of every screen capture (Desktop Duplication, Windows
    Graphics Capture, BitBlt). It stays visible on the monitor. Windows 10 2004+."""
    return bool(user32.SetWindowDisplayAffinity(hwnd, WDA_EXCLUDEFROMCAPTURE if exclude else WDA_NONE))


def is_excluded(hwnd: int) -> bool:
    value = wintypes.DWORD()
    return bool(user32.GetWindowDisplayAffinity(hwnd, ctypes.byref(value))) and value.value == WDA_EXCLUDEFROMCAPTURE


# ------------------------------------------------------------------ DXGI outputs
# FFmpeg's ddagrab captures "output N of adapter A". These walk the same lists
# through raw COM vtables, so a monitor can be matched to its output by position.

class DXGI_OUTPUT_DESC(ctypes.Structure):
    _fields_ = [("DeviceName", wintypes.WCHAR * 32), ("DesktopCoordinates", wintypes.RECT),
                ("AttachedToDesktop", wintypes.BOOL), ("Rotation", ctypes.c_uint), ("Monitor", wintypes.HMONITOR)]


class _GUID(ctypes.Structure):
    _fields_ = [("Data1", ctypes.c_uint32), ("Data2", ctypes.c_uint16), ("Data3", ctypes.c_uint16),
                ("Data4", ctypes.c_ubyte * 8)]


IID_IDXGIFactory1 = _GUID(0x770AAE78, 0xF26F, 0x4DBA, (ctypes.c_ubyte * 8)(0xA8, 0x29, 0x25, 0x3C, 0x83, 0xD1, 0xB3, 0x87))


def _method(obj: ctypes.c_void_p, index: int, restype, *argtypes):
    vtable = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    return ctypes.WINFUNCTYPE(restype, ctypes.c_void_p, *argtypes)(vtable[index])


def _release(obj: ctypes.c_void_p) -> None:
    if obj:
        _method(obj, 2, ctypes.c_ulong)(obj)


@dataclass(frozen=True)
class Output:
    adapter: int
    index: int
    rect: Rect
    device: str


def dxgi_outputs() -> list[Output]:
    outputs: list[Output] = []
    factory = ctypes.c_void_p()
    dxgi.CreateDXGIFactory1.argtypes = [ctypes.POINTER(_GUID), ctypes.POINTER(ctypes.c_void_p)]
    if dxgi.CreateDXGIFactory1(ctypes.byref(IID_IDXGIFactory1), ctypes.byref(factory)) != 0:
        return outputs
    try:
        a = 0
        while True:
            adapter = ctypes.c_void_p()
            # IDXGIFactory1::EnumAdapters1 is vtable slot 12
            if _method(factory, 12, ctypes.c_long, ctypes.c_uint, ctypes.POINTER(ctypes.c_void_p))(
                    factory, a, ctypes.byref(adapter)) != 0:
                break
            try:
                o = 0
                while True:
                    output = ctypes.c_void_p()
                    # IDXGIAdapter::EnumOutputs is slot 7
                    if _method(adapter, 7, ctypes.c_long, ctypes.c_uint, ctypes.POINTER(ctypes.c_void_p))(
                            adapter, o, ctypes.byref(output)) != 0:
                        break
                    desc = DXGI_OUTPUT_DESC()
                    # IDXGIOutput::GetDesc is slot 7
                    _method(output, 7, ctypes.c_long, ctypes.POINTER(DXGI_OUTPUT_DESC))(output, ctypes.byref(desc))
                    r = desc.DesktopCoordinates
                    outputs.append(Output(a, o, Rect(r.left, r.top, r.right - r.left, r.bottom - r.top),
                                          desc.DeviceName))
                    _release(output)
                    o += 1
            finally:
                _release(adapter)
            a += 1
    finally:
        _release(factory)
    return outputs


def output_for(rect: Rect) -> Output | None:
    """The DXGI output whose monitor holds this physical rectangle."""
    for out in dxgi_outputs():
        if out.rect.contains(rect):
            return out
    return None
