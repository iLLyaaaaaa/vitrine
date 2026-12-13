"""Orbit: a gently rocking plaque in front of two inclined satellite paths."""
import math

from PySide6.QtGui import QImage

from . import gl as G
from .gem_scene import AcrylicScene, GL_BLEND, SceneGeometry, gem_center
from .timeline import LAYER_PX, GemFrame, GemTimeline


class OrbitTimeline(GemTimeline):
    def frame(self, now: float, fx: float = 1.0) -> GemFrame:
        # Keep the name facing the viewer, including during an early retract.
        frame = self._frame(now)
        frame.yaw = 0.30 * math.sin(1.2 * frame.tau) * frame.p
        frame.tilt = (0.12 + 0.06 * math.cos(1.5 * frame.tau)) * frame.p
        return frame


class OrbitScene(AcrylicScene):
    def __init__(self, glw: G.OffscreenGL) -> None:
        super().__init__(glw)
        self.sky = G.build_program("fullscreen.vert", "orbit.frag")

    def render(self, frame: GemFrame, geo: SceneGeometry, fx: float = 1.0,
               measure: bool = False, backdrop: float = 1.0) -> QImage:
        self.glw.make_current()
        g = self.gl
        w, h = geo.width, geo.height
        self._ensure(w, h)
        if measure:
            self.timer.begin()
        size = max(8, round(LAYER_PX * geo.f / 2) * 2)
        x, y = gem_center(frame, geo)
        fx = max(0.0, min(1.0, fx))
        tex = self.object.render_layer(size, frame.yaw, frame.tilt, None,
                                       zoom=frame.scale, sweep_gain=fx, tint=(0.42, 0.72, 1.0))

        # Compose behind the plaque. Analytic halos need no bloom or glint readback.
        self.S.bind()
        g.glDisable(GL_BLEND)
        g.glViewport(0, 0, w, h)
        p = self.sky
        p.bind()
        self._common(p, geo, fx)
        p.setUniformValue("u_center", float(x), float(y))
        p.setUniformValue1f("u_time", float(frame.tau))
        p.setUniformValue1f("u_open", float(frame.k))
        p.setUniformValue1f("u_backdrop", float(backdrop))
        self.tri.draw()
        p.release()

        self._over_blend()
        g.glViewport(round(x - size / 2), h - round(y - size / 2) - size, size, size)
        self.blit.bind()
        self._bind_tex(0, tex)
        self.blit.setUniformValue1i("u_src", 0)
        self.blit.setUniformValue1f("u_opacity", float(frame.fade))
        self.tri.draw()
        self.blit.release()
        self.S.release()
        img = self._finish_image(w, h)
        if measure:
            self.last_gpu_ms = self.timer.end()
        return img

    def close(self) -> None:
        if self.glw.ctx.makeCurrent(self.glw.surface):
            self.object.close()
            self.sky = None
            self._close_common()
