# Panecord

**Record only the part of the screen you choose.** A small Windows screen recorder: press a key, drag a
rectangle on any monitor, press Record. The video holds exactly that rectangle, pixel for pixel, at a smooth
30 or 60 fps, with your microphone and the PC's sound in sync.

![Recording an area: a thin border marks it, the bar sits outside it](docs/recording.png)

<p align="center"><img src="docs/main.png" width="420" alt="Panecord window"></p>

## How it works

1. **Start** from the shortcut (**Ctrl+Alt+R**), the tray icon, or the Panecord window.
2. **Choose the area.** Every screen freezes and dims. Drag a rectangle on either monitor (a click takes
   the whole screen). **✓** or Enter keeps it, **✗** or Esc lets you choose again.
3. **Record.** A small bar appears just outside the area: Record, Pause, Stop, the timer, microphone and
   PC-sound switches, a cursor highlight and MP4/GIF. A thin border marks the area.
   **The border and the bar never appear in the video.**
4. **Stop** (■ or Ctrl+Alt+R again). A small window opens with **Open**, **Show in folder**, **Copy file**
   (paste it straight into a chat or a folder) and a **quick trim**.

Recordings are saved in `Videos\Panecord`.

| Choose the area | After Stop |
| --- | --- |
| ![Picking an area with the ✓ and ✗ buttons](docs/pick.png) | ![Saved window with trim](docs/done.png) |

## What it does well

- **Pixel-exact.** The area is tracked in physical pixels straight from Windows, so it is exact on every
  monitor at any display scaling. Width and height are kept even (H.264 needs it), and the size you see
  while choosing is the size of the video.
- **Light on the PC.** The picture is grabbed with Desktop Duplication and cropped on the graphics card. On
  NVIDIA cards the frames go straight to NVENC and never touch the processor: recording a full 1920×1200
  screen at 60 fps used about **0.4 % of the CPU** on a Ryzen 7 5700X. AMD (AMF) and Intel (Quick Sync)
  encoders are used when present; otherwise x264 on the CPU, at below-normal priority so the PC stays
  responsive.
- **Sound in sync.** Both the picture and the sound are timed with Windows' performance counter. FFmpeg
  reports the exact moment of the first frame, and each sound packet from WASAPI carries the time of its
  first sample, so the two are lined up when the file is written. Silence from a quiet PC is filled in,
  and sound-card clock drift is corrected.
- **Out of the video, on your screen.** The border and the bar use `WDA_EXCLUDEFROMCAPTURE`, the same
  Windows feature that hides windows from screen sharing, and the border is drawn outside the area anyway.
- **Pause and resume** as often as you like; the parts are joined without re-encoding.
- **MP4 or GIF.** GIFs get a proper palette for clean colours.
- **Colours you saw.** The video is tagged with exactly the colour conversion that was used, so players
  show the screen's real colours.

## Settings

![Settings window](docs/settings.png)

Shortcuts (record/stop and pause), 30 or 60 fps, quality, encoder, MP4 or GIF, mouse pointer on or off,
cursor highlight, microphone and PC-sound devices, the save folder, starting with Windows, and update notices.

## Install

Download `Panecord-Setup-1.0.2.exe` from [Releases](https://github.com/Niro54321/Panecord/releases) and run
it. It installs for your user only (no admin prompt). The installer is not code-signed, so Windows
SmartScreen may warn you: choose **More info → Run anyway**.

Panecord needs **FFmpeg 6 or newer** (for Desktop Duplication). The installer offers to download it with
winget (`Gyan.FFmpeg`). Requirements: Windows 10 2004 or newer (64-bit), Windows 11 recommended.

### Updates

A few seconds after Panecord starts, and every six hours, it asks GitHub whether a newer release is out.
Nothing about you or your recordings is sent. When there is one, a notice appears at the bottom of the
Panecord window with **What's new** and **Update**. Nothing is downloaded until you press Update. Then
Panecord downloads the installer, checks it against the SHA-256 that GitHub lists for it, installs it quietly
and opens again on the new version. You can turn the check off in Settings, or use **Check for updates** in
the tray menu.

## Run from source

```powershell
git clone https://github.com/Niro54321/Panecord
cd Panecord
py -3.14 -m venv .venv
.venv\Scripts\python -m pip install -e .[dev]
.venv\Scripts\python -m panecord
```

Build the installer (needs Inno Setup 6): `.venv\Scripts\python packaging\build.py`. It also runs a
self-test that records a small area for two seconds in the packaged app.

Tests in `tests/`: `measure.py` (pixel check, fps, size and CPU on every monitor, nothing shown),
`live_check.py` (shows a test card for about 15 seconds: A/V offset and proof that the bar and border are
not captured), `render_ui.py` and `docs_images.py` (draw the windows offscreen).

## How it's built

| Part | File |
| --- | --- |
| Choosing the area (frozen screens, ✓/✗) | `panecord/picker.py` |
| Recording, pause/resume, muxing, GIF | `panecord/recorder.py`, `panecord/ffmpeg.py` |
| Microphone and PC-sound capture (WASAPI, loopback) | `panecord/audio.py` |
| Border, control bar, cursor highlight | `panecord/overlay.py` |
| Window after Stop, trim | `panecord/done.py` |
| Monitors, DXGI outputs, capture exclusion | `panecord/winapi.py` |
| Glass windows | `panecord/glass.py`, `panecord/glassui.py` |

Python 3.14 + PySide6, comtypes and Pillow. FFmpeg runs as a separate program.

## License

MIT. See [LICENSE](LICENSE). The installer lists the licences of everything it bundles in
`THIRD-PARTY-NOTICES.txt`.
