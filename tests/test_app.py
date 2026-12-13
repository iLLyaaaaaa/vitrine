"""S7: settings take effect from the next hover, random shows all styles, pause stops polling."""
from __future__ import annotations

import random

import pytest

from vitrine import config as C
from vitrine.app import AppController
from vitrine.desktop import UIA_LISTITEM, DesktopItem, MonitorInfo, Rect
from vitrine.hover import Hide, Show

ICON = DesktopItem("Steam", Rect(100, 100, 176, 169), UIA_LISTITEM)
MON = MonitorInfo("\\\\.\\DISPLAY1", Rect(0, 0, 1920, 1080), Rect(0, 0, 1920, 1040), True, 144)


class Env:
    def __init__(self):
        self.polls = 0

    def cursor(self):
        self.polls += 1
        return (130, 130)

    def buttons_down(self):
        return False

    def listview_under(self, x, y):
        return True

    def renaming(self):
        return False

    def fullscreen(self):
        return False

    def item_at(self, x, y):
        return ICON


class FakeStage:
    def __init__(self):
        self.style, self.fx, self.fps = "gem", 1.0, 60
        self.shown, self.hidden, self.warmed = [], 0, 0

    def set_style(self, s):
        assert s in C.STYLES
        self.style = s

    def set_fx(self, fx):
        self.fx = fx

    def set_fps(self, fps):
        self.fps = fps

    def warm(self, styles=C.STYLES):
        self.warmed_styles = styles
        self.warmed += 1

    def show(self, item, geo):
        self.shown.append((self.style, geo))
        return ""

    def hide(self):
        self.hidden += 1

    def close(self):
        pass


@pytest.fixture
def setup(tmp_path):
    from vitrine.hover import HoverController
    env = Env()
    hover = HoverController(env=env)
    stage = FakeStage()
    ctl = AppController(C.Config(), hover, stage=stage, save_path=tmp_path / "config.json",
                        rng=random.Random(3), monitor_at=lambda x, y: MON)
    yield env, hover, stage, ctl, tmp_path
    hover.stop()


def hover_once(ctl):
    ctl.on_show(Show(ICON, (130, 130)))
    ctl.on_hide(Hide(ICON, "left"))


def test_style_and_fx_apply_on_the_next_hover(setup):
    env, hover, stage, ctl, _ = setup
    hover_once(ctl)
    assert stage.shown[-1][0] == "gem"
    ctl.update(style="holo", fx=40)
    assert stage.fx == pytest.approx(0.40)
    hover_once(ctl)
    assert stage.shown[-1][0] == "holo"
    ctl.update(style="card")
    hover_once(ctl)
    assert stage.shown[-1][0] == "card"


def test_size_dwell_and_fps(setup):
    env, hover, stage, ctl, _ = setup
    hover_once(ctl)
    medium = stage.shown[-1][1].u
    ctl.update(size="large", dwell_ms=1100, fps=30)
    hover_once(ctl)
    assert stage.shown[-1][1].u == pytest.approx(medium * 1.25)
    assert hover.logic.dwell == pytest.approx(1.1)
    assert stage.fps == 30


def test_random_shows_all_styles(setup):
    env, hover, stage, ctl, _ = setup
    ctl.update(style="random")
    for _ in range(12 * len(C.STYLES)):
        hover_once(ctl)
    seen = [s for s, _ in stage.shown]
    assert set(seen) == set(C.STYLES)
    assert min(seen.count(s) for s in C.STYLES) >= 5


def test_random_warms_every_scene(setup):
    from PySide6.QtCore import QCoreApplication
    env, hover, stage, ctl, _ = setup
    ctl.update(style="random")
    QCoreApplication.processEvents()
    assert stage.warmed == 1
    ctl.update(fx=10)
    QCoreApplication.processEvents()
    assert stage.warmed == 1


def test_changes_are_saved(setup):
    env, hover, stage, ctl, tmp = setup
    ctl.update(style="card", fx=55)
    ctl.save_now()
    assert C.load(tmp / "config.json") == C.Config(style="card", fx=55)
    changed = []
    ctl.changed.connect(changed.append)
    ctl.update(fx=55)              # no change, no signal
    assert changed == []


def test_pause_stops_polling_and_hides(setup):
    env, hover, stage, ctl, _ = setup
    hover.start()
    hover.logic.dwell = 0.0
    hover._tick()
    assert hover.logic.current is ICON
    ctl.set_paused(True)
    assert stage.hidden == 1 and not hover.timer.isActive()
    n = env.polls
    from PySide6.QtCore import QCoreApplication, QElapsedTimer
    t = QElapsedTimer()
    t.start()
    while t.elapsed() < 200:
        QCoreApplication.processEvents()
    assert env.polls == n            # nothing polled while paused
    shows = len(stage.shown)
    ctl.set_paused(False)
    assert hover.timer.isActive()
    assert len(stage.shown) == shows    # the controller does not show by itself


def test_random_never_repeats_the_last_pick(setup):
    env, hover, stage, ctl, _ = setup
    ctl.update(style="random")
    for _ in range(60):
        hover_once(ctl)
    seen = [s for s, _ in stage.shown]
    assert all(a != b for a, b in zip(seen, seen[1:]))
    assert set(seen) == set(C.STYLES)


def test_random_avoids_the_style_shown_before_switching(setup):
    env, hover, stage, ctl, _ = setup
    hover_once(ctl)                       # gem
    ctl.update(style="random")
    hover_once(ctl)
    assert stage.shown[-1][0] != "gem"


def make_ctl(tmp_path, saved, overrides):
    from vitrine.hover import HoverController
    hover = HoverController(env=Env())
    stage = FakeStage()
    ctl = AppController(saved, hover, stage=stage, save_path=tmp_path / "config.json",
                        rng=random.Random(3), monitor_at=lambda x, y: MON, overrides=overrides)
    return hover, stage, ctl


def test_command_line_overrides_are_not_saved(tmp_path):
    saved = C.Config(style="card", fx=80)
    C.save(saved, tmp_path / "config.json")
    hover, stage, ctl = make_ctl(tmp_path, saved, {"fx": 50, "style": "holo"})
    try:
        assert ctl.cfg.fx == 50 and ctl.cfg.style == "holo"
        assert stage.fx == pytest.approx(0.50)
        ctl.update(dwell_ms=1000)          # changing something else saves only that
        ctl.save_now()
        assert C.load(tmp_path / "config.json") == C.Config(style="card", fx=80, dwell_ms=1000)
        assert ctl.cfg.fx == 50 and ctl.cfg.style == "holo"   # still in effect this run
        ctl.close()                        # nothing pending sneaks the overrides in at exit
        assert C.load(tmp_path / "config.json") == C.Config(style="card", fx=80, dwell_ms=1000)
    finally:
        hover.stop()


def test_setting_an_overridden_value_by_hand_drops_the_override(tmp_path):
    hover, stage, ctl = make_ctl(tmp_path, C.Config(fx=80), {"fx": 50, "size": "large"})
    try:
        ctl.update(fx=50)                  # same as the override: still saved as a choice
        ctl.save_now()
        assert C.load(tmp_path / "config.json").fx == 50
        assert "fx" not in ctl.overrides
        ctl.update(fx=30)
        ctl.save_now()
        assert ctl.cfg.fx == 30 and stage.fx == pytest.approx(0.30)
        assert C.load(tmp_path / "config.json") == C.Config(fx=30)    # size override not saved
        assert ctl.cfg.size == "large"
    finally:
        hover.stop()


def test_pool_filters_hovers_and_preheats_only_members(setup):
    from PySide6.QtCore import QCoreApplication
    _, _, stage, ctl, _ = setup
    ctl.update(style="random", random_pool=("holo", "card"))
    QCoreApplication.processEvents()
    assert stage.warmed_styles == ("card", "holo")
    for _ in range(10):
        hover_once(ctl)
    styles = [key for key, _ in stage.shown]
    assert set(styles) == {"holo", "card"}
    assert all(a != b for a, b in zip(styles, styles[1:]))
    ctl.update(random_pool=("orbit",))
    QCoreApplication.processEvents()
    assert stage.warmed_styles == ("orbit",)
    for _ in range(3):
        hover_once(ctl)
        assert stage.shown[-1][0] == "orbit"
    ctl.update(style="magic")
    hover_once(ctl)
    assert stage.shown[-1][0] == "magic"


def test_random_uses_matching_strength_and_geometry(setup):
    _, _, stage, ctl, tmp = setup
    hover_once(ctl)
    medium = stage.shown[-1][1].u
    ctl.update(for_style="orbit", fx=20, size="large")
    ctl.update(style="random", random_pool=("gem", "orbit"))
    hover_once(ctl)
    assert stage.shown[-1][0] == "orbit" and stage.fx == 0.2
    assert stage.shown[-1][1].u == pytest.approx(medium * 1.25)
    hover_once(ctl)
    assert stage.shown[-1][0] == "gem" and stage.fx == 1
    assert stage.shown[-1][1].u == medium
    ctl.save_now()
    assert C.load(tmp / "config.json").display_for("orbit") == (20, "large")


def test_style_edit_only_releases_matching_cli_flag(tmp_path):
    saved = C.Config(style_fx={"gem": 15, "orbit": 10}, style_sizes={"gem": "small"})
    hover, stage, ctl = make_ctl(tmp_path, saved, {"fx": 60, "size": "large"})
    try:
        assert ctl.cfg.display_for("gem") == (60, "large")
        ctl.update(for_style="orbit", fx=60)
        assert ctl.cfg.display_for("gem") == (15, "large")
        assert stage.fx == 0.15
        ctl.save_now()
        restored = C.load(tmp_path / "config.json")
        assert restored.display_for("gem") == (15, "small")
        assert restored.display_for("orbit") == (60, "medium")
    finally:
        hover.stop()


def test_style_config_inherits_global_values_and_filters_bad_entries():
    cfg = C.Config.from_dict(dict(fx=75, size="large", style_fx={"orbit": -5, "gem": [], "random": 0},
                                  style_sizes={"gem": "small", "orbit": "bad", "unknown": "large"}))
    assert cfg.display_for("gem") == (75, "small")
    assert cfg.display_for("orbit") == (0, "large")
    assert cfg.display_for("card") == (75, "large")
    assert cfg.style_fx == {"orbit": 0} and cfg.style_sizes == {"gem": "small"}
    assert cfg.with_(style_fx=[], style_sizes=None).display_for("gem") == (75, "large")
