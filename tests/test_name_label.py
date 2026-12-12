"""S4 round 3: the item's name printed on the object's face (renderer/name_label.py)."""
from __future__ import annotations

import math
import sys
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from vitrine import icons as I
from vitrine.renderer import name_label as N

FIX = Path(__file__).resolve().parent / "fixtures"


def fitted(name: str) -> np.ndarray:
    rgba = np.asarray(Image.open(FIX / f"{name}.png").convert("RGBA"))
    return I.process_icon(I.icon_from_rgba(rgba), name).rgba


def width(text: str, px: int) -> float:
    """Fake metrics: CJK full width, everything else 0.55 em."""
    return sum(px * (1.0 if ord(c) > 0x2E7F else 0.55) for c in text)


BOX = N.TextBox(256, 256, 300, 160)


# ------------------------------------------------------------------ placement
def test_text_box_sits_on_the_folder_body_under_the_tab():
    rgba = fitted("folder")
    box = N.text_box(rgba[..., 3])
    ys, xs = np.nonzero(rgba[..., 3] >= 128)
    s = N.LABEL_TEX / rgba.shape[0]
    assert box.cy / s > (ys.min() + ys.max()) / 2              # below the middle: the tab is above
    assert rgba[int(box.cy / s), int(box.cx / s), 3] >= 128    # on the folder
    assert box.max_w / s < (xs.max() - xs.min()) and box.max_w / s > 0.6 * (xs.max() - xs.min())


def test_text_box_for_a_page_is_its_middle():
    a = np.zeros((256, 256), np.uint8)
    a[20:236, 60:196] = 255
    box = N.text_box(a)
    assert box.cx == pytest.approx(256, abs=4) and box.cy == pytest.approx(256, abs=6)
    assert box.max_w == pytest.approx(136 * 2 * N.WIDTH_USE, abs=6)


def test_no_room_no_box():
    assert N.text_box(np.zeros((256, 256), np.uint8)) is None


# ------------------------------------------------------------------ layout
def test_short_name_one_line_large():
    lay = N.layout_name("资料", BOX, width)
    assert lay.lines == ("资料",) and lay.px == N.MAX_PX and not lay.elided


def test_size_shrinks_with_length_then_wraps_to_two_lines():
    sizes = [N.layout_name(n, BOX, width).px for n in ("项目", "项目资料汇总", "二〇二六年项目资料")]
    assert sizes[0] >= sizes[1] >= sizes[2]
    lay = N.layout_name("二〇二六年度项目资料汇总与归档", BOX, width)
    assert len(lay.lines) == 2 and not lay.elided
    assert all(width(t, lay.px) <= BOX.max_w for t in lay.lines)
    assert len(lay.lines) * lay.px * N.LINE_GAP <= BOX.max_h + 1e-6


def test_two_lines_prefer_a_space():
    lay = N.layout_name("Quarterly report final version.docx", N.TextBox(256, 256, 380, 160), width)
    assert len(lay.lines) == 2 and lay.lines[0].endswith(("report", "final", "Quarterly"))


def test_words_are_broken_only_when_one_is_longer_than_a_line():
    box = N.TextBox(256, 256, 280, 160)
    lay = N.layout_name("Quarterly report final.pdf", box, width)
    # every line break falls at a space or right after the ellipsis, never inside a word
    for first, second in zip(lay.lines, lay.lines[1:]):
        assert first.endswith(N.ELLIPSIS) or " " + second in "Quarterly report final.pdf", lay.lines
    lay = N.layout_name("Supercalifragilisticexpialidocious", N.TextBox(256, 256, 380, 160), width)
    assert len(lay.lines) == 2 and not lay.elided                 # one huge word: split, kept whole


def test_dates_and_versions_stay_whole():
    box = N.TextBox(256, 256, 300, 160)
    lay = N.layout_name("会议纪要 2026-12.docx", box, width)
    assert all("2026-12" in t or "2026" not in t for t in lay.lines), lay.lines
    lay = N.layout_name("新建 文本文档.txt", box, width)
    assert "".join(lay.lines).replace(" ", "") == "新建文本文档.txt"


def test_too_long_is_elided_in_the_middle_keeping_the_extension():
    name = "二〇二六年度第三季度市场部项目资料汇总与归档最终修订版本（勿删）.docx"
    lay = N.layout_name(name, BOX, width)
    text = "".join(lay.lines)
    assert lay.elided and lay.px == N.MIN_PX and len(lay.lines) <= 2
    assert N.ELLIPSIS in text and text.endswith(".docx") and text.startswith("二〇二六")
    assert all(width(t, lay.px) <= BOX.max_w for t in lay.lines)
    # folders have no extension to keep: "a.b" is part of the name
    lay = N.layout_name(name, BOX, width, keep_ext=False)
    assert "".join(lay.lines).endswith("docx")
    assert N.split_name("v1.2 notes", True) == ("v1.2 notes", "")      # not an extension


def test_layout_fits_a_tiny_box_somehow():
    lay = N.layout_name("x" * 200 + ".pdf", N.TextBox(100, 100, 60, 30), width)
    assert lay.elided and "".join(lay.lines).endswith(".pdf")


# ------------------------------------------------------------------ legibility
def flat(rgb) -> np.ndarray:
    img = np.zeros((256, 256, 4), np.uint8)
    img[...] = (*rgb, 255)
    return img


def test_ink_follows_the_background():
    box = N.TextBox(256, 256, 300, 100)
    assert N.ink_for(flat((250, 250, 250)), box, 1, 40) == (N.DARK_INK, False)     # white page
    assert N.ink_for(flat((240, 190, 70)), box, 1, 40)[0] == N.DARK_INK             # yellow folder
    assert N.ink_for(flat((30, 60, 140)), box, 1, 40) == (N.LIGHT_INK, False)      # dark blue
    rng = np.random.default_rng(1)
    busy = flat((0, 0, 0))
    busy[..., :3] = rng.integers(0, 255, (256, 256, 3))
    assert N.ink_for(busy, box, 1, 40)[1]                                          # a photo: plate


@pytest.fixture(scope="module")
def qapp():
    from PySide6.QtGui import QGuiApplication
    return QGuiApplication.instance() or QGuiApplication(sys.argv)


def test_make_label_stays_inside_the_icon(qapp):
    rgba = fitted("folder")
    lab = N.make_label("工作资料", rgba)
    assert lab.shape == (N.LABEL_TEX, N.LABEL_TEX, 4)
    big_alpha = np.asarray(Image.fromarray(rgba[..., 3]).resize((N.LABEL_TEX,) * 2, Image.NEAREST))
    assert (lab[..., 3] > 0).sum() > 500
    assert lab[..., 3][big_alpha == 0].max() <= 2                 # nothing outside the folder
    ink = lab[lab[..., 3] > 250][..., :3]
    assert ink.mean() < 80                                        # dark ink on the yellow folder


def test_make_label_light_ink_on_dark(qapp):
    lab = N.make_label("Projects", flat((20, 40, 90)))
    ink = lab[lab[..., 3] > 250][..., :3]
    assert ink.mean() > 200


# ------------------------------------------------------------------ on the object (GL)
@pytest.fixture(scope="module")
def renderer(qapp):
    from vitrine.renderer.gl import OffscreenGL
    from vitrine.renderer.object import ObjectRenderer
    glw = OffscreenGL(16, 16, 0)
    r = ObjectRenderer(glw)
    yield r
    r.close()
    glw.close()


def side_mark(size: int = N.LABEL_TEX) -> np.ndarray:
    """A "name" that tells mirroring apart: a big block, then a small one to its right."""
    lab = np.zeros((size, size, 4), np.uint8)
    lab[150:230, 120:200] = (0, 0, 0, 255)
    lab[150:230, 240:256] = (0, 0, 0, 255)
    return lab


def shot(r, asset, yaw, label, force_sdf=False):
    from vitrine.renderer.gl import qimage_to_rgba
    r.set_icon(asset, force_sdf=force_sdf, label=label)
    return qimage_to_rgba(r.render(220, yaw, 0.0)).astype(int)


def mark_reads(r, asset, yaw, force_sdf=False) -> float | None:
    """Where the mark's weight sits within its own extent on screen: < 0.5 means
    the big block is on the left (reads right), > 0.5 mirrored; None if absent."""
    d = np.abs(shot(r, asset, yaw, side_mark(), force_sdf) - shot(r, asset, yaw, None, force_sdf)).max(axis=2)
    xs = np.nonzero(d > 60)[1]
    if len(xs) < 50:
        return None
    return float((xs.mean() - xs.min()) / max(1, xs.max() - xs.min()))


def test_name_reads_right_on_both_faces_of_a_box(renderer):
    a = I.process_icon(I.icon_from_rgba(flat((240, 200, 90))), "flat")
    assert a.kind == "box"
    assert mark_reads(renderer, a, 0.0) < 0.45
    assert mark_reads(renderer, a, math.pi) < 0.45          # from behind: not mirrored
    renderer.set_icon(a, label=side_mark())
    assert renderer.label_mode == 2


def test_name_reads_right_on_a_distance_field_back(renderer):
    """The back pattern stays "through glass"; the name on it reads normally."""
    a = I.process_icon(I.icon_from_rgba(fitted("folder")), "folder")
    assert a.kind == "sdf"
    assert mark_reads(renderer, a, 0.0) < 0.45
    back = mark_reads(renderer, a, math.pi)
    assert back is not None and back < 0.45
    renderer.set_icon(a, label=side_mark())
    assert renderer.label_mode == 1
    assert renderer.label_cu == pytest.approx((120 + 256) / 2 / N.LABEL_TEX)


def test_back_pattern_is_unchanged_without_a_name(renderer):
    """Only the name changed on the back: without one the back is as before
    (the icon seen through the glass, i.e. mirrored on screen)."""
    a = I.process_icon(I.icon_from_rgba(fitted("folder")), "folder")
    plain = shot(renderer, a, math.pi, None)
    named = shot(renderer, a, math.pi, side_mark())
    changed = np.abs(named - plain).max(axis=2) > 8
    assert 50 < changed.sum() < 0.25 * (plain[..., 3] > 0).sum()


# ------------------------------------------------------------------ thumbnails: the name goes low
def folder_preview() -> np.ndarray:
    """A folder thumbnail: back, a busy photo in the middle, a plain front flap below."""
    img = np.zeros((256, 256, 4), np.uint8)
    img[30:220, 20:236] = (230, 170, 40, 255)                 # back of the folder
    rng = np.random.default_rng(0)
    img[60:150, 30:226, :3] = rng.integers(0, 255, (90, 196, 3))   # the content preview
    img[140:220, 18:238] = (250, 200, 80, 255)                # the front flap
    return img


def test_thumbnail_name_sits_on_the_blank_lower_part():
    rgba = folder_preview()
    box = N.low_text_box(rgba)
    s = N.LABEL_TEX / 256
    assert 150 * s < box.cy - box.max_h / 2 and box.cy + box.max_h / 2 < 220 * s   # on the flap
    assert box.cy > N.text_box(rgba[..., 3]).cy                                   # lower than before
    # a page preview: text lines above, a blank bottom margin
    page = np.zeros((256, 256, 4), np.uint8)
    page[10:246, 40:216] = 255
    for y in range(30, 190, 8):
        page[y:y + 3, 55:200, :3] = 110
    box = N.low_text_box(page)
    assert box.cy - box.max_h / 2 > 186 * s and box.cy + box.max_h / 2 < 246 * s  # under the last line (185)
    # a short bottom margin: a smaller band still finds it
    for y in range(190, 206, 8):
        page[y:y + 3, 55:200, :3] = 110
    box = N.low_text_box(page)
    assert box.cy - box.max_h / 2 > 201 * s and box.cy + box.max_h / 2 < 246 * s


def test_thumbnail_without_a_blank_band_takes_the_lowest_band():
    page = np.zeros((256, 256, 4), np.uint8)
    page[10:246, 40:216] = 255
    for y in range(20, 240, 8):
        page[y:y + 3, 55:200, :3] = 110
    box = N.low_text_box(page)
    s = N.LABEL_TEX / 256
    assert box is not None and box.cy + box.max_h / 2 > 220 * s                  # still at the bottom


def test_make_label_for_a_thumbnail_keeps_off_the_content(qapp):
    rgba = folder_preview()
    lab = N.make_label("照片集", rgba, keep_ext=False, thumbnail=True)
    ys = np.nonzero(lab[..., 3].any(axis=1))[0]
    s = N.LABEL_TEX / 256
    assert ys.min() > 150 * s and ys.max() < 220 * s                              # below the photo
    middle = N.make_label("照片集", rgba, keep_ext=False)
    assert np.nonzero(middle[..., 3].any(axis=1))[0].min() < 150 * s               # plain icons: as before
