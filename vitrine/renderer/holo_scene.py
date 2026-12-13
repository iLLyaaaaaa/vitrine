"""The hologram stage: projector, beam, rings, the icon, data particles.

Per frame (styles.py holo_frame(), v2): backdrop, projector disc, beam and
dashed rings (holo_back) -> the icon layer (2x supersampled, hologram look)
drawn with scan lines, the moving band, flicker, the bottom-up reveal and
the one short glitch (holo_layer) -> data particles (holo_front) -> bloom ->
finish. Same geometry and blending rules as the other styles (gem_scene).
"""
from __future__ import annotations

import random

import numpy as np
from PySide6.QtGui import QImage

from .. import icons
from . import gl as G
from .gem_scene import SceneGeometry, StageScene
from .holo_timeline import HoloFrame
from .name_label import make_label
from .object import ObjectRenderer
from .styles import holo as H
from .timeline import LAYER_PX, Star


def holo_center(frame: HoloFrame, geo: SceneGeometry) -> tuple[float, float]:
    """Layer centre: above the icon (bob included), sinking into the base on retract."""
    ox, oy = geo.obj
    gy = oy + frame.bob * geo.f
    base_y = oy + H.BASE_BELOW * geo.f
    return ox, base_y - (base_y - gy) * frame.lift


class HoloScene(StageScene):
    def __init__(self, glw: G.OffscreenGL) -> None:
        super().__init__(glw)
        self.variant = None
        self.object = ObjectRenderer(glw, look="holo")
        self.fx_back = G.build_program("fullscreen.vert", "holo_back.frag")
        self.layer = G.build_program("fullscreen.vert", "holo_layer.frag")
        self.fx_front = G.build_program("fullscreen.vert", "holo_front.frag")
        warm = np.zeros((64, 64, 4), np.uint8)
        warm[4:60, 4:60] = 255
        make_label("文档 Aa.txt", warm)

    def set_icon(self, asset: icons.IconAsset) -> None:
        """Like the gem: items with generic icons carry their name on the face."""
        label = None
        if asset.wants_label and asset.name:
            label = make_label(asset.name, asset.rgba, keep_ext=asset.category != "folder")
        self.object.set_icon(asset, label=label)
        self.variant = random.choice([i for i in range(len(H.PALETTES)) if i != self.variant])

    def render(self, frame: HoloFrame, geo: SceneGeometry, fx: float = 1.0,
               measure: bool = False, backdrop: float = 1.0) -> QImage:
        glw, g = self.glw, self.gl
        glw.make_current()
        fx = max(0.0, min(1.0, fx))
        W, H_, f = geo.width, geo.height, geo.f
        self._ensure(W, H_)
        if measure:
            self.timer.begin()

        L = max(8, int(round(LAYER_PX * f / 2)) * 2)
        tex = self.object.render_layer(L, frame.yaw, frame.tilt)
        ox, oy = geo.obj
        gy = oy + frame.bob * f
        base_y = oy + H.BASE_BELOW * f
        k = frame.k
        colour = H.PALETTES[self.variant]

        # -- behind the icon
        self.S.bind()
        g.glViewport(0, 0, W, H_)
        g.glClearColor(0.0, 0.0, 0.0, 0.0)
        g.glClear(G.GL_COLOR_BUFFER_BIT)
        g.glDisable(0x0BE2)
        p = self.fx_back
        p.bind()
        self._common(p, geo, fx)
        p.setUniformValue("u_obj", float(ox), float(oy))
        p.setUniformValue1f("u_gy", float(gy))
        p.setUniformValue1f("u_base_y", float(base_y))
        p.setUniformValue("u_base_r", *[float(x) for x in H.BASE_R])
        p.setUniformValue1f("u_k", float(k))
        p.setUniformValue1f("u_base_k", float(frame.base_k))
        p.setUniformValue1f("u_tau", float(frame.tau))
        p.setUniformValue1f("u_flick", float(frame.flicker))
        p.setUniformValue1f("u_backdrop", float(k * H.BACKDROP_GAIN * fx * backdrop))
        p.setUniformValue("u_beam_w", *[float(x) for x in H.BEAM_W])
        p.setUniformValue1f("u_beam_above", float(H.BEAM_ABOVE))
        p.setUniformValue1f("u_beam_gain", float(H.BEAM_GAIN))
        rings = np.array(H.RINGS, np.float32)
        g.glUniform3fv(p.uniformLocation("u_rings"), 3, rings.ravel())
        p.setUniformValue1f("u_ring_gain", float(H.RING_GAIN))
        p.setUniformValue("u_col", *colour)
        p.setUniformValue1i("u_variant", self.variant)
        scan_y = frame.reveal - LAYER_PX/2 if frame.phase == "pop" else -120.0
        p.setUniformValue1f("u_scan_y", float(scan_y))
        self._stars(p, [])
        self.tri.draw()
        p.release()

        # -- the icon layer (scaled down on retract, like the prototype's resize)
        cx, cy = holo_center(frame, geo)
        Ls = max(2, int(round(L * frame.scale)))
        left, top = int(round(cx - Ls / 2)), int(round(cy - Ls / 2))
        self._over_blend()
        g.glViewport(left, H_ - (top + Ls), Ls, Ls)
        p = self.layer
        p.bind()
        self._bind_tex(0, tex)
        p.setUniformValue1i("u_src", 0)
        p.setUniformValue1f("u_tau", float(frame.tau))
        p.setUniformValue1f("u_k", float(k))
        p.setUniformValue1f("u_flick", float(frame.flicker))
        p.setUniformValue1f("u_reveal", -1.0 if frame.reveal is None else float(frame.reveal))
        bands = frame.glitch or []
        p.setUniformValue1i("u_nglitch", len(bands))
        if bands:
            vals = np.array([(b.y0, b.h, b.shift) for b in bands], np.float32)
            g.glUniform3fv(p.uniformLocation("u_glitch"), len(bands), vals.ravel())
        p.setUniformValue1f("u_split", float(H.GLITCH_SPLIT) if bands else 0.0)
        p.setUniformValue1f("u_scan_period", float(H.SCAN_PERIOD))
        p.setUniformValue1f("u_scan_depth", float(H.SCAN_DEPTH))
        p.setUniformValue1f("u_band_gain", float(H.BAND_GAIN))
        self.tri.draw()
        p.release()

        # Block particle and bloom light on the projected print, including text.
        mask = (tex, left, H_ - top - Ls, Ls)
        # -- data particles
        g.glViewport(0, 0, W, H_)
        bits = [Star(ox + x * f, oy + y * f, 2 * f, colour, inten, True)
                for x, y, inten in frame.data if inten > 0.002]
        if bits:
            self._glow_blend()
            p = self.fx_front
            p.bind()
            self._common(p, geo, fx)
            p.setUniformValue("u_col", *colour)
            self._set_mask(p, mask, W, H_, on_print=0.0)
            self._stars(p, bits)
            self.tri.draw()
            p.release()
        self.S.release()

        if fx > 0:
            self._bloom(W, H_, f, fx, mask, on_print=0.0)

        img = self._finish_image(W, H_)
        if measure:
            self.last_gpu_ms = self.timer.end()
        return img

    def close(self) -> None:
        if not self.glw.ctx.makeCurrent(self.glw.surface):
            return
        self.object.close()
        self.fx_back = self.layer = self.fx_front = None
        self._close_common()
