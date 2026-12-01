# PyInstaller recipe, run by packaging/build.py. Makes dist/Panecord with
# Panecord.exe and panecord-selftest.exe sharing one _internal folder; the
# self-test checks the build and is left out of the installer.

from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules

ROOT = Path(SPECPATH).parent
BUILD = ROOT / "build"
HIDDEN = collect_submodules("panecord") + collect_submodules("comtypes")
EXCLUDES = ["tkinter", "numpy", "psutil", "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets",
            "PySide6.QtQuick", "PySide6.QtQml", "PySide6.QtPdf", "PySide6.QtSvg"]


def analysis(script):
    return Analysis([str(ROOT / "packaging" / script)], pathex=[str(ROOT)], hiddenimports=HIDDEN,
                    excludes=EXCLUDES, noarchive=False)


app = analysis("launcher.py")
test = analysis("selftest.py")

app_exe = EXE(PYZ(app.pure), app.scripts, [], exclude_binaries=True, name="Panecord",
              icon=str(BUILD / "panecord.ico"), version=str(BUILD / "version.txt"),
              console=False, upx=False)
test_exe = EXE(PYZ(test.pure), test.scripts, [], exclude_binaries=True, name="panecord-selftest",
               icon=str(BUILD / "panecord.ico"), console=True, upx=False)

COLLECT(app_exe, app.binaries, app.datas, test_exe, test.binaries, test.datas, name="Panecord", upx=False)
