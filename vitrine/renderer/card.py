"""The card object (card draw style): ray-marched slab, 2x supersampled.

    r = CardRenderer(glw)
    r.set_faces(front_rgba, back_rgba)      # cardface.make_front / make_back
    tex = r.render_layer(220, yaw, tilt)    # GL texture id, premultiplied

The layer is square; its size maps to the prototype's 220 px card layer
(half view width styles.card.VW).
"""
from __future__ import annotations

import numpy as np
from PySide6.QtGui import QImage

from . import gl as G
from .object import CAMD, SUPERSAMPLE, _SRGB_LUT
from .styles import card as C


def face_texture_data(rgba: np.ndarray) -> np.ndarray:
    """sRGB uint8 face (alpha = foil weight) -> linear float, foil weight kept as is."""
    out = np.empty(rgba.shape, np.float32)
    out[..., :3] = _SRGB_LUT[rgba[..., :3]]
    out[..., 3] = rgba[..., 3].astype(np.float32) / 255.0
    return out


class CardRenderer:
    def __init__(self, glw: G.OffscreenGL) -> None:
        self.glw = glw
        glw.make_current()
        self.gl = glw.gl
        self.prog = G.build_program("fullscreen.vert", "card.frag")
        self.down_prog = G.build_program("fullscreen.vert", "downsample2x.frag")
        self.tri = G.FullscreenTriangle(self.gl)
        self.front_tex = None
        self.back_tex = None
        self._back_id: int | None = None
        self._size = 0
        self._big = self._out = None

    def set_faces(self, front: np.ndarray, back: np.ndarray) -> None:
        self.glw.make_current()
        if self.front_tex is not None:
            self.front_tex.destroy()
        self.front_tex = G.float_texture(face_texture_data(front), mipmaps=True)
        if self.back_tex is None or self._back_id != id(back):      # the back never changes
            if self.back_tex is not None:
                self.back_tex.destroy()
            self.back_tex = G.float_texture(face_texture_data(back), mipmaps=True)
            self._back_id = id(back)

    def _ensure_targets(self, size: int) -> None:
        if size == self._size:
            return
        self._big = G.render_target(size * SUPERSAMPLE, size * SUPERSAMPLE)
        self._out = G.render_target(size, size)
        self._size = size

    def render_layer(self, size: int, yaw: float, tilt: float, sweep: float | None = None,
                     zoom: float = 1.0, sweep_gain: float = 1.0) -> int:
        if self.front_tex is None:
            raise RuntimeError("set_faces() first")
        g = self.gl
        self.glw.make_current()
        self._ensure_targets(size)
        big = size * SUPERSAMPLE
        self._big.bind()
        g.glViewport(0, 0, big, big)
        g.glClearColor(0.0, 0.0, 0.0, 0.0)
        g.glClear(G.GL_COLOR_BUFFER_BIT)
        p = self.prog
        p.bind()
        p.setUniformValue("u_res", float(big), float(big))
        for name, val in (("u_vw", C.VW), ("u_camd", CAMD), ("u_yaw", yaw), ("u_tilt", tilt),
                          ("u_zoom", max(zoom, 1e-3)), ("u_ht", C.HALF_THICKNESS),
                          ("u_rc", C.CORNER_RADIUS), ("u_e", C.EDGE_ROUND), ("u_irid", C.IRID_GAIN * sweep_gain),
                          ("u_sweep", -10.0 if sweep is None else sweep), ("u_sweep_gain", sweep_gain)):
            p.setUniformValue1f(name, float(val))
        p.setUniformValue("u_half", float(C.HALF_W), float(C.HALF_H))
        p.setUniformValue("u_gold", *[float(x) for x in C.GOLD])
        self.front_tex.bind(0)
        self.back_tex.bind(1)
        p.setUniformValue1i("u_front", 0)
        p.setUniformValue1i("u_back", 1)
        self.tri.draw()
        p.release()
        self._big.release()

        self._out.bind()
        g.glViewport(0, 0, size, size)
        g.glClear(G.GL_COLOR_BUFFER_BIT)
        d = self.down_prog
        d.bind()
        g.glActiveTexture(G.GL_TEXTURE0)
        g.glBindTexture(G.GL_TEXTURE_2D, self._big.texture())
        d.setUniformValue1i("u_src", 0)
        self.tri.draw()
        d.release()
        self._out.release()
        return self._out.texture()

    def layer_image(self) -> QImage:
        return self._out.toImage(True)

    def close(self) -> None:
        if not self.glw.ctx.makeCurrent(self.glw.surface):
            return
        for t in (self.front_tex, self.back_tex):
            if t is not None:
                t.destroy()
        self.front_tex = self.back_tex = None
        self._big = self._out = None
        self.prog = self.down_prog = None
        self.tri.vao.destroy()
