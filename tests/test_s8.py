"""S8: slow-frame step-down, the 2D fallback stage, error fallback, the bench."""
from __future__ import annotations

import time

import numpy as np
import pytest
from PIL import Image
from PySide6.QtCore import QObject, Signal

from test_app import ICON, MON, Env, FakeStage
from test_card import app, sample_asset  # noqa: F401  (fixture)
from vitrine import config as C
from vitrine.app import AppController
from vitrine.desktop import Rect
from vitrine.overlay import stage_geometry
from vitrine.stage import (DEGRADE_FPS, DEGRADE_SCALE, SKIP_FRAMES, SLOW_COUNT, SLOW_WINDOW, Degrader,
                           scene_geometry)

GEO = stage_geometry(Rect(1000, 700, 1114, 803), Rect(0, 0, 2560, 1528))


# ------------------------------------------------------------------ degrader
def feed(d: Degrader, n: int, render_ms: float, gap_ms: float = 16.0, interval: float = 16.0):
    steps = []
    for _ in range(n):
        s = d.frame(render_ms, gap_ms, interval)
        if s is not None:
            steps.append(s)
    return steps


def test_fast_frames_never_step_down():
    d = Degrader()
    d.new_show()
    assert feed(d, 500, 6.0) == [] and d.level == 0 and d.scale == 1.0 and d.fps_cap is None


def test_slow_frames_step_down_twice_then_stop():
    d = Degrader()
    d.new_show()
    # the first frames of a show do not count, then 12 slow of 20
    assert feed(d, SKIP_FRAMES + SLOW_WINDOW - 1, 30.0) == []
    assert feed(d, 1, 30.0) == [1]
    assert d.scale == DEGRADE_SCALE and d.fps_cap is None
    assert feed(d, SLOW_WINDOW, 30.0) == [2]
    assert d.scale == DEGRADE_SCALE and d.fps_cap == DEGRADE_FPS
    assert feed(d, 200, 30.0) == []                 # nothing below level 2
    d.new_show()
    assert d.level == 2                             # kept for the run


def test_a_few_slow_frames_are_not_enough():
    d = Degrader()
    d.new_show()
    for i in range(400):
        d.frame(30.0 if i % 2 else 5.0, 16.0, 16.0)  # half slow: below 12 of 20
    assert d.level == 0
    assert SLOW_COUNT > SLOW_WINDOW // 2


def test_late_frames_count_as_slow():
    d = Degrader()
    d.new_show()
    assert feed(d, SKIP_FRAMES + SLOW_WINDOW, 3.0, gap_ms=40.0) == [1]
    d2 = Degrader()                 # at 30 fps a 33 ms gap is on time
    d2.new_show()
    assert feed(d2, 200, 3.0, gap_ms=34.0, interval=33.0) == []


def test_scaled_scene_geometry():
    full, low = scene_geometry(GEO), scene_geometry(GEO, 0.75)
    assert low.width == round(full.width * 0.75) and low.height == round(full.height * 0.75)
    assert low.f == pytest.approx(full.f * 0.75)
    assert low.obj == pytest.approx((full.obj[0] * 0.75, full.obj[1] * 0.75))
    assert low.ring_y == pytest.approx(full.ring_y * 0.75)


# ------------------------------------------------------------------ 0.75x render (GL)
@pytest.fixture(scope="module")
def glw(app):  # noqa: F811
    from vitrine.renderer.gl import OffscreenGL
    g = OffscreenGL(16, 16, 0)
    yield g
    g.close()


@pytest.mark.parametrize("style", C.STYLES)
def test_low_resolution_render_looks_like_the_full_one(glw, style):
    from vitrine.renderer.gl import qimage_to_rgba
    from vitrine.stage import make_style
    sc, tl_cls = make_style(style, glw)
    try:
        sc.set_icon(sample_asset())
        out = {}
        for s in (1.0, 0.75):
            tl = tl_cls()
            tl.start(0.0)
            out[s] = qimage_to_rgba(sc.render(tl.frame(2.0, 1.0), scene_geometry(GEO, s), 1.0))
        small = out[0.75].astype(np.float32)
        down = np.asarray(Image.fromarray(out[1.0]).resize((small.shape[1], small.shape[0]),
                                                           Image.BILINEAR)).astype(np.float32)
        assert np.abs(down - small).mean() < 3.0                       # of 255
        assert small[..., 3].sum() / down[..., 3].sum() == pytest.approx(1.0, abs=0.02)
    finally:
        sc.close()


# ------------------------------------------------------------------ GemStage: step-down and errors
class OneIcon:
    def __init__(self):
        self.asset = sample_asset()

    def get(self, name, occurrence=0):
        return self.asset


@pytest.fixture
def gem_stage(app):  # noqa: F811
    from vitrine.stage import GemStage
    st = GemStage(OneIcon(), fps=60)
    yield st
    st.close()


def test_slow_stage_renders_smaller_then_drops_to_30_fps(gem_stage, monkeypatch):
    st = gem_stage
    st.show(ICON, GEO)
    real = st.scene.render

    def slow(*a, **k):
        time.sleep(0.027)
        return real(*a, **k)
    monkeypatch.setattr(st.scene, "render", slow)
    for _ in range(SKIP_FRAMES + SLOW_WINDOW):
        st._tick()
    assert st.degrader.level == 1
    assert st.scene_geo.width == round(GEO.window.width * DEGRADE_SCALE)
    st._tick()                                      # from the next frame on
    img = st.window._image
    assert img.width() == st.scene_geo.width
    # the window paints it back at full size
    assert img.width() / img.devicePixelRatio() == pytest.approx(
        GEO.window.width / (st.window.devicePixelRatioF() or 1.0), abs=0.5)
    for _ in range(SLOW_WINDOW):
        st._tick()
    assert st.degrader.level == 2 and st.timer.interval() == round(1000 / DEGRADE_FPS)
    st.set_fps(60)                                  # the cap stays
    assert st.timer.interval() == round(1000 / DEGRADE_FPS)
    st.hide()


def test_repeated_errors_ask_for_the_2d_stage(gem_stage, monkeypatch):
    st = gem_stage
    broken = []
    st.broken.connect(broken.append)

    def boom(*a, **k):
        raise RuntimeError("driver lost")
    monkeypatch.setattr(st.scene, "set_icon", boom)
    for i in range(3):
        assert st.show(ICON, GEO) == "failed"
        assert not st.window.isVisible() and st.timeline is None
    assert broken == ["RuntimeError: driver lost"]


def test_a_good_show_resets_the_failure_count(gem_stage, monkeypatch):
    st = gem_stage
    real = st.scene.set_icon
    monkeypatch.setattr(st.scene, "set_icon", lambda a: (_ for _ in ()).throw(RuntimeError("x")))
    st.show(ICON, GEO)
    st.show(ICON, GEO)
    assert st.errors == 2
    monkeypatch.setattr(st.scene, "set_icon", real)
    st.show(ICON, GEO)
    st._tick()
    st.hide()                           # retract, then tick until it is over
    deadline = time.monotonic() + 5
    while st.timeline is not None and time.monotonic() < deadline:
        st._tick()
    assert st.errors == 0


def test_a_failing_frame_hides_the_stage(gem_stage, monkeypatch):
    st = gem_stage
    st.show(ICON, GEO)

    def boom(*a, **k):
        raise RuntimeError("lost")
    monkeypatch.setattr(st.scene, "render", boom)
    st._tick()
    assert st.timeline is None and not st.window.isVisible() and st.errors == 1


# ------------------------------------------------------------------ 2D stage
@pytest.fixture
def flat(app):  # noqa: F811
    from vitrine.flat_stage import FlatStage
    st = FlatStage(OneIcon())
    yield st
    st.close()


def alpha_of(img) -> np.ndarray:
    from vitrine.renderer.gl import qimage_to_rgba
    return qimage_to_rgba(img)[..., 3].astype(np.float32)


def test_flat_stage_pops_the_icon_with_a_glow(flat):
    st = flat
    note = st.show(ICON, GEO)
    assert note.startswith("2D") and st.window.isVisible()
    t0 = st.timeline.t0
    a = alpha_of(st.frame_image(t0 + 1.0))
    assert a.shape == (GEO.window.height, GEO.window.width)
    ox, oy = GEO.obj_center[0] - GEO.window.left, GEO.obj_center[1] - GEO.window.top
    assert a[oy, ox] > 200                          # the icon sits where the 3D object would
    st.set_fx(0.0)
    plain = alpha_of(st.frame_image(t0 + 1.0)).sum()
    st.set_fx(1.0)
    glow = alpha_of(st.frame_image(t0 + 1.0)).sum()
    assert glow > plain * 1.3                       # effect strength drives glow + ring
    st.hide()
    assert st.timeline.retracting
    later = st.timeline.t_retract + 1.0
    assert st.timeline.done(later)
    st._tick()                                      # still inside the retract
    assert st.timeline is not None


def test_flat_stage_finishes_and_hides(flat):
    st = flat
    st.show(ICON, GEO)
    st.hide()
    st.timeline.t_retract -= 1.0                    # pretend the retract is over
    st._tick()
    assert st.timeline is None and not st.window.isVisible()


def test_controller_can_swap_in_the_2d_stage(tmp_path, flat):
    from vitrine.hover import HoverController
    from test_app import hover_once
    hover = HoverController(env=Env())
    old = FakeStage()
    ctl = AppController(C.Config(fx=40, fps=30), hover, stage=old, save_path=tmp_path / "c.json",
                        monitor_at=lambda x, y: MON)
    try:
        ctl.replace_stage(flat)
        assert ctl.stage is flat and flat.fx == pytest.approx(0.40) and flat.timer.interval() == 33
        hover_once(ctl)
        assert old.shown == [] and flat.timeline is not None
    finally:
        hover.stop()


# ------------------------------------------------------------------ bench
class BenchStage(FakeStage, QObject):
    shown_stats = Signal(object)

    def __init__(self):
        QObject.__init__(self)
        FakeStage.__init__(self)
        self.timeline = None
        self.glw = None
        self.degrader = None
        self.last_style_shown = ""

    def info(self):
        return "fake"

    def show(self, item, geo):
        self.last_style_shown = self.style
        super().show(item, geo)
        from vitrine.stage import FrameStats
        self._stats = FrameStats(frames=30, started=0.0, ended=0.5)
        return ""

    def hide(self):
        super().hide()
        self.shown_stats.emit(self._stats)


def test_bench_reports_memory_and_fps(tmp_path, monkeypatch):
    from vitrine import bench
    from vitrine.hover import HoverController
    monkeypatch.setenv("VITRINE_HOME", str(tmp_path))
    hover = HoverController(env=Env())
    st = BenchStage()

    # Exercise every style in the short benchmark independently of pool size.
    class Rotation:
        def __init__(self):
            from itertools import cycle
            self.styles = cycle(C.STYLES)

        def choice(self, options):
            style = next(self.styles)
            assert style in options
            return style

    ctl = AppController(C.Config(style="random"), hover, stage=st, rng=Rotation(),
                        save_path=tmp_path / "c.json",
                        monitor_at=lambda x, y: MON)
    try:
        res = bench.run(ctl, 12, show_ms=5, items=[ICON] * 4)
    finally:
        hover.stop()
    assert res.hovers == 12 and res.warmup == 4 and len(st.shown) == 12
    assert set(res.fps) == set(C.STYLES) and all(f == [60.0] * len(f) for f in res.fps.values())
    assert res.mem_start[0] > 10 and res.mem_end[0] > 10
    text = bench.report(res)
    assert "PASS, limit 30" in text and "growth" in text
    assert (tmp_path / "bench.txt").read_text(encoding="utf-8").startswith("Vitrine bench: 12 hovers")


# ------------------------------------------------------------------ autostart key redirect
def test_autostart_key_can_be_redirected(monkeypatch):
    import os
    import winreg

    from vitrine import autostart as A
    key = rf"Software\VitrineTestRedirect{os.getpid()}\Run"
    monkeypatch.setenv("VITRINE_AUTOSTART_KEY", key)
    real = A.read(A.RUN_KEY)
    try:
        A.enable('"C:\\elsewhere\\Vitrine.exe"')
        assert A.read() == '"C:\\elsewhere\\Vitrine.exe"'
        assert A.refresh() and A.read() == A.command()
        assert A.read(A.RUN_KEY) == real                     # the real entry is untouched
    finally:
        A.disable()
        for sub in (key, key.rsplit("\\", 1)[0]):
            try:
                winreg.DeleteKey(winreg.HKEY_CURRENT_USER, sub)
            except OSError:
                pass
