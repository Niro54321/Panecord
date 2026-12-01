"""Builds the Windows installer.

    .venv\\Scripts\\python.exe packaging\\build.py [--skip-test]

1. icon, version info and third-party notices into build/
2. PyInstaller: dist/Panecord (the app, plus a self-test exe)
3. the self-test: records a small area for two seconds (nothing shows on screen)
4. Inno Setup: dist/Panecord-Setup-<version>.exe

Needs PyInstaller in the venv and Inno Setup 6 (winget install JRSoftware.InnoSetup).
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from importlib import metadata
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BUILD, DIST = ROOT / "build", ROOT / "dist"
sys.path.insert(0, str(ROOT))

from panecord import __version__  # noqa: E402

_KEEP: list = []
SHIPPED = {"pyside6-essentials", "shiboken6", "pillow", "comtypes"}


def step(text: str) -> None:
    print(f"\n== {text}", flush=True)


def prepare() -> None:
    from PySide6.QtGui import QGuiApplication

    from panecord.theme import save_ico

    BUILD.mkdir(exist_ok=True)
    _KEEP.append(QGuiApplication.instance() or QGuiApplication(["build"]))  # icons need Qt
    save_ico(BUILD / "panecord.ico")
    nums = ", ".join((__version__.split(".") + ["0"] * 4)[:4])
    (BUILD / "version.txt").write_text(f"""VSVersionInfo(
  ffi=FixedFileInfo(filevers=({nums}), prodvers=({nums})),
  kids=[StringFileInfo([StringTable('040904B0', [
    StringStruct('CompanyName', 'Niro54321'),
    StringStruct('FileDescription', 'Panecord'),
    StringStruct('FileVersion', '{__version__}'),
    StringStruct('LegalCopyright', 'MIT License'),
    StringStruct('ProductName', 'Panecord'),
    StringStruct('ProductVersion', '{__version__}')])]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])])
""", encoding="utf-8")


def notices(target: Path) -> None:
    """THIRD-PARTY-NOTICES.txt and every bundled package's own licence files."""
    licenses = target / "licenses"
    shutil.rmtree(licenses, ignore_errors=True)
    lines = ["Panecord is MIT licensed (see LICENSE.txt). The installer also contains the",
             "open-source software below, each under its own licence; the full texts are",
             "in the licenses folder next to this file.", "",
             f"Python {sys.version.split()[0]}  PSF-2.0  https://www.python.org/"]
    python_license = Path(sys.base_prefix) / "LICENSE.txt"
    if python_license.is_file():
        (licenses / "Python").mkdir(parents=True, exist_ok=True)
        shutil.copy2(python_license, licenses / "Python" / "LICENSE.txt")
    for dist in sorted(metadata.distributions(), key=lambda d: d.metadata["Name"].lower()):
        name = dist.metadata["Name"]
        if name.lower() not in SHIPPED:
            continue
        licence = dist.metadata.get("License-Expression") or next(
            (c.split("::")[-1].strip() for c in dist.metadata.get_all("Classifier") or [] if c.startswith("License ::")),
            (dist.metadata.get("License") or "see licence file").splitlines()[0][:60])
        url = next((u.split(",", 1)[-1].strip() for u in dist.metadata.get_all("Project-URL") or []
                    if u.lower().startswith(("source", "repository", "homepage", "code"))),
                   dist.metadata.get("Home-page") or "")
        lines.append(f"{name} {dist.version}  {licence}  {url}".rstrip())
        for f in dist.files or []:
            if any(part.lower().startswith(("license", "licence", "copying", "notice", "authors"))
                   for part in Path(f).parts[-1:]) or "licenses" in Path(f).parts:
                src = Path(dist.locate_file(f))
                if src.is_file():
                    dest = licenses / name / Path(f).name
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(src, dest)
    lines += ["",
              "- Qt 6 (inside PySide6), LGPL-3.0; source: https://download.qt.io/official_releases/qt/",
              "",
              "FFmpeg is not included. The installer can download it for you with winget",
              "(Gyan.FFmpeg); it runs as a separate program under its own licence."]
    (target / "THIRD-PARTY-NOTICES.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")


def pyinstaller() -> Path:
    shutil.rmtree(DIST / "Panecord", ignore_errors=True)
    subprocess.run([sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean",
                    "--distpath", str(DIST), "--workpath", str(BUILD / "pyinstaller"),
                    str(ROOT / "packaging" / "panecord.spec")], check=True)
    out = DIST / "Panecord"
    shutil.copy2(ROOT / "LICENSE", out / "LICENSE.txt")
    notices(out)
    return out


def selftest(out: Path) -> None:
    work = Path(tempfile.mkdtemp(prefix="panecord-selftest-"))
    subprocess.run([str(out / "panecord-selftest.exe"), str(work)], check=True)
    shutil.rmtree(work, ignore_errors=True)


def inno() -> Path:
    candidates = [Path(os.environ.get("LOCALAPPDATA", "")) / "Programs/Inno Setup 6/ISCC.exe",
                  Path(os.environ.get("ProgramFiles(x86)", "")) / "Inno Setup 6/ISCC.exe",
                  Path(os.environ.get("ProgramFiles", "")) / "Inno Setup 6/ISCC.exe"]
    iscc = next((c for c in candidates if c.is_file()), None) or shutil.which("ISCC")
    if not iscc:
        sys.exit("Inno Setup 6 not found: winget install JRSoftware.InnoSetup")
    subprocess.run([str(iscc), f"/DAppVersion={__version__}", str(ROOT / "packaging" / "panecord.iss")],
                   check=True)
    return DIST / f"Panecord-Setup-{__version__}.exe"


def main() -> None:
    step(f"Panecord {__version__}: icon and version info")
    prepare()
    step("PyInstaller")
    out = pyinstaller()
    if "--skip-test" not in sys.argv:
        step("Self-test in the packaged app")
        selftest(out)
    step("Inno Setup")
    setup = inno()
    print(f"\nDone: {setup} ({setup.stat().st_size / 1e6:.0f} MB)")


if __name__ == "__main__":
    main()
