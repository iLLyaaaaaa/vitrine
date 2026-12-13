"""The 2D stage: what Vitrine shows when 3D rendering is not available (S8).

Used when the OpenGL context cannot be created (old driver, remote desktop,
a VM without 3D) or when the GL stage keeps failing. QPainter only: the icon
pops up enlarged over a soft glow and a ring, bobs gently, and goes back.
Every style looks the same here; effect strength scales the glow and ring.

Same interface as stage.GemStage (show / hide / set_style / set_fx /
set_fps / warm / close), so the app controller does not care which it has.
"""
from __future__ import annotations

import logging
import math
import time

import numpy as np
from PySide6.QtCore import QObject, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPen, QRadialGradient

from . import icons
from .desktop import DesktopItem
from .overlay import OverlayWindow, StageGeometry

log = logging.getLogger(__name__)

POP_S = 0.30
RETRACT_S = 0.25
ICON_U = 2.0            # icon size on stage, in u (the 3D object is about 2.6 u)
BOB_PX = 2.0            # bob amplitude, prototype px (x f)
BOB_S = 2.4             # bob period


def ease_out_back(x: float) -> float:
    c = 1.4
    x -= 1.0
    return 1.0 + (c + 1.0) * x ** 3 + c * x ** 2


def rgba_to_qimage(rgba: np.ndarray) -> QImage:
    """Straight-alpha RGBA uint8 -> premultiplied QImage (copies)."""
    h, w = rgba.shape[:2]
    data = np.ascontiguousarray(rgba)
    img = QImage(data.data, w, h, w * 4, QImage.Format.Format_RGBA8888)
    return img.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)


class FlatTimeline:
    def __init__(self) -> None:
        self.t0 = 0.0
        self.t_retract: float | None = None

    def start(self, now: float) -> None:
        self.t0 = now

    @property
    def retracting(self) -> bool:
        return self.t_retract is not None

    def retract(self, now: float) -> None:
        if self.t_retract is None:
            self.t_retract = now

    def done(self, now: float) -> bool:
        return self.t_retract is not None and now - self.t_retract >= RETRACT_S

    def state(self, now: float) -> tuple[float, float, float]:
        """(s: 0 at the icon -> 1 on stage, scale 0..1+, opacity 0..1)."""
        t = now - self.t0
        k = min(1.0, t / POP_S)
        s = 1 - (1 - k) ** 3
        scale = 0.45 + 0.55 * ease_out_back(k)
        alpha = min(1.0, t / 0.12)
        if self.t_retract is not None:
            r = min(1.0, (now - self.t_retract) / RETRACT_S)
            e = r * r
            s *= 1 - e
            scale *= 1 - 0.55 * e
            alpha *= 1 - r
        return s, scale, alpha


class FlatStage(QObject):
    shown_stats = Signal(object)

    glw = None              # no GL context
    degrader = None

    def __init__(self, library: icons.IconLibrary, fx: float = 1.0, fps: int = 60, style: str = "gem") -> None:
        super().__init__()
        self.library = library
        self.fx = fx
        self.style = style
        self.window = OverlayWindow()
        self.timer = QTimer(self)
        self.timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.timer.timeout.connect(self._tick)
        self.set_fps(fps)
        self.timeline: FlatTimeline | None = None
        self.geo: StageGeometry | None = None
        self.icon: QImage | None = None
        self.name = ""
        self.frames = 0

    @staticmethod
    def info() -> str:
        return "2D stage (no OpenGL)"

    # ------------------------------------------------------------ interface
    def show(self, item: DesktopItem, geo: StageGeometry) -> str:
        asset = self.library.get(item.name)
        if asset is None:
            return "no icon"
        self.icon = rgba_to_qimage(asset.rgba)
        self.geo, self.name = geo, item.name
        self.timeline = FlatTimeline()
        now = time.monotonic()
        self.timeline.start(now)
        self.frames = 0
        self._render(now)
        delta = self.window.place_physical(geo.window)
        self.timer.start()
        return f"2D: {asset.category}, window {geo.window.width}x{geo.window.height}, delta {delta}px"

    def hide(self) -> None:
        if self.timeline is not None:
            self.timeline.retract(time.monotonic())

    def set_style(self, style: str) -> None:
        self.style = style            # all styles look the same in 2D

    def set_fx(self, fx: float) -> None:
        self.fx = max(0.0, min(1.0, fx))

    def set_fps(self, fps: int) -> None:
        self.timer.setInterval(max(1, round(1000 / fps)))

    def warm(self, styles=()) -> None:
        pass

    def close(self) -> None:
        self.timer.stop()
        self.window.hide()

    # ------------------------------------------------------------ frames
    def _tick(self) -> None:
        now = time.monotonic()
        tl = self.timeline
        if tl is None:
            self.timer.stop()
            return
        if tl.done(now):
            self.timer.stop()
            self.window.hide()
            self.window.set_image(None)
            self.timeline = None
            log.info("stage %r 2D: %d frames", self.name, self.frames)
            self.shown_stats.emit(None)
            return
        self._render(now)

    def _render(self, now: float) -> None:
        self.window.set_image(self.frame_image(now))
        self.frames += 1

    def frame_image(self, now: float) -> QImage:
        geo, tl = self.geo, self.timeline
        w = geo.window
        img = QImage(w.width, w.height, QImage.Format.Format_ARGB32_Premultiplied)
        img.fill(Qt.GlobalColor.transparent)
        s, scale, alpha = tl.state(now)
        f = geo.f
        ix, iy = geo.icon_center[0] - w.left, geo.icon_center[1] - w.top
        ox, oy = geo.obj_center[0] - w.left, geo.obj_center[1] - w.top
        bob = BOB_PX * f * math.sin(2 * math.pi * (now - tl.t0) / BOB_S) * s
        cx, cy = ix + (ox - ix) * s, iy + (oy - iy) * s + bob
        size = geo.u * ICON_U * scale
        fx = self.fx
        p = QPainter(img)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.setOpacity(alpha)
        if fx > 0:
            # glow behind the icon
            r = size * 0.95
            g = QRadialGradient(QPointF(cx, cy), r)
            g.setColorAt(0.0, QColor(150, 120, 255, round(150 * fx * s)))
            g.setColorAt(0.45, QColor(60, 200, 235, round(70 * fx * s)))
            g.setColorAt(1.0, QColor(60, 200, 235, 0))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(g)
            p.drawEllipse(QPointF(cx, cy), r, r)
            # ring under it
            ry = geo.ring_y - w.top
            rw, rh = size * 0.62, size * 0.16
            pulse = 0.75 + 0.25 * math.sin(2 * math.pi * (now - tl.t0) / 1.6)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(QColor(120, 220, 255, round(200 * fx * s * pulse)), max(1.5, 2.2 * f)))
            p.drawEllipse(QPointF(cx, ry), rw, rh)
            p.setPen(QPen(QColor(170, 140, 255, round(90 * fx * s)), max(1.0, 1.2 * f)))
            p.drawEllipse(QPointF(cx, ry), rw * 1.25, rh * 1.25)
        p.drawImage(QRectF(cx - size / 2, cy - size / 2, size, size), self.icon)
        p.end()
        img.setDevicePixelRatio(self.window.devicePixelRatioF() or 1.0)
        return img
