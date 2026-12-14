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
    .venv\\Scripts\\python main.py --no-gl         # the 2D stage (what you get when OpenGL fails)
    .venv\\Scripts\\python main.py --bench 200 --style random   # 200 simulated hovers, then a report

The packaged Vitrine.exe takes the same options.

Only one Vitrine runs at a time: starting it again opens the settings of the
running one. Quit from the tray menu (or Ctrl+C in the console).
"""
from __future__ import annotations

import argparse
import logging
import logging.handlers
import os
import signal
import sys
import time

from PySide6.QtCore import Qt, QTimer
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
    ap.add_argument("--no-gl", action="store_true", help="use the 2D stage, as when OpenGL is not available")
    ap.add_argument("--bench", type=int, metavar="N", help="hover the desktop icons N times, report memory and fps, exit")
    ap.add_argument("--bench-show", type=int, default=1500, metavar="MS", help="how long each bench hover shows")
    args = ap.parse_args(argv)

    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    app.setApplicationName("Vitrine")

    # ---- single instance: a second start talks to the first and leaves
    # (a bench runs on its own, next to a running Vitrine if there is one)
    inst = SingleInstance()
    if args.bench is None and not inst.acquire():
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
    def log_uncaught(kind, value, tb):     # pythonw / the exe have no console: keep it in the log
        log.critical("uncaught exception", exc_info=(kind, value, tb))
    sys.excepthook = log_uncaught
    # exit(), not quit(): in Qt 6 quit() first asks every window to close, and the
    # settings window refuses (closing it only hides it), which cancelled the quit
    def leave(*_) -> None:
        app.exit(0)
    signal.signal(signal.SIGINT, leave)
    keepalive = QTimer()          # lets Python see Ctrl+C while Qt's loop runs
    keepalive.timeout.connect(lambda: None)
    keepalive.start(250)

    from vitrine import __version__, brand
    from vitrine.i18n import tr
    from vitrine.app import AppController
    from vitrine.flat_stage import FlatStage
    from vitrine.hover import HoverController
    from vitrine.icons import IconLibrary
    from vitrine.overlay import CpuMeter, DebugBox
    from vitrine.settings_ui import SettingsWindow
    from vitrine.tray import Tray
    from PySide6.QtWidgets import QMessageBox

    def notice(text: str) -> None:            # one non-blocking message box
        box = QMessageBox(QMessageBox.Icon.Warning, "Vitrine", text)
        box.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        box.setModal(False)
        notices.append(box)
        box.show()
    notices: list = []
    log.info("Vitrine %s%s", __version__, " (packaged)" if getattr(sys, "frozen", False) else "")

    app.setWindowIcon(brand.app_icon())
    cfg = C.load()
    overrides = {k: v for k, v in (("style", args.style), ("fx", args.fx), ("dwell_ms", args.dwell),
                                   ("size", args.size), ("fps", args.fps)) if v is not None}
    saved, cfg = cfg, cfg.with_(**overrides)     # overrides are for this run only
    log.info("settings %s from %s%s", cfg, C.config_path(),
             f" (command line, this run only: {overrides})" if overrides else "")
    try:
        if args.bench is None and autostart.refresh():   # a bench may run from anywhere: leave it
            log.info("autostart pointed at another copy: now %s", autostart.command())
    except OSError:
        log.exception("autostart check failed")

    stage = box = None
    gl_failed = ""
    library = IconLibrary()
    if args.debug:
        box = DebugBox()
    elif args.no_gl:
        stage = FlatStage(library, fx=cfg.fx / 100, fps=cfg.fps, style=cfg.style)
        log.info("stage: 2D (--no-gl)")
    else:
        try:
            from vitrine.stage import GemStage
            if os.environ.get("VITRINE_SIMULATE_GL_FAILURE"):    # bundle check / trying the fallback
                from vitrine.renderer.gl import GLInitError
                raise GLInitError("simulated (VITRINE_SIMULATE_GL_FAILURE)")
            first = cfg.style if cfg.style != "random" else cfg.random_pool[0]
            stage = GemStage(library, fx=cfg.fx / 100, fps=cfg.fps, style=first)
            log.info("stage ready: %s", stage.glw.info())
        except Exception as ex:
            from vitrine.renderer.gl import GLInitError
            if isinstance(ex, GLInitError):   # expected on some PCs: a warning, not an error
                log.warning("GL init failed (%s), using the 2D stage", ex)
            else:
                log.exception("GL init failed, using the 2D stage")
            gl_failed = f"{type(ex).__name__}: {ex}"
            stage = FlatStage(library, fx=cfg.fx / 100, fps=cfg.fps, style=cfg.style)
            log.info("stage: 2D (OpenGL not available)")

    hover = HoverController(dwell_ms=cfg.dwell_ms)
    ctl = AppController(saved, hover, stage=stage, box=box, overrides=overrides)

    if args.bench is not None:
        from vitrine import bench
        try:
            res = bench.run(ctl, max(1, args.bench), show_ms=args.bench_show)
            text = bench.report(res)
            code = 0
        except Exception as ex:
            log.exception("bench failed")
            text, code = f"bench failed: {ex}", 1
        if sys.stdout is not None:
            print(text)
        else:
            QMessageBox.information(None, "Vitrine bench", text + f"\n\n(also in {C.home() / 'bench.txt'})")
        ctl.close()
        logging.shutdown()
        return code

    settings = SettingsWindow(ctl, stage if getattr(stage, "glw", None) is not None else None)
    tray = Tray(ctl)
    tray.settings_requested.connect(settings.open)
    tray.quit_requested.connect(leave)

    def on_command(cmd: str) -> None:
        log.info("command from another start: %r", cmd)
        if cmd == "quit":
            leave()
        else:
            settings.open()
    inst.command.connect(on_command)

    def on_broken(reason: str) -> None:       # the GL stage keeps failing mid-run
        old = ctl.stage
        log.error("3D stage keeps failing (%s): switching to the 2D stage", reason)
        settings.disable_preview()
        ctl.replace_stage(FlatStage(library, fx=ctl.cfg.fx / 100, fps=ctl.cfg.fps, style=ctl.cfg.style))
        old.close()
        notice(tr("3D 显示出错，已改用简化的 2D 效果（图标放大加光圈）。\n重启 Vitrine 会再试 3D。详情见日志：\n{log}",
                  log=C.log_dir() / "vitrine.log"))
    if hasattr(stage, "broken"):
        stage.broken.connect(on_broken)

    hover.start()
    tray.show()
    if args.settings:
        settings.open()
    if gl_failed:
        QTimer.singleShot(0, lambda: notice(
            tr("这台电脑上无法使用 3D 显示（OpenGL 3.3 初始化失败），已改用简化的 2D 效果（图标放大加光圈）。\n"
               "原因：{reason}\n详情见日志：\n{log}", reason=gl_failed, log=C.log_dir() / "vitrine.log")))

    if args.cpu:
        meter = CpuMeter()
        cpu_timer = QTimer()
        cpu_timer.timeout.connect(lambda: log.info("cpu   %.2f%% of machine (%.1f%% of one core)"
                                                   % meter.sample()[::-1]))
        cpu_timer.start(5000)

    log.info("running: %s, %s. Quit from the tray menu%s.", cfg,
             (stage.glw.info() if stage.glw is not None else stage.info()) if stage else "debug box", " or Ctrl+C" if sys.stdout is not None else "")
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
