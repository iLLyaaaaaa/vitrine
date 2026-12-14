"""S5: card draw timeline, card faces, and the composed card stage (GL)."""
from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from vitrine import icons as I
from vitrine.renderer import card_timeline as CT
from vitrine.renderer.card_timeline import CardTimeline
from vitrine.renderer.gem_scene import SceneGeometry, gem_center
from vitrine.renderer.styles import card as C

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "docs" / "prototype" / "sample_icon.png"
FIX = Path(__file__).parent / "fixtures"


@pytest.fixture(scope="module")
def app():
    from PySide6.QtGui import QGuiApplication
    return QGuiApplication.instance() or QGuiApplication([])


def sample_asset(name: str = "Aurora"):
    path = SAMPLE if SAMPLE.exists() else FIX / "rounded_square.png"
    return I.process_icon(I.icon_from_rgba(np.asarray(Image.open(path).convert("RGBA"))), name)


# ------------------------------------------------------------------ timeline
def test_particles_follow_the_prototype_draw_order():
    rng = np.random.default_rng(11)
    first = (rng.uniform(-1, 1), rng.uniform(-60, 60), rng.uniform(-170, -60), rng.uniform(2.5, 6))
    c = CT.CONFETTI[0]
    assert (c.x, c.vx, c.vy, c.size) == pytest.approx(first)
    assert len(CT.CONFETTI) == 46 and len(CT.INFALL) == 24
    assert all(80 <= p.r <= 150 for p in CT.INFALL)


def test_rise_charge_flip_show():
    tl = CardTimeline()
    assert tl.done(0.0)
    tl.start(10.0)
    f = tl.frame(10.0)
    assert f.phase == "pop" and f.fade == 0 and f.scale == pytest.approx(C.POP_SCALE0)
    assert f.yaw == pytest.approx(math.pi) and not f.flipped        # face down
    assert max(tl.frame(10.0 + t).s for t in np.linspace(0, C.T_RISE, 46)) > 1.05   # ease-out-back
    f = tl.frame(10.0 + C.T_RISE + 0.3)
    assert f.phase == "show" and 0.4 < f.charge < 0.6 and not f.flipped
    assert abs(f.yaw - math.pi) <= 0.06 and f.back_stars and not f.front_stars    # trembling, sparks fall in
    t_flip0 = C.T_RISE + C.T_CHARGE
    yaws = [tl.frame(10.0 + t_flip0 + C.T_FLIP * q).yaw for q in np.linspace(0, 1, 41)]
    assert min(yaws) < -0.05                                         # the flip overshoots the front
    f = tl.frame(10.0 + 3.0)
    assert f.flipped and f.burst is not None and not f.back_stars
    assert abs(f.yaw) <= C.SWAY + 1e-6 and f.scale == pytest.approx(1.0)


def test_burst_and_rating_stars_pop_in_one_by_one():
    tl = CardTimeline()
    tl.start(0.0)
    assert tl.frame(C.T_BURST - 0.01).burst is None
    f = tl.frame(C.T_BURST + 0.02)
    assert f.burst == pytest.approx(0.02) and len(f.front_stars) == 46 and f.rating == []
    counts = [len(tl.frame(C.T_BURST + C.STAR_DELAY + C.STAR_STEP * j + 0.01).rating) for j in range(5)]
    assert counts == [1, 2, 3, 4, 5]
    f = tl.frame(5.0)
    assert len(f.rating) == 5 and all(r.scale == pytest.approx(1.0) for r in f.rating)
    # above the card's top, in a gentle arch
    top = -C.CARD_HALF_PX * f.scale
    assert all(r.y + r.size / 2 < top for r in f.rating)
    assert f.rating[2].y < f.rating[0].y


def test_retract_shrinks_everything_and_ends():
    tl = CardTimeline()
    tl.start(0.0)
    tl.retract(3.0)
    assert tl.retracting
    f = tl.frame(3.0 + C.T_RET / 2)
    assert f.phase == "ret" and f.burst is None and f.front_stars == []
    assert 0 < f.rating[0].scale < 1
    assert tl.done(3.0 + C.T_RET + 0.01) and not tl.done(3.0 + C.T_RET - 0.01)


def test_early_retract_turns_face_down_card_away_smoothly():
    tl = CardTimeline()
    tl.start(0.0)
    p_then = tl.frame(0.2).p
    tl.retract(0.2)
    f0 = tl.frame(0.2)
    assert f0.p == pytest.approx(p_then, abs=1e-6) and f0.yaw == pytest.approx(math.pi)
    assert tl.done(0.2 + p_then * C.T_RET + 0.01)


def test_exit_before_flip_never_opens_the_wings():
    tl = CardTimeline()
    tl.start(0.0)
    tl.retract(C.T_BURST - 0.04)
    f = tl.frame(C.T_FLIPPED + 0.1)
    assert f.phase == "ret"
    assert not f.flipped and f.burst is None and not f.rating


def test_effect_strength_scales_particles():
    tl = CardTimeline()
    tl.start(0.0)
    full, half, none = (tl.frame(C.T_BURST + 0.5, fx) for fx in (1.0, 0.5, 0.0))
    assert len(full.front_stars) == 46 and len(half.front_stars) == 23 and len(none.front_stars) == 0
    assert len(none.rating) == len(full.rating)            # the rating is the card's, not an effect
    charge = tl.frame(C.T_RISE + 0.3, 0.5)
    assert len(charge.back_stars) == 12


def test_sweep_only_after_the_face_is_up():
    tl = CardTimeline()
    tl.start(0.0)
    t_face = C.T_RISE + C.T_CHARGE + C.T_FLIP
    assert all(tl.frame(t).sweep is None for t in np.linspace(0, t_face - 0.01, 20))
    assert tl.frame(t_face + 0.4).sweep is not None
    assert tl.frame(t_face + 1.0).sweep is None


# ------------------------------------------------------------------ faces
def test_ribbon_names_are_large_then_two_lines_then_elided(app):
    from vitrine import cardface as CF
    room = CF.ribbon_room()
    lines, px = CF.fit_name("Aurora")
    assert lines == ("Aurora",) and px == CF.NAME_MAX_PX
    lines, px = CF.fit_name("Microsoft Visual Studio Code")           # two lines, nothing hidden
    assert len(lines) == 2 and "…" not in "".join(lines) and px >= CF.NAME_MIN_PX
    assert " ".join(lines) == "Microsoft Visual Studio Code"
    lines, px = CF.fit_name("DeepSeek Desktop Express (2)")
    assert "…" not in "".join(lines) and px >= CF.NAME_MIN_PX
    lines, px = CF.fit_name("二〇二六年度工作总结报告最终修订版本（定稿）第三稿.docx")
    assert len(lines) <= 2 and "…" in "".join(lines) and lines[-1].endswith(".docx") and px == CF.NAME_MIN_PX
    for t in lines:
        assert CF._width(t, px) <= room


def test_ribbon_name_is_light_on_a_dark_plate(app):
    from vitrine import cardface as CF
    face = CF.make_front(sample_asset().rgba, "Microsoft Visual Studio Code")
    x0, y0, x1, y1 = CF.RIBBON
    plate = face[y0 + CF.PLATE_INSET + 2:y1 - CF.PLATE_INSET - 2, x0 + 60:x1 - 60]
    lum = plate[..., :3].astype(np.float32) @ np.array([0.2126, 0.7152, 0.0722], np.float32)
    assert (lum > 200).mean() > 0.05 and (lum < 60).mean() > 0.4      # bright ink, dark ground
    assert plate[..., 3].max() == 0                                    # no foil over the name


def test_front_face_and_foil(app):
    from vitrine import cardface as CF
    face = CF.make_front(sample_asset().rgba, "Aurora")
    assert face.shape == (CF.CARD_H, CF.CARD_W, 4)
    mid = face[CF.ICON_TOP + CF.ICON_PX // 2, CF.CARD_W // 2, 3]
    corner = face[120, 120, 3]
    assert mid < 140 and corner == 255                     # less foil over the icon
    back = CF.make_back()
    assert back is CF.make_back() and back.shape == face.shape and (back[..., 3] == 255).all()
    assert not np.array_equal(CF.make_front(sample_asset().rgba, "Other")[..., :3], face[..., :3])


def test_ribbon_follows_name_settings(app, monkeypatch):
    from vitrine import cardface as CF
    from vitrine.renderer import name_label as N
    x0, y0, x1, y1 = CF.RIBBON
    ribbon = (slice(y0 + CF.PLATE_INSET + 2, y1 - CF.PLATE_INSET - 2), slice(x0 + 60, x1 - 60))

    def ink(face):
        lum = face[ribbon][..., :3].astype(np.float32) @ np.array([0.2126, 0.7152, 0.0722], np.float32)
        return (lum > 200).mean()

    monkeypatch.setattr(N, "STYLE", N.NameStyle())
    shown = ink(CF.make_front(sample_asset().rgba, "Aurora"))
    N.set_style(N.NameStyle(scale=1.25))
    large = ink(CF.make_front(sample_asset().rgba, "Aurora"))
    N.set_style(N.NameStyle(show=False))
    hidden = ink(CF.make_front(sample_asset().rgba, "Aurora"))
    assert hidden < 0.002 < shown < large
    assert CF.fit_name("Aurora", scale=0.8)[1] < CF.fit_name("Aurora")[1]


# ------------------------------------------------------------------ GL scene
@pytest.fixture(scope="module")
def scene(app):
    from vitrine.renderer.card_scene import CardScene
    from vitrine.renderer.gl import OffscreenGL
    glw = OffscreenGL(16, 16, 0)
    sc = CardScene(glw)
    sc.set_icon(sample_asset())
    yield sc
    sc.close()
    glw.close()


GEO = SceneGeometry(400, 370, 1.0, (200, 230), (200, 190), 270, (0.0, 0.0, 400.0, 370.0))


def render(sc, t: float, fx: float = 1.0, geo: SceneGeometry = GEO) -> np.ndarray:
    from vitrine.renderer.gl import qimage_to_rgba
    tl = CardTimeline()
    tl.start(0.0)
    sc.render(tl.frame(t - 1 / 60, fx), geo, fx)
    return qimage_to_rgba(sc.render(tl.frame(t, fx), geo, fx))


def over(img: np.ndarray, bg=(0.25, 0.25, 0.3)) -> np.ndarray:
    a = img.astype(np.float32) / 255
    return a[..., :3] + np.array(bg, np.float32) * (1 - a[..., 3:4])


def test_output_is_valid_premultiplied(scene):
    for t in (0.1, 0.7, C.T_BURST + 0.02, 1.6, 3.0):
        img = render(scene, t)
        assert img.shape == (370, 400, 4)
        assert (img[..., :3].max(axis=2).astype(int) <= img[..., 3].astype(int) + 1).all(), t


def test_back_before_the_flip_face_after(scene):
    """Face down the card shows its dark violet back; face up, the bright face."""
    def card_mean(t):
        img = over(render(scene, t))
        tl = CardTimeline()
        tl.start(0.0)
        x, y = gem_center(tl.frame(t), GEO)
        x, y = int(x), int(y)
        return img[y - 30:y + 30, x - 25:x + 25].mean(axis=(0, 1))
    back, face = card_mean(0.9), card_mean(3.0)
    assert back[2] > back[1] and back.mean() < 0.45       # violet, darkish
    assert face.mean() > back.mean() + 0.1


def test_flash_stays_around_the_card(scene):
    """Plan S5: the flip's flash must not wash the whole screen white."""
    img = over(render(scene, C.T_BURST + 0.01))
    yy, xx = np.mgrid[0:GEO.height, 0:GEO.width]
    tl = CardTimeline()
    tl.start(0.0)
    gx, gy = gem_center(tl.frame(C.T_BURST + 0.01), GEO)
    r = np.hypot(xx - gx, yy - gy)
    lum = img.mean(axis=2)
    assert lum[r < 40].mean() > 0.9                        # white at the card
    far = r > 150
    assert (lum[far] > 0.8).mean() < 0.01 and lum[far].mean() < 0.5


def test_card_print_stays_clear_during_sweep_and_confetti(scene):
    icon = np.full((128, 128, 4), (20, 113, 210, 255), np.uint8)
    asset = I.process_icon(I.icon_from_rgba(icon), "Microsoft Visual Studio Code")
    scene.set_icon(asset)
    try:
        for t in (1.73, 1.85, 2.2):
            low = render(scene, t, 0.0).astype(int)
            high = render(scene, t, 1.0).astype(int)
            tl = CardTimeline()
            tl.start(0.0)
            x, y = (round(c) for c in gem_center(tl.frame(t), GEO))
            icon_core = np.s_[y-20:y+3, x-12:x+12, :3]
            name = np.s_[y+36:y+55, x-26:x+26, :3]
            assert np.ptp(high[name]) > 120
            assert np.abs(high[name]-low[name]).max() <= 2
            assert np.abs(high[icon_core]-low[icon_core]).max() <= 2
            assert np.abs(high[icon_core].mean(axis=(0, 1)) - [20, 113, 210]).max() < 6
        assert scene._prev_layer is None
    finally:
        scene.set_icon(sample_asset())


def test_draw_rolls_once_and_keeps_badge_stars_and_fx_in_sync(scene, monkeypatch):
    from vitrine.stage import prepare_show
    from vitrine.renderer.gl import qimage_to_rgba
    from vitrine import cardface
    assert [(r.label, r.stars, r.weight) for r in C.RARITIES] == [
        ("SR", 3, 20), ("SSR", 4, 25), ("UR", 5, 30), ("SP", 6, 25)]
    draws = iter(C.RARITIES)
    def draw(pool, weights):
        assert tuple(pool) == C.RARITIES
        assert weights == [20, 25, 30, 25]
        return [next(draws)]
    monkeypatch.setattr(C.random, "choices", draw)
    asset = sample_asset("Microsoft Visual Studio Code")
    images = []
    badges = []
    try:
        for rank in C.RARITIES:
            tl = prepare_show("card", scene, CardTimeline, asset)
            assert tl.rarity == scene.rarity == rank
            tl.start(0.0)
            frame = tl.frame(2.35)
            assert len(frame.rating) == rank.stars
            assert sum(star.x for star in frame.rating) == pytest.approx(0)
            face = cardface.make_front(asset.rgba, asset.name, rank)
            badges.append(face[50:150, 50:220, :3])
            image = qimage_to_rgba(scene.render(frame, GEO)).astype(int)
            off = qimage_to_rgba(scene.render(tl.frame(2.35, 0), GEO, 0)).astype(int)
            assert np.abs(image[229:244, 180:220] - off[229:244, 180:220]).max() <= 2
            images.append(image[128:252, 60:140])
            tl.retract(2.4)
            assert len(tl.frame(2.5).rating) == rank.stars
        for i in range(4):
            for j in range(i):
                assert not np.array_equal(badges[i], badges[j])
                assert np.abs(images[i] - images[j]).mean() > 10
    finally:
        scene.set_icon(sample_asset())


def test_effect_strength_changes_the_picture(scene):
    imgs = {fx: render(scene, 2.2, fx).astype(np.float32) for fx in (0.0, 0.5, 1.0)}
    assert np.abs(imgs[0.5] - imgs[0.0]).mean() > 3
    assert np.abs(imgs[1.0] - imgs[0.5]).mean() > 3
    glow = lambda im: im[..., 3][im[..., 3] < 250].sum()
    assert glow(imgs[0.0]) < glow(imgs[0.5]) < glow(imgs[1.0])


def test_effects_fade_out_at_the_stage_edge(scene):
    a = render(scene, 3.0)[..., 3].astype(int)
    assert max(a[0].max(), a[-1].max(), a[:, 0].max(), a[:, -1].max()) <= 3


def test_frame_cost(scene):
    tl = CardTimeline()
    tl.start(0.0)
    scene.render(tl.frame(2.0), GEO, 1.0, measure=True)
    scene.render(tl.frame(2.02), GEO, 1.0, measure=True)
    assert 0 < scene.last_gpu_ms < 4.0


def test_stage_builds_either_style(app):
    from vitrine.renderer.card_scene import CardScene
    from vitrine.renderer.gl import OffscreenGL
    from vitrine.stage import STYLES, make_style
    assert STYLES == ("gem", "prism", "orbit", "magic", "crystal", "card", "holo")
    glw = OffscreenGL(16, 16, 0)
    sc, cls = make_style("card", glw)
    try:
        assert isinstance(sc, CardScene) and cls is CardTimeline
        with pytest.raises(ValueError):
            make_style("neon", glw)
    finally:
        sc.close()
        glw.close()
