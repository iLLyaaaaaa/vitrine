"""The live stage: hover events -> timeline -> scene -> overlay window.

Each style registered in make_style has a scene and a timeline.
Scenes are built on first use and kept.

One overlay window, one offscreen GL context. A precise Qt timer drives
frames while something is on stage and stops when the retract has finished,
so an idle Vitrine renders nothing.

S8 fallbacks:
- Slow frames (plan 1, "超时降级"): when most recent frames take longer than
  25 ms (render + read-back) or arrive late, the stage first renders at 0.75x
  resolution (the window scales it back up), then, if still slow, drops to
  30 fps. Each step is logged and kept for the rest of the run.
- Errors: a show or a frame that raises is logged and the stage is hidden;
  after BREAK_AFTER failures in a row `broken` is emitted so the app can switch to the
  2D stage (flat_stage.py).
"""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field

import numpy as np
import win32con
import win32gui
import win32ui
from collections import deque

from PySide6.QtCore import QObject, Qt, QTimer, Signal

from . import icons
from .config import STYLES
from .desktop import DesktopItem, Rect
from .overlay import OverlayWindow, StageGeometry
from .renderer.gem_scene import GemScene, SceneGeometry, backdrop_for_luminance
from .renderer.gl import OffscreenGL
from .renderer.timeline import GemTimeline


def prepare_show(style, scene, timeline_cls, asset):
    """Roll once for both the texture and the timeline, on desktop and in preview."""
    if style == "card":
        from .renderer.styles.card import draw_rarity
        rarity = draw_rarity()
        scene.set_icon(asset, rarity)
        return timeline_cls(rarity)
    scene.set_icon(asset)
    return timeline_cls()


def make_style(style: str, glw: OffscreenGL):
    """(scene, timeline class) for a style name."""
    if style == "crystal":
        from .renderer.crystal_scene import CrystalScene, CrystalTimeline
        return CrystalScene(glw), CrystalTimeline
    if style == "magic":
        from .renderer.magic_scene import MagicScene, MagicTimeline
        return MagicScene(glw), MagicTimeline
    if style == "orbit":
        from .renderer.orbit_scene import OrbitScene, OrbitTimeline
        return OrbitScene(glw), OrbitTimeline
    if style == "card":
        from .renderer.card_scene import CardScene
        from .renderer.card_timeline import CardTimeline
        return CardScene(glw), CardTimeline
    if style == "holo":
        from .renderer.holo_scene import HoloScene
        from .renderer.holo_timeline import HoloTimeline
        return HoloScene(glw), HoloTimeline
    if style in ("gem", "prism"):
        return GemScene(glw, prism=style == "prism"), GemTimeline
    raise ValueError(f"unknown style {style!r}")

log = logging.getLogger(__name__)

LATE_MS = 25.0      # a frame later than this counts as a hitch (at 60 fps: > 1.5 frames)
SLOW_MS = 25.0      # plan 1: a frame whose render + read-back takes longer is slow
SLOW_WINDOW = 20    # judge on the last 20 frames...
SLOW_COUNT = 12     # ...of which this many slow -> step down
SKIP_FRAMES = 4     # not the first frames of a show (icon upload, first scene use)
DEGRADE_SCALE = 0.75
DEGRADE_FPS = 30
BREAK_AFTER = 3     # failures in a row before the GL stage gives up (-> 2D stage)


def screen_luminance(r: Rect) -> float | None:
    """Mean luminance (0..1) of the screen inside physical rect `r`.

    The rect is shrunk to 16 x 16 by the GPU-backed StretchBlt, so this costs
    about a millisecond. Call it while the stage window is hidden, or it
    measures our own glow.
    """
    n = 16
    hdc = win32gui.GetDC(0)
    try:
        src = win32ui.CreateDCFromHandle(hdc)
        mem = src.CreateCompatibleDC()
        bmp = win32ui.CreateBitmap()
        bmp.CreateCompatibleBitmap(src, n, n)
        mem.SelectObject(bmp)
        win32gui.SetStretchBltMode(mem.GetSafeHdc(), win32con.HALFTONE)
        mem.StretchBlt((0, 0), (n, n), src, (r.left, r.top), (r.width, r.height), win32con.SRCCOPY)
        raw = np.frombuffer(bmp.GetBitmapBits(True), np.uint8)
        mem.DeleteDC()
        win32gui.DeleteObject(bmp.GetHandle())
    except Exception:            # secure desktop, odd drivers: keep the default look
        log.debug("screen sample failed", exc_info=True)
        return None
    finally:
        win32gui.ReleaseDC(0, hdc)
    if raw.size < n * n * 4:
        return None
    bgr = raw[: n * n * 4].reshape(n, n, 4)[..., :3].astype(np.float32) / 255.0
    return float((bgr @ np.array([0.0722, 0.7152, 0.2126], np.float32)).mean())


def scene_geometry(geo: StageGeometry, scale: float = 1.0) -> SceneGeometry:
    """Physical stage geometry -> window-local scene geometry, rendered at `scale`."""
    w = geo.window
    s = scale
    return SceneGeometry(
        width=max(1, round(w.width * s)), height=max(1, round(w.height * s)), f=geo.f * s,
        icon=((geo.icon_center[0] - w.left) * s, (geo.icon_center[1] - w.top) * s),
        obj=((geo.obj_center[0] - w.left) * s, (geo.obj_center[1] - w.top) * s),
        ring_y=(geo.ring_y - w.top) * s,
        stage=(float(geo.stage.left - w.left) * s, float(geo.stage.top - w.top) * s,
               float(geo.stage.right - w.left) * s, float(geo.stage.bottom - w.top) * s),
    )


class Degrader:
    """Watches frame times and decides when to step down (plan 1).

    Level 0: full; 1: 0.75x resolution; 2: 0.75x and 30 fps. Kept for the run.
    """

    def __init__(self) -> None:
        self.level = 0
        self.recent: deque[bool] = deque(maxlen=SLOW_WINDOW)
        self.seen = 0

    @property
    def scale(self) -> float:
        return DEGRADE_SCALE if self.level >= 1 else 1.0

    @property
    def fps_cap(self) -> int | None:
        return DEGRADE_FPS if self.level >= 2 else None

    def new_show(self) -> None:
        self.recent.clear()
        self.seen = 0

    def frame(self, render_ms: float, gap_ms: float, interval_ms: float) -> int | None:
        """Record one frame; returns the new level when it is time to step down."""
        self.seen += 1
        if self.seen <= SKIP_FRAMES or self.level >= 2:
            return None
        slow = render_ms > SLOW_MS or gap_ms > max(LATE_MS, interval_ms * 1.5)
        self.recent.append(slow)
        if len(self.recent) == SLOW_WINDOW and sum(self.recent) >= SLOW_COUNT:
            self.level += 1
            self.recent.clear()
            return self.level
        return None


@dataclass
class FrameStats:
    frames: int = 0
    late: int = 0
    worst_gap: float = 0.0
    render_ms: list[float] = field(default_factory=list)

    started: float = 0.0
    ended: float = 0.0

    @property
    def fps(self) -> float:
        dt = self.ended - self.started
        return self.frames / dt if dt > 0 else 0.0

    def summary(self) -> str:
        if not self.frames:
            return "no frames"
        r = sorted(self.render_ms)
        p95 = r[min(len(r) - 1, int(len(r) * 0.95))]
        return (f"{self.frames} frames, {self.fps:.1f} fps, {self.late} late (>{LATE_MS:.0f} ms), "
                f"worst gap {self.worst_gap:.1f} ms, render avg {sum(r) / len(r):.2f} / p95 {p95:.2f} ms")


class GemStage(QObject):
    broken = Signal(str)        # the GL stage keeps failing: switch to the 2D one
    shown_stats = Signal(object)  # FrameStats of a finished show (bench)

    def __init__(self, library: icons.IconLibrary, fx: float = 1.0, fps: int = 60, style: str = "gem") -> None:
        super().__init__()
        self.library = library
        self.fx = fx
        self.fps = fps
        self.degrader = Degrader()
        self.errors = 0
        self.last_style_shown = ""
        self.glw = OffscreenGL(16, 16, 0)
        self._scenes: dict[str, tuple] = {}
        self.style = ""
        self.set_style(style)
        self.scene, self.timeline_cls = self._scenes[self.style]
        self.window = OverlayWindow()
        self.timer = QTimer(self)
        self.timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.timer.timeout.connect(self._tick)
        self._set_interval()
        self.timeline = None
        self.geo: StageGeometry | None = None
        self.scene_geo: SceneGeometry | None = None
        self.name = ""
        self.stats = FrameStats()
        self._last = 0.0
        self.backdrop = 1.0

    # ------------------------------------------------------------ events
    def show(self, item: DesktopItem, geo: StageGeometry) -> str:
        """Pop the gem for `item`. Returns a short note for the log."""
        try:
            return self._show(item, geo)
        except Exception as ex:
            log.exception("stage: show %r failed", item.name)
            self._fail(ex)
            return "failed"

    def _show(self, item: DesktopItem, geo: StageGeometry) -> str:
        t0 = time.perf_counter()
        asset = self.library.get(item.name)
        if asset is None:
            return "no icon"
        load_ms = (time.perf_counter() - t0) * 1000
        self.scene, self.timeline_cls = self._scenes[self.style]
        timeline = prepare_show(self.style, self.scene, self.timeline_cls, asset)
        # how bright is the wallpaper here? (only measurable while we are hidden)
        if not self.window.isVisible():
            lum = screen_luminance(geo.window)
            self.backdrop = 1.0 if lum is None else backdrop_for_luminance(lum)
        self.geo, self.name = geo, item.name
        self.scene_geo = scene_geometry(geo, self.degrader.scale)
        self.timeline = timeline
        now = time.monotonic()
        self.timeline.start(now)
        self.stats = FrameStats(started=now)
        self.degrader.new_show()
        self.last_style_shown = self.style
        self._render(now)                # first frame before the window appears
        delta = self.window.place_physical(geo.window)
        self._last = time.monotonic()
        self.timer.start()
        what = ("thumbnail" if asset.thumbnail else "icon") + (" + name on face" if asset.wants_label and self.style in ("gem", "prism", "orbit", "magic", "crystal", "holo") else "")
        low = f", degraded {self.degrader.scale:g}x" + (f" {self.degrader.fps_cap} fps" if self.degrader.fps_cap else "") \
            if self.degrader.level else ""
        return f"{self.style}: {asset.category} {what}, {asset.kind} ({load_ms:.0f} ms), backdrop {self.backdrop:.2f}, window {geo.window.width}x{geo.window.height}, delta {delta}px{low}"

    def hide(self) -> None:
        if self.timeline is not None and not self.timeline.retracting:
            self.timeline.retract(time.monotonic())

    def set_style(self, style: str) -> None:
        """Switch the style; takes effect from the next hover."""
        if style not in self._scenes:
            self._scenes[style] = make_style(style, self.glw)
        self.style = style

    def set_fx(self, fx: float) -> None:
        self.fx = max(0.0, min(1.0, fx))

    def set_fps(self, fps: int) -> None:
        self.fps = fps
        self._set_interval()

    def _set_interval(self) -> None:
        fps = min(self.fps, self.degrader.fps_cap or self.fps)
        self.timer.setInterval(max(1, round(1000 / fps)))

    def warm(self, styles=STYLES) -> None:
        """Build the scenes for `styles` now, so their first hover does not wait."""
        for s in styles:
            if s not in self._scenes:
                self._scenes[s] = make_style(s, self.glw)

    # ------------------------------------------------------------ frames
    def _render(self, now: float) -> float:
        frame = self.timeline.frame(now, self.fx)
        t0 = time.perf_counter()
        img = self.scene.render(frame, self.scene_geo, self.fx, backdrop=self.backdrop)
        # at a lower render scale the window paints the image scaled back up
        img.setDevicePixelRatio((self.window.devicePixelRatioF() or 1.0) * self.scene_geo.width / self.geo.window.width)
        self.window.set_image(img)
        ms = (time.perf_counter() - t0) * 1000
        self.stats.render_ms.append(ms)
        return ms

    def _tick(self) -> None:
        now = time.monotonic()
        gap = (now - self._last) * 1000
        self._last = now
        tl = self.timeline
        if tl is None:
            self.timer.stop()
            return
        if tl.done(now):
            self._finish()
            return
        self.stats.frames += 1
        self.stats.worst_gap = max(self.stats.worst_gap, gap)
        if gap > LATE_MS:
            self.stats.late += 1
        try:
            ms = self._render(now)
        except Exception as ex:
            log.exception("stage: frame for %r failed", self.name)
            self._finish()
            self._fail(ex)
            return
        step = self.degrader.frame(ms, gap, self.timer.interval())
        if step is not None:
            self._step_down(step)

    def _step_down(self, level: int) -> None:
        if level == 1:
            log.warning("stage: frames too slow (render %.1f ms avg), rendering at %gx resolution from now on",
                        sum(self.stats.render_ms[-SLOW_WINDOW:]) / SLOW_WINDOW, DEGRADE_SCALE)
            if self.geo is not None:
                self.scene_geo = scene_geometry(self.geo, self.degrader.scale)
        else:
            log.warning("stage: frames still too slow at %gx, dropping to %d fps from now on",
                        DEGRADE_SCALE, DEGRADE_FPS)
            self._set_interval()

    def _fail(self, ex: Exception) -> None:
        self.errors += 1
        self.timer.stop()
        self.timeline = None
        self.window.hide()
        self.window.set_image(None)
        if self.errors >= BREAK_AFTER:
            self.broken.emit(f"{type(ex).__name__}: {ex}")

    def _finish(self) -> None:
        self.timer.stop()
        self.window.hide()
        self.window.set_image(None)
        self.stats.ended = time.monotonic()
        if self.stats.frames:
            self.errors = 0              # BREAK_AFTER counts failures in a row
        log.info("stage %r %s: %s", self.name, self.last_style_shown, self.stats.summary())
        self.timeline = None
        self.shown_stats.emit(self.stats)

    def close(self) -> None:
        self.timer.stop()
        self.window.hide()
        for scene, _ in self._scenes.values():
            scene.close()
        self.glw.close()
