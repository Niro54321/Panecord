"""Tells the user when a newer Panecord is out, and updates it when they ask.

A few seconds after start and then every few hours it asks GitHub for the
latest release of Niro54321/Panecord. Nothing about the user or their files is
sent. A newer version shows a notice at the bottom of the Panecord window;
nothing is downloaded or installed until the user presses Update. Then it
downloads the release's installer (checked against the SHA-256 GitHub lists
for it), runs it quietly, and Panecord starts again on the new version.
"""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
import tempfile
import threading
import urllib.request
from pathlib import Path

from PySide6.QtCore import QObject, Signal

from panecord import __version__

REPO = "Niro54321/Panecord"
LATEST = f"https://api.github.com/repos/{REPO}/releases/latest"
HEADERS = {"User-Agent": f"Panecord/{__version__}", "Accept": "application/vnd.github+json"}
CHECK_EVERY_MS = 6 * 60 * 60 * 1000
FIRST_CHECK_MS = 20 * 1000


def version_tuple(text: str) -> tuple[int, ...]:
    return tuple(int(n) for n in re.findall(r"\d+", text)[:3])


def newer(latest: str, current: str = __version__) -> bool:
    return version_tuple(latest) > version_tuple(current)


def fetch_latest(url: str = LATEST, timeout: float = 15) -> dict | None:
    """{version, page, installer, name, sha256} for the latest release, or None."""
    request = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(request, timeout=timeout) as response:
        release = json.loads(response.read())
    asset = next((a for a in release.get("assets", []) if a.get("name", "").lower().endswith(".exe")
                  and "setup" in a["name"].lower()), None)
    if not asset:
        return None
    digest = asset.get("digest") or ""
    return {"version": release.get("tag_name", "").lstrip("v"), "page": release.get("html_url", ""),
            "installer": asset["browser_download_url"], "name": asset["name"],
            "sha256": digest.split(":", 1)[1].lower() if digest.startswith("sha256:") else ""}


def download(release: dict, progress=None) -> Path:
    """The installer in a new temp folder, after its checksum matched.
    progress(fraction) is called while it downloads."""
    if not release["installer"].startswith(f"https://github.com/{REPO}/releases/download/"):
        raise ValueError("unexpected download address")
    if not release["sha256"]:
        raise ValueError("the release lists no checksum for its installer")
    folder = Path(tempfile.mkdtemp(prefix="panecord-update-"))
    target = folder / Path(release["name"]).name
    sha = hashlib.sha256()
    request = urllib.request.Request(release["installer"], headers={"User-Agent": HEADERS["User-Agent"]})
    with urllib.request.urlopen(request, timeout=120) as response, open(target, "wb") as out:
        total = int(response.headers.get("Content-Length") or 0)
        done = 0
        while chunk := response.read(1 << 18):
            sha.update(chunk)
            out.write(chunk)
            done += len(chunk)
            if progress and total:
                progress(done / total)
    if sha.hexdigest() != release["sha256"]:
        target.unlink(missing_ok=True)
        raise ValueError("the download didn't match its checksum")
    return target


def run_installer(path: Path, version: str) -> None:
    """Quiet install over this copy. The installer closes Panecord, keeps the
    tasks chosen last time, and starts it again with --updated."""
    subprocess.Popen([str(path), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/MERGETASKS=!ffmpeg",
                      f"/UPDATEDTO={version}"], close_fds=True)


class Updater(QObject):
    """Checks and downloads in a background thread, reports on the Qt thread."""

    found = Signal(dict)          # a newer release is out
    latest = Signal()             # asked by hand, and this is the newest
    failed = Signal(str, bool)    # text, asked by hand
    progress = Signal(float)      # 0..1 while downloading
    downloaded = Signal(object)   # Path of the checked installer
    download_failed = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.busy = False

    def check(self, by_hand: bool = False) -> None:
        if self.busy:
            return
        self.busy = True

        def work():
            try:
                release = fetch_latest()
            except Exception:
                self.failed.emit("Couldn't reach GitHub to check for updates.", by_hand)
                return
            finally:
                self.busy = False
            if release is None:
                self.failed.emit("Couldn't find the latest release on GitHub.", by_hand)
            elif newer(release["version"]):
                self.found.emit(release)
            elif by_hand:
                self.latest.emit()

        threading.Thread(target=work, daemon=True).start()

    def fetch(self, release: dict) -> None:
        def work():
            try:
                self.downloaded.emit(download(release, self.progress.emit))
            except Exception as e:
                self.download_failed.emit(str(e) or type(e).__name__)

        threading.Thread(target=work, daemon=True).start()
