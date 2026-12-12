"""The item's name, printed on the front of the object (S4 rounds 3-5).

Folders, documents and shortcuts to them wear system icons, so their name is
what tells them apart. It is painted into a texture laid over the icon's
front face, so it turns with the object:

  placement   the best blank area of the icon: away from its outline and from
              its pattern (the PDF band, the Word / Excel / PowerPoint logos,
              the photos in a folder preview, a page's text), measured as
              colour distance from the icon's background colour. Among the
              largest blank rectangles, the one where this name comes out
              largest wins, nudged toward the middle. A plain folder or a
              .txt page is blank in the middle, so the name stays there.
  size        by the name's length and that blank area: as large as fits in
              FILL_W x FILL_H of it, MIN_PX .. MAX_PX; one line, else two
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
FILL_W = 0.80             # the text may use this share of its blank area's width...
FILL_H = 0.66             # ...and of its height: comfortable, when there is room
TIGHT_H = 0.90            # a short blank area may be filled this far, but only up to MIN_PX
TWO_LINES_GAIN = 1.3      # two lines only when they make the text this much larger than one
WIDTH_USE = 0.84          # fallback placement (no blank area): share of the solid run used
HEIGHT_USE = 0.62
PATTERN_DIST = 0.6        # colour distance from the background colour that counts as pattern
                          # (txt page lines ~0.5 do not; logos, colour bands > 0.8 do)
PATTERN_PAD = 0.025       # keep this far from the pattern (share of the icon size)
EDGE_PAD = 0.045          # ... and from the outline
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
    bg = background_colour(rgba, inner)
    dist = np.linalg.norm(rgba[..., :3].astype(np.float32) / 255.0 - bg, axis=2)
    pattern = ((dist > PATTERN_DIST) & mask).astype(np.uint8)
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
    return max(width(t, lay.px) for t in lay.lines), len(lay.lines) * lay.px * LINE_GAP


def place_name(name: str, rgba: np.ndarray, width: Callable[[str, int], float],
               keep_ext: bool = True, size: int = LABEL_TEX) -> tuple[TextBox, Layout] | None:
    """Where the name goes on this icon and how it is set (see the module doc).

    Every maximal blank rectangle is tried with the actual name; the score is
    the font size reached (an elided name counts for 70 %), times 0.85..1 by
    how close the rectangle is to the middle of the shape. Inside the winner
    the text moves toward the shape's centre line as far as the blank allows.
    An icon without a usable blank area (the logo fills the page): the spot
    where the text covers the least pattern.
    """
    mask = rgba[..., 3] >= 128
    ys, xs = np.nonzero(mask)
    if len(ys) < 16:
        return None
    n = rgba.shape[0]
    cell = size / GRID                                      # label px per grid cell
    sx, sy = (xs.min() + xs.max() + 1) / 2 * size / n, (ys.min() + ys.max() + 1) / 2 * size / n
    half_diag = math.hypot(xs.max() - xs.min(), ys.max() - ys.min()) / 2 * size / n
    min_w = int(math.ceil(2.2 * MIN_PX / FILL_W / cell))
    min_h = int(math.ceil(MIN_PX * LINE_GAP / TIGHT_H / cell))
    inner, pattern = icon_maps(rgba)
    best, best_score = None, -1.0
    for x0, y0, x1, y1 in blank_rects(inner & ~pattern, min_w, min_h):
        w, h = (x1 - x0) * cell, (y1 - y0) * cell
        # comfortable size where there is room; a short area may be filled
        # tighter, but that never pushes the text past MIN_PX
        box = TextBox((x0 + x1) / 2 * cell, (y0 + y1) / 2 * cell, w * FILL_W, h * TIGHT_H,
                      cap=max(MIN_PX, h * FILL_H / LINE_GAP))
        lay = layout_name(name, box, width, keep_ext)
        central = 1.0 - min(1.0, math.hypot(box.cx - sx, box.cy - sy) / max(half_diag, 1.0))
        score = worth(lay) * (0.85 + 0.15 * central)
        if score > best_score:
            best, best_score = (box, lay, x0 * cell, x1 * cell), score
    # the alternative: over the pattern with a plate, as little of it as possible
    over = least_overlap(name, rgba, width, keep_ext, inner, pattern, size)
    if over is not None and over[2] > best_score:
        return over[0], over[1]
    if best is not None:
        box, lay, rx0, rx1 = best
        tw, _ = _text_size(lay, width)
        margin = (rx1 - rx0) * (1 - FILL_W) / 2
        lo, hi = rx0 + margin + tw / 2, rx1 - margin - tw / 2
        cx = min(max(sx, lo), hi) if lo <= hi else box.cx
        return TextBox(cx, box.cy, box.max_w, box.max_h, box.cap), lay
    return None if over is None else (over[0], over[1])


OVERLAP_WORTH = 0.55      # text over the pattern (with a plate) counts this much of blank text...
OVERLAP_POW = 2.5         # ...times (share of the block left uncovered) ** this
OVERLAP_MAX_PX = 64       # and is never set larger than this


def least_overlap(name: str, rgba: np.ndarray, width: Callable[[str, int], float], keep_ext: bool,
                  inner: np.ndarray, pattern: np.ndarray,
                  size: int = LABEL_TEX) -> tuple[TextBox, Layout, float] | None:
    """Text over the pattern, as little as possible: (box, layout, score).

    The name is set for the shape's body (the old deepest-point box) at a few
    sizes down to MIN_PX; each block slides over the shape and keeps the spot
    covering the least pattern (nearer the middle on a tie). The score is the
    layout's worth x OVERLAP_WORTH x (share of the block left uncovered) **
    OVERLAP_POW, comparable with place_name's blank-area scores.
    """
    base = text_box(rgba[..., 3], size)
    if base is None or base.max_w < 40 or base.max_h < MIN_PX:
        return None
    n = rgba.shape[0]
    k = n / size
    ii_out = cv2.integral((~inner).astype(np.uint8))
    ii_pat = cv2.integral(pattern.astype(np.uint8))
    first = layout_name(name, TextBox(base.cx, base.cy, base.max_w, base.max_h, cap=OVERLAP_MAX_PX),
                        width, keep_ext)
    best = None
    for px in sorted({first.px, int(0.8 * first.px), MIN_PX}, reverse=True):
        if px < MIN_PX:
            continue
        box = TextBox(base.cx, base.cy, base.max_w, base.max_h, cap=px)
        lay = layout_name(name, box, width, keep_ext)
        tw, th = _text_size(lay, width)
        bw, bh = int(math.ceil(tw * k)) + 2, int(math.ceil(th * k)) + 2
        if bw >= n or bh >= n:
            continue
        out = ii_out[bh:, bw:] - ii_out[:-bh, bw:] - ii_out[bh:, :-bw] + ii_out[:-bh, :-bw]
        pat = ii_pat[bh:, bw:] - ii_pat[:-bh, bw:] - ii_pat[bh:, :-bw] + ii_pat[:-bh, :-bw]
        ok = out == 0
        if not ok.any():
            continue
        yy, xx = np.mgrid[0:out.shape[0], 0:out.shape[1]]
        far = np.hypot(xx - (base.cx * k - bw / 2), yy - (base.cy * k - bh / 2)) / n
        frac = pat / float(bw * bh)
        cost = np.where(ok, frac + 0.15 * far, np.inf)
        j = int(np.argmin(cost))
        ty, tx = divmod(j, cost.shape[1])
        score = worth(lay) * OVERLAP_WORTH * (1.0 - float(frac[ty, tx])) ** OVERLAP_POW
        if best is None or score > best[2]:
            best = (TextBox((tx + bw / 2) / k, (ty + bh / 2) / k, base.max_w, base.max_h, cap=px), lay, score)
    if best is None:
        return base, first, worth(first) * OVERLAP_WORTH * 0.5
    return best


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
                keep_ext: bool = True) -> Layout:
    """Largest font size (MAX_PX .. MIN_PX) at which the name fits in one or
    two lines; failing that, MIN_PX with the middle elided, extension kept.

    `width(text, px)` measures text at a font pixel size.
    """
    name = " ".join(name.split()) or "?"
    top = int(min(MAX_PX, box.cap, box.max_h / LINE_GAP))
    sizes = range(max(top, MIN_PX), MIN_PX - 1, -2)

    ext_len = len(split_name(name, keep_ext)[1])

    def fit_at(px: int, lines: int, mid_word: bool = False):
        fits = lambda t: width(t, px) <= box.max_w                # noqa: E731
        if fits(name):
            return (name,)
        if lines == 2 and 2 * px * LINE_GAP <= box.max_h:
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
    px = MIN_PX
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


def make_label(name: str, rgba: np.ndarray, keep_ext: bool = True) -> np.ndarray | None:
    """Straight-alpha RGBA uint8 (LABEL_TEX square) with the name for this icon,
    or None when the icon has no room. Needs a QGuiApplication (fonts)."""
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

    placed = place_name(name, rgba, width, keep_ext)
    if placed is None:
        return None
    box, lay = placed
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
