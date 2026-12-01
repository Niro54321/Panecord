"""Panecord: pick an area of the screen, record only that area.

Start from the tray, the window, or the shortcut (Ctrl+Alt+R). The screens
freeze, you drag a rectangle, ✓ keeps it. A small bar appears outside the
area: Record, Pause, Stop, the timer, the microphone and PC-sound switches,
and a cursor highlight. A thin border marks the area. Neither shows in the
video.
"""

from __future__ import annotations

import ctypes
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QGuiApplication
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication, QHBoxLayout, QLabel, QMenu, QMessageBox, QPushButton, QSystemTrayIcon, \
    QVBoxLayout

from panecord import __version__, ffmpeg as ff
from panecord.done import DoneWindow
from panecord.glassui import GlassWindow
from panecord.hotkey import Hotkeys
from panecord.overlay import AMBER, ControlBar, CursorHighlight, RegionBorder, screen_for
from panecord.picker import Picker
from panecord.recorder import Options, Session
from panecord.settings import APP, Settings
from panecord.settings_ui import SettingsWindow
from panecord.theme import INK, RED, app_icon, tray_icon
from panecord.widgets import FrameArt, shortcut_row
from panecord.winapi import Rect

SERVER = f"{APP}-{os.environ.get('USERNAME', 'user')}"


class MainWindow(GlassWindow):
    WIDTH = 392

    def __init__(self, app: "Panecord"):
        super().__init__("Panecord")
        self.app = app
        self.setWindowIcon(app_icon())
        lay = QVBoxLayout(self.body)
        lay.setContentsMargins(0, 2, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(FrameArt())
        lay.addSpacing(18)
        title = QLabel("Record exactly what you frame.")
        title.setProperty("title", True)
        lay.addWidget(title)
        lay.addSpacing(6)
        sub = QLabel("Drag over any part of either screen. Only that part is recorded; "
                     "the frame and the controls stay out of the video.")
        sub.setProperty("muted", True)
        sub.setWordWrap(True)
        lay.addWidget(sub)
        lay.addSpacing(18)
        self.record = QPushButton("Choose an area")
        self.record.setProperty("record", True)
        self.record.setCursor(Qt.CursorShape.PointingHandCursor)
        self.record.clicked.connect(app.new_recording)
        lay.addWidget(self.record)
        lay.addSpacing(12)
        self.keys_box = QVBoxLayout()
        self.keys_box.setContentsMargins(0, 0, 0, 0)
        lay.addLayout(self.keys_box)
        self.keys = None
        self.problem = QLabel()
        self.problem.setWordWrap(True)
        self.problem.setStyleSheet("color: #F5A524; font-weight: 600;")
        self.problem.hide()
        lay.addSpacing(8)
        lay.addWidget(self.problem)
        self.get_ffmpeg = QPushButton("Get FFmpeg (winget)")
        self.get_ffmpeg.clicked.connect(app.install_ffmpeg)
        self.get_ffmpeg.hide()
        lay.addWidget(self.get_ffmpeg)
        lay.addSpacing(10)
        row = QHBoxLayout()
        row.setSpacing(8)
        folder = QPushButton("Recordings")
        folder.clicked.connect(app.open_folder)
        settings = QPushButton("Settings")
        settings.clicked.connect(app.open_settings)
        version = QLabel(f"v{__version__}")
        version.setProperty("faint", True)
        row.addWidget(folder)
        row.addWidget(settings)
        row.addStretch(1)
        row.addWidget(version)
        lay.addLayout(row)
        self.refresh()

    def refresh(self):
        a = self.app
        if self.keys is not None:
            self.keys_box.removeWidget(self.keys)
            self.keys.deleteLater()
        self.keys = shortcut_row([(a.hotkeys.text("record"), "record / stop"), (a.hotkeys.text("pause"), "pause")])
        self.keys_box.addWidget(self.keys)
        if a.ffmpeg is None and a.ffmpeg_checked:
            self.problem.setText("FFmpeg 6 or newer is needed to record. Install it, then restart Panecord.")
            self.problem.show()
            self.get_ffmpeg.show()
        else:
            self.problem.hide()
            self.get_ffmpeg.hide()
        self.fit(self.WIDTH)

    def closeEvent(self, event):
        event.ignore()
        self.hide()
        self.app.tray_tip()


class Panecord(QObject):
    started = Signal(bool, str)
    finished = Signal(object, str)
    found = Signal()

    def __init__(self, qapp: QApplication, background: bool, updated_to: str = ""):
        super().__init__()
        self.qapp = qapp
        self.s = Settings.load()
        self.ffmpeg: Path | None = None
        self.ffmpeg_checked = False
        self.detected = ""
        self.session: Session | None = None
        self.region: Rect | None = None
        self.shot = None
        self.bar: ControlBar | None = None
        self.border: RegionBorder | None = None
        self.halo = CursorHighlight()
        self.mode = "idle"      # idle, picking, ready, starting, recording, paused, finishing
        self.bar_state = {}
        self.done_windows: list[DoneWindow] = []
        self.settings_win: SettingsWindow | None = None
        self.main_was_visible = False
        self.cancel_armed = 0.0

        self.hotkeys = Hotkeys({"record": self.hotkey_record, "pause": self.hotkey_pause})
        qapp.installNativeEventFilter(self.hotkeys)
        self.hotkeys.set("record", self.s.record_mods, self.s.record_key)
        self.hotkeys.set("pause", self.s.pause_mods, self.s.pause_key)

        self.picker = Picker(self.picked)
        self.started.connect(self._started)
        self.finished.connect(self._finished)
        self.found.connect(self._found)

        self.tick = QTimer(self)
        self.tick.setInterval(200)
        self.tick.timeout.connect(self._tick)

        self.tray = QSystemTrayIcon(tray_icon(), self)
        self.tray.setToolTip("Panecord")
        menu = QMenu()
        self.act_new = QAction("Record an area", menu, triggered=self.new_recording)
        self.act_stop = QAction("Stop recording", menu, triggered=self.stop)
        self.act_stop.setVisible(False)
        menu.addAction(self.act_new)
        menu.addAction(self.act_stop)
        menu.addAction(QAction("Open recordings folder", menu, triggered=self.open_folder))
        menu.addAction(QAction("Settings", menu, triggered=self.open_settings))
        menu.addAction(QAction("Show Panecord", menu, triggered=self.show_main))
        menu.addSeparator()
        self.act_update = QAction("Check for updates", menu, triggered=self.check_updates)
        menu.addAction(self.act_update)
        menu.addAction(QAction("Quit", menu, triggered=self.quit))
        self.menu = menu
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(self._tray_click)
        self.tray.messageClicked.connect(self._message_clicked)
        self.tray.show()
        self.message_page = ""      # a page to open when the last tray message is clicked
        self._start_updates(updated_to)

        self.main = MainWindow(self)
        if not background:
            self.show_main()
        threading.Thread(target=self._find_tools, daemon=True).start()

    # ---------------------------------------------------------- setup

    def _find_tools(self):
        self.ffmpeg = ff.find_ffmpeg(self.s.ffmpeg)
        self.ffmpeg_checked = True
        if self.ffmpeg is not None:
            key = f"{self.ffmpeg}|"
            if self.s.detected.startswith(key):
                self.detected = self.s.detected[len(key):]
            else:
                self.detected = ff.best_encoder(self.ffmpeg)
                self.s.detected = key + self.detected
                self.s.save()
        self.found.emit()

    def _found(self):
        self.main.refresh()
        if self.settings_win:
            self.settings_win.set_detected(self.detected)

    def encoder(self) -> str:
        return (self.detected or "x264") if self.s.encoder == "auto" else self.s.encoder

    def install_ffmpeg(self):
        subprocess.Popen(["cmd.exe", "/k", "winget install --id Gyan.FFmpeg --exact --source winget "
                          "--accept-package-agreements --accept-source-agreements && echo. && "
                          "echo Done. Close this window and restart Panecord."],
                         creationflags=subprocess.CREATE_NEW_CONSOLE)

    # ---------------------------------------------------------- updates

    def _start_updates(self, updated_to: str):
        from panecord import updates

        self.pending_update = None  # (release, installer) waiting for Panecord to be idle
        self.updater = updates.Updater(self)
        self.updater.found.connect(self._update_found)
        self.updater.ready.connect(self._update_ready)
        self.updater.latest.connect(lambda: self._notify(
            "Panecord is up to date", f"You have the latest version ({__version__})."))
        self.updater.failed.connect(self._update_failed)
        self.update_timer = QTimer(self, interval=updates.CHECK_EVERY_MS, timeout=self._auto_check)
        self.update_timer.start()
        self.install_timer = QTimer(self, interval=30 * 1000, timeout=self._install_when_idle)
        QTimer.singleShot(updates.FIRST_CHECK_MS, self._auto_check)
        if updated_to:
            QTimer.singleShot(1500, lambda: self._notify(
                f"Panecord updated to {updated_to}", "Click to see what's new.",
                f"https://github.com/{updates.REPO}/releases/tag/v{updated_to}"))

    def _notify(self, title: str, text: str, page: str = "", warning: bool = False):
        self.message_page = page
        self.tray.showMessage(title, text, QSystemTrayIcon.MessageIcon.Warning if warning else app_icon(), 8000)

    def _message_clicked(self):
        if self.message_page:
            os.startfile(self.message_page)

    def _auto_check(self):
        if self.s.auto_update and self.pending_update is None:
            self.updater.check()

    def check_updates(self):
        if self.pending_update is not None:
            self._install_when_idle(by_hand=True)
        else:
            self.updater.check(by_hand=True)

    def _update_found(self, release: dict):
        self.act_update.setText(f"Downloading Panecord {release['version']}…")
        self.act_update.setEnabled(False)

    def _update_failed(self, text: str, by_hand: bool):
        self.act_update.setText("Check for updates")
        self.act_update.setEnabled(True)
        if by_hand:
            self._notify("Panecord", text, warning=True)

    def _update_ready(self, release: dict, installer):
        self.pending_update = (release, installer)
        self.act_update.setText(f"Install Panecord {release['version']} now")
        self.act_update.setEnabled(True)
        self._install_when_idle()
        if self.pending_update is not None:  # busy: it installs once the recording is over
            self._notify(f"Panecord {release['version']} is ready",
                         "It installs by itself as soon as you're not recording.", release["page"])
            self.install_timer.start()

    def _busy(self) -> bool:
        windows = [self.main, self.settings_win, *self.done_windows]
        return self.mode != "idle" or any(w is not None and w.isVisible() for w in windows)

    def _install_when_idle(self, by_hand: bool = False):
        if self.pending_update is None:
            self.install_timer.stop()
            return
        if self.mode != "idle" or (self._busy() and not by_hand):
            return
        from panecord.updates import run_installer

        release, installer = self.pending_update
        self.install_timer.stop()
        self._notify(f"Updating Panecord to {release['version']}",
                     "Panecord closes for a few seconds and comes back in the tray.")
        run_installer(installer, release["version"])
        QTimer.singleShot(1500, self.quit)  # the installer replaces the files, then starts Panecord again

    # ---------------------------------------------------------- windows

    def show_main(self):
        self.main.refresh()
        if self.main.isVisible():
            self.main.show_glass()
        else:
            self.main.show_centered(QGuiApplication.primaryScreen().availableGeometry())

    def _tray_click(self, reason):
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            if self.mode in ("recording", "paused"):
                return
            self.show_main()

    def tray_tip(self):
        if not self.s.seen_tray_tip:
            self.s.seen_tray_tip = True
            self.s.save()
            self.tray.showMessage("Panecord is still here",
                                  f"Press {self.hotkeys.text('record')} or use the tray icon to record an area.",
                                  app_icon(), 4000)

    def open_folder(self):
        folder = Path(self.s.folder)
        folder.mkdir(parents=True, exist_ok=True)
        os.startfile(folder)

    def open_settings(self):
        if self.settings_win is None:
            self.settings_win = SettingsWindow(self.s, self.detected)
            self.settings_win.changed.connect(self._settings_changed)
            self.settings_win.hotkey_wanted.connect(self._change_hotkey)
            self.settings_win.setWindowIcon(app_icon())
        win = self.settings_win
        if win.isVisible():
            win.show_glass()
        else:
            screen = (QGuiApplication.screenAt(self.bar.geometry().center()) if self.bar else None) or \
                QGuiApplication.primaryScreen()
            win.show_centered(screen.availableGeometry())

    def _settings_changed(self):
        if self.bar and self.mode in ("ready",):
            self.bar_state.update(mic=self.s.mic, system=self.s.system, highlight=self.s.highlight, fmt=self.s.fmt)
            self._set_highlight(self.s.highlight)
            self.bar.relayout()
            self._warm()

    def _change_hotkey(self, name: str, mods: int, vk: int):
        old = (self.s.record_mods, self.s.record_key) if name == "record" else (self.s.pause_mods, self.s.pause_key)
        other = (self.s.pause_mods, self.s.pause_key) if name == "record" else (self.s.record_mods, self.s.record_key)
        ok = (mods, vk) != other and self.hotkeys.set(name, mods, vk)
        if ok:
            if name == "record":
                self.s.record_mods, self.s.record_key = mods, vk
            else:
                self.s.pause_mods, self.s.pause_key = mods, vk
            self.s.save()
        else:
            self.hotkeys.set(name, *old)
        self.settings_win.hotkey_result(name, ok, mods, vk)
        self.main.refresh()

    # ---------------------------------------------------------- the flow

    def hotkey_record(self):
        if self.mode == "idle":
            self.new_recording()
        elif self.mode == "ready":
            self.record()
        elif self.mode in ("recording", "paused"):
            self.stop()

    def hotkey_pause(self):
        if self.mode in ("recording", "paused"):
            self.pause()

    def new_recording(self):
        if self.mode != "idle":
            return
        if self.ffmpeg is None:
            if not self.ffmpeg_checked:
                QTimer.singleShot(300, self.new_recording)
                return
            self.show_main()
            return
        self.main_was_visible = self.main.isVisible()
        self.main.hide()
        if self.settings_win:
            self.settings_win.hide()
        self.mode = "picking"
        QTimer.singleShot(120, self.picker.start)

    def picked(self, rect: Rect | None, screen, shot):
        if rect is None:
            self.mode = "idle"
            if self.region is not None:   # "choose another area" cancelled: keep the old one
                self._show_overlays()
                return
            if self.main_was_visible:
                self.show_main()
            return
        self.region = rect
        self.shot = shot.toImage() if shot is not None else None
        self._show_overlays()

    def _show_overlays(self):
        self.mode = "ready"
        self.bar_state = {"mode": "ready", "mic": self.s.mic, "system": self.s.system,
                          "highlight": self.s.highlight, "fmt": self.s.fmt, "elapsed": 0, "levels": {}}
        self.border = RegionBorder(self.region)
        self.border.set_color(INK)
        self.border.show()
        self.bar = ControlBar(self.region, self.shot, self.bar_state)
        self.bar.clicked.connect(self._bar_clicked)
        self.bar.show_animated()
        self._set_highlight(self.s.highlight)
        self._warm()

    def _warm(self):
        """Have a session ready with its sound devices already opening, so a slow
        (wireless) headset is awake before Record is pressed."""
        if self.region is None or self.ffmpeg is None:
            return
        if self.session is None:
            self.session = Session(self.ffmpeg, self.region, self._options())
        elif self.mode == "ready":
            self.session.opts = self._options()
            self.session.encoder = self.session.opts.encoder
        elif self.mode == "paused":  # the picture settings stay as recorded; only the sound can change
            o, new = self.session.opts, self._options()
            o.mic, o.system, o.mic_device, o.system_device = new.mic, new.system, new.mic_device, new.system_device
        self.session.warm()

    def _drop_session(self):
        s, self.session = self.session, None
        if s is not None:
            threading.Thread(target=s.cleanup, daemon=True).start()

    def _close_overlays(self):
        for w in (self.bar, self.border):
            if w is not None:
                w.close()
                w.deleteLater()
        self.bar = self.border = None
        self.halo.stop()

    def _set_mode(self, mode: str):
        self.mode = mode
        if self.bar:
            self.bar_state["mode"] = mode
            self.bar.relayout()
        if self.border:
            self.border.set_color({"recording": RED, "paused": AMBER}.get(mode, INK))
        live = mode in ("starting", "recording", "paused", "finishing")
        self.act_stop.setVisible(mode in ("recording", "paused"))
        self.act_new.setEnabled(mode == "idle")
        self.tray.setIcon(tray_icon(recording=live))
        self.tray.setToolTip("Panecord: recording" if mode == "recording" else
                             "Panecord: paused" if mode == "paused" else "Panecord")

    def _set_highlight(self, on: bool):
        if on and self.bar is not None:
            self.halo.start()
        else:
            self.halo.stop()

    def _bar_clicked(self, key: str):
        st = self.bar_state
        if key == "record":
            self.record()
        elif key == "pause":
            self.pause()
        elif key == "stop":
            self.stop()
        elif key in ("mic", "system"):
            if self.mode in ("ready", "paused"):
                st[key] = not st[key]
                self.bar.relayout()
                self._warm()
        elif key == "highlight":
            st["highlight"] = not st["highlight"]
            self._set_highlight(st["highlight"])
            self.bar.relayout()
        elif key == "fmt":
            if self.mode != "finishing":
                st["fmt"] = "gif" if st["fmt"] == "mp4" else "mp4"
                if self.session:
                    self.session.opts.fmt = st["fmt"]
                self.bar.relayout()
        elif key == "redo":
            if self.mode == "ready":
                self._close_overlays()
                self._drop_session()
                self.mode = "picking"
                region = self.region
                QTimer.singleShot(120, lambda: self.picker.start(initial=region))
        elif key == "settings":
            self.open_settings()
        elif key == "cancel":
            if self.mode == "ready":
                self._close_overlays()
                self._drop_session()
                self.region = None
                self._set_mode("idle")
            elif self.mode in ("recording", "paused"):
                now = time.monotonic()
                if now - self.cancel_armed < 3:
                    self.discard()
                else:
                    self.cancel_armed = now
                    self.tray.showMessage("Discard this recording?", "Click ✕ again within 3 seconds to throw "
                                          "it away. Use ■ to save it.", app_icon(), 3000)

    def _options(self) -> Options:
        st = self.bar_state
        return Options(fps=self.s.fps, quality=self.s.quality, encoder=self.encoder(), draw_mouse=self.s.draw_mouse,
                       mic=st["mic"], mic_device=self.s.mic_device, system=st["system"],
                       system_device=self.s.system_device, fmt=st["fmt"], folder=Path(self.s.folder))

    def record(self):
        if self.mode == "paused":
            self.pause()
            return
        if self.mode != "ready" or self.region is None:
            return
        self._warm()
        self._set_mode("starting")
        threading.Thread(target=self._start_worker, daemon=True).start()

    def _start_worker(self):
        self.session.start()
        self.started.emit(self.session.state == "recording", self.session.error)

    def _started(self, ok: bool, error: str):
        if self.session is None:
            return
        if ok:
            self._set_mode("recording")
            self.tick.start()
        elif self.session.segments:  # resuming failed: keep what we have
            self._set_mode("paused")
            self._error("Could not resume", error)
        else:
            self.session.cleanup()
            self.session = None
            self._set_mode("ready")
            self._error("Could not start recording", error)

    def pause(self):
        s = self.session
        if s is None:
            return
        if self.mode == "recording":
            s.pause()
            self._set_mode("paused")
        elif self.mode == "paused":
            st = self.bar_state
            s.opts.mic, s.opts.system = st["mic"], st["system"]
            s.state = "paused"
            self._set_mode("starting")
            threading.Thread(target=self._start_worker, daemon=True).start()

    def stop(self):
        if self.mode not in ("recording", "paused") or self.session is None:
            return
        self.tick.stop()
        self._set_mode("finishing")
        self.halo.stop()
        threading.Thread(target=self._stop_worker, daemon=True).start()

    def _stop_worker(self):
        path = self.session.stop()
        self.finished.emit(path, self.session.error)

    def _finished(self, path, error: str):
        session, self.session = self.session, None
        self._close_overlays()
        self._set_mode("idle")
        if path is None:
            self._error("Saving failed", error or "Nothing was recorded.")
            return
        win = DoneWindow(self.ffmpeg, Path(path), trim_encoder="nvenc" if session and session.encoder == "nvenc"
                         else "x264")
        win.setWindowIcon(app_icon())
        self.done_windows = [w for w in self.done_windows if w.isVisible()] + [win]
        screen = screen_for(self.region)[0] if self.region is not None else QGuiApplication.primaryScreen()
        win.show_centered(screen.availableGeometry())
        self.region = None

    def discard(self):
        s, self.session = self.session, None
        self.tick.stop()
        if s:
            threading.Thread(target=s.cancel, daemon=True).start()
        self._close_overlays()
        self.region = None
        self._set_mode("idle")

    def _tick(self):
        s = self.session
        if s is None or self.bar is None:
            return
        self.bar_state["elapsed"] = s.elapsed()
        self.bar_state["levels"] = s.levels()
        if s.broken():
            err = s.segments[-1].error_text()
            s.pause()
            self._set_mode("paused")
            self._error("Recording stopped", "FFmpeg stopped unexpectedly. What was recorded so far is kept; "
                        "press ■ to save it.\n\n" + err)
        self.bar.update()

    def _error(self, title: str, text: str):
        box = QMessageBox(QMessageBox.Icon.Warning, title, text)
        box.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint)
        box.setWindowIcon(app_icon())
        box.exec()

    def quit(self):
        if self.session and self.mode in ("recording", "paused", "starting"):
            self.stop()
            QTimer.singleShot(500, self.quit)
            return
        if self.mode == "finishing":
            QTimer.singleShot(500, self.quit)
            return
        self.hotkeys.unregister_all()
        self.tray.hide()
        self.qapp.quit()

    # ---------------------------------------------------------- other instances

    def handle_message(self, message: str):
        if message == "record":
            self.new_recording()
        elif self.mode == "idle":
            self.show_main()


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv if argv is None else argv)
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Niro54321.Panecord")
    except Exception:
        pass
    QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    qapp = QApplication(argv)
    qapp.setApplicationName(APP)
    qapp.setQuitOnLastWindowClosed(False)
    qapp.setWindowIcon(app_icon())
    message = "record" if "--record" in argv else "show"

    probe = QLocalSocket()
    probe.connectToServer(SERVER)
    if probe.waitForConnected(300):
        probe.write(message.encode())
        probe.flush()
        probe.waitForBytesWritten(500)
        return 0
    QLocalServer.removeServer(SERVER)
    server = QLocalServer()
    server.listen(SERVER)

    updated_to = argv[argv.index("--updated") + 1] if "--updated" in argv[:-1] else ""
    app = Panecord(qapp, background="--background" in argv, updated_to=updated_to)

    def incoming():
        sock = server.nextPendingConnection()
        if sock is None:
            return
        sock.waitForReadyRead(500)
        app.handle_message(bytes(sock.readAll()).decode(errors="ignore"))
        sock.disconnectFromServer()

    server.newConnection.connect(incoming)
    if "--record" in argv:
        QTimer.singleShot(400, app.new_recording)
    return qapp.exec()


if __name__ == "__main__":
    raise SystemExit(main())
