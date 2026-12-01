"""Global shortcuts through Windows' RegisterHotKey, delivered on the UI thread."""

from __future__ import annotations

import ctypes
from ctypes import wintypes

from PySide6.QtCore import QAbstractNativeEventFilter, QTimer

user32 = ctypes.WinDLL("user32", use_last_error=True)
WM_HOTKEY = 0x0312
MOD_ALT, MOD_CONTROL, MOD_SHIFT, MOD_WIN, MOD_NOREPEAT = 0x1, 0x2, 0x4, 0x8, 0x4000
VK_SNAPSHOT = 0x2C

KEY_NAMES = {0x08: "Backspace", 0x09: "Tab", 0x0D: "Enter", 0x13: "Pause", 0x14: "Caps Lock", 0x1B: "Esc",
             0x20: "Space", 0x21: "Page Up", 0x22: "Page Down", 0x23: "End", 0x24: "Home", 0x25: "Left",
             0x26: "Up", 0x27: "Right", 0x28: "Down", VK_SNAPSHOT: "Print Screen", 0x2D: "Insert",
             0x2E: "Delete", 0x6A: "Num *", 0x6B: "Num +", 0x6D: "Num -", 0x6E: "Num .", 0x6F: "Num /",
             0x91: "Scroll Lock"}
# Keys that are fine on their own; anything else needs Ctrl, Alt, Shift or Win
# or it would stop working for typing.
ALONE_OK = {0x13, VK_SNAPSHOT, 0x2D, 0x91, *range(0x70, 0x88)}


def key_name(vk: int) -> str:
    if vk in KEY_NAMES:
        return KEY_NAMES[vk]
    if 0x30 <= vk <= 0x39 or 0x41 <= vk <= 0x5A:
        return chr(vk)
    if 0x60 <= vk <= 0x69:
        return f"Num {vk - 0x60}"
    if 0x70 <= vk <= 0x87:
        return f"F{vk - 0x6F}"
    char = user32.MapVirtualKeyW(vk, 2) & 0xFFFF
    return chr(char).upper() if char else f"Key {vk}"


def hotkey_text(modifiers: int, vk: int) -> str:
    mods = [name for flag, name in ((MOD_CONTROL, "Ctrl"), (MOD_ALT, "Alt"), (MOD_SHIFT, "Shift"),
                                    (MOD_WIN, "Win")) if modifiers & flag]
    return "+".join(mods + [key_name(vk)]) if vk else "None"


class Hotkeys(QAbstractNativeEventFilter):
    """Several named shortcuts. `actions` maps a name to a function."""

    BASE = 0x5043  # "PC"

    def __init__(self, actions: dict):
        super().__init__()
        self.actions = actions
        self.ids = {name: self.BASE + i for i, name in enumerate(actions)}
        self.keys: dict[str, tuple[int, int]] = {}

    def set(self, name: str, modifiers: int, vk: int) -> bool:
        """Register (or change) one shortcut; False if Windows refuses it (taken by another app)."""
        hid = self.ids[name]
        if name in self.keys:
            user32.UnregisterHotKey(None, hid)
            del self.keys[name]
        if not vk:
            return True
        if user32.RegisterHotKey(None, hid, modifiers | MOD_NOREPEAT, vk):
            self.keys[name] = (modifiers, vk)
            return True
        return False

    def text(self, name: str) -> str:
        mods, vk = self.keys.get(name, (0, 0))
        return hotkey_text(mods, vk)

    def unregister_all(self) -> None:
        for name in list(self.keys):
            user32.UnregisterHotKey(None, self.ids[name])
        self.keys.clear()

    def nativeEventFilter(self, event_type, message):
        if bytes(event_type) == b"windows_generic_MSG":
            msg = wintypes.MSG.from_address(int(message))
            if msg.message == WM_HOTKEY:
                for name, hid in self.ids.items():
                    if msg.wParam == hid:
                        QTimer.singleShot(0, self.actions[name])
                        return True, 0
        return False, 0
