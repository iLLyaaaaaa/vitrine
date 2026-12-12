"""Stage placement math (pure, physical px)."""
from __future__ import annotations

from vitrine.desktop import Rect
from vitrine.overlay import OBJ_ABOVE_ICON, STAGE_H, STAGE_W, stage_geometry

WORK = Rect(0, 0, 2560, 1528)          # 150 % laptop, taskbar at the bottom
ICON_MID = Rect(1000, 700, 1114, 803)  # an icon in the middle of the screen


def inside(r: Rect, work: Rect) -> bool:
    return r.left >= work.left and r.top >= work.top and r.right <= work.right and r.bottom <= work.bottom


def test_middle_icon_matches_prototype_ratios():
    g = stage_geometry(ICON_MID, WORK)
    u = ICON_MID.height * 0.70
    assert abs(g.u - u) < 1e-6
    icx = (ICON_MID.left + ICON_MID.right) / 2
    icy = ICON_MID.top + u * 0.625
    assert g.obj_center[0] == round(icx)
    assert abs(g.obj_center[1] - (icy - OBJ_ABOVE_ICON * u)) <= 1
    assert abs(g.window.width - STAGE_W * u) <= 1 and abs(g.window.height - STAGE_H * u) <= 1
    assert g.shifted == ""
    # ring lands at the label, like the prototype: about the bottom edge of the item rect
    assert abs(g.ring_y - ICON_MID.bottom) <= 0.1 * u
    # object is ~2.6 icon sizes
    assert abs(g.object_rect.width - 2.6 * u) <= 1


def test_top_left_icon_is_shifted_down_and_sideways_but_stays_inside():
    icon = Rect(0, 5, 114, 108)
    g = stage_geometry(icon, WORK)
    assert inside(g.window, WORK)
    assert "down" in g.shifted and "side" in g.shifted
    # object keeps its place inside the stage
    assert g.window.left < g.obj_center[0] < g.window.right
    assert g.window.top < g.obj_center[1] < g.window.bottom


def test_bottom_right_icon_stays_inside_work_area():
    icon = Rect(2440, 1420, 2554, 1523)
    g = stage_geometry(icon, WORK)
    assert inside(g.window, WORK)


def test_secondary_monitor_with_negative_origin():
    work = Rect(-1920, 0, 0, 1040)                 # 100 % screen on the left
    icon = Rect(-1900, 400, -1824, 469)
    g = stage_geometry(icon, work)
    assert inside(g.window, work)
    assert g.window.left == work.left and "side" in g.shifted


def test_size_setting_scales_stage():
    small = stage_geometry(ICON_MID, WORK, "small")
    large = stage_geometry(ICON_MID, WORK, "large")
    assert small.window.width < stage_geometry(ICON_MID, WORK).window.width < large.window.width
