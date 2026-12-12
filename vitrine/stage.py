"""The live stage: hover events -> timeline -> scene -> overlay window.

Styles: "gem" (GemScene + GemTimeline), "card" (S5: CardScene +
CardTimeline) and "holo" (S6: HoloScene + HoloTimeline). Each style's
scene is built on first use and kept.

One overlay window, one offscreen GL context. A precise Qt timer drives
frames while something is on stage and stops when the retract has finished,
so an idle Vitrine renders nothing.
"""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field

import numpy as np
import win32con
import win32gui
import win32ui
from PySide6.QtCore import QObject, Qt, QTimer

from . import icons
from .desktop import DesktopItem, Rect
from .overlay import OverlayWindow, StageGeometry
from .renderer.gem_scene import GemScene, SceneGeometry, backdrop_for_luminance
from .renderer.gl import OffscreenGL
from .renderer.timeline import GemTimeline

STYLES = ("gem", "card", "holo")


def make_style(style: str, glw: OffscreenGL):
    """(scene, timeline class) for a style name."""
    if style == "card":
        from .renderer.card_scene import CardScene
        from .renderer.card_timeline import CardTimeline
        return CardScene(glw), CardTimeline
    if style == "holo":
        from .renderer.holo_scene import HoloScene
        from .renderer.holo_timeline import HoloTimeline
        return HoloScene(glw), HoloTimeline
    if style == "gem":
        return GemScene(glw), GemTimeline
    raise ValueError(f"unknown style {style!r}")

log = logging.getLogger(__name__)

LATE_MS = 25.0      # a frame later than this counts as a hitch (at 60 fps: > 1.5 frames)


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


def scene_geometry(geo: StageGeometry) -> SceneGeometry:
    """Physical stage geometry -> window-local scene geometry."""
    w = geo.window
    return SceneGeometry(
        width=w.width, height=w.height, f=geo.f,
        icon=(geo.icon_center[0] - w.left, geo.icon_center[1] - w.top),
        obj=(geo.obj_center[0] - w.left, geo.obj_center[1] - w.top),
        ring_y=geo.ring_y - w.top,
        stage=(float(geo.stage.left - w.left), float(geo.stage.top - w.top),
               float(geo.stage.right - w.left), float(geo.stage.bottom - w.top)),
    )


@dataclass
class FrameStats:
    frames: int = 0
    late: int = 0
    worst_gap: float = 0.0
    render_ms: list[float] = field(default_factory=list)

    def summary(self) -> str:
        if not self.frames:
            return "no frames"
        r = sorted(self.render_ms)
        p95 = r[min(len(r) - 1, int(len(r) * 0.95))]
        return (f"{self.frames} frames, {self.late} late (>{LATE_MS:.0f} ms), worst gap {self.worst_gap:.1f} ms, "
                f"render avg {sum(r) / len(r):.2f} / p95 {p95:.2f} ms")


class GemStage(QObject):
    def __init__(self, library: icons.IconLibrary, fx: float = 1.0, fps: int = 60, style: str = "gem") -> None:
        super().__init__()
        self.library = library
        self.fx = fx
        self.glw = OffscreenGL(16, 16, 0)
        self._scenes: dict[str, tuple] = {}
        self.style = ""
        self.set_style(style)
        self.scene, self.timeline_cls = self._scenes[self.style]
        self.window = OverlayWindow()
        self.timer = QTimer(self)
        self.timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.timer.setInterval(max(1, round(1000 / fps)))
        self.timer.timeout.connect(self._tick)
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
        t0 = time.perf_counter()
        asset = self.library.get(item.name)
        if asset is None:
            return "no icon"
        load_ms = (time.perf_counter() - t0) * 1000
        self.scene, self.timeline_cls = self._scenes[self.style]
        self.scene.set_icon(asset)            # with the name on its face for generic icons
        # how bright is the wallpaper here? (only measurable while we are hidden)
        if not self.window.isVisible():
            lum = screen_luminance(geo.window)
            self.backdrop = 1.0 if lum is None else backdrop_for_luminance(lum)
        self.geo, self.scene_geo, self.name = geo, scene_geometry(geo), item.name
        self.timeline = self.timeline_cls()
        now = time.monotonic()
        self.timeline.start(now)
        self.stats = FrameStats()
        self._render(now)                # first frame before the window appears
        delta = self.window.place_physical(geo.window)
        self._last = time.monotonic()
        self.timer.start()
        what = ("thumbnail" if asset.thumbnail else "icon") + (" + name on face" if asset.wants_label and self.style in ("gem", "holo") else "")
        return f"{self.style}: {asset.category} {what}, {asset.kind} ({load_ms:.0f} ms), backdrop {self.backdrop:.2f}, window {geo.window.width}x{geo.window.height}, delta {delta}px"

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
        self.timer.setInterval(max(1, round(1000 / fps)))

    def warm(self, styles=STYLES) -> None:
        """Build the scenes for `styles` now, so their first hover does not wait."""
        for s in styles:
            if s not in self._scenes:
                self._scenes[s] = make_style(s, self.glw)

    # ------------------------------------------------------------ frames
    def _render(self, now: float) -> None:
        frame = self.timeline.frame(now, self.fx)
        t0 = time.perf_counter()
        img = self.scene.render(frame, self.scene_geo, self.fx, backdrop=self.backdrop)
        img.setDevicePixelRatio(self.window.devicePixelRatioF() or 1.0)
        self.window.set_image(img)
        self.stats.render_ms.append((time.perf_counter() - t0) * 1000)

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
        self._render(now)

    def _finish(self) -> None:
        self.timer.stop()
        self.window.hide()
        self.window.set_image(None)
        log.info("stage %r: %s", self.name, self.stats.summary())
        self.timeline = None

    def close(self) -> None:
        self.timer.stop()
        self.window.hide()
        for scene, _ in self._scenes.values():
            scene.close()
        self.glw.close()
