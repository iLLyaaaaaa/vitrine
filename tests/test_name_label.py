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


def corner_mark(size: int = N.LABEL_TEX) -> np.ndarray:
    """A label with a black block in the icon's upper-LEFT quarter (tells mirroring apart)."""
    lab = np.zeros((size, size, 4), np.uint8)
    lab[150:230, 120:220] = (0, 0, 0, 255)
    return lab


def shot(r, asset, yaw, label, force_sdf=False):
    from vitrine.renderer.gl import qimage_to_rgba
    r.set_icon(asset, force_sdf=force_sdf, label=label)
    return qimage_to_rgba(r.render(220, yaw, 0.0)).astype(int)


def mark_side(r, asset, yaw, force_sdf=False) -> float:
    """Mean x of where the mark shows (pixels the label changed), image px; nan if none."""
    d = np.abs(shot(r, asset, yaw, corner_mark(), force_sdf) - shot(r, asset, yaw, None, force_sdf)).max(axis=2)
    xs = np.nonzero(d > 60)[1]
    return float(xs.mean()) if len(xs) > 50 else math.nan


def test_name_shows_on_the_front_and_reads_right_on_a_box_back(renderer):
    a = I.process_icon(I.icon_from_rgba(flat((240, 200, 90))), "flat")
    assert a.kind == "box"
    front = mark_side(renderer, a, 0.0)
    back = mark_side(renderer, a, math.pi)
    assert front < 110                       # upper-left mark on the left, seen from the front
    assert back < 110                        # and still on the left from behind: not mirrored
    renderer.set_icon(a, label=corner_mark())
    assert renderer.label_mode == 2


def test_no_mirrored_name_on_a_distance_field_back(renderer):
    a = I.process_icon(I.icon_from_rgba(fitted("folder")), "folder")
    assert a.kind == "sdf"
    assert mark_side(renderer, a, 0.0) < 110
    assert math.isnan(mark_side(renderer, a, math.pi))            # nothing on the back
    renderer.set_icon(a, label=corner_mark())
    assert renderer.label_mode == 1
