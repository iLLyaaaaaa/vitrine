"""Style selector and random-pool editor. All artwork is drawn locally."""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QIcon, QLinearGradient, QPainter, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import QGridLayout, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from . import config as C
from .i18n import style_label, tr

COLOURS = {
    "gem": ("#7650e4", "#379cf3"), "prism": ("#d8489c", "#9355e8"),
    "orbit": ("#2957b3", "#4999eb"), "magic": ("#8830b6", "#e86b9c"),
    "crystal": ("#176b9d", "#32c1bc"), "card": ("#b96022", "#f4ae42"),
    "holo": ("#20559c", "#20b8d8"), "random": ("#46506e", "#827cac"),
}


def style_icon(key: str) -> QIcon:
    """Scalable marks for the compact gallery, independent of OpenGL."""
    pix = QPixmap(128, 128)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.scale(4, 4)
    g = QLinearGradient(1, 1, 30, 31)
    for i, colour in enumerate(COLOURS[key]):
        g.setColorAt(i, QColor(colour))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(g)
    p.drawRoundedRect(QRectF(0, 0, 32, 32), 9, 9)
    p.setPen(QPen(QColor("white"), 1.5, Qt.PenStyle.SolidLine,
                  Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    p.setBrush(Qt.BrushStyle.NoBrush)

    def path(*points):
        p.drawPolyline(QPolygonF([QPointF(x, y) for x, y in points]))

    if key == "gem":
        path((6, 13), (11, 8), (21, 8), (26, 13), (16, 25), (6, 13), (26, 13))
        path((13, 13), (16, 24), (19, 13), (16, 8), (13, 13))
    elif key == "prism":
        path((6, 23), (16, 7), (26, 23), (6, 23), (16, 17), (26, 23))
        p.drawLine(16, 8, 16, 17)
    elif key == "orbit":
        p.translate(16, 16)
        p.rotate(-32)
        p.drawEllipse(QPointF(), 7, 7)
        p.drawEllipse(QPointF(), 12, 3)
    elif key == "magic":
        p.translate(16, 16)
        p.drawEllipse(QPointF(), 10, 10)
        for _ in range(2):
            p.drawRect(QRectF(-6, -6, 12, 12))
            p.rotate(45)
    elif key == "crystal":
        p.drawEllipse(QPointF(16, 14), 8, 8)
        p.drawArc(QRectF(11, 9, 10, 10), 105*16, 55*16)
        path((11, 21), (9, 25), (23, 25), (21, 21))
    elif key == "card":
        p.drawRoundedRect(QRectF(9, 6, 14, 20), 2, 2)
        path((16, 10), (20, 16), (16, 22), (12, 16), (16, 10))
    elif key == "holo":
        p.drawEllipse(QPointF(16, 24), 9, 2)
        path((8, 14), (16, 6), (24, 14), (16, 22), (8, 14), (24, 14))
    else:
        for _ in range(2):
            path((7, 10), (11, 10), (21, 22), (25, 22))
            path((22, 19), (25, 22), (22, 25))
            p.translate(0, 32)
            p.scale(1, -1)
    p.end()
    return QIcon(pix)


class StyleGallery(QWidget):
    def __init__(self, controller, replay):
        super().__init__()
        self.ctl = controller
        self.replay = replay
        self.editing = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        head = QHBoxLayout()
        self.title = QLabel()
        self.title.setObjectName("section")
        head.addWidget(self.title)
        head.addStretch()
        self.edit = QPushButton()
        self.edit.setObjectName("link")
        self.edit.clicked.connect(self.toggle_edit)
        head.addWidget(self.edit)
        layout.addLayout(head)
        grid = QGridLayout()
        grid.setSpacing(10)
        self.buttons = {}
        for i, key in enumerate(C.STYLE_CHOICES):
            b = QPushButton(style_icon(key), style_label(key))
            b.setIconSize(QSize(32, 32))
            b.setObjectName("tile")
            b.setMinimumSize(182, 56)
            b.setCheckable(True)
            b.clicked.connect(lambda checked, k=key: self.choose(k))
            grid.addWidget(b, i//2, i%2)
            self.buttons[key] = b
        layout.addLayout(grid, 1)
        self.hint = QLabel()
        self.hint.setObjectName("muted")
        layout.addWidget(self.hint)

    def toggle_edit(self):
        self.editing = not self.editing
        self.sync(self.ctl.cfg)

    def choose(self, key):
        cfg = self.ctl.cfg
        if self.editing:
            if key == "random":
                self.ctl.update(random_pool=C.STYLES)
            elif key not in cfg.random_pool:
                self.ctl.update(random_pool=cfg.random_pool + (key,))
            elif len(cfg.random_pool) > 1:
                self.ctl.update(random_pool=tuple(s for s in cfg.random_pool if s != key))
            self.sync(self.ctl.cfg)
        else:
            self.ctl.update(style=key)
            self.sync(self.ctl.cfg)
            if cfg.style == key:
                self.replay()

    def sync(self, cfg):
        n = len(cfg.random_pool)
        self.title.setText(tr("随机池  {n} / {total}", n=n, total=len(C.STYLES)) if self.editing
                           else tr("展示风格"))
        self.edit.setText(tr("完成") if self.editing else tr("编辑随机池 · {n} 种", n=n))
        if self.editing:
            hint = tr("至少保留一种风格。") if n == 1 else tr("勾选参与随机的风格，至少保留一种。")
        elif cfg.style == "random":
            hint = (tr("仅展示{style}。", style=style_label(cfg.random_pool[0])) if n == 1
                    else tr("在 {n} 种风格中随机展示，相邻两次不重复。", n=n))
        else:
            hint = tr("点击卡片切换风格。选择「每次随机」启用随机池。")
        self.hint.setText(hint)
        for key, b in self.buttons.items():
            select_all = self.editing and key == "random"
            checked = key in cfg.random_pool if self.editing else key == cfg.style
            b.setChecked(checked)
            name = tr("全部选中") if select_all else style_label(key)
            b.setText("  " + name + ("  ✓" if checked else ""))
            b.setAccessibleName(name)
            b.setToolTip(tr("至少保留一种风格") if self.editing and checked and n == 1 else "")
