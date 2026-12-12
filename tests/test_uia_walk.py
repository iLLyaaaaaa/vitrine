"""UIA hit-test walk and its fallbacks.

The fakes mimic comtypes: a NULL COM pointer is a falsy object (not None)
whose properties raise ValueError("NULL COM pointer access").
"""
from __future__ import annotations

import sys
from types import SimpleNamespace

import pytest

from vitrine import desktop
from vitrine.desktop import UIA_EDIT, UIA_LIST, UIA_LISTITEM, DesktopItem, Rect, walk_to_item

UIA_PANE, UIA_TEXT = 50033, 50020


class Null:
    def __bool__(self) -> bool:
        return False

    def __getattr__(self, name):
        raise ValueError("NULL COM pointer access")


NULL = Null()


class El:
    def __init__(self, ct, cls="", name="", parent=NULL, rect=(0, 0, 10, 10)):
        self.CurrentControlType = ct
        self.CurrentClassName = cls
        self.CurrentName = name
        self.parent = parent
        r = rect
        self.CurrentBoundingRectangle = SimpleNamespace(left=r[0], top=r[1], right=r[2], bottom=r[3])


ROOT = El(UIA_PANE, "#32769", "桌面 1")
PROGMAN = El(UIA_PANE, "Progman", "Program Manager", parent=ROOT)
DESK_LIST = El(UIA_LIST, "SysListView32", "桌面", parent=PROGMAN)
ITEM = El(UIA_LISTITEM, "", "Steam", parent=DESK_LIST, rect=(100, 100, 176, 169))
TEXT = El(UIA_TEXT, "", "Steam", parent=ITEM)
OTHER_LIST = El(UIA_LIST, "DirectUIHWND", "Items View", parent=ROOT)
FOLDER_ITEM = El(UIA_LISTITEM, "", "a.txt", parent=OTHER_LIST)


def walk(el):
    return walk_to_item(el, lambda e: e.parent, lambda p: p is DESK_LIST)


def test_hit_on_list_item():
    item, _ = walk(ITEM)
    assert item == DesktopItem("Steam", Rect(100, 100, 176, 169), UIA_LISTITEM)


def test_hit_on_child_text_walks_up():
    item, trail = walk(TEXT)
    assert item and item.name == "Steam"
    assert trail[0].startswith(str(UIA_TEXT))


def test_hit_resolving_only_to_progman_reaches_null_without_raising():
    """The reported crash: Progman -> root -> NULL."""
    item, trail = walk(PROGMAN)
    assert item is None
    assert trail[-1] == "NULL"


def test_hit_on_root_then_null():
    item, trail = walk(ROOT)
    assert item is None and trail[-1] == "NULL"


def test_element_from_point_null():
    item, trail = walk(NULL)
    assert item is None and trail == ["NULL"]


def test_hit_the_list_itself():
    item, trail = walk(DESK_LIST)
    assert item is None and trail[-1] == "hit-the-list"


def test_list_item_of_another_window_is_rejected():
    item, trail = walk(FOLDER_ITEM)
    assert item is None and trail[-1] == "parent-not-desktop"


def test_list_item_with_null_parent():
    orphan = El(UIA_LISTITEM, "", "x")
    item, trail = walk(orphan)
    assert item is None and trail[-1] == "parent-not-desktop"


def test_rename_edit():
    edit = El(UIA_EDIT, "Edit", "Steam", parent=DESK_LIST)
    item, _ = walk(edit)
    assert item and item.control_type == UIA_EDIT


# --- item_at_ex: fallback scan and UIA rebuild ------------------------------

STEAM = DesktopItem("Steam", Rect(100, 100, 176, 169), UIA_LISTITEM)


def test_falls_back_to_list_scan_when_hit_test_misses(monkeypatch):
    monkeypatch.setattr(desktop, "_hit_test", lambda x, y, lv: (None, ["50033:Progman", "50033:#32769", "NULL"]))
    monkeypatch.setattr(desktop, "_scan_list", lambda x, y, lv: STEAM)
    item, detail = desktop.item_at_ex(130, 130, 0x1234)
    assert item == STEAM
    assert "NULL" in detail and "found by list scan" in detail


def test_no_scan_without_listview(monkeypatch):
    monkeypatch.setattr(desktop, "_hit_test", lambda x, y, lv: (None, ["NULL"]))
    monkeypatch.setattr(desktop, "_scan_list", lambda *a: pytest.fail("scan without a ListView"))
    assert desktop.item_at_ex(130, 130, None) == (None, "NULL")


def test_com_error_rebuilds_uia_and_retries(monkeypatch):
    calls = {"hit": 0, "reset": 0}

    def hit(x, y, lv):
        calls["hit"] += 1
        if calls["hit"] == 1:
            raise ValueError("NULL COM pointer access")
        return STEAM, ["50007:-"]

    monkeypatch.setattr(desktop, "_hit_test", hit)
    monkeypatch.setattr(desktop, "reset_uia", lambda: calls.__setitem__("reset", calls["reset"] + 1))
    item, _ = desktop.item_at_ex(130, 130, 0x1234)
    assert item == STEAM and calls == {"hit": 2, "reset": 1}


def test_two_failures_give_no_item_not_an_exception(monkeypatch):
    def boom(*a):
        raise OSError("RPC server unavailable")

    monkeypatch.setattr(desktop, "_hit_test", boom)
    monkeypatch.setattr(desktop, "reset_uia", lambda: None)
    item, detail = desktop.item_at_ex(130, 130, 0x1234)
    assert item is None and "uia failed twice" in detail and "RPC" in detail


# --- against the real UIA (Windows) ---------------------------------------

win = pytest.mark.skipif(sys.platform != "win32", reason="Windows only")


@win
def test_real_null_parent_of_root_is_handled():
    uia, walker = desktop._uia_client()
    item, trail = walk_to_item(uia.GetRootElement(), walker.GetParentElement, lambda p: False)
    assert item is None and trail[-1] == "NULL"


@win
def test_real_list_scan_finds_icon_by_rect():
    lv = desktop.find_desktop_listview()
    items = desktop.list_items(lv)
    if not items:
        pytest.skip("no desktop icons")
    it = items[len(items) // 2]
    cx, cy = (it.rect.left + it.rect.right) // 2, (it.rect.top + it.rect.bottom) // 2
    found = desktop._scan_list(cx, cy, lv)
    assert found is not None and found.name == it.name and found.rect == it.rect
