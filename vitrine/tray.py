"""Tray icon and menu: pause/resume, style, settings, quit."""
from __future__ import annotations

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QAction, QActionGroup
from PySide6.QtWidgets import QMenu, QSystemTrayIcon

from . import brand
from . import config as C
from .i18n import style_label, tr


class Tray(QObject):
    settings_requested = Signal()
    quit_requested = Signal()

    def __init__(self, controller) -> None:
        super().__init__()
        self.ctl = controller
        self._icons = (brand.app_icon(), brand.app_icon(grey=True))
        self.icon = QSystemTrayIcon(self._icons[0])
        self.menu = QMenu()

        self.pause_action = self.menu.addAction("")
        self.pause_action.triggered.connect(lambda: self.ctl.set_paused(not self.ctl.paused))

        self.style_menu = styles = self.menu.addMenu("")
        self.style_group = QActionGroup(self)
        self.style_group.setExclusive(True)
        self.style_actions: dict[str, QAction] = {}
        for key in C.STYLE_CHOICES:
            if key == "random":
                styles.addSeparator()
            act = styles.addAction("")
            act.setCheckable(True)
            act.setData(key)
            self.style_group.addAction(act)
            self.style_actions[key] = act
        self.style_group.triggered.connect(lambda act: self.ctl.update(style=act.data()))

        self.menu.addSeparator()
        self.settings_action = self.menu.addAction("")
        self.settings_action.triggered.connect(self.settings_requested.emit)
        self.menu.addSeparator()
        self.quit_action = self.menu.addAction("")
        self.quit_action.triggered.connect(self.quit_requested.emit)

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
        self.style_menu.setTitle(tr("风格"))
        for key, act in self.style_actions.items():
            act.setText(style_label(key))
        self.style_actions["random"].setText(tr("每次随机（{n} 种）", n=len(cfg.random_pool)))
        self.settings_action.setText(tr("设置…"))
        self.quit_action.setText(tr("退出"))
        paused = self.ctl.paused
        self.pause_action.setText(tr("继续") if paused else tr("暂停"))
        self.icon.setIcon(self._icons[1 if paused else 0])
        self.icon.setToolTip(f"Vitrine · {style_label(cfg.style)}" + (tr("（已暂停）") if paused else ""))
