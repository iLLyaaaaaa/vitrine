"""HoverLogic against a scripted fake desktop (no Windows APIs involved)."""
from __future__ import annotations

from vitrine.desktop import UIA_EDIT, UIA_LISTITEM, DesktopItem, Rect
from vitrine.hover import Hide, HoverLogic, Show, Skip

ICON = DesktopItem("Steam", Rect(100, 100, 176, 169), UIA_LISTITEM)
OTHER = DesktopItem("Word", Rect(100, 180, 176, 249), UIA_LISTITEM)


class FakeEnv:
    def __init__(self) -> None:
        self.pos = (0, 0)
        self.buttons = False
        self.on_desktop = True
        self.rename = False
        self.full = False
        self.items = [ICON, OTHER]
        self.uia_calls = 0

    def cursor(self):
        return self.pos

    def buttons_down(self):
        return self.buttons

    def listview_under(self, x, y):
        return self.on_desktop

    def renaming(self):
        return self.rename

    def fullscreen(self):
        return self.full

    def item_at(self, x, y):
        self.uia_calls += 1
        for it in self.items:
            if it.rect.contains(x, y):
                return it
        return None


class Clock:
    def __init__(self, logic: HoverLogic) -> None:
        self.logic, self.t, self.events = logic, 0.0, []

    def run(self, seconds: float) -> list:
        """Step every 50 ms for `seconds`; return the events seen."""
        out = []
        for _ in range(round(seconds / 0.05)):
            self.t += 0.05
            out += self.logic.step(self.t)
        self.events += out
        return out


def make(dwell_ms: int = 600):
    env = FakeEnv()
    logic = HoverLogic(env, dwell_ms)
    return env, logic, Clock(logic)


def shows(evs):
    return [e for e in evs if isinstance(e, Show)]


def hides(evs):
    return [e for e in evs if isinstance(e, Hide)]


def test_shows_after_dwell_not_before():
    env, logic, clk = make()
    env.pos = (130, 130)
    assert clk.run(0.5) == []
    evs = clk.run(0.2)
    assert [e.item.name for e in shows(evs)] == ["Steam"]
    assert env.uia_calls == 1


def test_small_jitter_keeps_dwell_and_does_not_hide():
    env, logic, clk = make()
    env.pos = (130, 130)
    for i in range(14):                        # 0.7 s with 3 px jitter (tolerance is 4)
        env.pos = (130 + (3 if i % 2 else 0), 130 + (0 if i % 2 else 2))
        clk.run(0.05)
    assert len(shows(clk.events)) == 1
    env.pos = (133, 131)
    assert hides(clk.run(0.3)) == []


def test_moving_restarts_dwell():
    env, logic, clk = make()
    env.pos = (130, 130)
    clk.run(0.4)
    env.pos = (140, 140)                       # > 4 px
    assert clk.run(0.4) == []
    assert shows(clk.run(0.3))


def test_hides_when_cursor_leaves_rect_with_side_slack():
    env, logic, clk = make()
    env.pos = (130, 130)
    clk.run(0.7)
    env.pos = (176 + 3, 130)                   # inside the 4 px side slack
    assert hides(clk.run(0.1)) == []
    env.pos = (176 + 6, 130)
    h = hides(clk.run(0.1))
    assert h and h[0].reason == "left"


def test_moving_to_next_icon_shows_it_after_dwell():
    env, logic, clk = make()
    env.pos = (130, 130)
    clk.run(0.7)
    env.pos = (130, 200)
    evs = clk.run(0.8)
    assert [e.reason for e in hides(evs)] == ["left"]
    assert [e.item.name for e in shows(evs)] == ["Word"]


def test_button_press_hides_immediately():
    env, logic, clk = make()
    env.pos = (130, 130)
    clk.run(0.7)
    env.buttons = True
    h = hides(clk.run(0.05))
    assert h and h[0].reason == "button"


def test_no_repop_after_click_until_cursor_moves():
    env, logic, clk = make()
    env.pos = (130, 130)
    clk.run(0.7)
    env.buttons = True
    clk.run(0.1)
    env.buttons = False
    assert shows(clk.run(2.0)) == []           # still resting on the icon
    env.pos = (140, 140)
    assert shows(clk.run(0.7))


def test_no_show_while_button_held_or_dragging():
    env, logic, clk = make()
    env.buttons = True
    env.pos = (130, 130)
    assert clk.run(1.0) == []
    env.pos = (130, 200)                       # drag onto another icon
    assert clk.run(1.0) == []
    env.buttons = False                        # drop, cursor still
    assert clk.run(1.0) == []
    assert env.uia_calls == 0


def test_right_click_menu_case():
    env, logic, clk = make()
    env.pos = (130, 130)
    clk.run(0.7)
    env.buttons = True                         # right button: same rule
    assert hides(clk.run(0.05))[0].reason == "button"
    env.buttons = False
    env.on_desktop = False                     # context menu now under cursor
    env.pos = (150, 150)
    evs = clk.run(1.0)
    assert shows(evs) == [] and Skip("not-desktop") in evs


def test_no_show_while_renaming():
    env, logic, clk = make()
    env.rename = True
    env.pos = (130, 130)
    evs = clk.run(1.0)
    assert evs == [Skip("renaming")]
    assert env.uia_calls == 0


def test_edit_element_is_skipped():
    env, logic, clk = make()
    env.items = [DesktopItem("Steam", ICON.rect, UIA_EDIT)]
    env.pos = (130, 130)
    assert clk.run(1.0) == [Skip("edit")]


def test_no_show_when_fullscreen():
    env, logic, clk = make()
    env.full = True
    env.pos = (130, 130)
    assert clk.run(1.0) == [Skip("fullscreen")]


def test_fullscreen_detail_reaches_the_log_and_false_tuple_shows():
    env, logic, clk = make()
    env.fullscreen = lambda: (True, "quns=3 foreground=UnrealWindow")
    env.pos = (130, 130)
    assert clk.run(1.0) == [Skip("fullscreen", "quns=3 foreground=UnrealWindow")]
    env.fullscreen = lambda: (False, "quns=2 foreground=WorkerW")   # desktop in front
    env.pos = (140, 140)
    assert shows(clk.run(0.7))


def test_no_show_when_icons_hidden_or_covered():
    env, logic, clk = make()
    env.on_desktop = False
    env.pos = (130, 130)
    assert clk.run(1.0) == [Skip("not-desktop")]


def test_hides_when_window_covers_icon():
    env, logic, clk = make()
    env.pos = (130, 130)
    clk.run(0.7)
    env.on_desktop = False
    assert hides(clk.run(0.05))[0].reason == "covered"


def test_pause_hides_and_blocks():
    env, logic, clk = make()
    env.pos = (130, 130)
    clk.run(0.7)
    logic.paused = True
    assert hides(clk.run(0.05))[0].reason == "paused"
    env.pos = (140, 140)
    assert clk.run(2.0) == []
    logic.paused = False
    env.pos = (130, 130)
    assert shows(clk.run(0.7))


def test_uia_is_called_once_per_rest():
    env, logic, clk = make()
    env.pos = (5, 5)                           # desktop, but between icons
    evs = clk.run(3.0)
    assert evs == [Skip("no-item")]
    assert env.uia_calls == 1


def test_rect_comes_from_uia_each_time():
    """Icons re-sorted: the next hover uses the new rect, nothing is cached."""
    env, logic, clk = make()
    env.pos = (130, 130)
    clk.run(0.7)
    env.pos = (400, 400)
    clk.run(0.1)
    moved = DesktopItem("Steam", Rect(300, 300, 376, 369), UIA_LISTITEM)
    env.items = [moved]
    env.pos = (330, 330)
    s = shows(clk.run(0.7))
    assert s and s[0].item.rect == moved.rect


def test_dwell_setting():
    env, logic, clk = make(dwell_ms=300)
    env.pos = (130, 130)
    assert shows(clk.run(0.4))
