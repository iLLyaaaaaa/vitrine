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


BOX = N.TextBox(256, 256, 400, 220)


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
    lay = N.layout_name("Quarterly report final version.docx", N.TextBox(256, 256, 500, 220), width)
    assert len(lay.lines) == 2 and lay.lines[0].endswith(("report", "final", "Quarterly"))


def test_words_are_broken_only_when_one_is_longer_than_a_line():
    for box in (N.TextBox(256, 256, 400, 220), N.TextBox(256, 256, 300, 220)):   # wrapped / elided
        lay = N.layout_name("Quarterly report final.pdf", box, width)
        for first, second in zip(lay.lines, lay.lines[1:]):
            assert first.endswith(N.ELLIPSIS) or " " + second in "Quarterly report final.pdf", lay.lines
    lay = N.layout_name("Supercalifragilisticexpialidocious", N.TextBox(256, 256, 480, 220), width)
    assert len(lay.lines) == 2 and not lay.elided                 # one huge word: split, kept whole


def test_dates_and_versions_stay_whole():
    box = N.TextBox(256, 256, 400, 220)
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


# ------------------------------------------------------------------ the best blank area (S4 round 5)
S = N.LABEL_TEX / 256


def page(lines=(), line_lum=110) -> np.ndarray:
    img = np.zeros((256, 256, 4), np.uint8)
    img[10:246, 40:216] = 255
    for y in lines:
        img[y:y + 3, 55:200, :3] = line_lum
    return img


def block(rgba, name, keep_ext=True):
    """(box, layout) and the text block's rectangle on the 256 px icon."""
    box, lay = N.place_name(name, rgba, width, keep_ext)
    tw = max(width(t, lay.px) for t in lay.lines)
    th = len(lay.lines) * lay.px * N.LINE_GAP
    return box, lay, ((box.cx - tw / 2) / S, (box.cy - th / 2) / S, (box.cx + tw / 2) / S, (box.cy + th / 2) / S)


def covered(rgba, rect) -> float:
    """Share of the text block over the icon's pattern."""
    _, pattern = N.icon_maps(rgba)
    x0, y0, x1, y1 = (int(round(v)) for v in rect)
    return float(pattern[max(0, y0):y1, max(0, x0):x1].mean())


def test_pdf_like_name_goes_on_the_blank_page_above_the_band():
    pdf = page(range(30, 120, 9), line_lum=200)                   # faint lines: still blank
    pdf[150:190, 30:226] = (210, 20, 30, 255)                     # the red band
    pdf[160:180, 60:200:12, :3] = 255                             # "PDF" letters on it
    _, lay, (x0, y0, x1, y1) = block(pdf, "资料.pdf")
    assert y1 < 150 and not lay.elided                            # above the band
    assert covered(pdf, (x0, y0, x1, y1)) == 0


def test_txt_like_page_keeps_the_name_in_the_middle():
    txt = page(range(20, 240, 8), line_lum=190)                   # faint ruled lines everywhere
    box, lay, _ = block(txt, "资料.txt")
    assert abs(box.cx / S - 128) < 12 and abs(box.cy / S - 128) < 30
    assert lay.lines == ("资料.txt",)                              # one line, ".txt" not on its own


def test_plain_folder_keeps_the_name_on_its_body():
    rgba = fitted("folder")
    ys, _ = np.nonzero(rgba[..., 3] >= 128)
    box, lay, _ = block(rgba, "工作资料", keep_ext=False)
    assert box.cy / S > (ys.min() + ys.max()) / 2 - 10             # the body, not the tab
    assert lay.px >= 60                                            # a big, comfortable size


def folder_preview() -> np.ndarray:
    """A folder thumbnail: back, a busy photo in the middle, a plain front flap below."""
    img = np.zeros((256, 256, 4), np.uint8)
    img[30:220, 20:236] = (230, 170, 40, 255)                     # back of the folder
    rng = np.random.default_rng(0)
    img[60:150, 30:226, :3] = rng.integers(0, 255, (90, 196, 3))  # the content preview
    img[140:220, 18:238] = (250, 200, 80, 255)                    # the front flap
    return img


def test_thumbnail_name_keeps_off_the_content():
    rgba = folder_preview()
    box, lay, rect = block(rgba, "照片集", keep_ext=False)
    assert rect[1] > 140 and rect[3] < 220                        # on the flap
    assert abs(box.cx / S - 128) < 6                              # centred on the folder
    pg = page(range(30, 186, 8))                                   # a page preview: text, then a margin
    _, _, rect = block(pg, "纪要.docx")
    assert rect[1] > 186 and covered(pg, rect) == 0


def test_size_follows_the_name_and_the_blank_area():
    rgba = fitted("folder")
    sizes = [block(rgba, n, keep_ext=False)[1].px for n in ("资料", "项目资料", "二〇二六年项目资料汇总")]
    assert sizes[0] >= sizes[1] > sizes[2]
    box, lay, _ = block(folder_preview(), "资料", keep_ext=False)
    assert lay.px <= max(N.MIN_PX, box.cap)                        # comfortable, not crammed
    assert lay.px * N.LINE_GAP <= box.max_h


def test_crowded_icon_puts_the_name_in_the_middle_on_a_plate():
    """Logo filling the page (Excel, PowerPoint): no squeezing into a crack:
    the name goes centred on the icon, normal size, with the plate."""
    xl = page()
    xl[36:126, 60:196] = (30, 140, 70, 255)                       # a two-tone logo, leaving only cracks
    xl[126:216, 60:196] = (20, 100, 50, 255)
    box, lay, _ = block(xl, "1234.xlsx")
    assert box.plate and abs(box.cx / S - 128) < 4 and abs(box.cy / S - 128) < 30
    assert not lay.elided and lay.px >= 56
    assert N.make_label("1234.xlsx", xl) is not None


def test_faint_lines_and_hairlines_are_blank_but_dense_detail_is_not():
    pg = page(range(30, 200, 9), line_lum=200)                    # faint ruled lines
    pg[60:62, 60:200, :3] = 60                                    # one dark hairline (a dog-ear's edge)
    assert N.blank_map(pg)[40:190, 70:190].all()
    rng = np.random.default_rng(1)
    pg[60:150, 50:206, :3] = rng.integers(0, 255, (90, 156, 3))   # photo-like detail
    assert not N.blank_map(pg)[70:140, 70:190].any()
    txt = page(range(60, 150, 8))                                 # a page preview's dark text lines
    assert not N.blank_map(txt)[70:140, 70:190].any()


def test_short_names_are_never_cut_to_nothing():
    lay = N.layout_name("资料.md", N.TextBox(100, 100, 80, 60), width)
    assert not lay.elided or lay.kept == 0                        # "资….md" is never offered
    assert N.worth(lay) == 0 or not lay.elided
    lay = N.layout_name("二〇二六年度第三季度项目资料.docx", N.TextBox(256, 256, 300, 120), width)
    stem_shown = "".join(lay.lines).replace(N.ELLIPSIS, "").replace(".docx", "")
    assert lay.elided and len(stem_shown) >= N.MIN_KEEP and N.worth(lay) > 0


def test_make_label_keeps_off_the_pattern(qapp):
    pdf = page(range(30, 120, 9), line_lum=200)
    pdf[150:190, 30:226] = (210, 20, 30, 255)
    lab = N.make_label("资料.pdf", pdf)
    ys = np.nonzero(lab[..., 3].any(axis=1))[0]
    assert ys.max() < 150 * S                                     # nothing on the band


# ------------------------------------------------------------------ user settings
def test_name_size_setting_scales_the_font():
    rgba = page()
    name = "a.md"              # short: never limited by the page's width
    small = N.place_name(name, rgba, width, scale=0.8)[1].px
    medium = N.place_name(name, rgba, width)[1].px
    large = N.place_name(name, rgba, width, scale=1.25)[1].px
    assert small < medium < large


def test_hidden_names_make_no_label_and_forced_plate_covers_more(qapp):
    rgba = page()
    assert N.make_label("资料.txt", rgba, style=N.NameStyle(show=False)) is None
    plain = N.make_label("资料.txt", rgba, style=N.NameStyle())
    plated = N.make_label("资料.txt", rgba, style=N.NameStyle(plate=True))
    assert (plated[..., 3] > 100).sum() > 1.5 * (plain[..., 3] > 100).sum()


def test_make_label_follows_the_current_settings(qapp, monkeypatch):
    monkeypatch.setattr(N, "STYLE", N.NameStyle())
    N.set_style(N.NameStyle(show=False))
    assert N.make_label("资料.txt", page()) is None


def test_small_names_shrink_even_when_the_width_is_full_and_large_never_cuts_sooner():
    rgba = page()
    name = "二〇二六年度第三季度项目资料终稿.docx"
    normal = N.place_name(name, rgba, width)[1]
    small = N.place_name(name, rgba, width, scale=0.8)[1]
    large = N.place_name(name, rgba, width, scale=1.25)[1]
    assert small.px < normal.px
    assert large.px >= normal.px and (not large.elided or large.kept >= normal.kept)
    assert not small.elided or small.kept >= normal.kept
