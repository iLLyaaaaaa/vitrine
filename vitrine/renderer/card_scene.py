"""The card draw stage: the card + its effects, one premultiplied image.

Per frame (styles.py card_frame()): backdrop, rays, magic circle, in-falling
sparks, shadow (card_back) -> the card layer (2x supersampled) -> flash,
shockwave, confetti, glint (card_front) -> bloom -> rating stars (over) ->
finish. Same geometry and blending rules as the gem stand (gem_scene).
"""
from __future__ import annotations

import math

import numpy as np
from PySide6.QtGui import QImage

from .. import cardface, icons
from . import gl as G
from .card import CardRenderer
from .card_timeline import CardFrame
from .gem_scene import GlintTracker, SceneGeometry, StageScene, gem_center
from .styles import card as C
from .timeline import Star


class CardScene(StageScene):
    def __init__(self, glw: G.OffscreenGL) -> None:
        super().__init__(glw)
        self.card = CardRenderer(glw)
        self.fx_back = G.build_program("fullscreen.vert", "card_back.frag")
        self.fx_front = G.build_program("fullscreen.vert", "card_front.frag")
        self.rating = G.build_program("fullscreen.vert", "card_rating.frag")
        self.tracker = GlintTracker(glass_only=False)
        self._prev_layer: np.ndarray | None = None
        self.glint: Star | None = None
        self.back_face = cardface.make_back()
        # the first face loads the fonts (CJK fallback) and the background: ~0.7 s, so not on a hover
        warm = np.zeros((64, 64, 4), np.uint8)
        warm[8:56, 8:56] = 255
        cardface.make_front(warm, "文档 Aa.txt")

    def set_icon(self, asset: icons.IconAsset, rarity: C.Rarity = C.UR) -> None:
        self.rarity = rarity
        front = cardface.make_front(asset.rgba, asset.name, rarity)
        self.card.set_faces(front, self.back_face)
        self._prev_layer = None
        self.tracker.reset()

    def render(self, frame: CardFrame, geo: SceneGeometry, fx: float = 1.0,
               measure: bool = False, backdrop: float = 1.0) -> QImage:
        glw, g = self.glw, self.gl
        glw.make_current()
        fx = max(0.0, min(1.0, fx))
        W, H, f = geo.width, geo.height, geo.f
        self._ensure(W, H)
        if measure:
            self.timer.begin()

        L = max(8, int(round(C.LAYER_PX * f / 2)) * 2)
        gx, gy = gem_center(frame, geo)
        tex = self.card.render_layer(L, frame.yaw, frame.tilt, frame.sweep, zoom=frame.scale, sweep_gain=fx)
        left, top = int(round(gx - L / 2)), int(round(gy - L / 2))
        prev = self._prev_layer
        if prev is not None and prev.shape[0] != L:
            prev = None
        spot = self.tracker.update(prev, frame.tau, frame.k, fx, f)
        self.glint = None
        if spot is not None and not frame.flipped:
            x, y, size, inten = spot
            self.glint = Star(left + x, top + y, size, (1.0, 1.0, 1.0), inten, True)

        def place(s: Star) -> Star:
            return Star(gx + s.x * f, gy + s.y * f, s.size * f, s.col, s.inten, s.front)

        back = [place(s) for s in frame.back_stars]
        front = [place(s) for s in frame.front_stars]
        rating_glow = [Star(geo.obj[0] + r.x * f, gy + r.y * f, 3 * f, (1.0, 0.9, 0.6), r.glow * fx, True)
                       for r in frame.rating if r.glow * fx > 0.01]
        front += rating_glow
        if self.glint:
            front.append(self.glint)

        # -- behind the card
        ox, oy = geo.obj
        k = frame.k
        self.S.bind()
        g.glViewport(0, 0, W, H)
        g.glClearColor(0.0, 0.0, 0.0, 0.0)
        g.glClear(G.GL_COLOR_BUFFER_BIT)
        g.glDisable(0x0BE2)
        p = self.fx_back
        p.bind()
        self._common(p, geo, fx)
        p.setUniformValue("u_obj", float(ox), float(oy))
        p.setUniformValue("u_gem", float(gx), float(gy))
        p.setUniformValue1f("u_ring_y", float(geo.ring_y))
        p.setUniformValue1f("u_backdrop", float(k * 1.3 * fx * backdrop))
        tau = frame.tau
        p.setUniformValue1i("u_rank", self.rarity.stars)
        p.setUniformValue1f("u_reveal", float(tau - C.T_BURST) if frame.flipped else -1.0)
        if not frame.flipped:
            q = frame.charge
            p.setUniformValue("u_ray_col", *[float(c) for c in C.PURPLE])
            p.setUniformValue("u_ray_n", 7.0, 11.0)
            p.setUniformValue1f("u_ray_tau", float(tau * 2))
            p.setUniformValue1f("u_ray_reach", float(60 + 40 * q))
            p.setUniformValue1f("u_ray_amp", float(0.35 + 0.5 * q))
            p.setUniformValue1f("u_ray_k", float(k * (0.25 + 0.75 * q) * fx))
            grow = 0.5 + 0.5 * k
            p.setUniformValue("u_circ_r", float(76 * grow * f), float(18 * grow * f))
            p.setUniformValue1f("u_circ_k", float(k * (0.5 + 0.5 * q) * (0.25 + 0.75 * fx)))
            p.setUniformValue("u_circ_col", *[float(c) for c in C.PURPLE_RING])
        else:
            p.setUniformValue("u_ray_col", *self.rarity.colour)
            p.setUniformValue("u_ray_n", 9.0, 13.0)
            p.setUniformValue1f("u_ray_tau", float(tau))
            p.setUniformValue1f("u_ray_reach", 105.0)
            p.setUniformValue1f("u_ray_amp", 0.65)
            p.setUniformValue1f("u_ray_k", float(k * 0.9 * fx))
            p.setUniformValue("u_circ_r", float(80 * f), float(19 * f))
            p.setUniformValue1f("u_circ_k", float(k * (0.25 + 0.75 * fx)))
            p.setUniformValue("u_circ_col", *self.rarity.colour)
        p.setUniformValue1f("u_circ_phase", float(tau * 2))
        rx = 46 * (0.3 + 0.7 * abs(math.cos(frame.yaw))) * (0.4 + 0.6 * k) * f
        p.setUniformValue("u_shadow", float(ox), float(geo.ring_y), float(max(rx, 1e-3)), float(9 * f))
        p.setUniformValue1f("u_shadow_k", float(k))
        self._stars(p, back)
        self.tri.draw()
        p.release()

        # -- the card
        self._over_blend()
        g.glViewport(left, H - (top + L), L, L)
        b = self.blit
        b.bind()
        self._bind_tex(0, tex)
        b.setUniformValue1i("u_src", 0)
        b.setUniformValue1f("u_opacity", float(frame.fade))
        self.tri.draw()
        b.release()

        # -- flash, shockwave, confetti, glint
        g.glViewport(0, 0, W, H)
        mask = (tex, left, H - top - L, L) if frame.flipped else None
        if front or frame.burst is not None:
            self._glow_blend()
            p = self.fx_front
            p.bind()
            self._common(p, geo, fx)
            p.setUniformValue("u_gem", float(gx), float(gy))
            self._set_mask(p, mask, W, H)
            p.setUniformValue1f("u_burst", -1.0 if frame.burst is None else float(frame.burst))
            p.setUniformValue1f("u_burst_k", float(k * fx))
            self._stars(p, front)
            self.tri.draw()
            p.release()
        self.S.release()

        if fx > 0:
            self._bloom(W, H, f, fx, mask, on_print=0.0)

        # -- rating stars on top
        if frame.rating:
            self.S.bind()
            g.glViewport(0, 0, W, H)
            self._over_blend()
            p = self.rating
            p.bind()
            p.setUniformValue("u_win", float(W), float(H))
            vals = np.array([(ox + r.x * f, gy + r.y * f, r.size * r.scale * f, 0.0) for r in frame.rating],
                            np.float32)
            p.setUniformValue("u_tint", *self.rarity.colour)
            p.setUniformValue1i("u_nrating", len(vals))
            g.glUniform4fv(p.uniformLocation("u_rating"), len(vals), vals.ravel())
            self.tri.draw()
            p.release()
            self.S.release()

        img = self._finish_image(W, H)
        if measure:
            self.last_gpu_ms = self.timer.end()
        # Only the back needs a tracked glint. The revealed face is protected.
        self._prev_layer = (G.qimage_to_rgba(self.card.layer_image())
                            if not frame.flipped and frame.k > 0.6 and fx > 0 else None)
        return img

    def close(self) -> None:
        if not self.glw.ctx.makeCurrent(self.glw.surface):
            return
        self.card.close()
        self.fx_back = self.fx_front = self.rating = None
        self._close_common()
