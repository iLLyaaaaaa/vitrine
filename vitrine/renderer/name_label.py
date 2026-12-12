"""The item's name, printed on the front of the object (S4 round 3).

Folders, documents and shortcuts to them wear system icons, so their name is
what tells them apart. It used to sit on a plate under the stand; now it is
painted into a texture laid over the icon's front face, so it turns with the
object:

  placement   the deepest point of the icon's shape (the folder's body, the
              middle of a page), within the run of solid pixels through it
  size        as large as fits, down to MIN_PX; one line, else two
  too long    elided in the middle, the extension kept ("报告…终稿.docx")
  legibility  dark or light ink by the colour underneath, a thin halo of the
              other tone, and a soft plate when the background is busy

The texture covers the same [-1, 1] icon space as the 256 px icon, at
LABEL_TEX px for crisp strokes, and never reaches outside the icon's own
alpha (the print mask of the later passes stays the icon's outline).
"""
from __future__ import annotations

import math
import os
from dataclasses import dataclass
from typing import Callable

import cv2
import numpy as np

LABEL_TEX = 512           # label texture size (icon space, like the 256 px icon)
MAX_PX = 60               # font pixel size range, label texture px
MIN_PX = 34               # ~12 px on screen at 150 % / medium: smaller is elided instead
LINE_GAP = 1.12           # line height / font size
WIDTH_USE = 0.84          # share of the solid run through the centre the text may use
HEIGHT_USE = 0.62         # share of the vertical run
DARK_INK = (24, 24, 30)
LIGHT_INK = (250, 250, 252)
BRIGHT_BG = 0.58          # background luminance above which the ink is dark
BUSY_STD = 0.11           # luminance spread above which a soft plate goes under the text
PLATE_ALPHA = 200         # that plate's opacity (0-255)
ELLIPSIS = "…"
LOW_BANDS = (0.20, 0.16, 0.12)   # thumbnails: band heights tried for the name, share of the shape's height
LOW_MARGIN = 0.05         # ... kept clear above the bottom edge (the rounded rim)
LOW_CALM = 0.012          # a band is blank when no row's mean gradient exceeds this
REF_PX = 64               # font size the per-character advances are measured at


@dataclass(frozen=True)
class TextBox:
    cx: float             # centre, label texture px
    cy: float
    max_w: float          # room for the text, label texture px
    max_h: float


@dataclass(frozen=True)
class Layout:
    lines: tuple[str, ...]
    px: int               # font pixel size
    elided: bool


def solid_run(line: np.ndarray, i: int) -> tuple[int, int]:
    """[start, end) of the run of non-zero values in `line` through index i."""
    back, fwd = line[i::-1], line[i:]
    start = i - int(np.argmin(back)) + 1 if not back.all() else 0
    end = i + int(np.argmin(fwd)) if not fwd.all() else len(line)
    return start, end


def text_box(alpha: np.ndarray, size: int = LABEL_TEX) -> TextBox | None:
    """Where the name goes on an icon with this alpha (straight, uint8, any size).

    The centre is the middle of the deepest part of the shape (distance
    transform maximum, averaged over its plateau), so a folder's name sits on
    its body under the tab and a page's in the middle of the page.
    """
    mask = (alpha >= 128).astype(np.uint8)
    if mask.sum() < 16:
        return None
    dt = cv2.distanceTransform(np.pad(mask, 1), cv2.DIST_L2, 5)[1:-1, 1:-1]
    ys, xs = np.nonzero(dt >= 0.97 * dt.max())
    cy, cx = int(round(ys.mean())), int(round(xs.mean()))
    if not mask[cy, cx]:                       # a ring-shaped plateau: use its deepest pixel
        cy, cx = np.unravel_index(int(np.argmax(dt)), dt.shape)
    row, col = mask[cy], mask[:, cx]
    x0, x1 = solid_run(row, cx)
    y0, y1 = solid_run(col, cy)
    s = size / alpha.shape[0]
    return TextBox((x0 + x1) / 2 * s, cy * s, (x1 - x0) * WIDTH_USE * s, (y1 - y0) * HEIGHT_USE * s)


def busyness(rgba: np.ndarray) -> np.ndarray:
    """Per-pixel detail: luminance gradient magnitude (0..~1), Sobel / 8."""
    f = rgba.astype(np.float32) / 255.0
    lum = (f[..., :3] @ np.array([0.2126, 0.7152, 0.0722], np.float32)) * f[..., 3]
    gx = cv2.Sobel(lum, cv2.CV_32F, 1, 0, ksize=3) / 8
    gy = cv2.Sobel(lum, cv2.CV_32F, 0, 1, ksize=3) / 8
    return np.sqrt(gx * gx + gy * gy)


def low_text_box(rgba: np.ndarray, size: int = LABEL_TEX) -> TextBox | None:
    """Where the name goes on a thumbnail: a blank band in its lower part.

    A thumbnail's middle is the content (photos peeking out of a folder, the
    text of a page), so the name goes below it. Scanning up from just above
    the bottom edge through the lower half, the first band that lies wholly
    inside the shape and has no busy row wins - the folder's front flap, a
    page's bottom margin. Bands shrink (LOW_BANDS) until one fits; without
    any blank band, the lowest band (the plate under the text keeps it
    readable). None if the shape has no room.
    """
    mask = rgba[..., 3] >= 128
    ys, xs = np.nonzero(mask)
    if len(ys) < 16:
        return None
    top, bot = int(ys.min()), int(ys.max()) + 1
    h = bot - top
    cx = int(round((xs.min() + xs.max()) / 2))
    busy = busyness(rgba)
    s = size / rgba.shape[0]
    lowest = None

    def candidates(band: int):
        y_end = bot - int(round(LOW_MARGIN * h))
        while y_end - band >= top + h // 2:
            y0 = y_end - band
            x0, x1 = solid_run(mask[(y0 + y_end) // 2], cx)
            inset = int(round((x1 - x0) * 0.08))
            ix0, ix1 = x0 + inset, x1 - inset
            if ix1 - ix0 >= 0.5 * (xs.max() - xs.min()) and mask[y0:y_end, ix0:ix1].all():
                # its busiest row: a single line of text spoils a band
                yield float(busy[y0:y_end, ix0:ix1].mean(axis=1).max()), x0, x1, y0, y_end
            y_end -= 2

    for share in LOW_BANDS:
        band = max(6, int(round(share * h)))
        for b, x0, x1, y0, y1 in candidates(band):
            if lowest is None:
                lowest = (x0, x1, y0, y1)
            if b <= LOW_CALM:
                return TextBox((x0 + x1) / 2 * s, (y0 + y1) / 2 * s, (x1 - x0) * WIDTH_USE * s, (y1 - y0) * s)
    if lowest is None:
        return None
    x0, x1, y0, y1 = lowest
    return TextBox((x0 + x1) / 2 * s, (y0 + y1) / 2 * s, (x1 - x0) * WIDTH_USE * s, (y1 - y0) * s)


def split_name(name: str, keep_ext: bool) -> tuple[str, str]:
    """(stem, extension) with the extension only when it is worth keeping."""
    if not keep_ext:
        return name, ""
    stem, ext = os.path.splitext(name)
    if stem and 1 < len(ext) <= 8 and " " not in ext:
        return stem, ext
    return name, ""


WORD_JOIN = "'-._"         # inside Latin words and numbers: "2026-12", "v1.2", "my_notes"


def _mid_word(text: str, i: int) -> bool:
    """Would breaking before text[i] split a Latin word, a number or a date?"""
    a, b = text[i - 1], text[i]
    return (a.isascii() and b.isascii() and (a.isalnum() or a in WORD_JOIN)
            and (b.isalnum() or b in WORD_JOIN))


def two_lines(text: str, fits: Callable[[str], bool], mid_word: bool = False) -> tuple[str, str] | None:
    """Best split of `text` into two lines that both fit, or None.

    Never inside a Latin word unless `mid_word`; prefers breaking after a
    space or separator, then the most even split. CJK may break anywhere.
    """
    best, best_score = None, math.inf
    for i in range(1, len(text)):
        if not mid_word and _mid_word(text, i):
            continue
        a, b = text[:i].rstrip(), text[i:].lstrip()
        if not a or not b or not fits(a) or not fits(b):
            continue
        score = abs(len(a) - len(b)) - (6 if text[i - 1] in " _-.、，" else 0)
        if score < best_score:
            best, best_score = (a, b), score
    return best


def layout_name(name: str, box: TextBox, width: Callable[[str, int], float],
                keep_ext: bool = True) -> Layout:
    """Largest font size (MAX_PX .. MIN_PX) at which the name fits in one or
    two lines; failing that, MIN_PX with the middle elided, extension kept.

    `width(text, px)` measures text at a font pixel size.
    """
    name = " ".join(name.split()) or "?"
    top = int(min(MAX_PX, box.max_h / LINE_GAP))
    sizes = range(max(top, MIN_PX), MIN_PX - 1, -2)
    def fit_at(px: int, mid_word: bool = False):
        fits = lambda t: width(t, px) <= box.max_w                # noqa: E731
        if fits(name):
            return (name,)
        if 2 * px * LINE_GAP <= box.max_h or px == MIN_PX:
            return two_lines(name, fits, mid_word)
        return None

    # fitting only gets easier as the font shrinks: binary search the size
    lo, hi, found = 0, len(sizes) - 1, None
    while lo <= hi:
        mid = (lo + hi) // 2
        got = fit_at(sizes[mid])
        if got:
            found, hi = (got, sizes[mid]), mid - 1
        else:
            lo = mid + 1
    if found:
        return Layout(found[0], found[1], False)
    px = MIN_PX
    if any(width(w, px) > box.max_w for w in name.split()):     # a word longer than a line: break it
        got = fit_at(px, mid_word=True)
        if got:
            return Layout(got, px, False)
    fits = lambda t: width(t, px) <= box.max_w                    # noqa: E731
    stem, ext = split_name(name, keep_ext)
    lo, hi, best = 1, max(1, len(stem) - 1), None
    while lo <= hi:                                               # most characters that still fit
        k = (lo + hi) // 2
        text = stem[:(k + 1) // 2] + ELLIPSIS + stem[len(stem) - k // 2:] + ext
        pair = (text,) if fits(text) else (two_lines(text, fits) or two_lines(text, fits, mid_word=True))
        if pair:
            best, lo = pair, k + 1
        else:
            hi = k - 1
    if best is None:
        best = (ELLIPSIS + ext,) if ext else (ELLIPSIS,)
    return Layout(tuple(best), px, True)


def ink_for(rgba: np.ndarray, box: TextBox, lines: int, px: int) -> tuple[tuple[int, int, int], bool]:
    """(ink colour, needs a plate) from the icon pixels under the text."""
    s = rgba.shape[0] / LABEL_TEX
    h = lines * px * LINE_GAP
    x0, x1 = int((box.cx - box.max_w / 2) * s), int(math.ceil((box.cx + box.max_w / 2) * s))
    y0, y1 = int((box.cy - h / 2) * s), int(math.ceil((box.cy + h / 2) * s))
    patch = rgba[max(0, y0):max(y0 + 1, y1), max(0, x0):max(x0 + 1, x1)].astype(np.float32) / 255.0
    a = patch[..., 3]
    if a.sum() < 1e-3:
        return LIGHT_INK, True
    lum = (patch[..., :3] @ np.array([0.2126, 0.7152, 0.0722], np.float32))
    mean = float((lum * a).sum() / a.sum())
    std = float(np.sqrt(((lum - mean) ** 2 * a).sum() / a.sum()))
    return (DARK_INK if mean > BRIGHT_BG else LIGHT_INK), std > BUSY_STD


def make_label(name: str, rgba: np.ndarray, keep_ext: bool = True,
               thumbnail: bool = False) -> np.ndarray | None:
    """Straight-alpha RGBA uint8 (LABEL_TEX square) with the name for this icon,
    or None when the icon has no room. Needs a QGuiApplication (fonts).
    `thumbnail`: keep off the content in the middle, use the blank lower part."""
    from PySide6.QtCore import QPointF, QRectF, Qt
    from PySide6.QtGui import QColor, QFont, QFontMetricsF, QImage, QPainter, QPainterPath, QPen

    box = low_text_box(rgba) if thumbnail else text_box(rgba[..., 3])
    if box is None or box.max_w < 40 or box.max_h < MIN_PX:
        return None

    def font(px: int):
        f = QFont()
        f.setFamilies(["Segoe UI", "Microsoft YaHei UI", "Microsoft YaHei"])
        f.setPixelSize(px)
        f.setWeight(QFont.Weight.DemiBold)
        return f, QFontMetricsF(f)

    # layout measures with per-character advances at one size, scaled (fast;
    # kerning is ignored, hence the 3 % slack); the drawing uses real metrics
    _, ref_fm = font(REF_PX)
    adv: dict[str, float] = {}

    def width(t: str, px: int) -> float:
        total = 0.0
        for c in t:
            if c not in adv:
                adv[c] = ref_fm.horizontalAdvance(c)
            total += adv[c]
        return total * px / REF_PX * 1.03

    lay = layout_name(name, box, width, keep_ext)
    ink, busy = ink_for(rgba, box, len(lay.lines), lay.px)
    halo = LIGHT_INK if ink == DARK_INK else DARK_INK
    qf, fm = font(lay.px)
    line_h = lay.px * LINE_GAP
    total_h = line_h * len(lay.lines)
    widths = [fm.horizontalAdvance(t) for t in lay.lines]

    img = QImage(LABEL_TEX, LABEL_TEX, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(Qt.GlobalColor.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
    top = box.cy - total_h / 2
    if busy:                                   # a soft plate of the halo tone under the text
        pad_x, pad_y = lay.px * 0.45, lay.px * 0.18
        w = max(widths) + 2 * pad_x
        r = QRectF(box.cx - w / 2, top - pad_y, w, total_h + 2 * pad_y)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(*halo, PLATE_ALPHA))
        p.drawRoundedRect(r, lay.px * 0.4, lay.px * 0.4)
    path = QPainterPath()
    for i, (t, w) in enumerate(zip(lay.lines, widths)):
        base = top + i * line_h + (line_h - fm.height()) / 2 + fm.ascent()
        path.addText(QPointF(box.cx - w / 2, base), qf, t)
    halo_w = max(2.0, lay.px * 0.12)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(QColor(*halo, 110 if busy else 150), halo_w, Qt.PenStyle.SolidLine,
                  Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    p.drawPath(path)                           # the halo: a soft stroke behind the ink
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(*ink))
    p.drawPath(path)
    p.end()

    ptr = img.constBits()
    bgra = np.frombuffer(ptr, np.uint8, img.sizeInBytes()).reshape(LABEL_TEX, img.bytesPerLine() // 4, 4)
    out = np.zeros((LABEL_TEX, LABEL_TEX, 4), np.uint8)
    rows = np.nonzero(bgra[..., 3].any(axis=1))[0]
    cols = np.nonzero(bgra[..., 3].any(axis=0))[0]
    if len(rows) == 0:
        return out
    ys, xs = slice(rows[0], rows[-1] + 1), slice(cols[0], cols[-1] + 1)   # only the text's area
    crop = bgra[ys, xs].astype(np.float32)
    a = crop[..., 3:4] / 255.0
    rgb = crop[..., 2::-1] / np.maximum(a, 1e-6)                          # unpremultiply, BGR -> RGB
    # keep inside the icon's own outline
    clip = cv2.resize(rgba[..., 3], (LABEL_TEX, LABEL_TEX), interpolation=cv2.INTER_LINEAR)[ys, xs]
    out[ys, xs, :3] = np.clip(rgb + 0.5, 0, 255).astype(np.uint8)
    out[ys, xs, 3] = np.clip(a[..., 0] * clip + 0.5, 0, 255).astype(np.uint8)
    return out
