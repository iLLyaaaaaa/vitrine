"""Card faces for the card draw style (plan 3.4, prototype styles.py).

Front: purple radial background with soft rays, gold frame with a thin inner
line, a warm glow behind the item's icon, the icon, a gold ribbon with the
item's desktop name (shrunk, then elided in the middle when long), "SSR".
Back: one fixed pattern (dark violet, diamond grid, gold frame, rings and an
eight-point star), made once.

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
RIBBON = (60, 600, CARD_W - 60, 690)      # x0, y0, x1, y1
RIBBON_NOTCH = 25
NAME_MAX_PX, NAME_MIN_PX = 56, 42          # font size range on the ribbon (42: ~12 px on screen at 150 %)
NAME_PAD = 12                              # keep the text this far inside the notches
NAME_INK = (70, 30, 10)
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


def fit_name(name: str, room: float) -> tuple[str, int]:
    """(text, font px) for the ribbon: the largest size NAME_MAX_PX..NAME_MIN_PX
    at which the whole name fits in `room` px, else NAME_MIN_PX elided in the
    middle (the end, with any extension, is kept)."""
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QFontMetricsF
    name = " ".join(name.split()) or "?"
    for px in range(NAME_MAX_PX, NAME_MIN_PX - 1, -2):
        if QFontMetricsF(name_font(px)).horizontalAdvance(name) <= room:
            return name, px
    fm = QFontMetricsF(name_font(NAME_MIN_PX))
    return fm.elidedText(name, Qt.TextElideMode.ElideMiddle, room), NAME_MIN_PX


def ribbon_room() -> float:
    x0, _, x1, _ = RIBBON
    return (x1 - x0) - 2 * (RIBBON_NOTCH + NAME_PAD)


def make_front(icon_rgba: np.ndarray, name: str) -> np.ndarray:
    """Card front for an icon (straight RGBA, any square size) and its name."""
    from PySide6.QtCore import QPointF, QRectF, Qt
    from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath, QPen, QPolygonF, QRadialGradient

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
    # ribbon with the name
    x0, y0, x1, y1 = RIBBON
    ym = (y0 + y1) / 2
    rib = QPolygonF([QPointF(x0, y0), QPointF(x1, y0), QPointF(x1 - RIBBON_NOTCH, ym), QPointF(x1, y1),
                     QPointF(x0, y1), QPointF(x0 + RIBBON_NOTCH, ym)])
    p.setBrush(_gold_brush(y0, y1))
    p.drawPolygon(rib)
    text, px = fit_name(name, ribbon_room())
    f = name_font(px)
    path = QPainterPath()
    from PySide6.QtGui import QFontMetricsF
    fm = QFontMetricsF(f)
    tw = fm.horizontalAdvance(text)
    base = ym - fm.height() / 2 + fm.ascent()
    path.addText(QPointF((CARD_W - tw) / 2, base), f, text)
    p.setBrush(QColor(*NAME_INK))
    p.drawPath(path)
    # SSR badge: dark outline, golden fill (prototype)
    badge = QPainterPath()
    badge.addText(QPointF(62, 62 + QFontMetricsF(name_font(64)).ascent()), name_font(64), "SSR")
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(QColor(90, 40, 10), 6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                  Qt.PenJoinStyle.RoundJoin))
    p.drawPath(badge)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(255, 225, 120))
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
    tx0 = int((CARD_W - tw) / 2) - 8
    foil[y0 + 8:y1 - 8, max(0, tx0):min(CARD_W, int(tx0 + tw) + 16)] = C.IRID_ON_ICON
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
    bg = np.array([0.10, 0.08, 0.32], np.float32) + np.array([0.25, 0.15, 0.5], np.float32) * np.exp(-r * r / 0.08)[..., None]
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
    p.end()
    out = _from_qimage(img)
    out[..., 3] = 255
    return out
