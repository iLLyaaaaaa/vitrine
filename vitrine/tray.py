"""Tray icon and menu: pause/resume, style, settings, quit."""
from __future__ import annotations

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QAction, QActionGroup
from PySide6.QtWidgets import QMenu, QSystemTrayIcon

from . import brand
from . import config as C

STYLE_LABELS = {"gem": "宝石台", "prism": "宝石台·棱彩", "orbit": "星轨", "magic": "魔法阵", "crystal": "水晶球", "card": "抽卡出货", "holo": "全息投影", "random": "每次随机"}


class Tray(QObject):
    settings_requested = Signal()
    quit_requested = Signal()

    def __init__(self, controller) -> None:
        super().__init__()
        self.ctl = controller
        self._icons = (brand.app_icon(), brand.app_icon(grey=True))
        self.icon = QSystemTrayIcon(self._icons[0])
        self.menu = QMenu()

        self.pause_action = self.menu.addAction("暂停")
        self.pause_action.triggered.connect(lambda: self.ctl.set_paused(not self.ctl.paused))

        styles = self.menu.addMenu("风格")
        self.style_group = QActionGroup(self)
        self.style_group.setExclusive(True)
        self.style_actions: dict[str, QAction] = {}
        for key in C.STYLE_CHOICES:
            if key == "random":
                styles.addSeparator()
            act = styles.addAction(STYLE_LABELS[key])
            act.setCheckable(True)
            act.setData(key)
            self.style_group.addAction(act)
            self.style_actions[key] = act
        self.style_group.triggered.connect(lambda act: self.ctl.update(style=act.data()))

        self.menu.addSeparator()
        self.menu.addAction("设置…").triggered.connect(self.settings_requested.emit)
        self.menu.addSeparator()
        self.menu.addAction("退出").triggered.connect(self.quit_requested.emit)

        self.icon.setContextMenu(self.menu)
        self.icon.activated.connect(self._activated)
        controller.changed.connect(self._sync)
        controller.paused_changed.connect(lambda _: self._sync(self.ctl.cfg))
        self._sync(controller.cfg)

    def show(self) -> None:
        self.icon.show()

    def hide(self) -> None:
        self.icon.hide()

    def _activated(self, reason) -> None:
        if reason in (QSystemTrayIcon.ActivationReason.DoubleClick, QSystemTrayIcon.ActivationReason.Trigger):
            self.settings_requested.emit()

    def _sync(self, cfg: C.Config) -> None:
        self.style_actions[cfg.style].setChecked(True)
        self.style_actions["random"].setText(f"每次随机（{len(cfg.random_pool)} 种）")
        paused = self.ctl.paused
        self.pause_action.setText("继续" if paused else "暂停")
        self.icon.setIcon(self._icons[1 if paused else 0])
        self.icon.setToolTip(f"Vitrine · {STYLE_LABELS[cfg.style]}" + ("（已暂停）" if paused else ""))
