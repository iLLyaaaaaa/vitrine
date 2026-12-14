# Vitrine

English | [中文](README.zh-CN.md)

Rest the mouse on a desktop icon and it rises from its place as a real-time 3D object. Move away and it settles back.

Vitrine runs in the tray. It only handles icons on the Windows desktop (files, folders and shortcuts), not the taskbar or the Start menu.

## Display styles

| Style | What you see |
|---|---|
| Gem Stand | The icon becomes a thick acrylic badge with a metal bevel, turning on a glowing stand with light beams, ripples and sparkles. |
| Prism Gem | The same badge on a faceted stand that takes its colours from the icon. |
| Orbit | Two tilted orbits with planets, a small sun, star dust and a nebula behind the icon. |
| Magic Circle | A purple circle lights up under the icon, then gold runes and geometry unfold. |
| Crystal Ball | The icon floats inside a solid glass ball on a brass stand, with refracted aurora light. |
| Card Draw | A card rises face down, charges up and flips. Each show rolls a rarity: SR, SSR, UR or SP. |
| Hologram | A projector prints the icon from the bottom up, with a scan edge and one short glitch. |
| Random | Picks from a pool of styles you choose, never the same one twice in a row. |

Folders, documents and shortcuts to them have their file name printed on the object, so look-alike icons can be told apart. Photos and videos with their own thumbnails do not need it.

## Features

- Effect strength and size are remembered separately for each style.
- File names: show or hide them, choose small / normal / large text, and optionally always put them on a plate.
- Interface in Chinese or English, or following the system language.
- Hover delay 0.3 to 1.5 s, 30 or 60 fps, Start with Windows, pause from the tray.
- Pressing any mouse button retracts the object at once, so clicks, drags and right-click menus are never blocked. The window lets all clicks through and never takes focus.
- Nothing shows while a full-screen game, video or presentation is running.
- If OpenGL 3.3 is not available, Vitrine falls back to a simple 2D effect (an enlarged icon with a glow).
- Idle CPU is about 0%. Rendering only runs while something is showing.

## Requirements

- Windows 10 or 11, 64-bit
- A graphics card with OpenGL 3.3
- To run from source: Python 3.10 or later

## Run from source

```powershell
git clone <this repository>
cd vitrine
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
.\.venv\Scripts\python main.py
```

Vitrine starts in the tray. Double-click the tray icon, or right-click it and choose Settings, to change the style and other options. Settings take effect at once and are saved automatically.

Command-line options apply to this run only and do not change the saved settings. They take effect when Vitrine is not already running:

```powershell
.\.venv\Scripts\python main.py --style card      # gem, prism, orbit, magic, crystal, card, holo or random
.\.venv\Scripts\python main.py --fx 50           # effect strength 0-100
.\.venv\Scripts\python main.py --size large      # small, medium or large
.\.venv\Scripts\python main.py --dwell 800       # hover delay in ms (300-1500)
.\.venv\Scripts\python main.py --fps 30          # 30 or 60
.\.venv\Scripts\python main.py --settings        # open the settings window (also in a running copy)
.\.venv\Scripts\python main.py --quit            # end the running Vitrine
.\.venv\Scripts\python main.py --no-gl           # use the 2D fallback
```

Only one copy runs at a time. Starting it again opens the settings window of the running copy.

## Build an executable

```powershell
.\.venv\Scripts\python tools\build.py
```

This builds `dist\Vitrine\Vitrine.exe` with PyInstaller and checks the result. To use it on another computer, copy the whole `dist\Vitrine` folder; Python is not needed there. The build tools are pinned in `requirements-build.txt` and are installed by the script when missing.

## Tests

```powershell
.\.venv\Scripts\python -m pytest -q
```

Some tests render with OpenGL, so they need a working graphics driver.

## Settings, logs and privacy

- Settings: `%APPDATA%\Vitrine\config.json`
- Logs: `%APPDATA%\Vitrine\logs\`
- Start with Windows writes one value under `HKCU\Software\Microsoft\Windows\CurrentVersion\Run`; turning it off removes it. No administrator rights are needed.

Vitrine makes no network connections. It reads desktop icon names and positions through Windows UI Automation and gets icons through the Windows Shell. It does not read other programs' memory or install global hooks.

## How it works

1. A 50 ms timer reads the cursor position. When the cursor rests on the desktop icon list, UI Automation gives the icon's name and rectangle.
2. The icon is fetched at 256 px through the Windows Shell, cropped, and turned into a rounded box or a distance field that follows its outline.
3. Each style is ray-marched and composited in OpenGL off screen, read back, and drawn in a transparent, click-through, always-on-top window over the icon.

Source layout: `main.py` (entry point), `vitrine/` (app, hover detection, icon pipeline, settings, tray), `vitrine/renderer/` (scenes, timelines and GLSL shaders), `tools/` (build and diagnostic scripts), `tests/`.

## Third-party software

Vitrine uses these libraries. A built executable includes them, under their own licenses:

| Library | License |
|---|---|
| [PySide6](https://doc.qt.io/qtforpython-6/) (Qt for Python) | LGPL-3.0 (or GPL-2.0 / GPL-3.0) |
| [opencv-python-headless](https://github.com/opencv/opencv-python) | Apache-2.0 |
| [NumPy](https://numpy.org/) | BSD-3-Clause |
| [comtypes](https://github.com/enthought/comtypes) | MIT |
| [pywin32](https://github.com/mhammond/pywin32) | PSF |
| [Pillow](https://python-pillow.org/) | MIT-CMU |
| [imageio](https://imageio.readthedocs.io/) | BSD-2-Clause |

Building uses [PyInstaller](https://pyinstaller.org/) (GPL-2.0 with an exception that allows distributing the built program), and tests use [pytest](https://pytest.org/) (MIT). Text is drawn with fonts already installed in Windows (Segoe UI, Microsoft YaHei); no font files are included.

## License

Vitrine is released under the [MIT License](LICENSE). The third-party libraries above keep their own licenses.
