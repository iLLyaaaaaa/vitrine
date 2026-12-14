"""Card faces for the card draw style (plan 3.4, prototype styles.py).

Front: purple radial background with soft rays, gold frame with a thin inner
line, a warm glow behind the item's icon, the icon, a gold ribbon with the
item's desktop name on a dark plate (large, two lines when long, then
elided in the middle keeping the extension), and a rarity badge.
Back: dark violet diamond grid, gilt inlays and a compass rose, made once.

Both are CARD_W x CARD_H RGBA uint8, sRGB. The card is opaque, so the alpha
channel carries something else: how much rainbow foil may show there (255 =
all of it). The icon and the name get less, so they stay readable.
Needs a QGuiApplication (QPainter, fonts).
"""
from __future__ import annotations

import math
from functools import lru_cache

import numpy as np

from .renderer.styles import card as C

CARD_W, CARD_H = 560, 800
ICON_PX = 330
ICON_TOP = 180
RIBBON = (34, 548, CARD_W - 34, 728)      # x0, y0, x1, y1: gold ribbon, as wide as the frame allows
RIBBON_NOTCH = 16
PLATE_INSET = 9                            # dark plate inside the ribbon; the gold shows as its border
PLATE = (34, 16, 52)                       # opaque, no foil on it: the text sits on a calm dark ground
NAME_MAX_PX, NAME_MIN_PX = 76, 46          # font size range (card texture px; the card is ~0.32x on
                                           # screen, so 46 -> ~15 px); one line, else two, else elided
NAME_PAD = 6                               # keep the text this far inside the plate's notches
NAME_PAD_Y = 6
NAME_INK = (255, 246, 222)                 # warm white...
NAME_HALO = (20, 8, 30)                    # ...with a dark outline (bloom and sweeps stay readable)
FONTS = ["Segoe UI", "Microsoft YaHei UI", "Microsoft YaHei"]


def _gold_stops(n: int = 48) -> list[tuple[float, tuple[int, int, int]]]:
    """The prototype's gold: brightness rippling three half-waves over the height."""
    out = []
    for i in range(n + 1):
        t = i / n
        c = 0.5 + 0.5 * math.cos(t * math.pi * 3)
        out.append((t, (int(170 + 85 * c), int(120 + 85 * c), int(40 + 60 * c))))
    return out


def _gold_brush(y0: float, y1: float):
    from PySide6.QtGui import QBrush, QColor, QLinearGradient
    g = QLinearGradient(0, y0, 0, y1)
    for t, c in _gold_stops():
        g.setColorAt(t, QColor(*c))
    return QBrush(g)


def _to_qimage(rgb: np.ndarray):
    from PySide6.QtGui import QImage
    h, w = rgb.shape[:2]
    rgba = np.empty((h, w, 4), np.uint8)
    rgba[..., :3] = rgb
    rgba[..., 3] = 255
    img = QImage(rgba.data, w, h, w * 4, QImage.Format.Format_RGBA8888)
    return img.copy()                       # own the pixels


def _from_qimage(img) -> np.ndarray:
    from PySide6.QtGui import QImage
    img = img.convertToFormat(QImage.Format.Format_RGBA8888)
    w, h = img.width(), img.height()
    buf = np.frombuffer(img.constBits(), np.uint8, img.sizeInBytes()).reshape(h, img.bytesPerLine())
    return buf[:, :w * 4].reshape(h, w, 4).copy()


@lru_cache(maxsize=1)
def _front_background() -> np.ndarray:
    """Purple radial gradient with soft rays (prototype), sRGB uint8 (H, W, 3)."""
    yy, xx = np.mgrid[0:CARD_H, 0:CARD_W].astype(np.float32)
    yy /= CARD_H
    xx /= CARD_W
    r = np.sqrt((xx - 0.5) ** 2 + ((yy - 0.42) * 1.2) ** 2)
    bg = (np.array([0.65, 0.40, 0.85], np.float32) * np.exp(-r * r / 0.05)[..., None]
          + np.array([0.28, 0.06, 0.42], np.float32) * (1 - r)[..., None])
    ang = np.arctan2(yy - 0.42, xx - 0.5)
    bg += (np.cos(ang * 12) ** 16)[..., None] * np.exp(-r / 0.35)[..., None] * np.array([0.5, 0.4, 0.2], np.float32)
    return (np.clip(bg, 0, 1) * 255).astype(np.uint8)


def _frame_path(outer_inset: float, outer_r: float, inner_inset: float, inner_r: float):
    from PySide6.QtCore import QRectF, Qt
    from PySide6.QtGui import QPainterPath
    path = QPainterPath()
    path.setFillRule(Qt.FillRule.OddEvenFill)
    path.addRoundedRect(QRectF(outer_inset, outer_inset, CARD_W - 2 * outer_inset, CARD_H - 2 * outer_inset),
                        outer_r, outer_r)
    path.addRoundedRect(QRectF(inner_inset, inner_inset, CARD_W - 2 * inner_inset, CARD_H - 2 * inner_inset),
                        inner_r, inner_r)
    return path


def name_font(px: int):
    from PySide6.QtGui import QFont
    f = QFont()
    f.setFamilies(FONTS)
    f.setPixelSize(px)
    f.setWeight(QFont.Weight.Bold)
    return f


@lru_cache(maxsize=64)
def _metrics(px: int):
    from PySide6.QtGui import QFontMetricsF
    return QFontMetricsF(name_font(px))


def _width(text: str, px: int) -> float:
    return _metrics(px).horizontalAdvance(text)


def fit_name(name: str, room: float | None = None, room_h: float | None = None,
             scale: float = 1.0) -> tuple[tuple[str, ...], int]:
    """(lines, font px) for the ribbon: the largest size NAME_MAX_PX..NAME_MIN_PX
    at which the name fits on one line, or two (name_label's break rules), else
    NAME_MIN_PX on two lines elided in the middle (extension kept)."""
    from .renderer import name_label as N
    room = ribbon_room() if room is None else room
    room_h = ribbon_room_h() if room_h is None else room_h
    def fit(min_px: int, max_px: int):
        box = N.TextBox(0.0, 0.0, room, room_h, cap=max_px)
        return N.layout_name(name, box, _width, keep_ext=True, min_px=min_px, max_px=max_px)

    # the user's name size, as on the icons (name_label.place_name)
    if scale >= 1:
        lay = fit(NAME_MIN_PX, round(NAME_MAX_PX * scale))
        return lay.lines, lay.px
    lay = fit(NAME_MIN_PX, NAME_MAX_PX)
    if lay.elided:
        small = fit(round(NAME_MIN_PX * scale), round(NAME_MAX_PX * scale))
        if not small.elided:
            return small.lines, small.px
    return lay.lines, max(8, round(lay.px * scale))


def ribbon_room() -> float:
    x0, _, x1, _ = RIBBON
    return (x1 - x0) - 2 * (RIBBON_NOTCH + PLATE_INSET + NAME_PAD)


def ribbon_room_h() -> float:
    _, y0, _, y1 = RIBBON
    return (y1 - y0) - 2 * (PLATE_INSET + NAME_PAD_Y)


def _ribbon_poly(inset: float):
    from PySide6.QtCore import QPointF
    from PySide6.QtGui import QPolygonF
    x0, y0, x1, y1 = RIBBON
    x0, y0, x1, y1 = x0 + inset, y0 + inset, x1 - inset, y1 - inset
    ym = (y0 + y1) / 2
    n = RIBBON_NOTCH
    return QPolygonF([QPointF(x0, y0), QPointF(x1, y0), QPointF(x1 - n, ym), QPointF(x1, y1),
                      QPointF(x0, y1), QPointF(x0 + n, ym)])


def _ornaments(p, *, back: bool) -> None:
    """Gilt inlays, with the compass rose reserved for the card back."""
    from PySide6.QtCore import QPointF, QRectF, Qt
    from PySide6.QtGui import QColor, QPen, QPolygonF

    def polygon(*points):
        p.drawPolygon(QPolygonF([QPointF(x, y) for x, y in points]))

    p.save()
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(QColor(89, 38, 37), 6))
    p.drawRoundedRect(QRectF(13, 13, CARD_W-26, CARD_H-26), 48, 48)
    p.setPen(QPen(QColor(255, 242, 168), 4))
    p.drawRoundedRect(QRectF(19, 19, CARD_W-38, CARD_H-38), 45, 45)
    for sx in (-1, 1):
        p.save()
        p.translate(CARD_W/2, 0)
        p.scale(sx, 1)
        p.setBrush(QColor(51, 20, 84))
        p.setPen(QPen(QColor(255, 201, 98), 5))
        polygon((234, 228), (258, 344), (234, 460), (210, 344))
        p.setBrush(QColor(133, 224, 255))
        polygon((234, 311), (246, 344), (234, 377), (222, 344))
        p.restore()

    p.translate(CARD_W/2, CARD_H/2 if back else 105)
    if back:
        for i in range(24):
            p.rotate(15)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(250, 197, 106) if i%3 == 0 else QColor(155, 111, 193))
            polygon((-6, 178), (0, 228 if i%3 == 0 else 194), (6, 178), (0, 171))
        p.setPen(QPen(QColor(234, 181, 88), 4))
        p.setBrush(Qt.BrushStyle.NoBrush)
        polygon((0, 309), (177, 0), (0, -309), (-177, 0))
        for _ in range(2):
            p.rotate(180)
            p.setBrush(QColor(95, 50, 149))
            polygon((0, 246), (19, 281), (0, 316), (-19, 281))
            p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(Qt.PenStyle.NoPen)
        for _ in range(4):
            p.rotate(90)
            p.setBrush(QColor(255, 240, 172))
            polygon((0, 0), (0, -125), (22, -23))
            p.setBrush(QColor(110, 215, 255))
            polygon((0, 0), (51, -51), (21, -9))
    else:
        p.setPen(QPen(QColor(255, 218, 132), 4))
        p.drawLine(0, 0, 201, 0)
        for x, size in ((27, 11), (84, 17), (151, 28)):
            p.setBrush(QColor(255, 222, 128))
            polygon((x-size*0.50, 0), (x, -size), (x+size*0.50, 0), (x, size))
    p.restore()


def make_front(icon_rgba: np.ndarray, name: str, rarity: C.Rarity = C.UR) -> np.ndarray:
    """Card front for an icon (straight RGBA, any square size) and its name."""
    from PySide6.QtCore import QPointF, QRectF, Qt
    from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath, QPen, QRadialGradient

    img = _to_qimage(_front_background())
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
    p.setPen(Qt.PenStyle.NoPen)
    # gold frame + thin inner line
    p.setBrush(_gold_brush(0, CARD_H))
    p.drawPath(_frame_path(0, 70, 30, 48))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(QColor(255, 235, 170), 4))
    p.drawRoundedRect(QRectF(42, 42, CARD_W - 85, CARD_H - 85), 40, 40)
    _ornaments(p, back=False)
    # warm glow behind the icon
    p.setPen(Qt.PenStyle.NoPen)
    cx, cy = CARD_W / 2, ICON_TOP + ICON_PX / 2
    glow = QRadialGradient(QPointF(cx, cy), 250)
    glow.setColorAt(0.0, QColor(255, 220, 170, 70))
    glow.setColorAt(0.55, QColor(255, 220, 170, 40))
    glow.setColorAt(1.0, QColor(255, 220, 170, 0))
    p.setBrush(glow)
    p.drawEllipse(QPointF(cx, cy), 250, 250)
    # the icon
    icon = np.ascontiguousarray(icon_rgba)
    ih, iw = icon.shape[:2]
    qicon = QImage(icon.data, iw, ih, iw * 4, QImage.Format.Format_RGBA8888).copy()
    icon_rect = QRectF((CARD_W - ICON_PX) / 2, ICON_TOP, ICON_PX, ICON_PX)
    p.drawImage(icon_rect, qicon)
    # ribbon: gold band, dark plate, the name in warm white with a dark outline
    x0, y0, x1, y1 = RIBBON
    ym = (y0 + y1) / 2
    p.setBrush(_gold_brush(y0, y1))
    p.drawPolygon(_ribbon_poly(0))
    p.setBrush(QColor(*PLATE))
    p.drawPolygon(_ribbon_poly(PLATE_INSET))
    from .renderer import name_label as N
    style = N.STYLE           # the user's name settings; the card's plate is always there
    lines, px = fit_name(name, scale=style.scale) if style.show else ((), NAME_MIN_PX)
    f = name_font(px)
    fm = _metrics(px)
    from .renderer.name_label import LINE_GAP
    line_h = px * LINE_GAP
    top = ym - line_h * len(lines) / 2
    path = QPainterPath()
    for i, t in enumerate(lines):
        base = top + i * line_h + (line_h - fm.height()) / 2 + fm.ascent()
        path.addText(QPointF((CARD_W - fm.horizontalAdvance(t)) / 2, base), f, t)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(QColor(*NAME_HALO), max(4.0, px * 0.12), Qt.PenStyle.SolidLine,
                  Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    p.drawPath(path)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(*NAME_INK))
    p.drawPath(path)
    # Rarity stays visible even with effects disabled.
    badge = QPainterPath()
    badge.addText(QPointF(62, 62 + _metrics(64).ascent()), name_font(64), rarity.label)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(QColor(90, 40, 10), 6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                  Qt.PenJoinStyle.RoundJoin))
    p.drawPath(badge)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor.fromRgbF(*[0.30 + 0.70*c for c in rarity.colour]))
    p.drawPath(badge)
    p.end()

    out = _from_qimage(img)
    # foil weight: less over the icon and the name, so they stay readable
    foil = np.full((CARD_H, CARD_W), 1.0, np.float32)
    import cv2
    a = cv2.resize(icon[..., 3], (ICON_PX, ICON_PX), interpolation=cv2.INTER_AREA).astype(np.float32) / 255
    a = cv2.GaussianBlur(a, (0, 0), 6)
    ix, iy = int(round((CARD_W - ICON_PX) / 2)), ICON_TOP
    foil[iy:iy + ICON_PX, ix:ix + ICON_PX] -= (1 - C.IRID_ON_ICON) * a
    # no foil on the plate (its notched ends keep a little, harmlessly)
    foil[y0 + PLATE_INSET:y1 - PLATE_INSET, x0 + PLATE_INSET:x1 - PLATE_INSET] = 0.0
    out[..., 3] = np.clip(foil * 255 + 0.5, 0, 255).astype(np.uint8)
    return out


@lru_cache(maxsize=1)
def make_back() -> np.ndarray:
    """The fixed card back (prototype card_back_img); foil weight 255 everywhere."""
    from PySide6.QtCore import QPointF, QRectF, Qt
    from PySide6.QtGui import QPainter, QPainterPath, QPolygonF

    yy, xx = np.mgrid[0:CARD_H, 0:CARD_W].astype(np.float32)
    yy /= CARD_H
    xx /= CARD_W
    r = np.sqrt((xx - 0.5) ** 2 + ((yy - 0.5) * 1.3) ** 2)
    bg = np.array([0.10, 0.08, 0.32], np.float32) + np.array([0.12, 0.065, 0.31], np.float32) * np.exp(-r * r / 0.08)[..., None]
    diam = (np.abs(((xx * 14) % 1) - 0.5) + np.abs(((yy * 20) % 1) - 0.5)) < 0.12
    bg = bg + diam[..., None] * 0.06
    img = _to_qimage((np.clip(bg, 0, 1) * 255).astype(np.uint8))

    gold = QPainterPath()
    gold.addPath(_frame_path(0, 70, 26, 50))
    line = QPainterPath()
    line.setFillRule(Qt.FillRule.OddEvenFill)
    line.addRoundedRect(QRectF(51, 51, CARD_W - 102, CARD_H - 102), 37, 37)
    line.addRoundedRect(QRectF(57, 57, CARD_W - 114, CARD_H - 114), 31, 31)
    gold.addPath(line)
    cx, cy = CARD_W / 2, CARD_H / 2
    for r_out, w in ((170, 10), (140, 4)):
        ring = QPainterPath()
        ring.setFillRule(Qt.FillRule.OddEvenFill)
        ring.addEllipse(QPointF(cx, cy), r_out, r_out)
        ring.addEllipse(QPointF(cx, cy), r_out - w, r_out - w)
        gold.addPath(ring)
    pts = []
    for k in range(8):
        a = k * math.pi / 4 - math.pi / 2
        rr = 125 if k % 2 == 0 else 32
        pts.append(QPointF(cx + rr * math.cos(a), cy + rr * math.sin(a)))
    star = QPainterPath()
    star.addPolygon(QPolygonF(pts))
    star.closeSubpath()
    gold.addPath(star)

    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(_gold_brush(0, CARD_H))
    p.drawPath(gold)
    _ornaments(p, back=True)
    p.end()
    out = _from_qimage(img)
    out[..., 3] = 255
    return out
