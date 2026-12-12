"""Vitrine entry point.

S1: hover state machine + debug box (a translucent stand-in for the 3D
stage). Every show / hide / skip is logged to the console.

    .venv\\Scripts\\python main.py                 # dwell 600 ms, medium size
    .venv\\Scripts\\python main.py --dwell 300 --size large --cpu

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
from vitrine.overlay import CpuMeter, DebugBox, stage_geometry


def main(argv: list[str] | None = None) -> int:
    if not sys.stdout.isatty():
        sys.stdout.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
    ap = argparse.ArgumentParser(description="Vitrine (S1: hover + debug box)")
    ap.add_argument("--dwell", type=int, default=600, help="ms to rest on an icon (300-1500)")
    ap.add_argument("--size", choices=("small", "medium", "large"), default="medium")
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

    box = DebugBox()
    hover = HoverController(dwell_ms=max(300, min(1500, args.dwell)))

    def on_show(ev: Show) -> None:
        r = ev.item.rect
        mon = desktop.monitor_at((r.left + r.right) // 2, (r.top + r.bottom) // 2)
        geo = stage_geometry(r, mon.work, args.size)
        delta = box.show_for(ev.item.name, geo)
        log(f"SHOW  {ev.item.name!r} icon {r} on {mon.device} {mon.scale_percent}% "
            f"-> stage {geo.window}{' shifted ' + geo.shifted if geo.shifted else ''} "
            f"(placement delta {delta}px){'  [' + ev.detail + ']' if 'scan' in ev.detail else ''}")

    def on_hide(ev: Hide) -> None:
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

    log(f"running: dwell {hover.logic.dwell * 1000:.0f} ms, size {args.size}. Ctrl+C to quit.")
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
