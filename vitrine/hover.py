"""Hover state machine (plan 3.1).

`HoverLogic` is pure: it reads the world through an `env` object and returns
events, so it can be unit-tested with a fake environment. `HoverController`
drives it from a 50 ms QTimer against the real desktop (`DesktopEnv`).

Rules:
- Poll the cursor every 50 ms. Nothing else runs while idle.
- Rest within 4 physical px for `dwell_ms` (default 600) -> ask UIA once.
- Show only for a ListItem of the desktop list, when the desktop ListView is
  visible and under the cursor, no rename box is open, nothing full-screen is
  in front, no mouse button is down, and we are not paused.
- Hide when the cursor leaves the icon rect (4 px slack left/right), any
  mouse button goes down, a window covers the spot, or we get paused.
- After a mouse button goes down, stay quiet until the buttons are up AND
  the cursor has moved: no re-pop right after a click, drag or menu.
"""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from typing import Protocol

from vitrine.desktop import UIA_EDIT, DesktopItem

POLL_MS = 50
log = logging.getLogger("vitrine.hover")
MOVE_TOLERANCE = 4
LEAVE_PAD_X = 4


class Env(Protocol):
    def cursor(self) -> tuple[int, int]: ...
    def buttons_down(self) -> bool: ...
    def listview_under(self, x: int, y: int) -> bool: ...
    def renaming(self) -> bool: ...
    def fullscreen(self) -> bool | tuple[bool, str]: ...
    def item_at(self, x: int, y: int) -> DesktopItem | None | tuple[DesktopItem | None, str]: ...


@dataclass(frozen=True)
class Show:
    item: DesktopItem
    cursor: tuple[int, int]
    detail: str = ""


@dataclass(frozen=True)
class Hide:
    item: DesktopItem
    reason: str      # "left", "button", "covered", "paused"


@dataclass(frozen=True)
class Skip:
    """Dwell completed but nothing was shown; reason is for the debug log."""
    reason: str      # "not-desktop", "renaming", "fullscreen", "no-item", "edit"
    detail: str = ""


class HoverLogic:
    def __init__(self, env: Env, dwell_ms: int = 600) -> None:
        self.env = env
        self.dwell = dwell_ms / 1000.0
        self.paused = False
        self.current: DesktopItem | None = None
        self._rest_pos: tuple[int, int] | None = None
        self._rest_since = 0.0
        self._queried = False
        self._blocked = False   # set by a button press, cleared by release + move

    def set_dwell_ms(self, ms: int) -> None:
        self.dwell = ms / 1000.0

    def step(self, now: float) -> list:
        env = self.env
        x, y = env.cursor()
        buttons = env.buttons_down()
        events: list = []

        moved = (
            self._rest_pos is None
            or abs(x - self._rest_pos[0]) > MOVE_TOLERANCE
            or abs(y - self._rest_pos[1]) > MOVE_TOLERANCE
        )
        if moved:
            self._rest_pos, self._rest_since, self._queried = (x, y), now, False
        if buttons:
            self._blocked = True
        elif moved:
            self._blocked = False

        if self.current is not None:
            reason = None
            if self.paused:
                reason = "paused"
            elif buttons:
                reason = "button"
            elif not self.current.rect.contains(x, y, LEAVE_PAD_X):
                reason = "left"
            elif not env.listview_under(x, y):
                reason = "covered"
            if reason:
                events.append(Hide(self.current, reason))
                self.current = None
            return events

        if self.paused or self._blocked or buttons or self._queried:
            return events
        if now - self._rest_since < self.dwell:
            return events

        self._queried = True
        if not env.listview_under(x, y):
            return [Skip("not-desktop")]
        if env.renaming():
            return [Skip("renaming")]
        full = env.fullscreen()
        full, detail = full if isinstance(full, tuple) else (bool(full), "")
        if full:
            return [Skip("fullscreen", detail)]
        item = env.item_at(x, y)
        item, detail = item if isinstance(item, tuple) else (item, "")
        if item is None:
            return [Skip("no-item", detail)]
        if item.control_type == UIA_EDIT:
            return [Skip("edit")]
        self.current = item
        return [Show(item, (x, y), detail)]


class DesktopEnv:
    """The real desktop, through vitrine.desktop."""

    def __init__(self) -> None:
        from vitrine import desktop

        self._d = desktop
        self.lv = desktop.DesktopListView()
        desktop.warm_up_uia()

    def cursor(self) -> tuple[int, int]:
        return self._d.cursor_pos()

    def buttons_down(self) -> bool:
        return self._d.any_mouse_button_down()

    def listview_under(self, x: int, y: int) -> bool:
        return self.lv.is_under(x, y)

    def renaming(self) -> bool:
        return self._d.is_renaming(self.lv.hwnd)

    def fullscreen(self) -> tuple[bool, str]:
        return self._d.fullscreen_check()

    def item_at(self, x: int, y: int) -> tuple[DesktopItem | None, str]:
        return self._d.item_at_ex(x, y, self.lv.hwnd)


def _qt_controller_class():
    from PySide6.QtCore import QObject, QTimer, Signal

    class HoverController(QObject):
        """Runs HoverLogic every 50 ms and re-emits its events as Qt signals."""

        shown = Signal(object)     # Show
        hidden = Signal(object)    # Hide
        skipped = Signal(object)   # Skip

        def __init__(self, env: Env | None = None, dwell_ms: int = 600, parent=None) -> None:
            super().__init__(parent)
            self.logic = HoverLogic(env or DesktopEnv(), dwell_ms)
            self.timer = QTimer(self)
            self.timer.setInterval(POLL_MS)
            self.timer.timeout.connect(self._tick)
            self._errors: dict[str, int] = {}

        def start(self) -> None:
            self.timer.start()

        def stop(self) -> None:
            self.timer.stop()

        def set_paused(self, paused: bool) -> None:
            self.logic.paused = paused
            self._tick()

        def _tick(self) -> None:
            try:
                events = self.logic.step(time.monotonic())
            except Exception as ex:   # never let one bad poll kill the loop
                self._on_error(ex)
                return
            for ev in events:
                if isinstance(ev, Show):
                    self.shown.emit(ev)
                elif isinstance(ev, Hide):
                    self.hidden.emit(ev)
                else:
                    self.skipped.emit(ev)

        def _on_error(self, ex: Exception) -> None:
            """Log the first traceback of each kind of error, then one line per repeat."""
            key = f"{type(ex).__name__}: {ex}"
            n = self._errors.get(key, 0) + 1
            self._errors[key] = n
            if n == 1:
                log.exception("hover poll failed: %s", key)
            else:
                log.warning("hover poll failed again (x%d): %s", n, key)
            cur = self.logic.current
            if cur is not None:
                self.logic.current = None
                self.hidden.emit(Hide(cur, "error"))

    return HoverController


def __getattr__(name: str):  # lazy, so HoverLogic can be imported without Qt
    if name == "HoverController":
        cls = _qt_controller_class()
        globals()["HoverController"] = cls
        return cls
    raise AttributeError(name)
