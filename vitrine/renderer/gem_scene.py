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
import random
from dataclasses import dataclass

import cv2
import numpy as np
from PySide6.QtGui import QImage

from .. import icons
from . import gl as G
from .name_label import make_label
from .object import GLASS_MAX, ObjectRenderer
from .timeline import LAYER_PX, GemFrame, Star

GL_BLEND = 0x0BE2
GL_TEXTURE_MIN_FILTER = 0x2801
GL_TEXTURE_MAG_FILTER = 0x2800
GL_TEXTURE_WRAP_S = 0x2802
GL_TEXTURE_WRAP_T = 0x2803
GL_LINEAR = 0x2601
GL_CLAMP_TO_EDGE = 0x812F
MAX_STARS = 64              # keep in step with fx_common.glsl

GLINT_LUM = 0.75          # prototype: glint when the brightest rim spot passes this
GLINT_GAIN = 1.0          # peak glint strength (prototype 1.4; S4 round 2: less light over the icon)
GLINT_SIZE = (4, 14)      # proto px: size = a + b * strength (prototype 4 + 20)
PRINT_ALPHA = 0.9         # acrylic layer: alpha above this is the printed icon, below is glass
BLOOM_ON_PRINT = 0.15     # how much bloom may fall on the printed icon
SPARKS_ON_PRINT = 0.35    # how much of a front sparkle / the glint shows over it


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


def layer_luminance(layer: np.ndarray, glass_only: bool = False) -> tuple[np.ndarray, np.ndarray]:
    """(raw, smoothed) brightness of an object layer on every 2nd pixel.

    lum = mean(premultiplied rgb) * alpha (the prototype's measure), 0..1.
    `glass_only` (acrylic look): the printed icon (alpha > PRINT_ALPHA) never
    glints, so the star sits on the rim; glass brightness is rescaled from its
    0..GLASS_MAX range to 0..1.
    The smoothed map (Gaussian, ~4 px) has one broad peak per highlight
    instead of a speckle of single bright pixels, so its maximum moves
    smoothly as the object turns.
    """
    sub = layer[::2, ::2]
    if glass_only:
        rgb = sub[..., :3].sum(axis=2, dtype=np.uint32).astype(np.float32) / (3 * 255 * GLASS_MAX)
        raw = np.where(sub[..., 3] > PRINT_ALPHA * 255, 0.0, rgb).astype(np.float32)
    else:
        raw = (sub[..., :3].sum(axis=2, dtype=np.uint32) * sub[..., 3]).astype(np.float32) / (3 * 255 * 255)
    return raw, cv2.GaussianBlur(raw, (0, 0), 2.0)


def peak(smooth: np.ndarray, raw: np.ndarray, near: tuple[float, float] | None = None,
         radius: float = 0.0) -> tuple[float, float, float]:
    """Brightest smoothed spot (x, y, raw brightness there), layer px.

    With `near`, only within `radius` layer px of that point.
    """
    h, w = smooth.shape
    x0 = y0 = 0
    area = smooth
    if near is not None:
        cx, cy, r = near[0] / 2, near[1] / 2, max(1.0, radius / 2)
        x0, x1 = max(0, int(cx - r)), min(w, int(cx + r) + 1)
        y0, y1 = max(0, int(cy - r)), min(h, int(cy + r) + 1)
        if x1 <= x0 or y1 <= y0:
            return near[0], near[1], 0.0
        area = smooth[y0:y1, x0:x1]
    j = int(np.argmax(area))
    jy, jx = divmod(j, area.shape[1])
    jy, jx = jy + y0, jx + x0
    m = float(raw[max(0, jy - 1):jy + 2, max(0, jx - 1):jx + 2].max())
    return jx * 2.0, jy * 2.0, m


class GlintTracker:
    """The corner glint: the prototype's "star on the brightest rim spot", made steady.

    Picking the single brightest pixel every frame makes the star jump between
    highlights (worst on irregular outlines, where several spots are about as
    bright). Instead the glint keeps to its highlight while that stays nearly
    the brightest, glides with it, and when another spot clearly wins it fades
    out where it is and fades in at the new spot; it never teleports while
    visible. Strength and size are smoothed too.
    Positions are object-layer px (they move with the object).
    """
    FOLLOW_T = 0.07     # s, position / size smoothing
    RISE_T = 0.10       # s, fade in
    FALL_T = 0.09       # s, fade out
    STAY = 0.80         # keep the current highlight while it has 80 % of the best
    NEAR = 14.0         # proto px: "the same highlight" radius
    GONE = 0.03         # below this strength the glint may move

    def __init__(self, glass_only: bool = False) -> None:
        self.glass_only = glass_only
        self.reset()

    def reset(self) -> None:
        self.x: float | None = None
        self.y = 0.0
        self.size = 0.0
        self.inten = 0.0
        self.t: float | None = None
        self.jumps = 0

    def update(self, layer: np.ndarray | None, t: float, k: float, fx: float,
               f: float) -> tuple[float, float, float, float] | None:
        """Advance to time `t` (s); returns (x, y, size, intensity) or None."""
        if self.t is None or t < self.t or t - self.t > 0.25:
            dt = 1 / 60
            if self.t is not None and t < self.t:     # a new timeline
                self.reset()
        else:
            dt = t - self.t
        self.t = t
        target, cand = 0.0, None
        if layer is not None and k > 0.6 and fx > 0:
            raw, smooth = layer_luminance(layer, self.glass_only)
            thr = GLINT_LUM + 0.2 * (1.0 - fx)        # weaker effects -> rarer glints
            gx, gy, gm = peak(smooth, raw)
            cand = (gx, gy, gm)
            if self.x is not None:
                lx, ly, lm = peak(smooth, raw, (self.x, self.y), self.NEAR * f)
                if lm >= self.STAY * gm:
                    cand = (lx, ly, lm)
            g = max(0.0, (cand[2] - thr) / (1.0 - thr))
            target = GLINT_GAIN * g * k * fx
            size_target = (GLINT_SIZE[0] + GLINT_SIZE[1] * g) * f
        if cand is not None and target > 0:
            far = self.x is None or math.hypot(cand[0] - self.x, cand[1] - self.y) > self.NEAR * f
            if far and self.inten > self.GONE:
                target = 0.0                          # fade out here first
            else:
                if far:                               # invisible: move freely
                    self.x, self.y, self.size = cand[0], cand[1], size_target
                    self.jumps += 1
                a = 1 - math.exp(-dt / self.FOLLOW_T)
                self.x += (cand[0] - self.x) * a
                self.y += (cand[1] - self.y) * a
                self.size += (size_target - self.size) * a
        tau = self.RISE_T if target > self.inten else self.FALL_T
        self.inten += (target - self.inten) * (1 - math.exp(-dt / tau))
        if self.x is None or self.inten < 0.01:
            return None
        return self.x, self.y, self.size, self.inten


class StageScene:
    """What every style's scene shares: render targets, blending, the star
    uniforms, bloom and the finishing pass (S5: split out of GemScene)."""

    def __init__(self, glw: G.OffscreenGL) -> None:
        self.glw = glw
        glw.make_current()
        self.gl = glw.gl
        self.blit = G.build_program("fullscreen.vert", "blit.frag")
        self.bloom = G.build_program("fullscreen.vert", "bloom.frag")
        self.finish = G.build_program("fullscreen.vert", "finish.frag")
        self.tri = G.FullscreenTriangle(self.gl)
        self.timer = G.GpuTimer()
        self._size = (0, 0)
        self.S = self.F = self.H1a = self.H1b = self.Qa = self.Qb = None
        self.last_gpu_ms = 0.0

    def _finish_image(self, W: int, H: int) -> QImage:
        """S -> F with alpha lifted to the brightest channel; read back."""
        g = self.gl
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
        return self.F.toImage(True)

    def _close_common(self) -> None:
        self.S = self.F = self.H1a = self.H1b = self.Qa = self.Qb = None
        self.blit = self.bloom = self.finish = None
        self.tri.vao.destroy()
        # drop the timer query while the context is current; calling destroy() on it
        # first makes its later deletion crash (seen once scenes were freed, S7)
        self.timer.q = None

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

    def _set_mask(self, p, mask, W: int, H: int, on_print: float = BLOOM_ON_PRINT) -> None:
        """Object layer as a print mask (print_mask.glsl; None: no mask)."""
        p.setUniformValue("u_win", float(W), float(H))
        p.setUniformValue1f("u_on_print", on_print)
        if mask is None:
            p.setUniformValue1i("u_mask_on", 0)
            return
        tex, x0, y0, size = mask
        self._bind_tex(2, tex)
        p.setUniformValue1i("u_obj", 2)
        p.setUniformValue1i("u_mask_on", 1)
        p.setUniformValue("u_obj_rect", float(x0), float(y0), float(size))
        p.setUniformValue1f("u_print_alpha", PRINT_ALPHA)

    def _pass(self, target, w, h, mode, src, texel, direction=(0.0, 0.0), sigma=1.0, mask=None,
              win=(1, 1)) -> None:
        g, p = self.gl, self.bloom
        target.bind()
        g.glViewport(0, 0, w, h)
        p.bind()
        self._set_mask(p, mask, *win)
        self._bind_tex(0, src)
        p.setUniformValue1i("u_src", 0)
        p.setUniformValue1i("u_mode", mode)
        p.setUniformValue("u_texel", float(texel[0]), float(texel[1]))
        p.setUniformValue("u_dir", float(direction[0]), float(direction[1]))
        p.setUniformValue1f("u_sigma", float(sigma))
        self.tri.draw()
        p.release()
        target.release()

    def _bloom(self, W: int, H: int, f: float, fx: float, mask=None, on_print=BLOOM_ON_PRINT) -> None:
        g = self.gl
        g.glDisable(GL_BLEND)
        w2, h2 = self.H1a.width(), self.H1a.height()
        w4, h4 = self.Qa.width(), self.Qa.height()
        t1 = (1.0 / w2, 1.0 / h2)
        t4 = (1.0 / w4, 1.0 / h4)
        # bright pass at half size, then blur 5 px (full-size px) -> b1
        self._pass(self.H1a, w2, h2, 0, self.S.texture(), (1.0 / W, 1.0 / H), mask=mask, win=(W, H))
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
        self._set_mask(p, mask, W, H, on_print)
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


def prism_tint(rgba: np.ndarray) -> tuple[float, float, float]:
    """Sample opaque colour accents once per icon, ignoring neutral paper and shadows."""
    sample = rgba[::4, ::4]
    rgb = sample[sample[..., 3] >= 160, :3].astype(np.float32)
    if len(rgb):
        chroma = np.ptp(rgb, axis=1)
        if chroma.max() >= 32:
            colour = np.average(rgb, axis=0, weights=chroma ** 2)
            spread = np.ptp(colour)
            if spread >= 24:
                return tuple(float(x) for x in 0.22 + 0.78 * (colour - colour.min()) / spread)
    return (0.34, 0.76, 1.0)


class AcrylicScene(StageScene):
    """A shaped acrylic plaque with the desktop name printed on generic icons."""

    def __init__(self, glw: G.OffscreenGL) -> None:
        super().__init__(glw)
        self.object = ObjectRenderer(glw)
        # load the fonts now (CJK fallback takes ~0.1 s), not on the first hover
        warm = np.zeros((64, 64, 4), np.uint8)
        warm[4:60, 4:60] = 255
        make_label("文档 Aa.txt", warm)

    def set_icon(self, asset: icons.IconAsset) -> None:
        """The object for `asset`; items with generic icons get their name
        printed on the front (name_label)."""
        label = None
        if asset.wants_label and asset.name:
            label = make_label(asset.name, asset.rgba, keep_ext=asset.category != "folder")
        self.object.set_icon(asset, label=label)


class BackdropScene(AcrylicScene):
    """One procedural backdrop behind a readable acrylic plaque."""
    shader: str
    tint: tuple[float, float, float]
    follow_object = True
    variant_count = 1
    variant: int | None = None

    def set_icon(self, asset: icons.IconAsset) -> None:
        super().set_icon(asset)
        if self.variant_count > 1:
            self.variant = random.choice([v for v in range(self.variant_count) if v != self.variant])

    def __init__(self, glw: G.OffscreenGL) -> None:
        super().__init__(glw)
        self.background = G.build_program("fullscreen.vert", self.shader)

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
                                       zoom=frame.scale, sweep_gain=fx, tint=self.tint)

        # Compose behind the plaque. Analytic halos need no bloom or glint readback.
        self.S.bind()
        g.glDisable(GL_BLEND)
        g.glViewport(0, 0, w, h)
        p = self.background
        p.bind()
        self._common(p, geo, fx)
        cx, cy = (x, y) if self.follow_object else geo.obj
        p.setUniformValue("u_center", float(cx), float(cy))
        p.setUniformValue1f("u_time", float(frame.tau))
        p.setUniformValue1f("u_open", float(frame.k))
        p.setUniformValue1f("u_backdrop", float(backdrop))
        if self.variant is not None:
            p.setUniformValue1i("u_variant", self.variant)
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
            self.background = None
            self._close_common()


class GemScene(AcrylicScene):
    def __init__(self, glw: G.OffscreenGL, prism: bool = False) -> None:
        super().__init__(glw)
        self.prism = prism
        self.tint = (0.0, 0.0, 0.0)
        self.fx_back = G.build_program("fullscreen.vert", "fx_back.frag")
        self.fx_front = G.build_program("fullscreen.vert", "fx_front.frag")
        self.glint: Star | None = None
        self.tracker = GlintTracker(glass_only=self.object.look == "acrylic")
        self._prev_layer: np.ndarray | None = None   # last frame's object layer, for the glint

    def set_icon(self, asset: icons.IconAsset) -> None:
        super().set_icon(asset)
        if self.prism:
            self.tint = prism_tint(asset.rgba)
        self._prev_layer = None
        self.tracker.reset()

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
                                           zoom=frame.scale, sweep_gain=fx, tint=self.tint)
        left, top = int(round(gx - L / 2)), int(round(gy - L / 2))
        # glint from the previous frame's layer: reading this frame's back now
        # would stall the GPU in the middle of the frame (16 ms late is invisible)
        prev = self._prev_layer
        if prev is not None and prev.shape[0] != L:
            prev = None
        spot = self.tracker.update(prev, frame.tau, frame.k, fx, f)
        self.glint = None
        if spot is not None:
            x, y, size, inten = spot
            self.glint = Star(left + x, top + y, size, (1.0, 1.0, 1.0), inten, True)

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
        p.setUniformValue("u_tint", *self.tint)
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

        # -- front sparkles + glint (dimmed over the printed icon)
        g.glViewport(0, 0, W, H)
        mask = (obj_tex, left, H - (top + L), L) if self.object.look == "acrylic" else None
        if front:
            self._glow_blend()
            p = self.fx_front
            p.bind()
            self._common(p, geo, fx)
            self._set_mask(p, mask, W, H, 0.0 if self.prism else SPARKS_ON_PRINT)
            self._stars(p, front)
            self.tri.draw()
            p.release()
        self.S.release()

        # -- bloom (kept off the printed icon: acrylic look)
        if fx > 0:
            self._bloom(W, H, f, fx, mask, 0.0 if self.prism else BLOOM_ON_PRINT)

        # -- make it valid premultiplied alpha
        img = self._finish_image(W, H)
        if measure:
            self.last_gpu_ms = self.timer.end()
        # keep this frame's object layer for the next frame's glint
        self._prev_layer = G.qimage_to_rgba(self.object.layer_image()) if frame.k > 0.6 and fx > 0 else None
        return img

    def close(self) -> None:
        if not self.glw.ctx.makeCurrent(self.glw.surface):
            return
        self.object.close()
        self.fx_back = self.fx_front = None
        self._close_common()
