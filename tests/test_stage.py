"""Stage placement math (pure, physical px)."""
from __future__ import annotations

from vitrine.desktop import Rect
from vitrine.overlay import (OBJ_ABOVE_ICON, OBJ_KEEP, STAGE_DOWN, STAGE_HALF_W, STAGE_UP,
                             stage_geometry)

WORK = Rect(0, 0, 2560, 1528)          # 150 % laptop, taskbar at the bottom
ICON_MID = Rect(1000, 700, 1114, 803)  # an icon in the middle of the screen


def inside(r: Rect, work: Rect) -> bool:
    return r.left >= work.left and r.top >= work.top and r.right <= work.right and r.bottom <= work.bottom


def natural_object(icon: Rect) -> tuple[float, float, float]:
    u = icon.height * 0.70
    return (icon.left + icon.right) / 2, icon.top + u * 0.625 - OBJ_ABOVE_ICON * u, u


def test_middle_icon_matches_prototype_ratios():
    g = stage_geometry(ICON_MID, WORK)
    ox, oy, u = natural_object(ICON_MID)
    assert abs(g.u - u) < 1e-6
    assert g.obj_center[0] == round(ox)
    assert abs(g.obj_center[1] - oy) <= 1
    assert abs(g.window.width - 2 * STAGE_HALF_W * u) <= 1
    assert abs(g.window.height - (STAGE_UP + STAGE_DOWN) * u) <= 1
    assert g.window == g.stage and g.shifted == ""
    # ring lands at the label, like the prototype: about the bottom edge of the item rect
    assert abs(g.ring_y - ICON_MID.bottom) <= 0.1 * u
    # object is ~2.6 icon sizes; the pop starts at the icon centre
    assert abs(g.object_rect.width - 2.6 * u) <= 1
    assert g.icon_center == (round(ox), round(ICON_MID.top + u * 0.625))


def test_stage_is_smaller_than_the_s1_window():
    """S1 used a 450 x 520 (proto px) window; the effects only need ~400 x 370."""
    g = stage_geometry(ICON_MID, WORK)
    assert g.window.width < 450 / 48 * g.u and g.window.height < 520 / 48 * g.u * 0.75


def test_top_left_icon_keeps_the_object_close():
    """S1 feedback: first row / first column gems sat far from their icons."""
    icon = Rect(0, 5, 114, 108)
    g = stage_geometry(icon, WORK)
    ox, oy, u = natural_object(icon)
    assert inside(g.window, WORK)
    # only the object is kept on screen, so it moves just enough
    keep = OBJ_KEEP * u
    assert abs(g.obj_center[0] - (WORK.left + keep)) <= 1
    assert abs(g.obj_center[1] - (WORK.top + keep)) <= 1
    assert "down" in g.shifted and "side" in g.shifted
    assert inside(g.object_rect, WORK)
    # the stage is clipped instead of being pushed away from the icon
    assert g.stage.top < WORK.top and g.stage.left < WORK.left
    assert g.window.top == WORK.top and g.window.left == WORK.left
    # much closer than S1, which moved it by the whole stage offset (~5.3 u down)
    assert g.obj_center[1] - oy < 2.8 * u


def test_second_row_icon_is_not_moved():
    icon = Rect(0, 160, 114, 263)
    g = stage_geometry(icon, WORK)
    ox, oy, u = natural_object(icon)
    assert abs(g.obj_center[1] - oy) <= 1
    assert inside(g.window, WORK) and g.window.top == WORK.top


def test_bottom_right_icon_stays_inside_work_area():
    icon = Rect(2440, 1420, 2554, 1523)
    g = stage_geometry(icon, WORK)
    assert inside(g.window, WORK)
    assert inside(g.object_rect, WORK)


def test_secondary_monitor_with_negative_origin():
    work = Rect(-1920, 0, 0, 1040)                 # 100 % screen on the left
    icon = Rect(-1900, 400, -1824, 469)
    g = stage_geometry(icon, work)
    assert inside(g.window, work)
    assert g.window.left == work.left and "side" in g.shifted
    assert inside(g.object_rect, work)


def test_size_setting_scales_stage():
    small = stage_geometry(ICON_MID, WORK, "small")
    large = stage_geometry(ICON_MID, WORK, "large")
    assert small.window.width < stage_geometry(ICON_MID, WORK).window.width < large.window.width
