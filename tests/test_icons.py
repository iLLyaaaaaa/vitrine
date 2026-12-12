"""S2 icon pipeline: crop, fit, shape detection, distance field, cache.

Sample PNGs live in tests/fixtures (regenerate with make_shapes.py).
"""
from __future__ import annotations

import logging
import os
import time
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from vitrine import icons as I

FIX = Path(__file__).resolve().parent / "fixtures"
INNER = I.ICON_SIZE * (1 - 2 * I.FIT_MARGIN)          # 225.28 px: where fitted content goes


def load(name: str) -> I.IconImage:
    return I.icon_from_rgba(np.asarray(Image.open(FIX / f"{name}.png").convert("RGBA")))


def asset(name: str) -> I.IconAsset:
    return I.process_icon(load(name), name)


def bbox_of(rgba: np.ndarray, t: int = I.CROP_ALPHA):
    ys, xs = np.nonzero(rgba[..., 3] >= t)
    return xs.min(), ys.min(), xs.max() + 1, ys.max() + 1


# ------------------------------------------------------------------ crop
def test_small_48px_icon_is_cropped_and_scaled_up(caplog):
    caplog.set_level(logging.INFO, logger="vitrine.icons")
    a = asset("small48")
    assert a.source_size <= 48 and a.small_source
    x0, y0, x1, y1 = bbox_of(a.rgba)
    assert abs((x1 - x0) - INNER) <= 3 and abs((y1 - y0) - INNER) <= 3
    assert abs((x0 + x1) / 2 - 128) <= 1.5 and abs((y0 + y1) / 2 - 128) <= 1.5
    assert any("small source icon" in r.message for r in caplog.records)


def test_faint_full_canvas_frame_is_ignored_when_cropping():
    plain, framed = asset("small48"), asset("faint_frame")
    assert framed.source_size == plain.source_size
    assert bbox_of(framed.rgba) == bbox_of(plain.rgba)


def test_full_size_icon_keeps_its_size_and_no_small_log(caplog):
    caplog.set_level(logging.INFO, logger="vitrine.icons")
    a = asset("rounded_square")
    assert not a.small_source
    x0, y0, x1, y1 = bbox_of(a.rgba)
    assert abs((x1 - x0) - INNER) <= 3
    assert not any("small source" in r.message for r in caplog.records)


def test_aspect_ratio_is_kept():
    rgba = np.zeros((256, 256, 4), np.uint8)
    rgba[100:140, 40:200] = (10, 200, 30, 255)          # 160 x 40 bar
    f = I.crop_and_fit(rgba)
    x0, y0, x1, y1 = f.placed
    assert abs((x1 - x0) / (y1 - y0) - 4.0) < 0.1
    assert abs((x1 - x0) - INNER) <= 1


def test_resampling_does_not_darken_edges():
    a = asset("solid_red")
    edge = (a.rgba[..., 3] > 10) & (a.rgba[..., 3] < 245)
    assert edge.sum() > 50
    rgb = a.rgba[..., :3][edge].astype(int)
    assert rgb[:, 0].min() >= 245 and rgb[:, 1:].max() <= 10


def test_empty_icon():
    a = I.process_icon(I.icon_from_rgba(np.zeros((256, 256, 4), np.uint8)))
    assert a.kind == "empty" and a.source_size == 0


def test_specks_are_not_content():
    rgba = np.zeros((256, 256, 4), np.uint8)
    rgba[100:150, 100:150] = 255
    rgba[3, 3] = rgba[250, 250] = (255, 255, 255, 200)  # two stray pixels
    assert I.content_bbox(rgba[..., 3]) == (100, 100, 150, 150)


# ------------------------------------------------------------------ shape
def test_rounded_square_uses_the_analytic_box():
    a = asset("rounded_square")
    assert a.kind == "box" and a.sdf is None
    assert a.fit.iou > 0.98
    assert abs(a.box.corner_ratio - 0.34) < 0.05        # prototype RC
    assert abs(a.box.cx) < 0.02 and abs(a.box.cy) < 0.02
    assert abs(a.box.hx - INNER / 256) < 0.03


def test_circle_is_a_fully_rounded_box():
    a = asset("circle")
    assert a.kind == "box"
    assert a.box.corner_ratio > 0.95
    assert abs(a.box.hx - a.box.hy) < 0.01


def test_folder_gets_a_distance_field_even_with_high_iou():
    a = asset("folder")
    assert a.kind == "sdf" and a.sdf is not None
    # the tab makes it look boxy by IoU alone; the outline check catches it
    assert a.fit.deviation > I.BOX_MAX_DEV


def test_shape_with_a_hole_gets_a_distance_field():
    a = asset("holed")
    assert a.kind == "sdf"
    assert a.fit.hole_area > I.HOLE_AREA
    c = a.sdf.shape[0] // 2
    assert a.sdf[c, c] > 0                                # the hole is outside
    assert a.sdf[c, int(c * 0.25)] < 0                     # the ring is inside


def test_distance_field_format_and_sign():
    a = asset("folder")
    f = a.sdf
    assert f.dtype == np.float16 and f.shape == (256, 256)
    assert f[180, 128] < 0                                 # body
    assert f[5, 250] > 0                                   # corner, outside
    assert f[44, 230] > 0                                  # right of the tab, outside
    assert a.inscribed == pytest.approx(float(-f.astype(np.float32).min()), rel=1e-3)


def test_distance_field_zero_crossing_follows_alpha_half():
    a = asset("folder")
    f = a.sdf.astype(np.float32)
    inside = a.rgba[..., 3] >= 128
    # pixels clearly inside / outside by alpha have the right sign
    deep_in = inside & (f < -2 * 2 / 256)
    assert (a.rgba[..., 3][f < -1.5 * 2 / 256] >= 100).all()
    assert (a.rgba[..., 3][f > 1.5 * 2 / 256] <= 155).all()
    assert deep_in.sum() > 0.5 * inside.sum()


def test_distance_values_match_a_disc():
    size, r_px = 256, 80.0
    yy, xx = np.mgrid[0:size, 0:size] + 0.5
    exact_px = np.hypot(xx - 128, yy - 128) - r_px
    mask = exact_px <= 0
    got_px = I.signed_distance(mask) * (size / 2)
    # within the band the bevel uses, the field is within 1 px of the truth
    band = np.abs(exact_px) < 30
    assert np.abs(got_px - exact_px)[band].max() < 1.0


def test_box_sdf_agrees_with_raster():
    b = I.RoundedBox(0.0, 0.0, 0.8, 0.6, 0.2)
    gx, gy = I.pixel_grid(256)
    d = b.sdf(gx, gy)
    assert d[128, 128] == pytest.approx(-0.6, abs=0.01)
    assert b.sdf(np.array([0.8]), np.array([0.0]))[0] == pytest.approx(0.0, abs=1e-6)
    corner = b.sdf(np.array([0.8]), np.array([0.6]))[0]
    assert corner == pytest.approx(np.hypot(0.2, 0.2) - 0.2, abs=1e-6)


def test_edge_colour_of_a_solid_icon():
    a = asset("solid_red")
    r, g, b = a.edge_rgb
    assert r > 0.95 and g < 0.05 and b < 0.05


def test_field_preview_for_both_kinds():
    for name in ("rounded_square", "folder"):
        f = asset(name).field()
        assert f.shape == (256, 256) and f.dtype == np.float32
        assert f[128, 128] < 0 and f[2, 2] > 0


# ------------------------------------------------------------------ cache
class FakeShell:
    def __init__(self, names):
        self.entries = [I.ShellEntry(n, f"C:\\fake\\{n}") for n in names]
        self.mtimes = {e.parsing_name: 1 for e in self.entries}
        self.fetches: list[str] = []
        self.enums = 0
        self.img = load("rounded_square")

    def enumerate(self):
        self.enums += 1
        return list(self.entries)

    def fetch(self, path):
        self.fetches.append(path)
        return self.img

    def library(self, size=I.CACHE_SIZE, category=lambda p: "app", thumb=None):
        return I.IconLibrary(self.enumerate, self.fetch, lambda p: self.mtimes.get(p, 0), I.LRUCache(size),
                             category_fn=category, thumb_fn=thumb or (lambda p, c: None))


# ------------------------------------------------------------------ thumbnails / categories
def test_item_category(tmp_path):
    (tmp_path / "pics").mkdir()
    for n in ("a.lnk", "b.EXE", "c.url", "notes.txt", "page.docx"):
        (tmp_path / n).write_bytes(b"")
    assert I.item_category("::{20D04FE0-3AEA-1069-A2D8-08002B30309D}") == "virtual"
    assert I.item_category(str(tmp_path / "pics")) == "folder"
    assert [I.item_category(str(tmp_path / n)) for n in ("a.lnk", "b.EXE", "c.url")] == ["app"] * 3
    assert I.item_category(str(tmp_path / "notes.txt")) == "document"
    assert I.item_category(str(tmp_path / "page.docx")) == "document"


def test_folders_and_documents_use_their_thumbnail():
    sh = FakeShell(["pics", "doc", "app"])
    thumb_img = load("folder")
    asked = []

    def thumb(path, cat):
        asked.append((path.rsplit("\\", 1)[-1], cat))
        return thumb_img if path.endswith("pics") else None

    cats = {"pics": "folder", "doc": "document", "app": "app"}
    lib = sh.library(category=lambda p: cats[p.rsplit("\\", 1)[-1]], thumb=thumb)
    pics, doc, app = lib.get("pics"), lib.get("doc"), lib.get("app")
    assert asked == [("pics", "folder"), ("doc", "document")]   # apps never ask for thumbnails
    assert pics.thumbnail and pics.category == "folder" and pics.wants_label   # thumbnails get the name too
    assert pics.kind == "sdf"                                   # the folder-shaped thumbnail, not the square icon
    assert not doc.thumbnail and doc.wants_label                # no thumbnail -> name plate
    assert not app.thumbnail and not app.wants_label
    assert sh.fetches == ["C:\\fake\\doc", "C:\\fake\\app"]


def test_photos_and_videos_showing_themselves_get_no_name():
    sh = FakeShell(["cat.png", "clip.MP4", "report.docx", "pics", "noprev.jpg"])
    thumb_img = load("rounded_square")
    lib = sh.library(category=lambda p: "folder" if p.endswith("pics") else "document",
                     thumb=lambda p, c: None if p.endswith("noprev.jpg") else thumb_img)
    png, mp4, docx, pics, noprev = (lib.get(n) for n in ("cat.png", "clip.MP4", "report.docx", "pics", "noprev.jpg"))
    assert png.media and not png.wants_label                    # the picture is its own label
    assert mp4.media and not mp4.wants_label
    assert docx.thumbnail and not docx.media and docx.wants_label   # a page preview keeps the name
    assert pics.thumbnail and not pics.media and pics.wants_label   # so does a folder's contents preview
    assert not noprev.thumbnail and noprev.wants_label          # an image without a preview shows a system icon
    assert I.is_media("C:\\a\\b.HEIC") and not I.is_media("C:\\a\\b.pdf")


def test_thumbnail_errors_fall_back_to_the_icon():
    sh = FakeShell(["doc"])

    def broken(path, cat):
        raise OSError("handler crashed")

    a = sh.library(category=lambda p: "document", thumb=broken).get("doc")
    assert a is not None and not a.thumbnail and a.wants_label


def test_second_get_hits_the_cache_fast():
    sh = FakeShell(["a", "b"])
    lib = sh.library()
    first = lib.get("a")
    t0 = time.perf_counter()
    second = lib.get("a")
    ms = (time.perf_counter() - t0) * 1000
    assert second is first
    assert sh.fetches == ["C:\\fake\\a"]
    assert lib.cache.hits == 1 and lib.cache.misses == 1
    assert ms < 1.0


def test_lru_evicts_the_least_recently_used():
    sh = FakeShell([f"i{k}" for k in range(5)])
    lib = sh.library(size=3)
    for n in ("i0", "i1", "i2"):
        lib.get(n)
    lib.get("i0")                 # i0 is now the newest
    lib.get("i3")                 # evicts i1
    assert len(lib.cache) == 3
    n_fetch = len(sh.fetches)
    lib.get("i0")
    assert len(sh.fetches) == n_fetch            # still cached
    lib.get("i1")
    assert len(sh.fetches) == n_fetch + 1        # was evicted


def test_default_cache_holds_64():
    assert I.CACHE_SIZE == 64
    sh = FakeShell([f"i{k}" for k in range(65)])
    lib = sh.library()
    for e in sh.entries:
        lib.get(e.display_name)
    assert len(lib.cache) == 64


def test_changed_file_time_is_a_miss():
    sh = FakeShell(["a"])
    lib = sh.library()
    lib.get("a")
    sh.mtimes["C:\\fake\\a"] = 2
    lib.get("a")
    assert len(sh.fetches) == 2


def test_new_icon_triggers_one_re_enumeration():
    sh = FakeShell(["a"])
    lib = sh.library()
    lib.get("a")
    assert sh.enums == 1
    sh.entries.append(I.ShellEntry("new", "C:\\fake\\new"))
    assert lib.get("new") is not None
    assert sh.enums == 2
    assert lib.get("gone") is None              # unknown: one more look, then give up
    assert sh.enums == 3


def test_duplicate_names_pick_by_occurrence():
    sh = FakeShell([])
    sh.entries = [I.ShellEntry("dup", "C:\\user\\dup.lnk"), I.ShellEntry("dup", "C:\\public\\dup.lnk")]
    lib = sh.library()
    assert lib.resolve("dup", 0).parsing_name == "C:\\user\\dup.lnk"
    assert lib.resolve("dup", 1).parsing_name == "C:\\public\\dup.lnk"
    assert lib.resolve("dup", 5).parsing_name == "C:\\public\\dup.lnk"
    lib.get("dup", 0)
    lib.get("dup", 1)
    assert sh.fetches == ["C:\\user\\dup.lnk", "C:\\public\\dup.lnk"]


def test_file_mtime_of_virtual_item_is_zero(tmp_path):
    assert I.file_mtime("::{20D04FE0-3AEA-1069-A2D8-08002B30309D}") == 0
    p = tmp_path / "x.txt"
    p.write_text("x")
    assert I.file_mtime(str(p)) > 0


# ------------------------------------------------------------------ real shell
@pytest.mark.skipif(not hasattr(I, "enumerate_desktop"), reason="windows only")
def test_real_desktop_icon_through_the_library():
    I.init_com()
    lib = I.IconLibrary()
    entries = I.enumerate_desktop()
    assert entries
    name = entries[0].display_name
    a = lib.get(name)
    assert a is not None and a.kind in ("box", "sdf")
    t0 = time.perf_counter()
    assert lib.get(name) is a
    assert (time.perf_counter() - t0) * 1000 < 1.0


def test_name_plate_for_generic_icons_only(tmp_path):
    """Folders and documents (system icons, thumbnails) get a plate; apps do not;
    a shortcut goes by its target unless it carries its own icon."""
    (tmp_path / "dir").mkdir()
    assert I.has_generic_icon(str(tmp_path / "dir"), "folder")
    assert I.has_generic_icon(str(tmp_path / "a.pdf"), "document")
    assert not I.has_generic_icon(str(tmp_path / "x.exe"), "app")
    assert not I.has_generic_icon("::{645FF040-5081-101B-9F08-00AA002F954E}", "virtual")
    targets = {"to_dir.lnk": (str(tmp_path / "dir"), False), "to_doc.lnk": (str(tmp_path / "n.txt"), False),
               "to_app.lnk": (r"C:\Program Files\x\x.exe", False),
               "styled.lnk": (str(tmp_path / "dir"), True), "broken.lnk": None}
    orig = I.shortcut_target
    I.shortcut_target = lambda p: targets[os.path.basename(p)]
    try:
        got = {n: I.has_generic_icon(str(tmp_path / n), "app") for n in targets}
    finally:
        I.shortcut_target = orig
    assert got == {"to_dir.lnk": True, "to_doc.lnk": True, "to_app.lnk": False,
                   "styled.lnk": False, "broken.lnk": False}


def test_real_shortcut_is_read(tmp_path):
    import pythoncom
    from win32com.shell import shell
    (tmp_path / "dir").mkdir()
    link = pythoncom.CoCreateInstance(shell.CLSID_ShellLink, None, pythoncom.CLSCTX_INPROC_SERVER,
                                      shell.IID_IShellLink)
    link.SetPath(str(tmp_path / "dir"))
    lnk = str(tmp_path / "to_dir.lnk")
    link.QueryInterface(pythoncom.IID_IPersistFile).Save(lnk, 0)
    assert I.shortcut_target(lnk) == (str(tmp_path / "dir"), False)
    assert I.has_generic_icon(lnk, I.item_category(lnk))
