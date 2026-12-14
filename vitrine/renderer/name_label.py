"""The item's name, printed on the front of the object (S4 rounds 3-6).

Folders, documents and shortcuts to them wear system icons, so their name is
what tells them apart (a photo's or video's own thumbnail gets none, see
IconAsset.wants_label). It is painted into a texture laid over the icon's
front face, so it turns with the object:

  placement   the best blank area of the icon: away from its outline and from
              its pattern (the PDF band, the Word / Excel / PowerPoint logos,
              the photos in a folder preview, a page preview's text), measured
              as colour distance from the icon's background colour. Thin faint
              texture (ruled lines, a dog-ear's outline) is blank. Among the
              largest blank rectangles, the one where this name comes out
              largest wins, nudged toward the middle. A plain folder or a
              .txt page is blank in the middle, so the name stays there.
  crowded     when the blank areas are only cracks (a logo filling the page),
              the name goes in the middle of the icon on a soft plate
  size        by the name's length and that blank area: as large as fits
              comfortably in it, MIN_PX .. MAX_PX; one line, else two
  too long    below MIN_PX it is elided in the middle instead, the extension
              kept ("报告…终稿.docx"): the text stays readable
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
MAX_PX = 88               # font pixel size range, label texture px
MIN_PX = 44               # ~16 px on screen at 150 % / medium: smaller is elided instead
LINE_GAP = 1.12           # line height / font size


@dataclass(frozen=True)
class NameStyle:
    """The user's file name settings (config name_*), shared by every style."""
    show: bool = True     # print the name at all
    scale: float = 1.0    # font sizes x this (small 0.8 / medium 1 / large 1.25)
    plate: bool = False   # always put the soft plate under the text


STYLE = NameStyle()


def set_style(style: NameStyle) -> None:
    """Applies to labels made from now on (the next hover or preview)."""
    global STYLE
    STYLE = style


def block_h(lines: int, px: float) -> float:
    """Height the text's ink takes: line spacing between lines, one font size for the last."""
    return px * (LINE_GAP * (lines - 1) + 1.0)

FILL_W = 0.96             # the text may use this share of its blank area's width (the
                          # area already keeps EDGE_PAD / PATTERN_PAD off the outline and pattern)...
FILL_H = 0.66             # ...and of its height: comfortable, when there is room
TIGHT_H = 1.00            # a short blank area may be filled this far, but only up to MIN_PX
TWO_LINES_GAIN = 1.3      # two lines only when they make the text this much larger than one
WIDTH_USE = 0.84          # fallback placement (no blank area): share of the solid run used
HEIGHT_USE = 0.62
PATTERN_DIST = 0.6        # colour distance from the background colour that counts as pattern
                          # (txt page lines ~0.5 do not; logos, colour bands > 0.8 do)
THIN = 0.025              # pattern thinner than this (share of the icon size) is texture, not
                          # pattern: ruled lines, the dog-ear's outline, hairlines...
DENSE = 0.33              # ...unless thin strokes cover this share of a small window around it
                          # (a page preview's text, a photo's detail)
PATTERN_PAD = 0.025       # keep this far from the pattern (share of the icon size)
EDGE_PAD = 0.030          # ... and from the outline
GRID = 64                 # blank-area search grid (cells of 4 px on the 256 px icon)
DARK_INK = (24, 24, 30)
LIGHT_INK = (250, 250, 252)
BRIGHT_BG = 0.58          # background luminance above which the ink is dark
BUSY_STD = 0.11           # luminance spread above which a soft plate goes under the text
PLATE_ALPHA = 200         # that plate's opacity (0-255)
ELLIPSIS = "…"
MIN_KEEP = 4              # an elided name keeps at least this many of its characters
REF_PX = 64               # font size the per-character advances are measured at


@dataclass(frozen=True)
class TextBox:
    cx: float             # centre, label texture px
    cy: float
    max_w: float          # room for the text, label texture px
    max_h: float
    cap: float = math.inf # largest comfortable font size here, px
    plate: bool = False   # always put the soft plate under the text (it sits on the pattern)


@dataclass(frozen=True)
class Layout:
    lines: tuple[str, ...]
    px: int               # font pixel size
    elided: bool
    kept: float = 1.0     # share of the name's own characters (not the extension) shown


def worth(lay: Layout) -> float:
    """How good a layout is, before placement: its size, discounted for what
    the ellipsis hides (a name cut to a third is worth much less; cut below
    MIN_KEEP characters it says nothing, worth 0)."""
    if not lay.elided:
        return float(lay.px)
    return 0.0 if lay.kept <= 0 else lay.px * (0.3 + 0.5 * lay.kept)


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


def background_colour(rgba: np.ndarray, mask: np.ndarray) -> np.ndarray:
    """The icon's most common colour inside `mask` (sRGB 0..1): the page, the folder."""
    px = rgba[..., :3][mask]
    q = (px // 16).astype(np.int32)
    key = (q[:, 0] * 16 + q[:, 1]) * 16 + q[:, 2]
    top = np.bincount(key, minlength=4096).argmax()
    return px[key == top].mean(axis=0) / 255.0


def icon_maps(rgba: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """(inner, pattern) on the icon's own grid: inside the outline with EDGE_PAD,
    and the icon's pattern grown by PATTERN_PAD."""
    n = rgba.shape[0]
    mask = rgba[..., 3] >= 128
    if mask.sum() < 16:
        return np.zeros(mask.shape, bool), np.zeros(mask.shape, bool)
    edge = max(1, int(round(EDGE_PAD * n)))
    inner = cv2.erode(mask.astype(np.uint8), cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * edge + 1,) * 2)) > 0
    if not inner.any():
        return inner, np.zeros(mask.shape, bool)
    body = cv2.erode(mask.astype(np.uint8), np.ones((5, 5), np.uint8)) > 0   # all but the rim
    bg = background_colour(rgba, body if body.any() else mask)
    dist = np.linalg.norm(rgba[..., :3].astype(np.float32) / 255.0 - bg, axis=2)
    pattern = ((dist > PATTERN_DIST) & mask).astype(np.uint8)
    thin = max(1, int(round(THIN * n)))
    solid = cv2.morphologyEx(pattern, cv2.MORPH_OPEN, np.ones((thin, thin), np.uint8))
    win = 2 * thin + 1
    fine = (pattern & (1 - solid)).astype(np.float32)             # only the thin strokes count here
    dense = cv2.blur(fine, (win, win)) > DENSE
    pattern = (solid | dense).astype(np.uint8)
    pad = max(1, int(round(PATTERN_PAD * n)))
    pattern = cv2.dilate(pattern, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * pad + 1,) * 2)) > 0
    return inner, pattern


def blank_map(rgba: np.ndarray) -> np.ndarray:
    """Pixels where text may go: inside the outline and away from the pattern."""
    inner, pattern = icon_maps(rgba)
    return inner & ~pattern


def blank_rects(free: np.ndarray, min_w: int = 6, min_h: int = 6) -> list[tuple[int, int, int, int]]:
    """Maximal all-blank rectangles (x0, y0, x1, y1), in GRID cells.

    A cell is blank when all of its pixels are. Rectangles that could grow
    by a row up or down with the same columns are left out (their larger
    versions are listed).
    """
    cells = cv2.resize(free.astype(np.float32), (GRID, GRID), interpolation=cv2.INTER_AREA) > 0.999
    out = []
    for y0 in range(GRID):
        if not cells[y0].any():
            continue
        cols = cells[y0].copy()
        for y1 in range(y0 + 1, GRID + 1):
            if y1 > y0 + 1:
                cols &= cells[y1 - 1]
            if not cols.any():
                break
            if y1 - y0 < min_h:
                continue
            edges = np.flatnonzero(np.diff(np.concatenate(([0], cols.astype(np.int8), [0]))))
            for x0, x1 in zip(edges[::2], edges[1::2]):
                if x1 - x0 < min_w:
                    continue
                down = y1 < GRID and cells[y1, x0:x1].all()
                up = y0 > 0 and cells[y0 - 1, x0:x1].all()
                if not down and not up:
                    out.append((int(x0), y0, int(x1), y1))
    return out


def _text_size(lay: Layout, width: Callable[[str, int], float]) -> tuple[float, float]:
    return max(width(t, lay.px) for t in lay.lines), block_h(len(lay.lines), lay.px)


BLANK_MIN_SHARE = 0.08    # a blank area smaller than this share of the shape is a crack, not room
BLANK_BIG_SHARE = 0.16    # one at least this big always takes the name (a PDF's page above the band)
CENTRE_MAX_PX = 64        # the centred fallback's largest font size
CENTRE_WORTH = 0.65       # a blank area wins unless the centred name would be this much better


def place_name(name: str, rgba: np.ndarray, width: Callable[[str, int], float],
               keep_ext: bool = True, size: int = LABEL_TEX,
               scale: float = 1.0) -> tuple[TextBox, Layout] | None:
    """Where the name goes on this icon and how it is set (see the module doc).
    `scale` is the user's name size setting: above 1 it only raises the size
    caps (a name as wide as its room cannot grow, and it is never cut sooner);
    below 1 the normal result is shrunk, or set at the smaller minimum size
    when that fits a name the normal size had to elide.

    Every maximal blank rectangle of at least BLANK_MIN_SHARE of the shape is
    tried with the actual name (FILL_W of its width, FILL_H of its height
    for a comfortable size, all of its height at MIN_PX); the score is the layout's worth (font size,
    discounted for eliding), times 0.85..1 by how close the rectangle is to
    the middle of the shape. Inside the winner the text moves toward the
    shape's centre line as far as the blank allows. When no blank area is big
    enough, or (none being BLANK_BIG_SHARE) the name would be much smaller
    there than in the middle or only fit elided, it goes in the middle of the shape on a plate
    (`centred`).
    """
    if scale >= 1:      # larger: only the caps rise (never cut sooner; a full-width name stays)
        return _place(name, rgba, width, keep_ext, size, MIN_PX, max(8, round(MAX_PX * scale)), scale)
    # smaller: what the normal size prints, shrunk (always fits); when that is
    # elided, the smaller minimum size may fit the whole name instead
    normal = _place(name, rgba, width, keep_ext, size, MIN_PX, MAX_PX, 1.0)
    if normal is None:
        return None
    if normal[1].elided:
        small = _place(name, rgba, width, keep_ext, size, max(8, round(MIN_PX * scale)),
                       max(8, round(MAX_PX * scale)), scale)
        if small is not None and not small[1].elided:
            return small
    box, lay = normal
    return box, Layout(lay.lines, max(8, round(lay.px * scale)), lay.elided, lay.kept)


def _place(name: str, rgba: np.ndarray, width: Callable[[str, int], float], keep_ext: bool,
           size: int, min_px: int, max_px: int, scale: float) -> tuple[TextBox, Layout] | None:
    mask = rgba[..., 3] >= 128
    ys, xs = np.nonzero(mask)
    if len(ys) < 16:
        return None
    n = rgba.shape[0]
    cell = size / GRID                                      # label px per grid cell
    sx, sy = (xs.min() + xs.max() + 1) / 2 * size / n, (ys.min() + ys.max() + 1) / 2 * size / n
    half_diag = math.hypot(xs.max() - xs.min(), ys.max() - ys.min()) / 2 * size / n
    min_w = int(math.ceil(2.2 * min_px / FILL_W / cell))
    min_h = int(math.ceil(block_h(1, min_px) / TIGHT_H / cell))
    min_cells = BLANK_MIN_SHARE * mask.sum() / (n / GRID) ** 2
    inner, pattern = icon_maps(rgba)
    big_cells = BLANK_BIG_SHARE * mask.sum() / (n / GRID) ** 2
    best, best_score, big = None, -1.0, False
    for x0, y0, x1, y1 in blank_rects(inner & ~pattern, min_w, min_h):
        area = (x1 - x0) * (y1 - y0)
        if area < min_cells:
            continue
        w, h = (x1 - x0) * cell, (y1 - y0) * cell
        # comfortable size where there is room; a short area may be filled
        # tighter, but that never pushes the text past MIN_PX
        box = TextBox((x0 + x1) / 2 * cell, (y0 + y1) / 2 * cell, w * FILL_W, h * TIGHT_H,
                      cap=max(min_px, h * FILL_H * scale))
        lay = layout_name(name, box, width, keep_ext, min_px=min_px, max_px=max_px)
        central = 1.0 - min(1.0, math.hypot(box.cx - sx, box.cy - sy) / max(half_diag, 1.0))
        score = worth(lay) * (0.85 + 0.15 * central)
        if score > best_score:
            best, best_score = (box, lay, x0 * cell, x1 * cell), score
        big = big or area >= big_cells
    mid = None if big else centred(name, rgba, width, keep_ext, sx, size, min_px, max_px, scale)
    if best is None or (mid is not None and (best_score < CENTRE_WORTH * worth(mid[1])
                                             or best[1].elided and not mid[1].elided)):
        return mid
    box, lay, rx0, rx1 = best
    tw, _ = _text_size(lay, width)
    margin = (rx1 - rx0) * (1 - FILL_W) / 2
    lo, hi = rx0 + margin + tw / 2, rx1 - margin - tw / 2
    cx = min(max(sx, lo), hi) if lo <= hi else box.cx
    return TextBox(cx, box.cy, box.max_w, box.max_h, box.cap), lay


def centred(name: str, rgba: np.ndarray, width: Callable[[str, int], float], keep_ext: bool,
            sx: float, size: int = LABEL_TEX, min_px: int = MIN_PX, max_px: int = MAX_PX,
            scale: float = 1.0) -> tuple[TextBox, Layout] | None:
    """The name in the middle of the shape, on a plate: centred on the shape's
    width, at the height of its body's deepest point (a page's middle, a
    folder's body under the tab), in a normal size up to CENTRE_MAX_PX."""
    base = text_box(rgba[..., 3], size)
    if base is None or base.max_w < 40 or base.max_h < min_px:
        return None
    box = TextBox(sx, base.cy, base.max_w, base.max_h, cap=CENTRE_MAX_PX * scale, plate=True)
    return box, layout_name(name, box, width, keep_ext, min_px=min_px, max_px=max_px)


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


def _cjk(c: str) -> bool:
    return ord(c) > 0x2E7F


def _run(text: str, i: int, step: int) -> int:
    """Length of the run of CJK characters from text[i] going by `step`."""
    k = 0
    while 0 <= i < len(text) and _cjk(text[i]):
        k, i = k + 1, i + step
    return k


def two_lines(text: str, fits: Callable[[str], bool], mid_word: bool = False,
              ext_len: int = 0) -> tuple[str, str] | None:
    """Best split of `text` into two lines that both fit, or None.

    Never inside a Latin word unless `mid_word`, never inside or right before
    the extension (the last `ext_len` characters), never leaving a single CJK
    character on either side of the break ("资 / 料"); prefers breaking after
    a space or separator, then the most even split.
    """
    best, best_score = None, math.inf
    for i in range(1, len(text)):
        if not mid_word and _mid_word(text, i):
            continue
        if ext_len and i >= len(text) - ext_len:
            continue
        if _cjk(text[i - 1]) and _cjk(text[i]) and min(_run(text, i - 1, -1), _run(text, i, 1)) < 2:
            continue
        if text[i] in ".,，。、)）" or text[i - 1] in "(（":     # no line starts with ".txt" or ")"
            continue
        a, b = text[:i].rstrip(), text[i:].lstrip()
        if not a or not b or not fits(a) or not fits(b):
            continue
        score = abs(len(a) - len(b)) - (6 if text[i - 1] in " _-.、，" else 0)
        if score < best_score:
            best, best_score = (a, b), score
    return best


def layout_name(name: str, box: TextBox, width: Callable[[str, int], float],
                keep_ext: bool = True, min_px: int = MIN_PX, max_px: int = MAX_PX) -> Layout:
    """Largest font size (MAX_PX .. MIN_PX) at which the name fits in one or
    two lines; failing that, MIN_PX with the middle elided, extension kept.

    `width(text, px)` measures text at a font pixel size; `min_px` replaces
    MIN_PX (the card's ribbon uses its own range, capped by `box.cap`).
    """
    name = " ".join(name.split()) or "?"
    top = int(min(max_px, box.cap, box.max_h / block_h(1, 1)))
    sizes = range(max(top, min_px), min_px - 1, -2)

    ext_len = len(split_name(name, keep_ext)[1])

    def fit_at(px: int, lines: int, mid_word: bool = False):
        fits = lambda t: width(t, px) <= box.max_w                # noqa: E731
        if fits(name):
            return (name,)
        if lines == 2 and block_h(2, px) <= box.max_h:
            return two_lines(name, fits, mid_word, ext_len)
        return None

    def largest(lines: int):
        # fitting only gets easier as the font shrinks: binary search the size
        lo, hi, found = 0, len(sizes) - 1, None
        while lo <= hi:
            mid = (lo + hi) // 2
            got = fit_at(sizes[mid], lines)
            if got:
                found, hi = (got, sizes[mid]), mid - 1
            else:
                lo = mid + 1
        return found

    one, two = largest(1), largest(2)
    if one and (two is None or two[1] < TWO_LINES_GAIN * one[1]):
        return Layout(one[0], one[1], False)
    if two:
        return Layout(two[0], two[1], False)
    px = min_px
    if any(width(w, px) > box.max_w for w in name.split()):     # a word longer than a line: break it
        got = fit_at(px, 2, mid_word=True)
        if got:
            return Layout(got, px, False)
    fits = lambda t: width(t, px) <= box.max_w                    # noqa: E731
    stem, ext = split_name(name, keep_ext)
    best, kept = None, 0
    # most characters that still fit; the break rules make this non-monotonic,
    # so count down rather than bisect (names are short)
    for mid_word in (False, True):          # whole words if any length allows, else split one
        for k in range(len(stem) - 1, MIN_KEEP - 1, -1):
            text = stem[:(k + 1) // 2] + ELLIPSIS + stem[len(stem) - k // 2:] + ext
            if width(text, px) > 2 * box.max_w:
                continue
            pair = (text,) if fits(text) else two_lines(text, fits, mid_word, len(ext))
            if pair:
                best, kept = pair, k
                break
        if best:
            break
    if best is None:
        best = (ELLIPSIS + ext,) if ext else (ELLIPSIS,)
    return Layout(tuple(best), px, True, kept / max(1, len(stem)))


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
               style: NameStyle | None = None) -> np.ndarray | None:
    """Straight-alpha RGBA uint8 (LABEL_TEX square) with the name for this icon,
    or None when the icon has no room or names are turned off (`style`, by
    default the user's settings in STYLE). Needs a QGuiApplication (fonts)."""
    style = STYLE if style is None else style
    if not style.show:
        return None
    from PySide6.QtCore import QPointF, QRectF, Qt
    from PySide6.QtGui import QColor, QFont, QFontMetricsF, QImage, QPainter, QPainterPath, QPen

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

    placed = place_name(name, rgba, width, keep_ext, scale=style.scale)
    if placed is None:
        return None
    box, lay = placed
    ink, busy = ink_for(rgba, box, len(lay.lines), lay.px)
    busy = busy or box.plate or style.plate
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
