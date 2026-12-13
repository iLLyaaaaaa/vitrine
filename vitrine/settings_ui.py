"""Settings window: every control takes effect as soon as it changes.

Style, effect strength, dwell time, size, frame rate, start with Windows,
and a preview that plays the chosen style once on Vitrine's own icon.
"""
from __future__ import annotations

import logging
import time

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QImage, QPainter, QRadialGradient
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QFormLayout, QHBoxLayout, QLabel,
                               QMessageBox, QPushButton, QRadioButton, QSlider, QVBoxLayout, QWidget)

from . import autostart as A
from . import brand, icons
from . import config as C
from .desktop import Rect
from .overlay import ICON_OF_RECT, ICON_TOP_PAD, OBJ_ABOVE_ICON, STAGE_DOWN, STAGE_HALF_W, STAGE_UP, stage_geometry
from .tray import STYLE_LABELS

log = logging.getLogger(__name__)

SIZE_LABELS = {"small": "小", "medium": "中", "large": "大"}
PREVIEW_SIZE = (340, 310)       # logical px
PREVIEW_HOLD_S = 5.0            # how long the preview shows before it retracts (holo glitch at 3.6 s)


def preview_geometry(w: int, h: int):
    """A stage that fits a w x h (physical px) box, popping from an icon near its bottom."""
    u = min(w / (2 * STAGE_HALF_W), h / (STAGE_UP + STAGE_DOWN))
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
        self._icon = brand.draw_icon(128)
        self.timeline = None
        self.style = ""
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
        if self._asset is None:
            self._asset = icons.process_icon(icons.icon_from_rgba(brand.icon_rgba(256)), "Vitrine")
        return self._asset

    def play(self, style: str, fx: float, fps: int) -> None:
        from .stage import make_style, prepare_show, scene_geometry
        if style not in self._scenes:
            self._scenes[style] = make_style(style, self.stage.glw)
        scene, tl_cls = self._scenes[style]
        timeline = prepare_show(style, scene, tl_cls, self.asset())
        dpr = self.devicePixelRatioF() or 1.0
        self.geo = preview_geometry(round(self.width() * dpr), round(self.height() * dpr))
        self.scene_geo = scene_geometry(self.geo)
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
        p.fillRect(r, g)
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
        self.setWindowTitle("Vitrine 设置")
        self.setWindowIcon(brand.app_icon())

        form = QFormLayout()
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)

        self.style_box = QComboBox()
        for key in C.STYLE_CHOICES:
            self.style_box.addItem(STYLE_LABELS[key], key)
        self.style_box.currentIndexChanged.connect(
            lambda i: self.ctl.update(style=self.style_box.itemData(i)))
        form.addRow("风格", self.style_box)

        self.fx_slider, self.fx_label = self._slider(0, 100, 5)
        self.fx_slider.valueChanged.connect(self._fx_changed)
        form.addRow("效果强度", self._pair(self.fx_slider, self.fx_label))

        self.dwell_slider, self.dwell_label = self._slider(C.DWELL_MIN // 100, C.DWELL_MAX // 100, 1)
        self.dwell_slider.valueChanged.connect(self._dwell_changed)
        form.addRow("停留时间", self._pair(self.dwell_slider, self.dwell_label))

        self.size_group, size_row = self._radios({k: SIZE_LABELS[k] for k in C.SIZES})
        self.size_group.idClicked.connect(lambda i: self.ctl.update(size=C.SIZES[i]))
        form.addRow("大小", size_row)

        self.fps_group, fps_row = self._radios({str(f): f"{f} fps" for f in C.FPS_CHOICES})
        self.fps_group.idClicked.connect(lambda i: self.ctl.update(fps=C.FPS_CHOICES[i]))
        form.addRow("帧率", fps_row)

        self.autostart_box = QCheckBox("登录 Windows 后自动运行")
        self.autostart_box.toggled.connect(self._autostart_toggled)
        form.addRow("开机自启", self.autostart_box)

        self.preview = PreviewView(stage) if stage is not None else None
        self.preview_button = QPushButton("预览")
        self.preview_button.clicked.connect(self.play_preview)
        if self.preview is None:
            self.preview_button.setEnabled(False)
            self.preview_button.setToolTip("3D 渲染不可用（调试模式或 GL 初始化失败）")

        lay = QVBoxLayout(self)
        lay.addLayout(form)
        if self.preview is not None:
            lay.addWidget(self.preview, 0, Qt.AlignmentFlag.AlignHCenter)
        lay.addWidget(self.preview_button)
        self.note = QLabel("改动立即生效，并自动保存。")
        self.note.setStyleSheet("color: gray")
        lay.addWidget(self.note)

        controller.changed.connect(self.sync)
        self.sync(controller.cfg)
        self.sync_autostart()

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

    @staticmethod
    def _radios(labels: dict[str, str]):
        group = QButtonGroup()
        w = QWidget()
        h = QHBoxLayout(w)
        h.setContentsMargins(0, 0, 0, 0)
        for i, text in enumerate(labels.values()):
            b = QRadioButton(text)
            group.addButton(b, i)
            h.addWidget(b)
        h.addStretch(1)
        w._group = group      # keep it alive with the row
        return group, w

    # ------------------------------------------------------------ events
    def _fx_changed(self, v: int) -> None:
        self.fx_label.setText(f"{v}%")
        self.ctl.update(fx=v)
        if self.preview is not None:
            self.preview.set_fx(v / 100)

    def _dwell_changed(self, v: int) -> None:
        self.dwell_label.setText(f"{v / 10:.1f} 秒")
        self.ctl.update(dwell_ms=v * 100)

    def _autostart_toggled(self, on: bool) -> None:
        try:
            self.autostart.set_enabled(on)
        except OSError as ex:
            log.exception("autostart change failed")
            QMessageBox.warning(self, "Vitrine", f"开机自启设置失败：{ex}")
        self.sync_autostart()

    def play_preview(self) -> None:
        if self.preview is None:
            return
        cfg = self.ctl.cfg
        style = self.ctl.pick_style(after=getattr(self, "_last_preview", ""))
        self._last_preview = style
        try:
            self.preview.play(style, cfg.fx / 100, cfg.fps)
        except Exception:
            log.exception("preview failed")
            self.disable_preview()
            return
        self.preview_button.setText(f"预览（{STYLE_LABELS[style]}）" if cfg.style == "random" else "预览")

    def sync(self, cfg: C.Config) -> None:
        widgets = (self.style_box, self.fx_slider, self.dwell_slider)
        for w in widgets:
            w.blockSignals(True)
        self.style_box.setCurrentIndex(C.STYLE_CHOICES.index(cfg.style))
        self.fx_slider.setValue(cfg.fx)
        self.fx_label.setText(f"{cfg.fx}%")
        self.dwell_slider.setValue(cfg.dwell_ms // 100)
        self.dwell_label.setText(f"{cfg.dwell_ms / 1000:.1f} 秒")
        self.size_group.button(C.SIZES.index(cfg.size)).setChecked(True)
        self.fps_group.button(C.FPS_CHOICES.index(cfg.fps)).setChecked(True)
        for w in widgets:
            w.blockSignals(False)
        if self.preview is not None:
            self.preview.set_fx(cfg.fx / 100)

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

    def closeEvent(self, ev) -> None:      # closing only hides; Vitrine keeps running
        if self.preview is not None:
            self.preview.stop()
        ev.ignore()
        self.hide()

    def disable_preview(self) -> None:
        """The 3D stage is gone (S8 fallback): no more previews."""
        if self.preview is not None:
            self.preview.close_scenes()
            self.preview.hide()
            self.preview = None
        self.preview_button.setEnabled(False)
        self.preview_button.setToolTip("3D 渲染不可用（调试模式或 GL 初始化失败）")

    def shutdown(self) -> None:
        if self.preview is not None:
            self.preview.close_scenes()
