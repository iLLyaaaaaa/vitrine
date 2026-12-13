"""The 3D icon object: ray-marched SDF, 2x supersampled, premultiplied readback.

    r = ObjectRenderer(OffscreenGL(16, 16, 0))
    r.set_icon(asset)                     # an icons.IconAsset from S2
    img = r.render(220, yaw, tilt)        # QImage, premultiplied, 220 x 220
    r.last_gpu_ms                         # GL_TIME_ELAPSED of that frame

The layer is square. Its pixel size maps to the prototype's 220 px gem layer:
the object's half size (1 world unit) is size / 2 / VW px.
"""
from __future__ import annotations

import logging

import numpy as np
from PySide6.QtGui import QImage

from .. import icons
from . import gl as G
from .styles import gem

log = logging.getLogger("vitrine.renderer")

VW = 1.75          # half view width at the object plane (world units), prototype
CAMD = 6.0         # camera distance, prototype
SUPERSAMPLE = 2
GLASS_MAX = 0.88   # acrylic: glass alpha never exceeds this, the print reaches 1 (object.frag)


def srgb_to_linear(c: np.ndarray) -> np.ndarray:
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)


_SRGB_LUT = srgb_to_linear(np.arange(256, dtype=np.float64) / 255.0).astype(np.float32)


def icon_texture_data(rgba: np.ndarray) -> np.ndarray:
    """Straight sRGB uint8 -> premultiplied linear float (what the prototype samples)."""
    alpha = rgba[..., 3:4].astype(np.float32) / 255.0
    out = np.empty(rgba.shape, np.float32)
    out[..., :3] = _SRGB_LUT[rgba[..., :3]] * alpha
    out[..., 3:] = alpha
    return out


class ShapeParams:
    """Uniform values that describe one icon's shape (pure; testable without GL)."""

    def __init__(self, asset: icons.IconAsset, half_thickness: float | None = None,
                 bevel: float = gem.BEVEL, force_sdf: bool = False, look: str = "acrylic") -> None:
        if look not in gem.LOOKS + ("holo",):
            raise ValueError(f"unknown look {look!r}")
        self.look = look
        box = asset.box or icons.RoundedBox(0.0, 0.0, 0.88, 0.88, 0.3)
        self.kind = 1 if (asset.kind == "sdf" or force_sdf) else 0
        self.box = (box.cx, box.cy, box.hx, box.hy)
        self.box_r = box.r
        # icon units per world unit: the content's longest half side becomes 1
        self.k = max(box.hx, box.hy)
        # bevel scales with the shape's deepest inside distance (plan 3.2, S2 note)
        inscribed = asset.inscribed if asset.inscribed > 0 else min(box.hx, box.hy)
        if look == "holo":
            # hologram (S6): a thin plate in the icon's outline, slightly rounded edges
            from .styles import holo
            self.half_thickness = holo.HALF_THICKNESS if half_thickness is None else half_thickness
            self.bevel = holo.EDGE_ROUND
            self.margin = 0.0
            self.bound = 1.45
        elif look == "proto":
            self.half_thickness = gem.HALF_THICKNESS if half_thickness is None else half_thickness
            self.bevel = bevel * min(1.0, inscribed / self.k)
            self.margin = 0.0
            self.bound = 1.45
        else:
            # a fully rounded rim; the clear border keeps even thin parts at
            # least 2 x margin wide, so the rim always fits
            self.half_thickness = gem.ACRYLIC_HALF_THICKNESS if half_thickness is None else half_thickness
            self.bevel = self.half_thickness
            self.margin = gem.ACRYLIC_MARGIN
            self.bound = 1.45 + 1.5 * self.margin
        self.step = 1.0 if self.kind == 0 else 0.9
        self.edge = tuple(float(x) for x in srgb_to_linear(np.array(asset.edge_rgb)))


class ObjectRenderer:
    def __init__(self, glw: G.OffscreenGL, look: str = "acrylic") -> None:
        self.glw = glw
        self.look = look
        glw.make_current()
        self.gl = glw.gl
        self.obj_prog = G.build_program("fullscreen.vert", "object.frag")
        self.down_prog = G.build_program("fullscreen.vert", "downsample2x.frag")
        self.tri = G.FullscreenTriangle(self.gl)
        self.timer = G.GpuTimer()
        self.icon_tex = None
        self.sdf_tex = None
        self.label_tex = None
        self.label_cu = 0.5
        self.shape: ShapeParams | None = None
        self._size = 0
        self._big = self._out = None
        self.last_gpu_ms = 0.0
        # a 1x1 stand-in so the sdf sampler is always bound to something valid
        self._dummy_sdf = G.float_texture(np.ones((1, 1), np.float32))

    # ------------------------------------------------------------ icon
    def set_icon(self, asset: icons.IconAsset, force_sdf: bool = False, look: str | None = None,
                 label: np.ndarray | None = None) -> None:
        """`label`: straight RGBA (any square size) printed over the icon's front
        (name_label.make_label), or None."""
        self.glw.make_current()
        self._free_icon()
        self.shape = ShapeParams(asset, force_sdf=force_sdf, look=look or self.look)
        self.icon_tex = G.float_texture(icon_texture_data(asset.rgba), mipmaps=True)
        self.label_cu = 0.5
        if label is not None:
            self.label_tex = G.float_texture(icon_texture_data(label), mipmaps=True)
            cols = np.nonzero(label[..., 3].any(axis=0))[0]
            if len(cols):                       # mirror axis for a distance-field back
                self.label_cu = (cols[0] + cols[-1] + 1) / 2 / label.shape[1]
        if self.shape.kind == 1:
            field = asset.sdf if asset.sdf is not None else \
                icons.signed_distance(asset.rgba[..., 3] >= icons.SHAPE_ALPHA)
            self.sdf_tex = G.float_texture(field.astype(np.float32))
        log.debug("icon %r: kind=%s k=%.3f bevel=%.3f", asset.name,
                  "sdf" if self.shape.kind else "box", self.shape.k, self.shape.bevel)

    def _free_icon(self) -> None:
        for t in (self.icon_tex, self.sdf_tex, self.label_tex):
            if t is not None:
                t.destroy()
        self.icon_tex = self.sdf_tex = self.label_tex = None

    @property
    def label_mode(self) -> int:
        """u_label_on: 0 none, 1 distance field (back mirrored about the name's
        centre), 2 box (back uses the box's mirrored uv)."""
        if self.label_tex is None or self.shape is None:
            return 0
        return 2 if self.shape.kind == 0 else 1

    # ------------------------------------------------------------ targets
    def _ensure_targets(self, size: int) -> None:
        if size == self._size:
            return
        self._big = G.render_target(size * SUPERSAMPLE, size * SUPERSAMPLE)
        self._out = G.render_target(size, size)
        self._size = size

    # ------------------------------------------------------------ frame
    def render(self, size: int, yaw: float, tilt: float, sweep: float | None = None,
               measure: bool = True) -> QImage:
        """Render the object into a `size` px square; premultiplied QImage."""
        if measure:
            self.timer.begin()
        self.render_layer(size, yaw, tilt, sweep)
        if measure:
            self.last_gpu_ms = self.timer.end()
        return self._out.toImage(True)

    def render_layer(self, size: int, yaw: float, tilt: float, sweep: float | None = None,
                     zoom: float = 1.0, sweep_gain: float = 1.0,
                     tint: tuple[float, float, float] = (0.0, 0.0, 0.0)) -> int:
        """Render into the internal `size` px target and return its GL texture id
        (premultiplied, GL orientation). `zoom` < 1 draws the object smaller."""
        if self.shape is None:
            raise RuntimeError("set_icon() first")
        glw, g, s = self.glw, self.gl, self.shape
        glw.make_current()
        self._ensure_targets(size)
        big = size * SUPERSAMPLE

        # pass 1: ray march at 2x
        self._big.bind()
        g.glViewport(0, 0, big, big)
        g.glClearColor(0.0, 0.0, 0.0, 0.0)
        g.glClear(G.GL_COLOR_BUFFER_BIT)
        p = self.obj_prog
        p.bind()
        p.setUniformValue("u_res", float(big), float(big))
        for name, val in (("u_vw", VW), ("u_camd", CAMD), ("u_yaw", yaw), ("u_tilt", tilt),
                          ("u_box_r", s.box_r), ("u_k", s.k), ("u_ht", s.half_thickness),
                          ("u_eb", s.bevel), ("u_step", s.step),
                          ("u_sweep", -10.0 if sweep is None else sweep),
                          ("u_sweep_gain", sweep_gain), ("u_zoom", max(zoom, 1e-3)),
                          ("u_margin", s.margin), ("u_bound", s.bound)):
            p.setUniformValue1f(name, float(val))
        p.setUniformValue1i("u_kind", s.kind)
        p.setUniformValue1i("u_look", {"proto": 0, "acrylic": 1, "holo": 2}[s.look])
        p.setUniformValue("u_box", *[float(x) for x in s.box])
        p.setUniformValue("u_edge", *s.edge)
        p.setUniformValue("u_tint", *tint)
        self.icon_tex.bind(0)
        (self.sdf_tex or self._dummy_sdf).bind(1)
        (self.label_tex or self._dummy_sdf).bind(2)
        p.setUniformValue1i("u_icon", 0)
        p.setUniformValue1i("u_sdf", 1)
        p.setUniformValue1i("u_label", 2)
        p.setUniformValue1i("u_label_on", self.label_mode)
        p.setUniformValue1f("u_label_cu", float(self.label_cu))
        self.tri.draw()
        p.release()
        self._big.release()

        # pass 2: 2x2 box filter down to the output size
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
        """Read back the last rendered layer (premultiplied, top row first)."""
        return self._out.toImage(True)

    def close(self) -> None:
        """Free GL objects (call before the context goes away)."""
        if not self.glw.ctx.makeCurrent(self.glw.surface):
            return
        self._free_icon()
        self._dummy_sdf.destroy()
        self._big = self._out = None
        self.obj_prog = self.down_prog = None
        self.tri.vao.destroy()
        self.timer.q = None          # not destroy(): see gem_scene._close_common
