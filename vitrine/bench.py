"""`Vitrine --bench N`: hover the desktop icons N times and report (S8).

For the plan's acceptance checks: memory over 200 hovers (working set
growth < 30 MB) and frame rate while showing (>= 30 fps, also on an
integrated GPU). The hovers are simulated inside the app: no cursor is
moved, but everything after hover detection is real (icon loading, the
stage, the overlay window on your desktop). Each icon on the desktop is
shown in turn, with the style from the settings / command line (random
cycles through all three).

The report goes to the log, to bench.txt next to config.json, to the
console when there is one, and to a message box at the end.
"""
from __future__ import annotations

import ctypes
import logging
import time
from ctypes import wintypes
from dataclasses import dataclass, field

from PySide6.QtCore import QEventLoop, QTimer

from . import config as C
from . import desktop
from .hover import Hide, Show
from .overlay import CpuMeter

log = logging.getLogger(__name__)

# The memory baseline is taken after one round over the icons (every icon loaded once, the
# icon cache full, every style's scene built), but at most after half of the hovers.


class PROCESS_MEMORY_COUNTERS(ctypes.Structure):
    _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD),
                ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t), ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t)]


def memory_mb() -> tuple[float, float]:
    """(working set, private bytes) of this process, MB."""
    pmc = PROCESS_MEMORY_COUNTERS()
    pmc.cb = ctypes.sizeof(pmc)
    k32 = ctypes.WinDLL("kernel32")
    k32.GetCurrentProcess.restype = wintypes.HANDLE
    psapi = ctypes.WinDLL("psapi")
    psapi.GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESS_MEMORY_COUNTERS), wintypes.DWORD]
    psapi.GetProcessMemoryInfo.restype = wintypes.BOOL
    if not psapi.GetProcessMemoryInfo(k32.GetCurrentProcess(), ctypes.byref(pmc), pmc.cb):
        raise ctypes.WinError()
    return pmc.WorkingSetSize / 1e6, pmc.PagefileUsage / 1e6


def wait(ms: int) -> None:
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


@dataclass
class BenchResult:
    hovers: int = 0
    items: int = 0
    mem_start: tuple[float, float] = (0.0, 0.0)
    mem_warm: tuple[float, float] = (0.0, 0.0)
    mem_end: tuple[float, float] = (0.0, 0.0)
    warmup: int = 0
    fps: dict[str, list[float]] = field(default_factory=dict)
    cpu: float = 0.0                 # % of the whole machine while showing
    stage: str = ""
    degraded: str = ""
    seconds: float = 0.0

    @property
    def growth(self) -> float:
        return self.mem_end[0] - self.mem_warm[0]

    def lines(self) -> list[str]:
        ws0, ws1, ws2 = self.mem_start[0], self.mem_warm[0], self.mem_end[0]
        out = [
            f"Vitrine bench: {self.hovers} hovers over {self.items} desktop icons in {self.seconds:.0f} s",
            f"stage: {self.stage}",
            f"working set: start {ws0:.1f} MB, after {self.warmup} warm-up hovers {ws1:.1f} MB, "
            f"end {ws2:.1f} MB -> growth {self.growth:+.1f} MB "
            f"({'PASS' if self.growth < 30 else 'FAIL'}, limit +30 MB)",
            f"private bytes: start {self.mem_start[1]:.1f} MB, after warm-up {self.mem_warm[1]:.1f} MB, "
            f"end {self.mem_end[1]:.1f} MB",
        ]
        worst = None
        for style, fps in sorted(self.fps.items()):
            if not fps:
                continue
            lo = min(fps)
            worst = lo if worst is None else min(worst, lo)
            out.append(f"fps {style}: avg {sum(fps) / len(fps):.1f}, lowest show {lo:.1f} ({len(fps)} shows)")
        if worst is not None:
            out.append(f"lowest show fps {worst:.1f} ({'PASS' if worst >= 30 else 'FAIL'}, limit 30)")
        out.append(f"process CPU while showing: {self.cpu:.1f}% of the machine")
        out.append(f"degraded: {self.degraded or 'no'}")
        return out


def run(ctl, n: int, show_ms: int = 1500, items: list | None = None) -> BenchResult:
    """Show `n` hovers through the app controller; returns the result."""
    if items is None:
        lv = desktop.find_desktop_listview()
        items = desktop.list_items(lv) if lv else []
    if not items:
        raise RuntimeError("no desktop icons found")
    stage = ctl.stage
    res = BenchResult(hovers=n, items=len(items))
    res.warmup = min(len(items), n // 2)

    def on_stats(stats):
        if stats is not None and stats.frames:
            res.fps.setdefault(getattr(stage, "last_style_shown", "") or "2D", []).append(stats.fps)

    stage.shown_stats.connect(on_stats)
    cpu = CpuMeter()
    cpu_total = cpu_time = 0.0
    t0 = time.monotonic()
    res.mem_start = memory_mb()
    try:
        for i in range(n):
            if i == res.warmup:
                res.mem_warm = memory_mb()
            item = items[i % len(items)]
            r = item.rect
            ctl.on_show(Show(item, ((r.left + r.right) // 2, (r.top + r.bottom) // 2), "bench"))
            cpu.reset()
            wait(show_ms)
            ctl.on_hide(Hide(item, "bench"))
            deadline = time.monotonic() + 3.0
            while stage.timeline is not None and time.monotonic() < deadline:
                wait(20)
            one_core, machine = cpu.sample()
            cpu_total += machine * show_ms
            cpu_time += show_ms
            wait(60)
        if res.warmup == 0:
            res.mem_warm = res.mem_start
        res.mem_end = memory_mb()
    finally:
        stage.shown_stats.disconnect(on_stats)
    res.seconds = time.monotonic() - t0
    res.cpu = cpu_total / cpu_time if cpu_time else 0.0
    res.stage = stage.glw.info() if getattr(stage, "glw", None) is not None else stage.info()
    d = getattr(stage, "degrader", None)
    if d is not None and d.level:
        res.degraded = f"{d.scale:g}x resolution" + (f", {d.fps_cap} fps" if d.fps_cap else "")
    return res


def report(res: BenchResult) -> str:
    text = "\n".join(res.lines())
    for line in res.lines():
        log.info("bench: %s", line)
    try:
        C.home().mkdir(parents=True, exist_ok=True)
        (C.home() / "bench.txt").write_text(text + "\n", encoding="utf-8")
    except OSError:
        log.exception("could not write bench.txt")
    return text
