"""Vitrine's own picture, drawn with QPainter (no image files to ship).

A rounded tile, violet to cyan, with a faceted white gem. Used for the tray
icon (grey while paused), the settings window and the settings preview.
"""
from __future__ import annotations

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QImage, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap, QPolygonF


def draw_icon(n: int = 256, grey: bool = False) -> QImage:
    img = QImage(n, n, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(Qt.GlobalColor.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    m = n * 0.06
    tile = QRectF(m, m, n - 2 * m, n - 2 * m)
    g = QLinearGradient(tile.topLeft(), tile.bottomRight())
    if grey:
        g.setColorAt(0, QColor(150, 150, 158))
        g.setColorAt(1, QColor(88, 90, 98))
    else:
        g.setColorAt(0, QColor(124, 70, 230))
        g.setColorAt(1, QColor(24, 190, 220))
    path = QPainterPath()
    path.addRoundedRect(tile, n * 0.22, n * 0.22)
    p.fillPath(path, g)

    # the gem: crown on top, pavilion to a point below
    cx, top, mid, bot = n / 2, n * 0.27, n * 0.42, n * 0.78
    w1, w2 = n * 0.17, n * 0.31
    crown = QPolygonF([QPointF(cx - w1, top), QPointF(cx + w1, top), QPointF(cx + w2, mid), QPointF(cx - w2, mid)])
    pav = QPolygonF([QPointF(cx - w2, mid), QPointF(cx + w2, mid), QPointF(cx, bot)])
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(255, 255, 255, 245))
    p.drawPolygon(crown)
    p.setBrush(QColor(255, 255, 255, 205))
    p.drawPolygon(pav)
    pen = QPen(QColor(60, 40, 120, 110) if not grey else QColor(70, 70, 76, 110), max(1.0, n * 0.012))
    p.setPen(pen)
    for a, b in (((cx - w1 * 0.35, top), (cx - w2 * 0.45, mid)), ((cx + w1 * 0.35, top), (cx + w2 * 0.45, mid)),
                 ((cx - w2 * 0.45, mid), (cx, bot)), ((cx + w2 * 0.45, mid), (cx, bot)),
                 ((cx - w2, mid), (cx + w2, mid))):
        p.drawLine(QPointF(*a), QPointF(*b))
    p.end()
    return img


def app_icon(grey: bool = False) -> QIcon:
    icon = QIcon()
    for n in (16, 20, 24, 32, 40, 48, 64, 256):
        icon.addPixmap(QPixmap.fromImage(draw_icon(n, grey)))
    return icon


def icon_rgba(n: int = 256) -> np.ndarray:
    """Straight-alpha RGBA (n, n, 4) uint8, for the icon pipeline."""
    img = draw_icon(n).convertToFormat(QImage.Format.Format_RGBA8888)
    arr = np.frombuffer(img.constBits(), np.uint8, img.sizeInBytes()).reshape(n, img.bytesPerLine() // 4, 4)
    return arr[:, :n].copy()
