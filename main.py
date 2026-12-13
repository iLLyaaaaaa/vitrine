"""Vitrine entry point.

Hover a desktop icon and it pops up in 3D: the gem stand, the card draw or
the hologram (or a random one each time). Lives in the tray: pause/resume,
style, settings, quit. Settings are saved in %APPDATA%\\Vitrine\\config.json,
the log in %APPDATA%\\Vitrine\\logs\\vitrine.log.

    .venv\\Scripts\\python main.py                 # run with the saved settings
    .venv\\Scripts\\python main.py --settings      # ... and open the settings window
    .venv\\Scripts\\python main.py --quit          # end the running Vitrine
    .venv\\Scripts\\python main.py --style holo --fx 50   # override settings for this run only (never saved)
    .venv\\Scripts\\python main.py --debug         # the S1 debug box instead of the 3D stage

Only one Vitrine runs at a time: starting it again opens the settings of the
running one. Quit from the tray menu (or Ctrl+C in the console).
"""
from __future__ import annotations

import argparse
import logging
import logging.handlers
import signal
import sys
import time

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

from vitrine import autostart
from vitrine import config as C
from vitrine.instance import SingleInstance, send

LOG_BYTES, LOG_BACKUPS = 1_000_000, 3


def setup_logging(t0: float) -> None:
    class _Fmt(logging.Formatter):
        def format(self, record: logging.LogRecord) -> str:
            text = f"[{time.monotonic() - t0:8.2f}] {record.levelname.lower():5s} {record.getMessage()}"
            if record.exc_info:
                text += "\n" + self.formatException(record.exc_info)
            return text

    handlers: list[logging.Handler] = []
    if sys.stdout is not None:            # pythonw (autostart) has no console
        if not sys.stdout.isatty():
            sys.stdout.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
        sh = logging.StreamHandler(sys.stdout)
        sh.setFormatter(_Fmt())
        handlers.append(sh)
    try:
        C.log_dir().mkdir(parents=True, exist_ok=True)
        fh = logging.handlers.RotatingFileHandler(C.log_dir() / "vitrine.log", maxBytes=LOG_BYTES,
                                                  backupCount=LOG_BACKUPS, encoding="utf-8")
        fh.setFormatter(logging.Formatter("%(asctime)s %(levelname)-5s %(name)s: %(message)s"))
        handlers.append(fh)
    except OSError:
        pass
    logging.basicConfig(level=logging.INFO, handlers=handlers, force=True)
    logging.getLogger("comtypes").setLevel(logging.WARNING)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Vitrine: desktop icons in 3D on hover")
    ap.add_argument("--style", choices=C.STYLE_CHOICES, help="display style (overrides the saved one)")
    ap.add_argument("--fx", type=int, help="effect strength 0-100 %%")
    ap.add_argument("--dwell", type=int, help="ms to rest on an icon (300-1500)")
    ap.add_argument("--size", choices=C.SIZES)
    ap.add_argument("--fps", type=int, choices=C.FPS_CHOICES)
    ap.add_argument("--settings", action="store_true", help="open the settings window")
    ap.add_argument("--quit", action="store_true", help="end the running Vitrine and exit")
    ap.add_argument("--debug", action="store_true", help="show the S1 debug box instead of the 3D stage")
    ap.add_argument("--cpu", action="store_true", help="log process CPU every 5 s")
    args = ap.parse_args(argv)

    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    app.setApplicationName("Vitrine")

    # ---- single instance: a second start talks to the first and leaves
    inst = SingleInstance()
    if not inst.acquire():
        cmd = "quit" if args.quit else "settings"
        ok = False
        for _ in range(10):          # the first one may still be starting
            if send(cmd, inst.name):
                ok = True
                break
            time.sleep(0.2)
        if sys.stdout is not None:
            print(f"Vitrine is already running: sent {cmd!r}" if ok else "Vitrine is already running")
        return 0
    if args.quit:
        inst.release()
        if sys.stdout is not None:
            print("Vitrine is not running")
        return 0

    t0 = time.monotonic()
    setup_logging(t0)
    log = logging.getLogger("vitrine")
    signal.signal(signal.SIGINT, lambda *_: app.quit())
    keepalive = QTimer()          # lets Python see Ctrl+C while Qt's loop runs
    keepalive.timeout.connect(lambda: None)
    keepalive.start(250)

    from vitrine import brand
    from vitrine.app import AppController
    from vitrine.hover import HoverController
    from vitrine.icons import IconLibrary
    from vitrine.overlay import CpuMeter, DebugBox
    from vitrine.settings_ui import SettingsWindow
    from vitrine.tray import Tray

    app.setWindowIcon(brand.app_icon())
    cfg = C.load()
    overrides = {k: v for k, v in (("style", args.style), ("fx", args.fx), ("dwell_ms", args.dwell),
                                   ("size", args.size), ("fps", args.fps)) if v is not None}
    saved, cfg = cfg, cfg.with_(**overrides)     # overrides are for this run only
    log.info("settings %s from %s%s", cfg, C.config_path(),
             f" (command line, this run only: {overrides})" if overrides else "")
    try:
        if autostart.refresh():
            log.info("autostart pointed at another copy: now %s", autostart.command())
    except OSError:
        log.exception("autostart check failed")

    stage = box = None
    if not args.debug:
        try:
            from vitrine.stage import GemStage
            first = cfg.style if cfg.style != "random" else "gem"
            stage = GemStage(IconLibrary(), fx=cfg.fx / 100, fps=cfg.fps, style=first)
            log.info("stage ready: %s", stage.glw.info())
        except Exception:
            logging.exception("GL init failed, falling back to the debug box")
            stage = None
    if stage is None:
        box = DebugBox()

    hover = HoverController(dwell_ms=cfg.dwell_ms)
    ctl = AppController(saved, hover, stage=stage, box=box, overrides=overrides)
    settings = SettingsWindow(ctl, stage)
    tray = Tray(ctl)
    tray.settings_requested.connect(settings.open)
    tray.quit_requested.connect(app.quit)

    def on_command(cmd: str) -> None:
        if cmd == "quit":
            app.quit()
        else:
            settings.open()
    inst.command.connect(on_command)

    hover.start()
    tray.show()
    if args.settings:
        settings.open()

    if args.cpu:
        meter = CpuMeter()
        cpu_timer = QTimer()
        cpu_timer.timeout.connect(lambda: log.info("cpu   %.2f%% of machine (%.1f%% of one core)"
                                                   % meter.sample()[::-1]))
        cpu_timer.start(5000)

    log.info("running: %s, %s. Quit from the tray menu%s.", cfg,
             f"{stage.glw.info()}" if stage else "debug box", " or Ctrl+C" if sys.stdout is not None else "")
    code = app.exec()
    log.info("quitting")
    tray.hide()
    settings.shutdown()
    ctl.close()
    inst.release()
    logging.shutdown()
    return code


if __name__ == "__main__":
    raise SystemExit(main())
