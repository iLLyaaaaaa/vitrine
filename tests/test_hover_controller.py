"""HoverController keeps running and logs once when a poll raises."""
from __future__ import annotations

import logging

import pytest

from vitrine.desktop import UIA_LISTITEM, DesktopItem, Rect
from vitrine.hover import Hide

ICON = DesktopItem("Steam", Rect(100, 100, 176, 169), UIA_LISTITEM)


@pytest.fixture(scope="module")
def qapp():
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


class Env:
    def __init__(self):
        self.pos = (130, 130)
        self.fail_item = True
        self.fail_under = False

    def cursor(self):
        return self.pos

    def buttons_down(self):
        return False

    def listview_under(self, x, y):
        if self.fail_under:
            raise ValueError("NULL COM pointer access")
        return True

    def renaming(self):
        return False

    def fullscreen(self):
        return False

    def item_at(self, x, y):
        if self.fail_item:
            raise ValueError("NULL COM pointer access")
        return ICON


def make(qapp):
    from vitrine.hover import HoverController

    env = Env()
    ctl = HoverController(env=env, dwell_ms=600)
    ctl.logic.dwell = 0.0          # query on the first tick
    got = {"shown": [], "hidden": []}
    ctl.shown.connect(got["shown"].append)
    ctl.hidden.connect(got["hidden"].append)
    return env, ctl, got


def test_exception_is_caught_and_traceback_logged_once(qapp, caplog):
    env, ctl, got = make(qapp)
    caplog.set_level(logging.INFO, logger="vitrine.hover")
    for i in range(4):                       # four rests, four failures
        env.pos = (130 + 10 * i, 130)
        ctl._tick()                          # must not raise
    recs = [r for r in caplog.records if r.name == "vitrine.hover"]
    assert len(recs) == 4
    assert recs[0].exc_info is not None and recs[0].levelno == logging.ERROR
    assert all(r.exc_info is None and r.levelno == logging.WARNING for r in recs[1:])
    assert "(x4)" in recs[-1].getMessage()


def test_recovers_after_failures(qapp):
    env, ctl, got = make(qapp)
    ctl._tick()                              # fails
    env.fail_item = False
    env.pos = (140, 140)                     # new rest
    ctl._tick()
    assert [e.item.name for e in got["shown"]] == ["Steam"]


def test_error_while_shown_hides_the_box(qapp):
    env, ctl, got = make(qapp)
    env.fail_item = False
    ctl._tick()
    assert got["shown"]
    env.fail_under = True
    ctl._tick()
    assert got["hidden"] and isinstance(got["hidden"][0], Hide) and got["hidden"][0].reason == "error"
    assert ctl.logic.current is None
