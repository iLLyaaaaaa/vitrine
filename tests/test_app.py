"""S7: settings take effect from the next hover, random shows all three, pause stops polling."""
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

    def warm(self):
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


def test_random_shows_all_three(setup):
    env, hover, stage, ctl, _ = setup
    ctl.update(style="random")
    for _ in range(30):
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
