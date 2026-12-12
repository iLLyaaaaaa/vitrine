"""Full-screen decision: the desktop itself must never count as full screen."""
from __future__ import annotations

import pytest

from vitrine.desktop import (
    QUNS_BUSY,
    QUNS_PRESENTATION_MODE,
    QUNS_RUNNING_D3D_FULL_SCREEN,
    Rect,
    is_fullscreen,
)

MON = Rect(0, 0, 2560, 1600)
FULL = Rect(0, 0, 2560, 1600)
BORDERLESS = Rect(-8, -8, 2568, 1608)      # maximised-style overhang
WINDOWED = Rect(100, 100, 1500, 900)
ACCEPTS_NOTIFICATIONS = 5


@pytest.mark.parametrize("cls", ["Progman", "WorkerW", "SHELLDLL_DefView", "SysListView32"])
@pytest.mark.parametrize("quns", [QUNS_BUSY, QUNS_RUNNING_D3D_FULL_SCREEN, QUNS_PRESENTATION_MODE])
def test_desktop_in_front_is_never_fullscreen(cls, quns):
    assert not is_fullscreen(quns, cls, FULL, MON)


def test_real_fullscreen_app_counts():
    assert is_fullscreen(QUNS_BUSY, "Chrome_WidgetWin_1", FULL, MON)
    assert is_fullscreen(QUNS_RUNNING_D3D_FULL_SCREEN, "UnrealWindow", BORDERLESS, MON)


def test_busy_without_a_covering_window_is_not_trusted():
    assert not is_fullscreen(QUNS_BUSY, "Notepad", WINDOWED, MON)
    assert not is_fullscreen(QUNS_BUSY, "", None, None)


def test_presentation_mode_needs_no_window():
    assert is_fullscreen(QUNS_PRESENTATION_MODE, "Notepad", WINDOWED, MON)


def test_normal_state_is_not_fullscreen():
    assert not is_fullscreen(ACCEPTS_NOTIFICATIONS, "UnrealWindow", FULL, MON)


def test_fullscreen_on_another_monitor_uses_that_monitor():
    left = Rect(-1920, 0, 0, 1080)
    assert is_fullscreen(QUNS_BUSY, "UnrealWindow", Rect(-1920, 0, 0, 1080), left)
