"""S6: hologram timeline (v2 parameters) and the composed hologram stage (GL)."""
from __future__ import annotations

import math

import numpy as np
import pytest

from vitrine.renderer import holo_timeline as HT
from vitrine.renderer.gem_scene import SceneGeometry
from vitrine.renderer.holo_timeline import HoloTimeline
from vitrine.renderer.styles import holo as H

from test_card import app, over, sample_asset  # noqa: F401  (fixture)


# ------------------------------------------------------------------ timeline
def test_data_particles_follow_the_prototype_draw_order():
    rng = np.random.default_rng(5)
    first = (rng.uniform(-1, 1), rng.uniform(0, 1), rng.uniform(0.5, 1.0))
    d = HT.DATA[0]
    assert (d.x, d.ph, d.sp) == pytest.approx(first)
    assert len(HT.DATA) == 26


def test_projection_reveals_from_the_bottom_then_turns_uniformly():
    tl = HoloTimeline()
    tl.start(0.0)
    reveals = [tl.frame(t).reveal for t in np.linspace(0.0, H.T_POP - 0.01, 30)]
    assert reveals[0] == pytest.approx(220.0) and all(a >= b for a, b in zip(reveals, reveals[1:]))
    f = tl.frame(2.0)
    assert f.phase == "show" and f.reveal is None and f.k == 1.0 and f.scale == 1.0
    assert f.yaw == pytest.approx(2 * math.pi / 5.0 * 2.0) and f.tilt == H.TILT


def test_flicker_stays_within_two_percent():
    vals = [HT.flicker_at(t) for t in np.linspace(0, 10, 4001)]
    assert min(vals) >= 0.96 - 1e-9 and max(vals) <= 1.0 + 1e-9


def test_exactly_one_short_glitch_per_show():
    tl = HoloTimeline()
    tl.start(0.0)
    ts = np.arange(0.0, 12.0, 0.001)
    on = np.array([tl.frame(t).glitch is not None for t in ts])
    starts = np.flatnonzero(np.diff(on.astype(int)) == 1)
    assert len(starts) == 1
    assert on.sum() * 0.001 == pytest.approx(H.GLITCH_LEN, abs=0.002)
    bands = tl.frame(H.GLITCH_AT + 0.01).glitch
    assert len(bands) == 3 and all(abs(b.shift) <= 6 for b in bands)


def test_retract_shrinks_into_the_base():
    tl = HoloTimeline()
    tl.start(0.0)
    tl.retract(3.0)
    f = tl.frame(3.2)
    assert f.phase == "ret" and 0.4 < f.scale < 1 and 0 < f.lift < 1 and f.glitch is None
    assert not tl.done(3.39) and tl.done(3.41)


def test_retract_keeps_unprinted_rows_hidden():
    tl = HoloTimeline()
    tl.start(0.0)
    before = tl.frame(0.32)
    tl.retract(0.32)
    after = tl.frame(0.32)
    assert before.reveal is not None and after.reveal == before.reveal
    assert (after.lift, after.scale, after.k) == pytest.approx((1, 1, before.k))
    assert tl.frame(0.4).reveal == before.reveal
    assert tl.done(0.8)


def test_shape_params_for_the_hologram():
    from vitrine.renderer.object import ShapeParams
    s = ShapeParams(sample_asset(), look="holo")
    assert s.half_thickness == H.HALF_THICKNESS and s.bevel == H.EDGE_ROUND and s.margin == 0.0


# ------------------------------------------------------------------ GL scene
@pytest.fixture(scope="module")
def scene(app):  # noqa: F811
    from vitrine.renderer.gl import OffscreenGL
    from vitrine.renderer.holo_scene import HoloScene
    glw = OffscreenGL(16, 16, 0)
    sc = HoloScene(glw)
    sc.set_icon(sample_asset())
    yield sc
    sc.close()
    glw.close()


GEO = SceneGeometry(400, 370, 1.0, (200, 230), (200, 190), 270, (0.0, 0.0, 400.0, 370.0))


def render(sc, t: float, fx: float = 1.0) -> np.ndarray:
    from vitrine.renderer.gl import qimage_to_rgba
    tl = HoloTimeline()
    tl.start(0.0)
    return qimage_to_rgba(sc.render(tl.frame(t, fx), GEO, fx))


def test_output_is_valid_premultiplied(scene):
    for t in (0.2, 0.6, 2.0, H.GLITCH_AT + 0.02, 5.0):
        img = render(scene, t)
        assert img.shape == (370, 400, 4)
        assert (img[..., :3].max(axis=2).astype(int) <= img[..., 3].astype(int) + 1).all(), t


def test_icon_is_clear_and_not_glaring(scene):
    """Face-on (t = 5 s, one full turn) the icon keeps its colours: nearly
    opaque, not blown out to white or tinted solid cyan."""
    img = over(render(scene, 5.0))
    patch = img[190 - 40:190 + 40, 200 - 40:200 + 40]
    a = render(scene, 5.0)[190 - 40:190 + 40, 200 - 40:200 + 40, 3]
    assert (a > 200).mean() > 0.9
    assert (patch.min(axis=2) > 0.95).mean() < 0.05                 # not blown out
    icon = sample_asset().rgba[96:160, 96:160, :3].reshape(-1, 3).mean(axis=0) / 255
    seen = patch.reshape(-1, 3).mean(axis=0)
    assert np.argmax(seen) == np.argmax(icon) or seen[0] > seen[1]  # still the icon's hue, not cyan


def test_glitch_changes_the_picture_only_while_it_runs(scene):
    from vitrine.renderer.gl import qimage_to_rgba
    tl = HoloTimeline()
    tl.start(0.0)
    t = H.GLITCH_AT + 0.03
    with_g = qimage_to_rgba(scene.render(tl.frame(t), GEO)).astype(np.float32)
    f = tl.frame(t)
    f.glitch = None
    without = qimage_to_rgba(scene.render(f, GEO)).astype(np.float32)
    assert np.abs(with_g - without).max() > 40


def test_effect_strength_changes_the_picture(scene):
    imgs = {fx: render(scene, 2.2, fx).astype(np.float32) for fx in (0.0, 0.5, 1.0)}
    assert np.abs(imgs[0.5] - imgs[0.0]).mean() > 1
    assert np.abs(imgs[1.0] - imgs[0.5]).mean() > 1
    glow = lambda im: im[..., 3][im[..., 3] < 250].sum()             # noqa: E731
    assert glow(imgs[0.0]) < glow(imgs[0.5]) < glow(imgs[1.0])


def test_effects_fade_out_at_the_stage_edge(scene):
    a = render(scene, 3.0)[..., 3].astype(int)
    assert max(a[0].max(), a[-1].max(), a[:, 0].max(), a[:, -1].max()) <= 3


@pytest.mark.parametrize("paper", [32, 245])
def test_hud_variants_preserve_print_and_change_only_on_new_show(scene, paper):
    import dataclasses
    from vitrine import icons
    rgba = np.full((128, 128, 4), paper, np.uint8)
    rgba[..., 3] = 255
    asset = icons.process_icon(icons.icon_from_rgba(rgba), "报告.txt")
    asset = dataclasses.replace(asset, category="document", generic=True)
    images = []
    face = np.s_[169:208, 178:222, :3]
    try:
        for i in range(3):
            prev = scene.variant
            scene.set_icon(asset)
            assert scene.variant != prev
            scene.variant = i
            full = render(scene, 5.0, 1.0).astype(int)
            off = render(scene, 5.0, 0.0).astype(int)
            assert scene.variant == i
            assert np.ptp(full[face]) > 100
            assert np.abs(full[face] - off[face]).max() <= 2
            for image in images:
                assert np.abs(full[90:260, 65:120] - image[90:260, 65:120]).mean() > 5
                assert np.array_equal(full[face], image[face])
            images.append(full)
    finally:
        scene.set_icon(sample_asset())


def test_frame_cost(scene):
    tl = HoloTimeline()
    tl.start(0.0)
    scene.render(tl.frame(2.0), GEO, 1.0, measure=True)
    scene.render(tl.frame(2.02), GEO, 1.0, measure=True)
    assert 0 < scene.last_gpu_ms < 4.0


def test_stage_builds_the_hologram(app):  # noqa: F811
    from vitrine.renderer.gl import OffscreenGL
    from vitrine.renderer.holo_scene import HoloScene
    from vitrine.stage import make_style
    glw = OffscreenGL(16, 16, 0)
    sc, cls = make_style("holo", glw)
    try:
        assert isinstance(sc, HoloScene) and cls is HoloTimeline
    finally:
        sc.close()
        glw.close()
