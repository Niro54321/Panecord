"""The settings window: shortcuts, video, cursor, sound, folder."""

from __future__ import annotations

import os
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFileDialog, QGridLayout, QHBoxLayout, QLabel,
                               QPushButton, QVBoxLayout, QWidget)

from panecord import audio
from panecord.ffmpeg import ENCODER_NAMES
from panecord.glassui import GlassWindow, heading
from panecord.widgets import segments
from panecord.hotkey import ALONE_OK, MOD_ALT, MOD_CONTROL, MOD_SHIFT, MOD_WIN, hotkey_text
from panecord.settings import Settings, set_start_with_windows, starts_with_windows

MODIFIER_VKS = {0x10, 0x11, 0x12, 0x5B, 0x5C, 0xA0, 0xA1, 0xA2, 0xA3, 0xA4, 0xA5}


class HotkeyButton(QPushButton):
    """Click, then press the new key combination. Esc cancels."""

    captured = Signal(int, int)

    def __init__(self, mods: int, vk: int):
        super().__init__(hotkey_text(mods, vk))
        self.mods, self.vk = mods, vk
        self.setCheckable(True)
        self.setProperty("hotkey", True)
        self.toggled.connect(self._toggled)

    def _toggled(self, on: bool):
        self.setText("Press keys…" if on else hotkey_text(self.mods, self.vk))
        if on:
            self.grabKeyboard()
        else:
            self.releaseKeyboard()

    def show_keys(self, mods: int, vk: int):
        self.mods, self.vk = mods, vk
        self.setText(hotkey_text(mods, vk))

    def keyPressEvent(self, e):
        if not self.isChecked():
            return super().keyPressEvent(e)
        vk = e.nativeVirtualKey()
        if e.key() == Qt.Key.Key_Escape:
            self.setChecked(False)
            return
        if vk in MODIFIER_VKS or not vk:
            return
        m = e.modifiers()
        mods = ((MOD_CONTROL if m & Qt.KeyboardModifier.ControlModifier else 0)
                | (MOD_ALT if m & Qt.KeyboardModifier.AltModifier else 0)
                | (MOD_SHIFT if m & Qt.KeyboardModifier.ShiftModifier else 0)
                | (MOD_WIN if m & Qt.KeyboardModifier.MetaModifier else 0))
        if not mods and vk not in ALONE_OK:
            self.setText("Add Ctrl, Alt or Shift")
            return
        self.setChecked(False)
        self.captured.emit(mods, vk)


class SettingsWindow(GlassWindow):
    changed = Signal()
    hotkey_wanted = Signal(str, int, int)   # name, modifiers, vk; the app answers with hotkey_result()

    def __init__(self, settings: Settings, detected: str):
        super().__init__("Settings")
        self.s = settings
        lay = QVBoxLayout(self.body)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        def card(title: str) -> QGridLayout:
            lay.addWidget(heading(title))
            lay.addSpacing(6)
            box = QWidget()
            box.setProperty("card", True)
            box.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
            grid = QGridLayout(box)
            grid.setContentsMargins(14, 10, 14, 10)
            grid.setHorizontalSpacing(16)
            grid.setVerticalSpacing(8)
            grid.setColumnStretch(1, 1)
            lay.addWidget(box)
            lay.addSpacing(14)
            return grid

        def line(grid: QGridLayout, text: str, widget: QWidget):
            row = grid.rowCount()
            label = QLabel(text)
            label.setProperty("muted", True)
            grid.addWidget(label, row, 0)
            grid.addWidget(widget, row, 1)

        def check(grid: QGridLayout, box: QCheckBox):
            grid.addWidget(box, grid.rowCount(), 0, 1, 2)

        g = card("Shortcuts, from any app")
        self.hk_record = HotkeyButton(settings.record_mods, settings.record_key)
        self.hk_record.captured.connect(lambda m, v: self.hotkey_wanted.emit("record", m, v))
        self.hk_pause = HotkeyButton(settings.pause_mods, settings.pause_key)
        self.hk_pause.captured.connect(lambda m, v: self.hotkey_wanted.emit("pause", m, v))
        line(g, "Choose, record, stop", self.hk_record)
        line(g, "Pause, resume", self.hk_pause)
        self.hk_note = QLabel("")
        self.hk_note.setProperty("faint", True)
        self.hk_note.setWordWrap(True)
        self.hk_note.hide()
        g.addWidget(self.hk_note, g.rowCount(), 1)

        g = card("Video")
        line(g, "Frame rate", segments([("30 fps", 30), ("60 fps", 60)], settings.fps, lambda v: self._set("fps", v)))
        line(g, "Quality", segments([("High", "high"), ("Balanced", "balanced"), ("Small", "small")],
                                    settings.quality, lambda v: self._set("quality", v)))
        line(g, "Save as", segments([("MP4", "mp4"), ("GIF", "gif")], settings.fmt, lambda v: self._set("fmt", v)))
        self.encoder = QComboBox()
        self.encoder.addItem(f"Automatic: {ENCODER_NAMES.get(detected, 'checking…')}", "auto")
        for key, name in ENCODER_NAMES.items():
            self.encoder.addItem(name, key)
        self.encoder.setCurrentIndex(max(0, self.encoder.findData(settings.encoder)))
        self.encoder.currentIndexChanged.connect(lambda _: self._set("encoder", self.encoder.currentData()))
        line(g, "Encoder", self.encoder)

        g = card("Sound")
        self.mic_dev = self._devices("mic", settings.mic_device)
        self.mic_dev.currentIndexChanged.connect(lambda _: self._set("mic_device", self.mic_dev.currentData()))
        line(g, "Microphone", self.mic_dev)
        self.sys_dev = self._devices("system", settings.system_device)
        self.sys_dev.currentIndexChanged.connect(lambda _: self._set("system_device", self.sys_dev.currentData()))
        line(g, "PC sound from", self.sys_dev)
        self.sys_on = QCheckBox("Record PC sound by default")
        self.sys_on.setChecked(settings.system)
        self.sys_on.toggled.connect(lambda v: self._set("system", v))
        check(g, self.sys_on)
        self.mic_on = QCheckBox("Record the microphone by default")
        self.mic_on.setChecked(settings.mic)
        self.mic_on.toggled.connect(lambda v: self._set("mic", v))
        check(g, self.mic_on)

        g = card("Cursor")
        self.draw_mouse = QCheckBox("Show the mouse pointer in the video")
        self.draw_mouse.setChecked(settings.draw_mouse)
        self.draw_mouse.toggled.connect(lambda v: self._set("draw_mouse", v))
        check(g, self.draw_mouse)
        self.highlight = QCheckBox("Highlight the cursor and clicks by default")
        self.highlight.setChecked(settings.highlight)
        self.highlight.toggled.connect(lambda v: self._set("highlight", v))
        check(g, self.highlight)

        g = card("Saving")
        self.folder = QLabel(settings.folder)
        self.folder.setWordWrap(True)
        buttons = QHBoxLayout()
        buttons.setSpacing(6)
        change = QPushButton("Change…")
        change.clicked.connect(self._pick_folder)
        open_btn = QPushButton("Open")
        open_btn.clicked.connect(lambda: (Path(self.s.folder).mkdir(parents=True, exist_ok=True),
                                          os.startfile(self.s.folder)))
        buttons.addWidget(change)
        buttons.addWidget(open_btn)
        row = g.rowCount()
        g.addWidget(self.folder, row, 0)
        g.addLayout(buttons, row, 1, Qt.AlignmentFlag.AlignRight)
        g.setColumnStretch(0, 1)
        g.setColumnStretch(1, 0)
        self.autostart = QCheckBox("Start Panecord with Windows (waits in the tray)")
        self.autostart.setChecked(starts_with_windows())
        self.autostart.toggled.connect(set_start_with_windows)
        check(g, self.autostart)
        self.auto_update = QCheckBox("Update Panecord by itself when a new version is out")
        self.auto_update.setChecked(settings.auto_update)
        self.auto_update.toggled.connect(lambda v: self._set("auto_update", v))
        check(g, self.auto_update)
        lay.addStretch(1)
        self.fit(460)

    def _devices(self, kind: str, current: str) -> QComboBox:
        box = QComboBox()
        default = audio.default_device(kind)
        box.addItem(f"Windows default ({default.name})" if default else "Windows default", "")
        for dev in audio.list_devices(kind):
            box.addItem(dev.name, dev.id)
        box.setCurrentIndex(max(0, box.findData(current)))
        return box

    def _set(self, key: str, value):
        setattr(self.s, key, value)
        self.s.save()
        self.changed.emit()

    def _pick_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "Save recordings in", self.s.folder)
        if folder:
            self.folder.setText(folder)
            self._set("folder", folder)

    def hotkey_result(self, name: str, ok: bool, mods: int, vk: int):
        button = self.hk_record if name == "record" else self.hk_pause
        if ok:
            button.show_keys(mods, vk)
            self.hk_note.setText("")
            self.hk_note.hide()
        else:
            button.show_keys(button.mods, button.vk)
            self.hk_note.setText(f"{hotkey_text(mods, vk)} is taken by another app or Windows. Try another.")
            self.hk_note.show()
            self.fit(460)

    def set_detected(self, detected: str):
        self.encoder.setItemText(0, f"Automatic: {ENCODER_NAMES.get(detected, 'checking…')}")
