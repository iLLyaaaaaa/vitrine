"""The gem stand: object + every 2D effect, composed into one premultiplied image.

Per frame (plan 3.3): clear -> background effects (backdrop, rays, shadow,
base ring, sparkles behind) -> object (2x supersampled, its own layer) ->
front sparkles + corner glint -> bloom (bright pass, two blurred levels) ->
finish (alpha lifted to the brightest channel: valid premultiplied output).

Light layers add their colour like the prototype's additive glow, while
their alpha composites "over"; the finish pass makes the result valid for
the layered window again.

Geometry is in window pixels (top-left origin) plus `f` = px per proto px
(u / 48 * size), so every prototype constant scales with the icon size.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
from PySide6.QtGui import QImage

from .. import icons
from . import gl as G
from .object import ObjectRenderer
from .timeline import LAYER_PX, GemFrame, Star

GL_BLEND = 0x0BE2
GL_TEXTURE_MIN_FILTER = 0x2801
GL_TEXTURE_MAG_FILTER = 0x2800
GL_TEXTURE_WRAP_S = 0x2802
GL_TEXTURE_WRAP_T = 0x2803
GL_LINEAR = 0x2601
GL_CLAMP_TO_EDGE = 0x812F
MAX_STARS = 40

GLINT_LUM = 0.75          # prototype: glint when the brightest rim spot passes this


def backdrop_for_luminance(lum: float) -> float:
    """Spotlight darkening for a wallpaper of mean luminance `lum` (0..1).

    The prototype dims the desktop around the stage, which reads as a spotlight
    on a dark wallpaper but as a grey haze on a bright one. Full strength up to
    lum 0.3, fading to 15 % on white.
    """
    return float(min(1.0, max(0.15, 1.0 - (lum - 0.3) / 0.7 * 0.85)))


@dataclass(frozen=True)
class SceneGeometry:
    width: int                       # window size, px
    height: int
    f: float                         # px per proto px
    icon: tuple[float, float]        # icon centre (pop starts here), window px
    obj: tuple[float, float]         # where the object rests, window px
    ring_y: float                    # base ring centre y, window px
    stage: tuple[float, float, float, float]   # full stage rect in window px (may exceed it)


def gem_center(frame: GemFrame, geo: SceneGeometry) -> tuple[float, float]:
    """Object centre for this frame: icon -> stage along s, plus the bob."""
    ix, iy = geo.icon
    ox, oy = geo.obj
    return ix + (ox - ix) * frame.s, iy + (oy - iy) * frame.s + frame.bob * geo.f


def glint_star(layer: np.ndarray, frame: GemFrame, left: float, top: float, f: float,
               fx: float) -> Star | None:
    """Corner glint on the brightest spot of the object layer (prototype rule)."""
    if frame.k <= 0.6 or fx <= 0:
        return None
    # lum = mean(premultiplied rgb) * alpha, in integers on every 2nd pixel
    # (a glint is ~20 px wide, so 2 px steps cannot miss it; ~10x faster)
    sub = layer[::2, ::2]
    lum = sub[..., :3].sum(axis=2, dtype=np.uint32) * sub[..., 3]
    j = int(np.argmax(lum))
    jy, jx = divmod(j, lum.shape[1])
    m = float(lum.flat[j]) / (3 * 255 * 255)
    jy, jx = jy * 2, jx * 2
    thr = GLINT_LUM + 0.2 * (1.0 - fx)          # weaker effects -> rarer glints
    if m <= thr:
        return None
    g = (m - thr) / (1.0 - thr)
    return Star(left + jx, top + jy, (4 + 20 * g) * f, (1.0, 1.0, 1.0), 1.4 * g * frame.k * fx, True)


class GemScene:
    def __init__(self, glw: G.OffscreenGL) -> None:
        self.glw = glw
        glw.make_current()
        self.gl = glw.gl
        self.object = ObjectRenderer(glw)
        self.fx_back = G.build_program("fullscreen.vert", "fx_back.frag")
        self.fx_front = G.build_program("fullscreen.vert", "fx_front.frag")
        self.blit = G.build_program("fullscreen.vert", "blit.frag")
        self.bloom = G.build_program("fullscreen.vert", "bloom.frag")
        self.finish = G.build_program("fullscreen.vert", "finish.frag")
        self.tri = G.FullscreenTriangle(self.gl)
        self.timer = G.GpuTimer()
        self._size = (0, 0)
        self.S = self.F = self.H1a = self.H1b = self.Qa = self.Qb = None
        self.last_gpu_ms = 0.0
        self.glint: Star | None = None
        self._prev_layer: np.ndarray | None = None   # last frame's object layer, for the glint

    def set_icon(self, asset: icons.IconAsset) -> None:
        self.object.set_icon(asset)
        self._prev_layer = None

    def _glow_blend(self) -> None:
        """Glow layers: colour adds (prototype), alpha composites "over"."""
        g = self.gl
        g.glEnable(GL_BLEND)
        g.glBlendFuncSeparate(G.GL_ONE, G.GL_ONE, G.GL_ONE, G.GL_ONE_MINUS_SRC_ALPHA)

    def _over_blend(self) -> None:
        g = self.gl
        g.glEnable(GL_BLEND)
        g.glBlendFunc(G.GL_ONE, G.GL_ONE_MINUS_SRC_ALPHA)

    # ------------------------------------------------------------ targets
    def _ensure(self, w: int, h: int) -> None:
        if (w, h) == self._size:
            return
        self.S = G.render_target(w, h)
        self.F = G.render_target(w, h)
        w2, h2 = max(1, w // 2), max(1, h // 2)
        w4, h4 = max(1, w // 4), max(1, h // 4)
        self.H1a, self.H1b = G.render_target(w2, h2), G.render_target(w2, h2)
        self.Qa, self.Qb = G.render_target(w4, h4), G.render_target(w4, h4)
        self._size = (w, h)

    def _bind_tex(self, unit: int, tex_id: int) -> None:
        g = self.gl
        g.glActiveTexture(G.GL_TEXTURE0 + unit)
        g.glBindTexture(G.GL_TEXTURE_2D, tex_id)
        g.glTexParameteri(G.GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_LINEAR)
        g.glTexParameteri(G.GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_LINEAR)
        g.glTexParameteri(G.GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE)
        g.glTexParameteri(G.GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE)

    # ------------------------------------------------------------ uniforms
    @staticmethod
    def _common(p, geo: SceneGeometry, fx: float) -> None:
        p.setUniformValue("u_win", float(geo.width), float(geo.height))
        p.setUniformValue1f("u_f", float(geo.f))
        p.setUniformValue("u_stage", *[float(x) for x in geo.stage])
        p.setUniformValue1f("u_fx", float(fx))

    def _stars(self, p, stars: list[Star]) -> None:
        stars = stars[:MAX_STARS]
        p.setUniformValue1i("u_nstars", len(stars))
        if not stars:
            return
        # one upload per array instead of 2 x 40 named lookups
        pos = np.array([(s.x, s.y, s.size, s.inten) for s in stars], np.float32)
        col = np.array([s.col for s in stars], np.float32)
        self.gl.glUniform4fv(p.uniformLocation("u_star"), len(stars), pos.ravel())
        self.gl.glUniform3fv(p.uniformLocation("u_star_col"), len(stars), col.ravel())

    # ------------------------------------------------------------ frame
    def render(self, frame: GemFrame, geo: SceneGeometry, fx: float = 1.0,
               measure: bool = False, backdrop: float = 1.0) -> QImage:
        glw, g = self.glw, self.gl
        glw.make_current()
        fx = max(0.0, min(1.0, fx))
        W, H, f = geo.width, geo.height, geo.f
        self._ensure(W, H)
        if measure:
            self.timer.begin()

        # -- object layer (zoomed for the pop instead of resized)
        L = max(8, int(round(LAYER_PX * f / 2)) * 2)
        gx, gy = gem_center(frame, geo)
        obj_tex = self.object.render_layer(L, frame.yaw, frame.tilt, frame.sweep,
                                           zoom=frame.scale, sweep_gain=fx)
        left, top = int(round(gx - L / 2)), int(round(gy - L / 2))
        # glint from the previous frame's layer: reading this frame's back now
        # would stall the GPU in the middle of the frame (16 ms late is invisible)
        self.glint = None
        prev = self._prev_layer
        if prev is not None and prev.shape[0] == L and frame.k > 0.6 and fx > 0:
            self.glint = glint_star(prev, frame, left, top, f, fx)

        ox, oy = geo.obj
        back = [Star(ox + s.x * f, geo.ring_y + s.y * f, s.size * f, s.col, s.inten, s.front)
                for s in frame.stars if not s.front]
        front = [Star(ox + s.x * f, geo.ring_y + s.y * f, s.size * f, s.col, s.inten, s.front)
                 for s in frame.stars if s.front]
        if self.glint:
            front.append(self.glint)

        # -- background effects
        self.S.bind()
        g.glViewport(0, 0, W, H)
        g.glClearColor(0.0, 0.0, 0.0, 0.0)
        g.glClear(G.GL_COLOR_BUFFER_BIT)
        g.glDisable(GL_BLEND)
        p = self.fx_back
        p.bind()
        self._common(p, geo, fx)
        k = frame.k
        p.setUniformValue("u_obj", float(ox), float(oy))
        p.setUniformValue("u_gem", float(gx), float(gy))
        p.setUniformValue1f("u_ring_y", float(geo.ring_y))
        p.setUniformValue1f("u_k", float(k))
        p.setUniformValue1f("u_tau", float(frame.tau))
        p.setUniformValue1f("u_backdrop", float(backdrop))
        rx = 58 * (0.35 + 0.65 * abs(math.cos(frame.yaw))) * (0.4 + 0.6 * k) * f
        p.setUniformValue("u_shadow", float(ox), float(geo.ring_y), float(max(rx, 1e-3)), float(11 * f))
        p.setUniformValue1f("u_shadow_k", float(k * (1 - abs(frame.bob) / 30)))
        p.setUniformValue("u_ring_r", float(72 * (0.5 + 0.5 * frame.ring_grow) * f),
                          float(19 * (0.5 + 0.5 * k) * f))
        self._stars(p, back)
        self.tri.draw()
        p.release()

        # -- object, premultiplied over
        self._over_blend()
        g.glViewport(left, H - (top + L), L, L)
        b = self.blit
        b.bind()
        self._bind_tex(0, obj_tex)
        b.setUniformValue1i("u_src", 0)
        b.setUniformValue1f("u_opacity", float(frame.fade))
        self.tri.draw()
        b.release()

        # -- front sparkles + glint
        g.glViewport(0, 0, W, H)
        if front:
            self._glow_blend()
            p = self.fx_front
            p.bind()
            self._common(p, geo, fx)
            self._stars(p, front)
            self.tri.draw()
            p.release()
        self.S.release()

        # -- bloom
        if fx > 0:
            self._bloom(W, H, f, fx)

        # -- make it valid premultiplied alpha
        g.glDisable(GL_BLEND)
        self.F.bind()
        g.glViewport(0, 0, W, H)
        p = self.finish
        p.bind()
        self._bind_tex(0, self.S.texture())
        p.setUniformValue1i("u_src", 0)
        self.tri.draw()
        p.release()
        self.F.release()

        if measure:
            self.last_gpu_ms = self.timer.end()
        img = self.F.toImage(True)
        # keep this frame's object layer for the next frame's glint
        self._prev_layer = G.qimage_to_rgba(self.object.layer_image()) if frame.k > 0.6 and fx > 0 else None
        return img

    def _pass(self, target, w, h, mode, src, texel, direction=(0.0, 0.0), sigma=1.0) -> None:
        g, p = self.gl, self.bloom
        target.bind()
        g.glViewport(0, 0, w, h)
        p.bind()
        self._bind_tex(0, src)
        p.setUniformValue1i("u_src", 0)
        p.setUniformValue1i("u_mode", mode)
        p.setUniformValue("u_texel", float(texel[0]), float(texel[1]))
        p.setUniformValue("u_dir", float(direction[0]), float(direction[1]))
        p.setUniformValue1f("u_sigma", float(sigma))
        self.tri.draw()
        p.release()
        target.release()

    def _bloom(self, W: int, H: int, f: float, fx: float) -> None:
        g = self.gl
        g.glDisable(GL_BLEND)
        w2, h2 = self.H1a.width(), self.H1a.height()
        w4, h4 = self.Qa.width(), self.Qa.height()
        t1 = (1.0 / w2, 1.0 / h2)
        t4 = (1.0 / w4, 1.0 / h4)
        # bright pass at half size, then blur 5 px (full-size px) -> b1
        self._pass(self.H1a, w2, h2, 0, self.S.texture(), (1.0 / W, 1.0 / H))
        s1 = max(0.5, 5.0 * f / 2)
        self._pass(self.H1b, w2, h2, 1, self.H1a.texture(), t1, (1, 0), s1)
        self._pass(self.H1a, w2, h2, 1, self.H1b.texture(), t1, (0, 1), s1)
        # quarter size from b1, blur to ~16 px in total -> b2
        self._pass(self.Qa, w4, h4, 3, self.H1a.texture(), t1)
        s2 = max(0.5, math.sqrt(16.0 ** 2 - 5.0 ** 2) * f / 4)
        self._pass(self.Qb, w4, h4, 1, self.Qa.texture(), t4, (1, 0), s2)
        self._pass(self.Qa, w4, h4, 1, self.Qb.texture(), t4, (0, 1), s2)
        # add back onto the stage as a glow layer
        self.S.bind()
        g.glViewport(0, 0, W, H)
        self._glow_blend()
        p = self.bloom
        p.bind()
        self._bind_tex(0, self.H1a.texture())
        self._bind_tex(1, self.Qa.texture())
        p.setUniformValue1i("u_src", 0)
        p.setUniformValue1i("u_src2", 1)
        p.setUniformValue1i("u_mode", 2)
        p.setUniformValue1f("u_gain", float(fx))
        self.tri.draw()
        p.release()
        self.S.release()
        g.glDisable(GL_BLEND)

    def close(self) -> None:
        if not self.glw.ctx.makeCurrent(self.glw.surface):
            return
        self.object.close()
        self.S = self.F = self.H1a = self.H1b = self.Qa = self.Qb = None
        self.fx_back = self.fx_front = self.blit = self.bloom = self.finish = None
        self.tri.vao.destroy()
        self.timer.q.destroy()
