"""S0 smoke tests. They talk to the real desktop and GPU, so run them on Windows."""
from __future__ import annotations

import sys

import numpy as np
import pytest

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows only")

THIS_PC = "::{20D04FE0-3AEA-1069-A2D8-08002B30309D}"


@pytest.fixture(scope="module")
def qapp():
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


def test_desktop_listview_found():
    from vitrine import desktop

    lv = desktop.find_desktop_listview()
    assert lv, "desktop SysListView32 not found"
    assert desktop.class_name(lv) == "SysListView32"
    assert desktop.class_name(desktop.user32.GetParent(lv)) == "SHELLDLL_DefView"


def test_monitor_info_sane():
    from vitrine import desktop

    m = desktop.monitor_at(0, 0)
    assert m.dpi >= 96
    assert m.rect.width > 0 and m.rect.height > 0
    assert m.work.width <= m.rect.width


def test_uia_lists_desktop_icons():
    from vitrine import desktop

    lv = desktop.find_desktop_listview()
    items = desktop.list_items(lv)
    for it in items:
        assert it.name
        assert it.rect.width > 0 and it.rect.height > 0


def test_fetch_icon_256_with_alpha():
    from vitrine import icons

    icons.init_com()
    img = icons.fetch_icon(THIS_PC, 256)
    assert img.size == (256, 256)
    a = img.rgba[..., 3]
    assert a.min() == 0 and a.max() == 255, "expected a real alpha channel"


def test_enumerate_desktop_runs():
    from vitrine import icons

    icons.init_com()
    entries = icons.enumerate_desktop()
    assert all(e.display_name and e.parsing_name for e in entries)
    assert not any(e.display_name.lower().endswith(".lnk") for e in entries)


def test_offscreen_cube_renders_premultiplied(qapp):
    from vitrine.overlay import SpinningCube
    from vitrine.renderer.gl import OffscreenGL

    glw = OffscreenGL(200, 200)
    img = SpinningCube(glw).render(0.3)
    assert img.width() == 200 and img.height() == 200
    center = img.pixelColor(100, 100)
    corner = img.pixelColor(2, 2)
    assert center.alpha() == 255, "cube should cover the centre"
    assert corner.alpha() == 0, "background must stay transparent"


def test_physical_to_logical_primary_origin(qapp):
    from PySide6.QtGui import QGuiApplication

    from vitrine.overlay import physical_to_logical

    g = QGuiApplication.primaryScreen().geometry()
    p = physical_to_logical(g.x(), g.y())
    assert (p.x(), p.y()) == (g.x(), g.y())


def test_bgra_premultiplied_is_unpremultiplied():
    from vitrine.icons import bgra_to_icon

    bgra = np.zeros((4, 4, 4), np.uint8)
    bgra[1, 1] = (32, 64, 96, 128)       # premultiplied: every channel <= alpha
    bgra[2, 2] = (10, 20, 30, 255)
    img = bgra_to_icon(bgra)
    assert img.was_premultiplied
    assert tuple(img.rgba[1, 1]) == (191, 128, 64, 128)   # RGB order, x 255/128
    assert tuple(img.rgba[2, 2]) == (30, 20, 10, 255)
    assert img.content_bbox == (1, 1, 3, 3)


def test_bgra_straight_alpha_left_alone():
    from vitrine.icons import bgra_to_icon

    bgra = np.zeros((2, 2, 4), np.uint8)
    bgra[0, 0] = (200, 200, 200, 100)    # colour > alpha, so not premultiplied
    img = bgra_to_icon(bgra)
    assert not img.was_premultiplied
    assert tuple(img.rgba[0, 0]) == (200, 200, 200, 100)


def test_bgra_without_alpha_becomes_opaque():
    from vitrine.icons import bgra_to_icon

    img = bgra_to_icon(np.full((2, 2, 4), (1, 2, 3, 0), np.uint8))
    assert (img.rgba[..., 3] == 255).all()
