"""S3 renderer: shape uniforms, turntable motion, and offscreen GL renders.

The GL tests compare against the prototype's own numpy ray marcher
(docs/prototype/proto_v2.py render_gem) for the same pose.
"""
from __future__ import annotations

import math
import sys
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from vitrine import icons as I
from vitrine.renderer import timeline
from vitrine.renderer.object import CAMD, VW, ShapeParams, icon_texture_data
from vitrine.renderer.styles import gem

ROOT = Path(__file__).resolve().parents[1]
FIX = Path(__file__).resolve().parent / "fixtures"


def asset(name: str) -> I.IconAsset:
    rgba = np.asarray(Image.open(FIX / f"{name}.png").convert("RGBA"))
    return I.process_icon(I.icon_from_rgba(rgba), name)


# ------------------------------------------------------------------ pure
def test_box_shape_params_match_the_prototype_badge():
    s = ShapeParams(asset("rounded_square"), look="proto")
    assert s.kind == 0
    assert s.k == pytest.approx(0.88, abs=0.01)           # content -> [-1, 1] world
    assert s.box_r / s.k == pytest.approx(gem.CORNER_RADIUS, abs=0.04)
    assert s.bevel == pytest.approx(gem.BEVEL, abs=1e-6)
    assert s.half_thickness == gem.HALF_THICKNESS


def test_sdf_shape_params_scale_the_bevel():
    folder, holed = ShapeParams(asset("folder"), look="proto"), ShapeParams(asset("holed"), look="proto")
    assert folder.kind == 1 and holed.kind == 1
    assert 0 < holed.bevel < folder.bevel < gem.BEVEL    # thinner body -> smaller bevel
    assert folder.step < 1.0


def test_acrylic_is_thin_with_a_round_rim_and_a_clear_border():
    s, proto = ShapeParams(asset("rounded_square")), ShapeParams(asset("rounded_square"), look="proto")
    assert s.look == "acrylic"                              # the default
    assert s.half_thickness == gem.ACRYLIC_HALF_THICKNESS <= proto.half_thickness / 2
    assert s.bevel == s.half_thickness                      # fully rounded edge
    assert s.margin == gem.ACRYLIC_MARGIN >= s.bevel        # the rim lies in the clear border
    assert proto.margin == 0.0
    with pytest.raises(ValueError):
        ShapeParams(asset("rounded_square"), look="brick")


def test_force_sdf_switches_kind_only():
    a = asset("rounded_square")
    s0, s1 = ShapeParams(a), ShapeParams(a, force_sdf=True)
    assert (s0.kind, s1.kind) == (0, 1)
    assert s0.k == s1.k and s0.bevel == s1.bevel


def test_icon_texture_is_premultiplied_linear():
    rgba = np.zeros((2, 2, 4), np.uint8)
    rgba[0, 0] = (255, 128, 0, 255)
    rgba[0, 1] = (255, 255, 255, 128)
    t = icon_texture_data(rgba)
    assert t[0, 0, 0] == pytest.approx(1.0) and t[0, 0, 1] == pytest.approx(0.2158, abs=1e-3)
    assert t[0, 1, 0] == pytest.approx(128 / 255, abs=1e-6)
    assert t[0, 1, 3] == pytest.approx(128 / 255, abs=1e-6)
    assert (t[1, 1] == 0).all()


def test_turntable_follows_the_plan_formulas():
    for tau in (0.0, 0.7, 2.0, 3.6, 5.3):
        yaw, tilt, bob = timeline.turntable(tau)
        th = timeline.turntable_theta(tau)
        assert yaw == pytest.approx(th - 0.35 * math.sin(2 * th))
        assert 0.13 - 1e-9 <= tilt <= 0.27 + 1e-9
        assert abs(bob) <= 4.0 + 1e-9
    # one revolution per 3.6 s once the soft start has faded
    t0 = timeline.turntable_theta(10.0)
    assert timeline.turntable_theta(13.6) - t0 == pytest.approx(2 * math.pi, abs=1e-6)


def test_sweep_schedule():
    assert gem.sweep_at(0.0) == pytest.approx(-2.2)
    assert gem.sweep_at(0.4) == pytest.approx(0.0)
    assert gem.sweep_at(1.0) is None                       # between sweeps
    assert gem.sweep_at(1.8) == pytest.approx(-2.2)


# ------------------------------------------------------------------ GL
@pytest.fixture(scope="module")
def renderer():
    from PySide6.QtGui import QGuiApplication

    from vitrine.renderer.gl import OffscreenGL
    from vitrine.renderer.object import ObjectRenderer

    app = QGuiApplication.instance() or QGuiApplication(sys.argv)  # noqa: F841
    glw = OffscreenGL(16, 16, 0)
    r = ObjectRenderer(glw)
    yield r
    r.close()
    glw.close()


def render(r, a, yaw=0.0, tilt=0.0, size=220, sweep=None, force_sdf=False, look="proto"):
    from vitrine.renderer.gl import qimage_to_rgba
    r.set_icon(a, force_sdf=force_sdf, look=look)
    return qimage_to_rgba(r.render(size, yaw, tilt, sweep))


def screen_px(q, size=220, z=gem.HALF_THICKNESS, k=0.88):
    """Icon-space point on the front face (yaw = tilt = 0) -> output pixel (x, y)."""
    px_per_world = size / 2 / VW * CAMD / (CAMD - z)
    return (round(size / 2 + q[0] / k * px_per_world), round(size / 2 + q[1] / k * px_per_world))


def test_output_is_premultiplied_and_framed(renderer):
    img = render(renderer, asset("rounded_square"), 0.5, 0.2)
    assert img.shape == (220, 220, 4)
    assert (img[..., :3].max(axis=2) <= img[..., 3].astype(int) + 1).all()
    assert img[0, 0, 3] == 0 and img[-1, -1, 3] == 0
    assert img[110, 110, 3] == 255
    edge = (img[..., 3] > 0) & (img[..., 3] < 255)
    assert edge.sum() > 100                                # antialiased silhouette (2x supersampling)


def test_matches_the_prototype_ray_marcher(renderer):
    sys.path.insert(0, str(ROOT / "docs" / "prototype"))
    import proto_v2 as P

    a = I.process_icon(I.icon_from_rgba(np.asarray(P.ICON)), "sample")
    for yaw, tilt, sweep in ((0.6, 0.22, None), (2.6, 0.25, 0.3)):
        mine = render(renderer, a, yaw, tilt, sweep=sweep).astype(int)
        prem, alpha = P.render_gem(yaw, tilt, sweep)
        ref = (np.clip(np.concatenate([prem, alpha[..., None]], 2), 0, 1) * 255 + 0.5).astype(int)
        d = np.abs(mine - ref)
        assert d.mean() < 2.0, d.mean()
        assert np.percentile(d, 95) < 6


def test_distance_field_path_matches_the_analytic_box(renderer):
    a = asset("rounded_square")
    # front-facing poses only: the back face is textured differently on purpose
    # (mirrored for boxes like the prototype, unmirrored for distance fields)
    for yaw, tilt in ((0.0, 0.0), (0.9, 0.2), (1.4, 0.25)):
        box = render(renderer, a, yaw, tilt).astype(int)
        sdf = render(renderer, a, yaw, tilt, force_sdf=True).astype(int)
        assert np.abs(box - sdf).mean() < 1.0


def test_folder_silhouette_follows_its_outline(renderer):
    a = asset("folder")
    img = render(renderer, a)
    alpha = a.rgba[..., 3]
    ys, xs = np.nonzero(alpha >= 128)
    top = ys.min()
    # a point on the tab (top-left) and the empty notch right of it, same row
    row = top + 6
    tab_x = xs[ys == row].min() + 10
    notch_x = int(np.median(xs)) + 60
    assert alpha[row, tab_x] > 200 and alpha[row, notch_x] == 0
    to_q = lambda x, y: ((x + 0.5) / 128 - 1, (y + 0.5) / 128 - 1)  # noqa: E731
    k = renderer.shape.k
    tx, ty = screen_px(to_q(tab_x, row), k=k)
    nx, ny = screen_px(to_q(notch_x, row), k=k)
    assert img[ty, tx, 3] == 255                            # the tab is solid
    assert img[ny, nx, 3] == 0                              # the notch stays empty: not a box


def test_folder_has_no_black_holes_on_the_back(renderer):
    img = render(renderer, asset("folder"), yaw=math.pi, tilt=0.2)
    solid = img[..., 3] == 255
    lum = img[..., :3].mean(axis=2)
    assert solid.sum() > 5000
    assert (lum[solid] < 25).mean() < 0.01


def test_gpu_time_is_measured_and_small(renderer):
    render(renderer, asset("folder"), 0.7, 0.2, size=330)
    assert 0.0 < renderer.last_gpu_ms < 4.0


# ------------------------------------------------------------------ acrylic look (S4 round 2)
def flat_icon(rgb=(200, 60, 40)) -> I.IconAsset:
    img = np.zeros((256, 256, 4), np.uint8)
    img[30:226, 30:226] = (*rgb, 255)
    return I.process_icon(I.icon_from_rgba(img), "flat")


@pytest.mark.parametrize("name", ["rounded_square", "folder"])
def test_acrylic_output_is_premultiplied_with_print_and_glass(renderer, name):
    from vitrine.renderer.object import GLASS_MAX
    img = render(renderer, asset(name), 0.5, 0.2, look="acrylic")
    assert (img[..., :3].max(axis=2) <= img[..., 3].astype(int) + 1).all()
    assert img[110, 110, 3] == 255                          # the print is opaque
    glass = (img[..., 3] > 0) & (img[..., 3] < 255)
    assert glass.sum() > 400                                # a visible border of glass
    # away from the print's antialiased outline, glass never reaches print alpha
    import cv2
    near_print = cv2.dilate((img[..., 3] == 255).astype(np.uint8), np.ones((5, 5), np.uint8)) > 0
    assert img[..., 3][glass & ~near_print].max() <= GLASS_MAX * 255 + 2


def test_acrylic_border_is_clear_face_on(renderer):
    """Just outside the print, the flat border lets the wallpaper through."""
    img = render(renderer, flat_icon(), 0.0, 0.0, look="acrylic", size=440)
    row = img[220, 220:]
    a = row[..., 3].astype(int)
    edge = int(np.argmax(a < 255))                          # first pixel off the print
    gap = a[edge + 2: edge + 6]
    assert gap.max() < 0.25 * 255, a[edge - 2: edge + 14]
    assert a[edge + 6: edge + 30].max() > 150               # the bright rounded rim further out


def test_acrylic_print_keeps_the_icon_colours(renderer):
    """The icon reads as itself: an even light, no highlight or glint band on it."""
    from vitrine.renderer.gl import qimage_to_rgba  # noqa: F401
    a = flat_icon()
    want = np.array([200, 60, 40])
    for yaw, tilt, sweep in ((0.0, 0.2, None), (0.5, 0.22, None), (0.3, 0.2, 0.0), (0.3, 0.2, 0.4)):
        img = render(renderer, a, yaw, tilt, sweep=sweep, look="acrylic").astype(int)
        print_px = img[img[..., 3] == 255][..., :3]
        assert len(print_px) > 4000
        assert np.percentile(np.abs(print_px - want).max(axis=1), 95) < 40, (yaw, sweep)
    # the prototype look washes the same icon out far more
    img = render(renderer, a, 0.3, 0.2, sweep=0.0).astype(int)
    print_px = img[img[..., 3] == 255][..., :3]
    assert np.percentile(np.abs(print_px - want).max(axis=1), 95) > 60


def test_acrylic_is_thin_edge_on(renderer):
    width = lambda im: (im[..., 3] > 40).any(axis=0).sum()       # noqa: E731
    a = asset("rounded_square")
    thin = width(render(renderer, a, math.pi / 2, 0.0, look="acrylic"))
    thick = width(render(renderer, a, math.pi / 2, 0.0))
    assert thin < 0.65 * thick, (thin, thick)


def test_acrylic_distance_field_matches_the_box_and_keeps_notches(renderer):
    a = asset("rounded_square")
    for yaw, tilt in ((0.0, 0.0), (0.9, 0.2)):
        box = render(renderer, a, yaw, tilt, look="acrylic").astype(int)
        sdf = render(renderer, a, yaw, tilt, force_sdf=True, look="acrylic").astype(int)
        assert np.abs(box - sdf).mean() < 1.5
    # nothing outside the plate: no stray slivers beyond the texture square
    img = render(renderer, asset("folder"), 0.0, 0.0, look="acrylic")
    cols = np.nonzero(img[..., 3].max(axis=0) > 0)[0]
    assert cols.max() - cols.min() < 200 and (np.diff(cols) == 1).all()
