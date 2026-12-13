"""S4: gem timeline, scene geometry, and the composed gem stand (GL)."""
from __future__ import annotations

import math
import sys
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from vitrine import icons as I
from vitrine.desktop import Rect
from vitrine.overlay import stage_geometry
from vitrine.renderer import timeline as T
from vitrine.renderer.gem_scene import (GLINT_GAIN, GlintTracker, SceneGeometry, backdrop_for_luminance, gem_center,
                                        layer_luminance, peak)
from vitrine.renderer.timeline import GemTimeline
from vitrine.stage import scene_geometry

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "docs" / "prototype" / "sample_icon.png"
FIX = Path(__file__).parent / "fixtures"


# ------------------------------------------------------------------ timeline
def test_sparkles_are_the_prototypes():
    sys.path.insert(0, str(ROOT / "docs" / "prototype"))
    import proto_v2 as P
    assert len(T.SPARKS) == len(P.SPARK) == 34
    for mine, theirs in zip(T.SPARKS, P.SPARK):
        assert mine.a == pytest.approx(theirs["a"]) and mine.R == pytest.approx(theirs["R"])
        assert mine.ph == pytest.approx(theirs["ph"]) and mine.life == pytest.approx(theirs["life"])
        assert mine.size == pytest.approx(theirs["size"]) and tuple(mine.col) == tuple(theirs["col"])


def test_phases_pop_show_retract():
    tl = GemTimeline()
    assert tl.done(0.0)                       # nothing started
    tl.start(10.0)
    f = tl.frame(10.0)
    assert f.phase == "pop" and f.p == 0 and f.scale == pytest.approx(T.POP_SCALE0) and f.fade == 0
    f = tl.frame(10.25)
    assert f.phase == "pop" and 0 < f.k < 1
    assert max(tl.frame(10.0 + t).s for t in np.linspace(0, 0.5, 51)) > 1.05   # ease-out-back overshoot
    f = tl.frame(12.0)
    assert f.phase == "show" and f.k == 1 and f.scale == pytest.approx(1.0) and f.fade == 1
    assert len(f.stars) == 34
    tl.retract(13.0)
    assert tl.retracting and tl.frame(13.1).phase == "ret"
    assert not tl.done(13.0 + T.T_RET - 0.01)
    assert tl.done(13.0 + T.T_RET + 0.01)


def test_retract_turns_to_the_front_or_back():
    for t_ret in (11.3, 12.0, 12.9, 14.4):
        tl = GemTimeline()
        tl.start(10.0)
        tl.retract(t_ret)
        f = tl.frame(t_ret + T.T_RET - 1e-3)
        assert abs(math.sin(f.yaw)) < 0.02, t_ret          # ends on k * pi
        assert abs(f.tilt) < 0.01


def test_early_retract_starts_from_where_the_pop_was():
    tl = GemTimeline()
    tl.start(0.0)
    p_then = tl.frame(0.2).p
    tl.retract(0.2)
    assert tl.frame(0.2).p == pytest.approx(p_then, abs=1e-6)
    assert tl.done(0.2 + p_then * T.T_RET + 0.01)       # shorter than a full retract


def test_effect_strength_scales_sparkles_and_sweep():
    tl = GemTimeline()
    tl.start(0.0)
    full, half, none = tl.frame(1.0, 1.0), tl.frame(1.0, 0.5), tl.frame(1.0, 0.0)
    assert len(full.stars) == 34 and len(half.stars) == 17 and len(none.stars) == 0
    assert sum(s.inten for s in half.stars) < sum(s.inten for s in full.stars[:17])


# ------------------------------------------------------------------ geometry
def test_scene_geometry_is_window_local():
    work = Rect(0, 0, 2560, 1528)
    geo = stage_geometry(Rect(0, 5, 114, 108), work)          # top-left icon: window clipped
    sg = scene_geometry(geo)
    assert (sg.width, sg.height) == (geo.window.width, geo.window.height)
    assert sg.obj == (geo.obj_center[0] - geo.window.left, geo.obj_center[1] - geo.window.top)
    assert sg.stage[0] < 0 and sg.stage[1] < 0                 # clipped edges lie outside
    assert sg.f == pytest.approx(geo.u / 48)


def test_pop_starts_on_the_icon():
    sg = SceneGeometry(400, 370, 1.0, (200, 230), (200, 190), 270, (0, 0, 400, 370))
    tl = GemTimeline()
    tl.start(0.0)
    assert gem_center(tl.frame(0.0), sg) == pytest.approx((200, 230))
    x, y = gem_center(tl.frame(3.0), sg)
    assert x == pytest.approx(200) and abs(y - 190) <= 4.01            # resting + bob


def test_backdrop_dims_less_on_bright_wallpapers():
    assert backdrop_for_luminance(0.05) == 1.0
    assert backdrop_for_luminance(1.0) == pytest.approx(0.15)
    assert backdrop_for_luminance(0.4) > backdrop_for_luminance(0.7) > backdrop_for_luminance(0.95)


def spot_layer(spots: list[tuple[int, int, int]], n: int = 120) -> np.ndarray:
    """Object layer with soft bright spots (x, y, brightness 0-255) on a mid-grey body."""
    layer = np.zeros((n, n, 4), np.uint8)
    layer[..., 3] = 255
    layer[..., :3] = 110
    yy, xx = np.mgrid[0:n, 0:n]
    for x, y, b in spots:
        g = np.exp(-((xx - x) ** 2 + (yy - y) ** 2) / (2 * 3.0 ** 2))
        layer[..., :3] = np.maximum(layer[..., :3], (110 + (b - 110) * g)[..., None].astype(np.uint8))
    return layer


def test_peak_finds_the_brightest_highlight():
    raw, smooth = layer_luminance(spot_layer([(70, 30, 255), (20, 90, 200)]))
    x, y, m = peak(smooth, raw)
    assert abs(x - 70) <= 2 and abs(y - 30) <= 2 and m > 0.9
    x, y, m = peak(smooth, raw, near=(22, 88), radius=12)       # local search
    assert abs(x - 20) <= 2 and abs(y - 90) <= 2


def test_acrylic_glint_ignores_the_print():
    """A white page icon is the brightest thing on the layer, but the star belongs on the rim."""
    lay = spot_layer([(70, 30, 255)])                             # opaque: print
    lay[85:95, 15:25, 3] = 200                                    # a glass spot, bright for glass
    lay[85:95, 15:25, :3] = 200
    raw, smooth = layer_luminance(lay, glass_only=True)
    x, y, m = peak(smooth, raw)
    assert abs(x - 20) <= 4 and abs(y - 90) <= 4 and m > 0.8


def run_tracker(layers, fx=1.0, k=1.0):
    tr = GlintTracker()
    out = []
    for i, lay in enumerate(layers):
        out.append(tr.update(lay, i / 60, k, fx, 1.0))
    return tr, out


def test_glint_keeps_its_highlight_when_another_is_about_as_bright():
    """Two highlights flickering in brightness (irregular outlines): the
    prototype's argmax jumps every frame; the glint must stay put."""
    a = spot_layer([(70, 30, 255), (20, 90, 248)])
    b = spot_layer([(70, 30, 248), (20, 90, 255)])
    tr, out = run_tracker([a, b] * 60)
    vis = [o for o in out[10:] if o is not None]
    assert len(vis) > 100
    xs = {round(o[0] / 10) for o in vis}
    assert len(xs) == 1 and tr.jumps == 1


def test_glint_moves_by_fading_never_by_teleporting():
    a = spot_layer([(70, 30, 255)])
    b = spot_layer([(20, 90, 255), (70, 30, 140)])                # the old spot went dull
    tr, out = run_tracker([a] * 40 + [b] * 60)
    prev = None
    for o in out:
        if o is not None and prev is not None:
            moved = math.hypot(o[0] - prev[0], o[1] - prev[1])
            if moved > 6:                                          # a jump happened...
                assert prev[3] < 0.05                              # ...only while invisible
        prev = o
    assert out[-1] is not None and abs(out[-1][0] - 20) <= 3      # ended on the new spot
    assert tr.jumps == 2


def test_glint_strength_ramps_and_obeys_fx():
    a = spot_layer([(70, 30, 255)])
    _, out = run_tracker([a] * 30)
    ints = [0 if o is None else o[3] for o in out]
    assert max(np.diff(ints)) < 0.3 and ints[-1] > 0.8 * GLINT_GAIN   # fades in over several frames
    _, out = run_tracker([a] * 30, fx=0.0)
    assert all(o is None for o in out)
    _, out = run_tracker([spot_layer([(70, 30, 170)])] * 30)      # nothing bright enough
    assert all(o is None for o in out)
    _, out = run_tracker([a] * 30 + [None] * 30)                  # object gone: fades out
    assert out[-1] is None and out[31] is not None


# ------------------------------------------------------------------ GL scene
@pytest.fixture(scope="module")
def scene():
    from PySide6.QtGui import QGuiApplication
    app = QGuiApplication.instance() or QGuiApplication([])  # noqa: F841
    from vitrine.renderer.gem_scene import GemScene
    from vitrine.renderer.gl import OffscreenGL
    path = SAMPLE if SAMPLE.exists() else FIX / "rounded_square.png"
    asset = I.process_icon(I.icon_from_rgba(np.asarray(Image.open(path).convert("RGBA"))), path.stem)
    glw = OffscreenGL(16, 16, 0)
    sc = GemScene(glw)
    sc.set_icon(asset)
    yield sc
    sc.close()
    glw.close()


GEO = SceneGeometry(400, 370, 1.0, (200, 230), (200, 190), 270, (0.0, 0.0, 400.0, 370.0))


def render(sc, t: float, fx: float = 1.0, geo: SceneGeometry = GEO, backdrop: float = 1.0) -> np.ndarray:
    from vitrine.renderer.gl import qimage_to_rgba
    tl = GemTimeline()
    tl.start(0.0)
    sc.render(tl.frame(t - 1 / 60, fx), geo, fx, backdrop=backdrop)     # previous frame (glint)
    return qimage_to_rgba(sc.render(tl.frame(t, fx), geo, fx, backdrop=backdrop))


def test_prism_tint_ignores_paper_and_transparent_pixels():
    from vitrine.renderer.gem_scene import prism_tint
    img = np.full((64, 64, 4), 255, np.uint8)
    img[:32] = (255, 0, 0, 0)
    assert prism_tint(img) == (0.34, 0.76, 1.0)
    img[32:40] = (12, 195, 60, 255)
    r, g, b = prism_tint(img)
    assert g > b > r > 0


@pytest.mark.parametrize("paper", [35, 235])
def test_prism_protects_name_and_face(scene, paper):
    import dataclasses
    from vitrine.stage import make_style
    img = np.zeros((128, 128, 4), np.uint8)
    img[6:-6, 6:-6] = (paper, paper, paper, 255)
    asset = I.process_icon(I.icon_from_rgba(img), "报告.txt")
    prism, _ = make_style("prism", scene.glw)
    try:
        prism.set_icon(dataclasses.replace(asset, category="document", generic=True))
        for t in (0.55, 2.3):
            low = render(prism, t, 0.0).astype(int)
            high = render(prism, t, 1.0).astype(int)
            assert (high[..., :3].max(axis=2) <= high[..., 3] + 1).all()
            face = np.s_[166:210, 176:224, :3]
            assert np.ptp(high[face]) > 100  # label against the paper
            assert np.abs(high[face] - low[face]).max() <= 2
            assert np.abs(high[255:285] - low[255:285]).mean() > 5
    finally:
        prism.close()


def test_orbit_faces_forward_even_when_interrupted():
    from vitrine.renderer.orbit_scene import OrbitTimeline
    tl = OrbitTimeline()
    tl.start(0.0)
    assert all(abs(tl.frame(t).yaw) <= 0.3 for t in np.arange(0, 12, 0.1))
    before = tl.frame(0.24)
    tl.retract(0.24)
    assert tl.frame(0.24).yaw == pytest.approx(before.yaw)
    assert tl.done(0.6)


@pytest.mark.parametrize("scale", [0.7, 1.0])
@pytest.mark.parametrize("variant", range(4))
def test_orbit_moves_without_covering_the_label(scene, scale, variant):
    import dataclasses
    from vitrine.stage import make_style
    from vitrine.renderer.gl import qimage_to_rgba
    img = np.full((128, 128, 4), 255, np.uint8)
    asset = I.process_icon(I.icon_from_rgba(img), "报告.txt")
    sc, timeline = make_style("orbit", scene.glw)
    w, h = int(400 * scale), int(370 * scale)
    geo = SceneGeometry(w, h, scale, (w/2, h/2), (w/2, h/2), 270*scale, (0, 0, w, h))
    tl = timeline()
    tl.start(0.0)
    try:
        sc.set_icon(dataclasses.replace(asset, generic=True, category="document"))
        sc.variant = variant
        def shot(t, fx):
            return qimage_to_rgba(sc.render(tl.frame(t, fx), geo, fx,
                                            backdrop=backdrop_for_luminance(1.0))).astype(int)
        off, half, full = [shot(1.3, fx) for fx in (0.0, 0.5, 1.0)]
        y, x = np.ogrid[:h, :w]
        r = np.hypot(x-w/2, y-h/2) / scale
        face = r < 30
        # The tilted square's glass corners can extend beyond radius 95.
        # Sample outside the entire object viewport, including its bob.
        from vitrine.renderer.timeline import LAYER_PX
        sky = np.abs(x - w/2) / scale > LAYER_PX / 2 + 2
        sky = np.broadcast_to(sky, r.shape)
        assert np.ptp(full[face, :3]) > 100
        assert np.array_equal(off[face], full[face])
        # The coloured arms and satellite paths should reach well beyond the
        # plaque on both sides, even when the backdrop is almost disabled.
        outer = (r > 100) & (r < 140)
        for side in (x < w/2, x >= w/2):
            rgb = full[outer & side, :3]
            assert np.count_nonzero(np.ptp(rgb, axis=1) > 45) > 300 * scale**2
        assert off[sky, 3].sum() == 0
        assert 0 < half[sky, 3].sum() < full[sky, 3].sum()
        assert np.abs(full[sky] - shot(2.1, 1.0)[sky]).max() > 100
        assert (full[..., :3].max(axis=2) <= full[..., 3] + 1).all()
        assert (255 - full[sky, 3] + full[sky, :3].min(axis=1)).mean() > 235
        assert max(full[[0, -1], :, 3].max(), full[:, [0, -1], 3].max()) <= 3
    finally:
        sc.close()


def test_magic_retracts_from_current_pose():
    from vitrine.renderer.magic_scene import MagicTimeline
    tl = MagicTimeline()
    tl.start(0)
    before = tl.frame(0.25)
    tl.retract(0.25)
    after = tl.frame(0.25)
    assert (after.s, after.scale, after.yaw, after.k) == pytest.approx(
        (before.s, before.scale, before.yaw, before.k))
    assert tl.frame(0.32).k < after.k
    assert tl.done(0.45)


@pytest.mark.parametrize("scale", [0.7, 1.0])
@pytest.mark.parametrize("variant", range(3))
def test_magic_circle_lights_in_layers_behind_print(scene, scale, variant):
    import dataclasses
    from vitrine.stage import make_style
    from vitrine.renderer.gl import qimage_to_rgba
    img = np.full((128, 128, 4), 255, np.uint8)
    asset = I.process_icon(I.icon_from_rgba(img), "报告.txt")
    sc, timeline = make_style("magic", scene.glw)
    w, h = round(400*scale), round(370*scale)
    geo = SceneGeometry(w, h, scale, (w/2, h/2+40*scale), (w/2, h/2),
                        h/2+80*scale, (0, 0, w, h))
    tl = timeline()
    tl.start(0.0)
    try:
        sc.set_icon(dataclasses.replace(asset, generic=True, category="document"))
        sc.variant = variant

        def shot(t, fx):
            return qimage_to_rgba(sc.render(tl.frame(t, fx), geo, fx,
                                            backdrop=backdrop_for_luminance(1.0))).astype(int)

        y, x = np.ogrid[:h, :w]
        x, y = (x-w/2)/scale, (y-h/2)/scale
        face = np.hypot(x,y) < 28
        arch = (np.hypot(x,y+15) > 96) & (y < -90)
        floor = (y > 90) & (y < 120) & (abs(x) < 110)
        early, full, off = shot(0.37, 1), shot(1.2, 1), shot(1.2, 0)
        assert early[floor, 3].mean() > 12
        assert full[arch, 3].mean() > early[arch, 3].mean() + 12
        assert np.abs(full[arch] - shot(2.0, 1)[arch]).mean() > 5
        assert np.array_equal(off[face], full[face])
        assert np.ptp(full[face, :3]) > 100
        assert off[arch, 3].max() == 0
        assert (full[..., :3].max(axis=2) <= full[..., 3] + 1).all()
        assert max(full[[0, -1], :, 3].max(), full[:, [0, -1], 3].max()) <= 3
    finally:
        sc.close()


@pytest.mark.parametrize("style", ["orbit", "magic"])
def test_backdrop_rolls_per_show_not_per_frame(scene, style):
    from vitrine.stage import make_style, prepare_show
    sc, cls = make_style(style, scene.glw)
    asset = I.process_icon(I.icon_from_rgba(np.full((128, 128, 4), 255, np.uint8)), "same")
    try:
        previous = None
        for _ in range(5):
            tl = prepare_show(style, sc, cls, asset)
            current = sc.variant
            assert current in range(sc.variant_count) and current != previous
            tl.start(0.0)
            for t in (0.3, 1.8):
                sc.render(tl.frame(t), GEO)
                assert sc.variant == current
            previous = current
    finally:
        sc.close()


def test_crystal_retracts_without_jumping():
    from vitrine.renderer.crystal_scene import CrystalTimeline
    tl = CrystalTimeline()
    tl.start(0.0)
    for t in np.arange(0.0, 8.0, 0.1):
        assert abs(tl.frame(t).yaw) <= 0.32
    tl.start(10.0)
    before = tl.frame(10.08)
    tl.retract(10.08)
    after = tl.frame(10.08)
    assert (after.s, after.fade, after.scale, after.k) == pytest.approx(
        (before.s, before.fade, before.scale, before.k))
    assert tl.frame(10.11).fade < before.fade
    assert tl.done(10.2)


@pytest.mark.parametrize("scale, paper", [(0.7, 30), (1.0, 240)])
def test_crystal_glass_surrounds_the_print(scene, scale, paper):
    import dataclasses
    from vitrine.stage import make_style
    from vitrine.renderer.gl import qimage_to_rgba
    img = np.full((128, 128, 4), paper, np.uint8)
    img[..., 3] = 255
    asset = I.process_icon(I.icon_from_rgba(img), "报告.txt")
    sc, timeline = make_style("crystal", scene.glw)
    w, h = round(400*scale), round(370*scale)
    geo = SceneGeometry(w, h, scale, (w/2, h/2+40*scale), (w/2, h/2),
                        h/2+80*scale, (0, 0, w, h))
    tl = timeline()
    tl.start(0.0)
    try:
        sc.set_icon(dataclasses.replace(asset, generic=True, category="document"))

        def shot(t, fx):
            image = sc.render(tl.frame(t, fx), geo, fx, backdrop=backdrop_for_luminance(paper/255))
            return qimage_to_rgba(image).astype(int)

        y, x = np.ogrid[:h, :w]
        x, y = (x-w/2)/scale, (y-h/2)/scale
        r = np.hypot(x, y)
        face = r < 29
        rim = (r > 106) & (r < 116) & (y < 70)
        base = (abs(x) < 49) & (y > 111) & (y < 125)
        off, half, full = [shot(1.1, f) for f in (0, 0.5, 1)]
        assert np.array_equal(off[face], full[face])
        assert np.ptp(full[face, :3]) > 100
        assert off[rim, 3].max() == 0
        for t in (0.5, 1.4, 2.8, 4.2, 5.6):
            assert shot(t, 0)[r > 106, 3].max() == 0
        assert 0 < half[rim, 3].mean() < full[rim, 3].mean()
        # Dense glass at the rim, with a clean silhouette instead of a halo.
        assert full[rim, 3].mean() > 235
        outside = (r > 121) & (r < 136) & (y < 0)
        assert full[outside, 3].mean() < 1
        assert full[base, 3].min() > 240
        assert np.abs(full[rim, :3] - shot(2.8, 1)[rim, :3]).mean() > 10
        assert (full[..., :3].max(axis=2) <= full[..., 3] + 1).all()
        assert max(full[[0, -1], :, 3].max(), full[:, [0, -1], 3].max()) <= 3
    finally:
        sc.close()


def test_output_is_valid_premultiplied(scene):
    for t in (0.1, 0.3, 1.0, 2.3):
        img = render(scene, t)
        assert img.shape == (370, 400, 4)
        assert (img[..., :3].max(axis=2).astype(int) <= img[..., 3].astype(int) + 1).all(), t


def test_effects_fade_out_at_the_stage_edge(scene):
    img = render(scene, 2.0)
    a = img[..., 3].astype(int)
    # the outermost pixels are (almost) empty: no hard cut where the window ends
    assert max(a[0].max(), a[-1].max(), a[:, 0].max(), a[:, -1].max()) <= 3
    assert a[185, 200] == 255                                   # object in the middle


def test_clipped_edge_is_not_faded(scene):
    # stage extends past the top of the window (icon in the first row): the
    # window edge there is the screen edge, the effects run into it
    geo = SceneGeometry(400, 300, 1.0, (200, 160), (200, 120), 200, (0.0, -70.0, 400.0, 300.0))
    a = render(scene, 2.0, geo=geo)[..., 3].astype(int)
    assert a[0, 150:250].mean() > 10


def test_effect_strength_changes_the_picture(scene):
    imgs = {fx: render(scene, 2.2, fx).astype(np.float32) for fx in (0.0, 0.5, 1.0)}
    d_low = np.abs(imgs[0.5] - imgs[0.0]).mean()
    d_high = np.abs(imgs[1.0] - imgs[0.5]).mean()
    assert d_low > 3 and d_high > 3, (d_low, d_high)
    glow = lambda im: im[..., 3][im[..., 3] < 250].sum()        # everything but the object
    assert glow(imgs[0.0]) < glow(imgs[0.5]) < glow(imgs[1.0])


def test_bright_wallpaper_is_not_greyed(scene):
    """Over white the stage may tint, but must not turn the wallpaper grey."""
    img = render(scene, 2.2, backdrop=backdrop_for_luminance(1.0)).astype(np.float32) / 255
    out = img[..., :3] + (1 - img[..., 3:4])                    # over white
    ring_free = out[:120, :]                                    # above the object: rays + backdrop only
    assert ring_free.min(axis=2).mean() > 0.93


def test_name_goes_on_the_face_not_under_the_stand(scene):
    """Generic icons get their name printed on the object; nothing under the ring."""
    import dataclasses
    path = SAMPLE if SAMPLE.exists() else FIX / "rounded_square.png"
    a = I.process_icon(I.icon_from_rgba(np.asarray(Image.open(path).convert("RGBA"))), "新建 文本文档.txt")
    scene.set_icon(a)                                                # an app: no name
    plain = render(scene, 2.2)
    named = dataclasses.replace(a, category="document", generic=True)
    scene.set_icon(named)
    try:
        assert scene.object.label_mode == 2                          # a box: front and back
        img = render(scene, 2.2)
    finally:
        scene.set_icon(a)
    d = np.abs(img.astype(int) - plain.astype(int)).max(axis=2)
    ys, xs = np.nonzero(d > 40)
    assert len(ys) > 200
    assert ys.max() < GEO.ring_y - 20                                # all of it on the object, above the ring
    assert (img[..., :3].max(axis=2).astype(int) <= img[..., 3].astype(int) + 1).all()
    assert np.array_equal(render(scene, 2.2), plain)                 # an app icon: no name


def test_frame_cost(scene):
    from vitrine.renderer.gl import qimage_to_rgba  # noqa: F401
    tl = GemTimeline()
    tl.start(0.0)
    scene.render(tl.frame(2.0), GEO, 1.0, measure=True)
    scene.render(tl.frame(2.02), GEO, 1.0, measure=True)
    assert 0 < scene.last_gpu_ms < 4.0


def test_effects_barely_touch_the_printed_icon(scene):
    """S4 round 2: bloom, sparkles and the glint stay off the icon face, so
    turning effects from 0 to 100 % hardly changes the icon itself, while the
    stage around it changes a lot."""
    from vitrine.renderer.gl import qimage_to_rgba
    diffs_on, diffs_off = [], []
    for t in (1.3, 2.2, 2.62, 3.1):
        imgs = {fx: render(scene, t, fx).astype(np.float32) for fx in (0.0, 1.0)}
        lay = qimage_to_rgba(scene.object.layer_image())          # layer of the fx = 1 frame
        L = lay.shape[0]
        tl = GemTimeline()
        tl.start(0.0)
        gx, gy = gem_center(tl.frame(t, 1.0), GEO)
        left, top = int(round(gx - L / 2)), int(round(gy - L / 2))
        on = np.zeros(imgs[0.0].shape[:2], bool)
        on[top:top + L, left:left + L] = lay[..., 3] == 255
        d = np.abs(imgs[1.0] - imgs[0.0])[..., :3].max(axis=2)
        diffs_on.append(np.percentile(d[on], 95))
        diffs_off.append(d[~on].mean())
    assert max(diffs_on) < 40, diffs_on
    assert min(diffs_off) > 8, diffs_off
