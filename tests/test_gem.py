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
from vitrine.renderer.gem_scene import SceneGeometry, backdrop_for_luminance, gem_center, glint_star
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


def test_glint_finds_the_brightest_spot():
    layer = np.zeros((100, 100, 4), np.uint8)
    layer[..., 3] = 255
    layer[..., :3] = 100
    layer[30:36, 60:66] = 255
    f = GemTimeline()
    f.start(0.0)
    fr = f.frame(2.0)
    s = glint_star(layer, fr, 10, 20, 1.0, 1.0)
    assert s is not None and 70 <= s.x <= 76 and 50 <= s.y <= 56
    assert glint_star(layer, fr, 10, 20, 1.0, 0.0) is None           # fx 0: no glint
    layer[30:36, 60:66] = 150
    assert glint_star(layer, fr, 10, 20, 1.0, 1.0) is None           # nothing bright enough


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


def test_frame_cost(scene):
    from vitrine.renderer.gl import qimage_to_rgba  # noqa: F401
    tl = GemTimeline()
    tl.start(0.0)
    scene.render(tl.frame(2.0), GEO, 1.0, measure=True)
    scene.render(tl.frame(2.02), GEO, 1.0, measure=True)
    assert 0 < scene.last_gpu_ms < 4.0
