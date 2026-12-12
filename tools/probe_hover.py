"""Print the desktop icon under the cursor: name, rect, monitor, DPI.

    .venv\\Scripts\\python tools\\probe_hover.py           # console only
    .venv\\Scripts\\python tools\\probe_hover.py --show    # also outline the rect on screen

Rest the cursor on a desktop icon for --dwell ms (default 600). With --show,
a red click-through frame is drawn on the reported rect, and the frame's real
window rect (GetWindowRect, physical px) is printed next to the UIA rect so
alignment on every monitor / scale can be checked by eye and by numbers.
Ctrl+C to quit.
"""
from __future__ import annotations

import argparse
import signal
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from vitrine import desktop  # noqa: E402
from vitrine.desktop import UIA_EDIT, DesktopItem  # noqa: E402

MOVE_TOLERANCE = 4   # physical px
LEAVE_PAD_X = 4


class Probe:
    """Minimal dwell detector (S1 turns this into hover.py's state machine)."""

    def __init__(self, dwell_ms: int, on_hit, on_leave) -> None:
        self.dwell = dwell_ms / 1000.0
        self.on_hit, self.on_leave = on_hit, on_leave
        self.lv = desktop.DesktopListView()
        self.last = desktop.cursor_pos()
        self.rest_since = time.perf_counter()
        self.queried = False
        self.current: DesktopItem | None = None

    def poll(self) -> None:
        x, y = desktop.cursor_pos()
        now = time.perf_counter()
        if abs(x - self.last[0]) > MOVE_TOLERANCE or abs(y - self.last[1]) > MOVE_TOLERANCE:
            self.last, self.rest_since, self.queried = (x, y), now, False

        if self.current:
            if desktop.any_mouse_button_down():
                self._leave("mouse button")
            elif not self.current.rect.contains(x, y, LEAVE_PAD_X):
                self._leave("cursor left rect")

        if not self.queried and now - self.rest_since >= self.dwell:
            self.queried = True
            if desktop.any_mouse_button_down() or not self.lv.is_under(x, y):
                return
            t0 = time.perf_counter()
            item = desktop.item_at(x, y, self.lv.hwnd)
            ms = (time.perf_counter() - t0) * 1000
            if item is None:
                return
            if item.control_type == UIA_EDIT:
                print(f"[skip] renaming ({item.name!r})")
                return
            if self.current and self.current.name == item.name and self.current.rect == item.rect:
                return
            self.current = item
            self.on_hit(item, (x, y), ms)

    def _leave(self, why: str) -> None:
        print(f"[leave] {self.current.name!r}: {why}")
        self.current = None
        self.on_leave()


def describe(item: DesktopItem, cursor, uia_ms: float) -> str:
    cx = (item.rect.left + item.rect.right) // 2
    cy = (item.rect.top + item.rect.bottom) // 2
    mon = desktop.monitor_at(cx, cy)
    return (
        f"[hit]  {item.name!r}\n"
        f"       rect   {item.rect}   cursor {cursor}   uia {uia_ms:.0f} ms\n"
        f"       monitor {mon.device}{' (primary)' if mon.primary else ''} "
        f"{mon.rect}  work {mon.work}\n"
        f"       dpi    {mon.dpi} ({mon.scale_percent}%)"
    )


def run_console(args) -> int:
    desktop.enable_per_monitor_dpi()
    desktop.warm_up_uia()
    probe = Probe(args.dwell, lambda it, c, ms: print(describe(it, c, ms)), lambda: None)
    print(f"probing every {args.interval} ms, dwell {args.dwell} ms. Ctrl+C to quit.")
    try:
        while True:
            probe.poll()
            time.sleep(args.interval / 1000)
    except KeyboardInterrupt:
        return 0


def run_with_outline(args) -> int:
    # Qt 6 makes the process Per-Monitor-V2 itself; do not call it twice.
    from PySide6.QtCore import QRect, Qt, QTimer
    from PySide6.QtGui import QColor, QPainter, QPen
    from PySide6.QtWidgets import QApplication, QWidget

    from vitrine.overlay import (
        apply_click_through,
        physical_rect_to_logical,
        window_rect_physical,
    )

    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    signal.signal(signal.SIGINT, lambda *_: app.quit())

    class Outline(QWidget):
        def __init__(self) -> None:
            super().__init__(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
                             | Qt.WindowType.Tool | Qt.WindowType.WindowTransparentForInput
                             | Qt.WindowType.WindowDoesNotAcceptFocus)
            self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
            self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)

        def showEvent(self, e) -> None:  # noqa: N802
            super().showEvent(e)
            apply_click_through(int(self.winId()))

        def paintEvent(self, _e) -> None:  # noqa: N802
            p = QPainter(self)
            p.setPen(QPen(QColor(255, 40, 60), 2))
            p.drawRect(QRect(1, 1, self.width() - 2, self.height() - 2))
            p.end()

    outline = Outline()
    desktop.warm_up_uia()

    def on_hit(item: DesktopItem, cursor, ms: float) -> None:
        print(describe(item, cursor, ms))
        r = item.rect
        outline.setGeometry(physical_rect_to_logical(r.left, r.top, r.right, r.bottom))
        outline.show()
        outline.raise_()
        QTimer.singleShot(50, lambda: report(item))

    def report(item: DesktopItem) -> None:
        got = window_rect_physical(int(outline.winId()))
        r = item.rect
        dl, dt = got.x() - r.left, got.y() - r.top
        dr, db = got.x() + got.width() - r.right, got.y() + got.height() - r.bottom
        worst = max(abs(dl), abs(dt), abs(dr), abs(db))
        verdict = "MATCH" if worst <= 1 else "OFF"
        print(f"       outline {got.x()},{got.y()} {got.width()}x{got.height()} physical "
              f"-> delta L{dl:+d} T{dt:+d} R{dr:+d} B{db:+d}  [{verdict}]  "
              f"(logical {outline.geometry().getRect()}, dpr {outline.screen().devicePixelRatio()})")

    probe = Probe(args.dwell, on_hit, outline.hide)
    timer = QTimer()
    timer.setInterval(args.interval)
    timer.timeout.connect(probe.poll)
    timer.start()
    print(f"probing every {args.interval} ms, dwell {args.dwell} ms, outline on. Ctrl+C to quit.")
    return app.exec()


def main(argv: list[str] | None = None) -> int:
    if not sys.stdout.isatty():
        sys.stdout.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dwell", type=int, default=600, help="ms the cursor must rest (default 600)")
    ap.add_argument("--interval", type=int, default=50, help="poll interval ms (default 50)")
    ap.add_argument("--show", action="store_true", help="draw a red frame on the reported rect")
    args = ap.parse_args(argv)
    return run_with_outline(args) if args.show else run_console(args)


if __name__ == "__main__":
    raise SystemExit(main())
