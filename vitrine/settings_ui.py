"""Settings window: every control takes effect as soon as it changes.

Style, effect strength, dwell time, size, frame rate, file names, start
with Windows, and a preview that plays the chosen style once on Vitrine's own
icon (on a sample document once a file name setting is touched, so the name shows).
"""
from __future__ import annotations

import logging
import time

import numpy as np

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QImage, QPainter, QPen, QPolygonF, QRadialGradient
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QGridLayout, QHBoxLayout, QLabel, QScrollArea,
                               QMessageBox, QPushButton, QRadioButton, QSlider, QVBoxLayout, QWidget)

from . import autostart as A
from . import brand, icons
from . import config as C
from .desktop import Rect
from .overlay import ICON_OF_RECT, ICON_TOP_PAD, OBJ_ABOVE_ICON, SIZE_SCALE, STAGE_DOWN, STAGE_HALF_W, STAGE_UP, stage_geometry
from .i18n import style_label, tr
from .style_gallery import StyleGallery

log = logging.getLogger(__name__)

SIZE_LABELS = {"small": "小", "medium": "中", "large": "大"}
NAME_SIZE_LABELS = {"small": "小", "medium": "标准", "large": "大"}
NAME_PLATE_LABELS = {"auto": "自动", "plate": "始终加底板"}
LANGUAGE_LABELS = {"": "跟随系统", "zh": "中文", "en": "English"}   # the names stay in their own language
SAMPLE_DOC_NAME = "季度报告 终稿.docx"     # long enough to show two lines and eliding (translated)


def sample_document_rgba(n: int = 256) -> np.ndarray:
    """A plain document icon (white page, folded corner, a few faint lines), straight RGBA."""
    img = QImage(n, n, QImage.Format.Format_RGBA8888)
    img.fill(Qt.GlobalColor.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    x0, y0, x1, y1, fold = n * 0.16, n * 0.06, n * 0.84, n * 0.94, n * 0.18
    page = QPolygonF([QPointF(x0, y0), QPointF(x1 - fold, y0), QPointF(x1, y0 + fold),
                      QPointF(x1, y1), QPointF(x0, y1)])
    p.setPen(QPen(QColor(176, 182, 196), n * 0.012))
    p.setBrush(QColor(250, 251, 253))
    p.drawPolygon(page)
    p.setBrush(QColor(222, 226, 236))
    p.drawPolygon(QPolygonF([QPointF(x1 - fold, y0), QPointF(x1 - fold, y0 + fold), QPointF(x1, y0 + fold)]))
    p.setPen(QPen(QColor(205, 211, 224), n * 0.012))
    for k in range(3):
        y = y1 - n * (0.10 + 0.06 * k)
        p.drawLine(QPointF(x0 + n * 0.08, y), QPointF(x1 - n * (0.08 + 0.10 * (k == 0)), y))
    p.end()
    ptr = img.constBits()
    raw = np.frombuffer(ptr, np.uint8, img.sizeInBytes()).reshape(n, img.bytesPerLine() // 4, 4)
    return raw[:, :n].copy()
PREVIEW_SIZE = (340, 310)       # logical px
PREVIEW_HOLD_S = 5.0            # how long the preview shows before it retracts (holo glitch at 3.6 s)


THEME = """
QWidget#panel { background: #f5f6fb; }
QWidget#controls { background: white; border: 1px solid #dedfec; border-radius: 14px; }
QLabel, QPushButton, QCheckBox, QRadioButton {
    font: 14px "Microsoft YaHei UI"; color: #232741;
}
QLabel#brand { font: 700 23px "Segoe UI"; letter-spacing: 0.4px; }
QLabel#section { font-size: 16px; font-weight: 600; }
QLabel#muted { color: #606882; font-size: 13px; }
QLabel#unavailable { background: #202338; color: #cbd1ee; border-radius: 14px; }
QPushButton { background: white; border: 1px solid #dce0ed; border-radius: 10px; padding: 6px 12px; }
QPushButton#tile { text-align: left; font-weight: 600; }
QPushButton#tile:hover { border-color: #a49adf; background: #faf9ff; }
QPushButton#tile:checked { background: #e9e5ff; color: #4935ad; border: 2px solid #7254dc; padding: 5px 11px; }
QPushButton#link { color: #533bb1; background: #ece9fc; border-color: transparent; }
QPushButton#link:hover { background: #e1dcfc; }
QPushButton#primary { background: #6346cb; color: white; border-color: transparent; }
QPushButton#primary:hover { background: #5137b3; }
QPushButton#primary:disabled { background: #82869a; }
QPushButton:focus { border-color: #4935ad; }
QSlider::groove:horizontal { background: #e3e4ef; height: 5px; border-radius: 2px; }
QSlider::sub-page:horizontal { background: #7459df; border-radius: 2px; }
QSlider::handle:horizontal { background: #684bd5; border: 2px solid white; width: 14px; margin: -6px 0; border-radius: 8px; }
QSlider { min-height: 24px; }
QRadioButton, QCheckBox { spacing: 6px; }
"""


def preview_geometry(w: int, h: int, size: str = "medium"):
    """A stage that fits a w x h (physical px) box, popping from an icon near its bottom."""
    u = min(w / (2 * STAGE_HALF_W), h / (STAGE_UP + STAGE_DOWN))
    u *= SIZE_SCALE[size] / max(SIZE_SCALE.values())
    ocx, ocy = w / 2, STAGE_UP * u + (h - (STAGE_UP + STAGE_DOWN) * u) / 2
    icy = ocy + OBJ_ABOVE_ICON * u
    item_h = u / ICON_OF_RECT
    top = icy - u * (ICON_TOP_PAD + 0.5)
    item = Rect(round(ocx - item_h * 0.5), round(top), round(ocx + item_h * 0.5), round(top + item_h))
    return stage_geometry(item, Rect(0, 0, w, h), "medium")


class PreviewView(QWidget):
    """Plays one show (pop -> hold -> retract) of a style, using the stage's GL context."""

    def __init__(self, stage, parent=None) -> None:
        super().__init__(parent)
        self.stage = stage
        self.setFixedSize(*PREVIEW_SIZE)
        self._scenes: dict[str, tuple] = {}
        self._asset = None
        self._doc = None
        self.sample = "brand"     # "brand": Vitrine's icon; "doc": a named document (file name settings)
        self._icon = brand.draw_icon(128)
        self.timeline = None
        self.style = ""
        self.preview_size = "medium"
        self.image: QImage | None = None
        self.geo = None
        self._t0 = 0.0
        self.fx = 1.0
        self.timer = QTimer(self)
        self.timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.timer.timeout.connect(self._tick)
        self.frames = 0

    @property
    def playing(self) -> bool:
        return self.timeline is not None

    def asset(self):
        if self.sample == "doc":
            if self._doc is None or self._doc.name != tr(SAMPLE_DOC_NAME):
                doc = icons.process_icon(icons.icon_from_rgba(sample_document_rgba(256)), tr(SAMPLE_DOC_NAME))
                doc.category, doc.generic = "document", True
                self._doc = doc
            return self._doc
        if self._asset is None:
            self._asset = icons.process_icon(icons.icon_from_rgba(brand.icon_rgba(256)), "Vitrine")
        return self._asset

    def play(self, style: str, fx: float, fps: int) -> None:
        from .stage import make_style, prepare_show
        if style not in self._scenes:
            self._scenes[style] = make_style(style, self.stage.glw)
        scene, tl_cls = self._scenes[style]
        timeline = prepare_show(style, scene, tl_cls, self.asset())
        self.set_size(self.preview_size)
        self.style, self.fx = style, fx
        self.timeline = timeline
        self._t0 = time.monotonic()
        self.timeline.start(self._t0)
        self.frames = 0
        self.timer.setInterval(max(1, round(1000 / fps)))
        self.timer.start()
        self._render(self._t0)

    def stop(self) -> None:
        self.timer.stop()
        self.timeline = None
        self.image = None
        self.update()

    def set_size(self, size: str) -> None:
        from .stage import scene_geometry
        self.preview_size = size
        dpr = self.devicePixelRatioF() or 1.0
        self.geo = preview_geometry(round(self.width() * dpr), round(self.height() * dpr), size)
        self.scene_geo = scene_geometry(self.geo)
        self.update()

    def set_fx(self, fx: float) -> None:
        self.fx = fx

    def _tick(self) -> None:
        now = time.monotonic()
        tl = self.timeline
        if tl is None:
            self.timer.stop()
            return
        if not tl.retracting and now - self._t0 > PREVIEW_HOLD_S:
            tl.retract(now)
        if tl.done(now):
            self.stop()
            return
        self._render(now)

    def _render(self, now: float) -> None:
        scene, _ = self._scenes[self.style]
        frame = self.timeline.frame(now, self.fx)
        img = scene.render(frame, self.scene_geo, self.fx, backdrop=1.0)
        img.setDevicePixelRatio(self.devicePixelRatioF() or 1.0)
        self.image = img
        self.frames += 1
        self.update()

    def paintEvent(self, _ev) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        r = QRectF(self.rect())
        g = QRadialGradient(r.center(), max(r.width(), r.height()) * 0.75)
        g.setColorAt(0, QColor(46, 52, 78))
        g.setColorAt(1, QColor(16, 18, 30))
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(g)
        p.drawRoundedRect(r, 15, 15)
        dpr = self.devicePixelRatioF() or 1.0
        if self.image is None:
            geo = self.geo or preview_geometry(round(self.width() * dpr), round(self.height() * dpr))
            cx, cy = geo.icon_center
            s = geo.u / dpr
            p.drawImage(QRectF(cx / dpr - s / 2, cy / dpr - s / 2, s, s), self._icon)
        else:
            w = self.geo.window
            p.drawImage(QPointF(w.left / dpr, w.top / dpr), self.image)
        p.end()

    def close_scenes(self) -> None:
        self.stop()
        for scene, _ in self._scenes.values():
            scene.close()
        self._scenes.clear()


class SettingsWindow(QWidget):
    def __init__(self, controller, stage=None, autostart_mod=A) -> None:
        super().__init__()
        self.ctl = controller
        self.autostart = autostart_mod
        self._texts: list[tuple[QWidget, str]] = []    # (widget, Chinese source text) for retranslate
        self.setWindowIcon(brand.app_icon())

        self._last_cfg = controller.cfg
        self.gallery = StyleGallery(controller, self.play_preview)
        self.fx_slider, self.fx_label = self._slider(0, 100, 5)
        self.fx_slider.valueChanged.connect(self._fx_changed)

        self.dwell_slider, self.dwell_label = self._slider(C.DWELL_MIN // 100, C.DWELL_MAX // 100, 1)
        self.dwell_slider.valueChanged.connect(self._dwell_changed)

        self.size_group, size_row = self._radios({k: SIZE_LABELS[k] for k in C.SIZES})
        self.size_group.idClicked.connect(lambda i: self.ctl.update(for_style=self._editing_style, size=C.SIZES[i]))

        self.fps_group, fps_row = self._radios({str(f): f"{f} fps" for f in C.FPS_CHOICES})
        self.fps_group.idClicked.connect(lambda i: self.ctl.update(fps=C.FPS_CHOICES[i]))

        self.name_box = self._t(QCheckBox(), "在图标上显示文件名")
        self.name_box.toggled.connect(lambda on: self.ctl.update(name_show=on))
        self.name_size_group, name_size_row = self._radios(NAME_SIZE_LABELS)
        self.name_size_group.idClicked.connect(lambda i: self.ctl.update(name_size=C.SIZES[i]))
        self.name_plate_group, name_plate_row = self._radios(NAME_PLATE_LABELS)
        self.name_plate_group.idClicked.connect(lambda i: self.ctl.update(name_plate=i == 1))
        self.name_rows = (name_size_row, name_plate_row)

        self.language_group, language_row = self._radios(LANGUAGE_LABELS)
        self.language_group.idClicked.connect(
            lambda i: self.ctl.update(language=tuple(LANGUAGE_LABELS)[i]))

        self.autostart_box = self._t(QCheckBox(), "登录 Windows 后自动运行")
        self.autostart_box.toggled.connect(self._autostart_toggled)

        self.preview = PreviewView(stage) if stage is not None else None
        self.preview_button = QPushButton()
        self.preview_button.setObjectName("primary")
        self.preview_button.clicked.connect(self.play_preview)
        self.preview_title = QLabel()
        self.preview_title.setObjectName("section")
        self.unavailable = self._t(QLabel(), "当前模式不支持 3D 预览")
        self.unavailable.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.unavailable.setObjectName("unavailable")
        self.unavailable.setFixedSize(*PREVIEW_SIZE)
        self.unavailable.setVisible(self.preview is None)
        if self.preview is None:
            self.preview_button.setEnabled(False)

        self.setObjectName("settings")
        self.setStyleSheet(THEME)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        outer.addWidget(scroll)
        panel = QWidget()
        panel.setObjectName("panel")
        lay = QVBoxLayout(panel)
        lay.setContentsMargins(24, 18, 24, 18)
        lay.setSpacing(14)
        header = QHBoxLayout()
        mark = QLabel()
        mark.setPixmap(brand.app_icon().pixmap(32, 32))
        header.addWidget(mark)
        title = QLabel("Vitrine")
        title.setObjectName("brand")
        header.addWidget(title)
        header.addStretch()
        self.note = self._t(QLabel(), "设置自动保存")
        self.note.setObjectName("muted")
        header.addWidget(self.note)
        lay.addLayout(header)
        row = QHBoxLayout()
        row.setSpacing(24)
        row.addWidget(self.gallery, 1)
        preview_col = QVBoxLayout()
        preview_col.setSpacing(10)
        tools = QHBoxLayout()
        tools.addWidget(self.preview_title)
        tools.addStretch()
        tools.addWidget(self.preview_button)
        preview_col.addLayout(tools)
        if self.preview is not None:
            preview_col.addWidget(self.preview)
        preview_col.addWidget(self.unavailable)
        row.addLayout(preview_col)
        lay.addLayout(row)

        controls = QWidget()
        controls.setObjectName("controls")
        grid = QGridLayout(controls)
        grid.setContentsMargins(18, 12, 18, 12)
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(9)
        self.style_heading = QLabel()
        self.style_heading.setObjectName("section")
        general = self._t(QLabel(), "全局设置")
        general.setObjectName("section")
        grid.addWidget(self.style_heading, 0, 0, 1, 2)
        grid.addWidget(general, 0, 3, 1, 2)
        for i, (label, field) in enumerate((
            ("效果强度", self._pair(self.fx_slider, self.fx_label)),
            ("停留时间", self._pair(self.dwell_slider, self.dwell_label)),
            ("展示大小", size_row), ("帧率", fps_row),
        )):
            col = (i%2)*3
            grid.addWidget(self._t(QLabel(), label), 1 + i//2, col)
            grid.addWidget(field, 1 + i//2, col+1)
            grid.setColumnStretch(col+1, 1)
        grid.setColumnMinimumWidth(2, 14)
        grid.addWidget(self.autostart_box, 3, 3, 1, 2)
        names = self._t(QLabel(), "文件名 · 全局")
        names.setObjectName("section")
        grid.addWidget(names, 4, 0, 1, 2)
        grid.addWidget(self.name_box, 5, 0, 1, 2)
        grid.addWidget(self._t(QLabel(), "字号"), 5, 3)
        grid.addWidget(name_size_row, 5, 4)
        grid.addWidget(self._t(QLabel(), "可读性"), 6, 0)
        grid.addWidget(name_plate_row, 6, 1)
        grid.addWidget(QLabel("语言 · Language"), 6, 3)       # findable in either language
        grid.addWidget(language_row, 6, 4)
        lay.addWidget(controls)
        lay.addStretch()
        for button in panel.findChildren(QPushButton):
            button.setCursor(Qt.CursorShape.PointingHandCursor)
        scroll.setWidget(panel)
        controller.changed.connect(self.sync)
        self.sync(controller.cfg)
        self.sync_autostart()
        # Keep all controls reachable on small or high-scaling displays.
        area = self.screen().availableGeometry()
        self.resize(min(panel.sizeHint().width()+20, area.width()-32),
                    min(panel.sizeHint().height()+8, area.height()-64))

    # ------------------------------------------------------------ building
    @staticmethod
    def _slider(lo: int, hi: int, step: int):
        s = QSlider(Qt.Orientation.Horizontal)
        s.setRange(lo, hi)
        s.setSingleStep(step)
        s.setPageStep(step * 2)
        lab = QLabel()
        lab.setMinimumWidth(48)
        lab.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        return s, lab

    @staticmethod
    def _pair(a: QWidget, b: QWidget) -> QWidget:
        w = QWidget()
        h = QHBoxLayout(w)
        h.setContentsMargins(0, 0, 0, 0)
        h.addWidget(a, 1)
        h.addWidget(b)
        return w

    def _t(self, widget, text: str):
        """Show `text` (Chinese source) in the current language, and again after a switch."""
        self._texts.append((widget, text))
        widget.setText(tr(text))
        return widget

    def _radios(self, labels: dict[str, str]):
        group = QButtonGroup()
        w = QWidget()
        h = QHBoxLayout(w)
        h.setContentsMargins(0, 0, 0, 0)
        for i, text in enumerate(labels.values()):
            b = self._t(QRadioButton(), text)
            group.addButton(b, i)
            h.addWidget(b)
        h.addStretch(1)
        w._group = group      # keep it alive with the row
        return group, w

    # ------------------------------------------------------------ events
    def _fx_changed(self, v: int) -> None:
        self.fx_label.setText(f"{v}%")
        self.ctl.update(for_style=self._editing_style, fx=v)

    def _dwell_changed(self, v: int) -> None:
        self.dwell_label.setText(tr("{s:.1f} 秒", s=v / 10))
        self.ctl.update(dwell_ms=v * 100)

    def _autostart_toggled(self, on: bool) -> None:
        try:
            self.autostart.set_enabled(on)
        except OSError as ex:
            log.exception("autostart change failed")
            QMessageBox.warning(self, "Vitrine", tr("开机自启设置失败：{ex}", ex=ex))
        self.sync_autostart()

    def _sync_display(self, style: str) -> None:
        self._editing_style = style
        self.style_heading.setText(tr("{style} · 独立设置", style=style_label(style)))
        doc = self.preview is not None and self.preview.sample == "doc"
        self.preview_title.setText(tr("预览 · {style}", style=style_label(style)) + (tr(" · 文件名示例") if doc else ""))
        fx, size = self.ctl.cfg.display_for(style)
        self.fx_slider.blockSignals(True)
        self.fx_slider.setValue(fx)
        self.fx_slider.blockSignals(False)
        self.fx_label.setText(f"{fx}%")
        self.size_group.button(C.SIZES.index(size)).setChecked(True)
        if self.preview is not None:
            self.preview.set_fx(fx / 100)
            if self.preview.preview_size != size or self.preview.geo is None:
                self.preview.set_size(size)

    def play_preview(self) -> None:
        if self.preview is not None:
            self._play(self.ctl.pick_style(after=getattr(self, "_last_preview", "")))

    def _play(self, style: str) -> None:
        self._last_preview = style
        self._sync_display(style)
        try:
            self.preview.play(style, self.preview.fx, self.ctl.cfg.fps)
        except Exception:
            log.exception("preview failed")
            self.disable_preview()

    def sync(self, cfg: C.Config) -> None:
        old, self._last_cfg = self._last_cfg, cfg
        self.gallery.sync(cfg)
        self.dwell_slider.blockSignals(True)
        self.dwell_slider.setValue(cfg.dwell_ms // 100)
        self.dwell_slider.blockSignals(False)
        self.dwell_label.setText(tr("{s:.1f} 秒", s=cfg.dwell_ms / 1000))
        self.fps_group.button(C.FPS_CHOICES.index(cfg.fps)).setChecked(True)
        self.name_box.blockSignals(True)
        self.name_box.setChecked(cfg.name_show)
        self.name_box.blockSignals(False)
        self.name_size_group.button(C.SIZES.index(cfg.name_size)).setChecked(True)
        self.name_plate_group.button(int(cfg.name_plate)).setChecked(True)
        for row in self.name_rows:
            row.setEnabled(cfg.name_show)
        names_changed = (old.name_show, old.name_size, old.name_plate) != \
                        (cfg.name_show, cfg.name_size, cfg.name_plate)
        self.preview_button.setText(tr("换一个") if cfg.style == "random" and len(cfg.random_pool) > 1 else tr("重新预览"))
        self.language_group.button(tuple(LANGUAGE_LABELS).index(cfg.language)).setChecked(True)
        if old.language != cfg.language or self.windowTitle() != tr("Vitrine 设置"):
            self.retranslate()
        if self.preview is not None and old.fps != cfg.fps:
            self.preview.timer.setInterval(max(1, round(1000 / cfg.fps)))

        style = cfg.style
        if style == "random":
            style = getattr(self, "_last_preview", "")
            if style not in cfg.random_pool:
                style = cfg.random_pool[0]
        visible = self.preview is not None and self.isVisible()
        if visible and names_changed:
            self.preview.sample = "doc"       # a named document, so the change is visible
            if old.style != cfg.style:
                self.play_preview()
            else:
                self._play(style)
        elif visible and (old.style != cfg.style or style != getattr(self, "_last_preview", "")):
            self.play_preview()
        elif visible and not self.preview.playing and old.display_for(style) != cfg.display_for(style):
            self._play(style)
        else:
            self._sync_display(style)

    def retranslate(self) -> None:
        """Every fixed text in the current language (the changing ones are set in sync)."""
        self.setWindowTitle(tr("Vitrine 设置"))
        for widget, text in self._texts:
            widget.setText(tr(text))

    def sync_autostart(self) -> None:
        self.autostart_box.blockSignals(True)
        self.autostart_box.setChecked(self.autostart.is_enabled())
        self.autostart_box.blockSignals(False)

    def open(self) -> None:
        self.sync(self.ctl.cfg)
        self.sync_autostart()
        self.show()
        self.setWindowState(self.windowState() & ~Qt.WindowState.WindowMinimized)
        self.raise_()
        self.activateWindow()
        self.play_preview()

    def closeEvent(self, ev) -> None:      # closing only hides; Vitrine keeps running
        if self.preview is not None:
            self.preview.stop()
            self.preview.sample = "brand"
        if self.gallery.editing:
            self.gallery.toggle_edit()
        ev.ignore()
        self.hide()

    def disable_preview(self) -> None:
        """The 3D stage is gone (S8 fallback): no more previews."""
        if self.preview is not None:
            self.preview.close_scenes()
            self.preview.hide()
            self.preview = None
        self.preview_button.setEnabled(False)
        self.unavailable.show()

    def shutdown(self) -> None:
        if self.preview is not None:
            self.preview.close_scenes()
