"""Vitrine entry point.

Hover the desktop icons and the stage pops up: the gem stand (S4: pop ->
turntable -> retract), the card draw (S5: rise -> charge -> flip -> show) or
the hologram (S6: projected from the bottom up, turning, one short glitch).
Every show / hide / skip, and each stage's frame timing, is logged.

    .venv\\Scripts\\python main.py                 # gem, dwell 600 ms, medium size, effects 100 %
    .venv\\Scripts\\python main.py --style card    # the card draw
    .venv\\Scripts\\python main.py --style holo    # the hologram
    .venv\\Scripts\\python main.py --fx 50 --size large --cpu
    .venv\\Scripts\\python main.py --debug         # the S1 debug box instead of the gem

Ctrl+C to quit. Single instance, tray and settings arrive in S7.
"""
from __future__ import annotations

import argparse
import logging
import signal
import sys
import time

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

from vitrine import desktop
from vitrine.hover import Hide, HoverController, Show, Skip
from vitrine.icons import IconLibrary
from vitrine.overlay import CpuMeter, DebugBox, stage_geometry


def main(argv: list[str] | None = None) -> int:
    if not sys.stdout.isatty():
        sys.stdout.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
    ap = argparse.ArgumentParser(description="Vitrine (S6: gem stand / card draw / hologram on hover)")
    ap.add_argument("--dwell", type=int, default=600, help="ms to rest on an icon (300-1500)")
    ap.add_argument("--size", choices=("small", "medium", "large"), default="medium")
    ap.add_argument("--fx", type=int, default=100, help="effect strength 0-100 %%")
    ap.add_argument("--fps", type=int, choices=(30, 60), default=60)
    ap.add_argument("--style", choices=("gem", "card", "holo"), default="gem", help="display style")
    ap.add_argument("--debug", action="store_true", help="show the S1 debug box instead of the gem")
    ap.add_argument("--cpu", action="store_true", help="print process CPU every 5 s")
    args = ap.parse_args(argv)

    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    signal.signal(signal.SIGINT, lambda *_: app.quit())
    keepalive = QTimer()          # lets Python see Ctrl+C while Qt's loop runs
    keepalive.timeout.connect(lambda: None)
    keepalive.start(250)

    t0 = time.monotonic()

    def log(msg: str) -> None:
        print(f"[{time.monotonic() - t0:8.2f}] {msg}")

    class _Fmt(logging.Formatter):
        def format(self, record: logging.LogRecord) -> str:
            text = f"[{time.monotonic() - t0:8.2f}] {record.levelname.lower():5s} {record.getMessage()}"
            if record.exc_info:
                text += "\n" + self.formatException(record.exc_info)
            return text

    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(_Fmt())
    logging.basicConfig(level=logging.INFO, handlers=[handler])

    stage = box = None
    if not args.debug:
        try:
            from vitrine.stage import GemStage
            stage = GemStage(IconLibrary(), fx=max(0, min(100, args.fx)) / 100, fps=args.fps, style=args.style)
            log(f"{args.style} stage ready: {stage.glw.info()}")
        except Exception:
            logging.exception("GL init failed, falling back to the debug box")
    if stage is None:
        box = DebugBox()
    hover = HoverController(dwell_ms=max(300, min(1500, args.dwell)))

    def on_show(ev: Show) -> None:
        r = ev.item.rect
        mon = desktop.monitor_at((r.left + r.right) // 2, (r.top + r.bottom) // 2)
        geo = stage_geometry(r, mon.work, args.size)
        if stage is not None:
            note = stage.show(ev.item, geo)
        else:
            note = f"placement delta {box.show_for(ev.item.name, geo)}px"
        log(f"SHOW  {ev.item.name!r} icon {r} on {mon.device} {mon.scale_percent}% "
            f"-> stage {geo.window}{' object moved ' + geo.shifted if geo.shifted else ''} "
            f"({note}){'  [' + ev.detail + ']' if 'scan' in ev.detail else ''}")

    def on_hide(ev: Hide) -> None:
        if stage is not None:
            stage.hide()
        else:
            box.hide()
        log(f"HIDE  {ev.item.name!r}: {ev.reason}")

    hover.shown.connect(on_show)
    hover.hidden.connect(on_hide)
    hover.skipped.connect(lambda ev: log(f"skip  {ev.reason}{'  [' + ev.detail + ']' if ev.detail else ''}"))
    hover.start()

    if args.cpu:
        meter = CpuMeter()
        cpu_timer = QTimer()
        cpu_timer.timeout.connect(lambda: log("cpu   %.2f%% of machine (%.1f%% of one core)"
                                              % meter.sample()[::-1]))
        cpu_timer.start(5000)

    log(f"running: dwell {hover.logic.dwell * 1000:.0f} ms, size {args.size}"
        + (f", {stage.style}, fx {stage.fx * 100:.0f}%, {args.fps} fps" if stage else ", debug box") + ". Ctrl+C to quit.")
    code = app.exec()
    if stage is not None:
        stage.close()
    return code


if __name__ == "__main__":
    raise SystemExit(main())
