"""The running app: config + hover + stage, and the knobs tray/settings turn.

Every change goes through `AppController.update(...)`: it takes effect right
away (fx and frame rate even on a stage that is showing; style, size and
dwell from the next hover) and is saved to config.json a moment later.
Pause stops the hover poll altogether, so a paused Vitrine does nothing.
"""
from __future__ import annotations

import logging
import random

from PySide6.QtCore import QObject, QTimer, Signal

from . import config as C
from . import desktop
from .hover import Hide, Show, Skip
from .overlay import stage_geometry

log = logging.getLogger(__name__)

SAVE_DELAY_MS = 400


class AppController(QObject):
    changed = Signal(object)          # Config
    paused_changed = Signal(bool)

    def __init__(self, cfg: C.Config, hover, stage=None, box=None, save_path=None,
                 rng: random.Random | None = None, monitor_at=desktop.monitor_at) -> None:
        super().__init__()
        self.cfg = cfg.validated()
        self.hover = hover
        self.stage = stage
        self.box = box
        self.save_path = save_path
        self.rng = rng or random.Random()
        self.monitor_at = monitor_at
        self.paused = False
        self.last_style = ""
        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.setInterval(SAVE_DELAY_MS)
        self._save_timer.timeout.connect(self.save_now)
        hover.shown.connect(self.on_show)
        hover.hidden.connect(self.on_hide)
        hover.skipped.connect(self.on_skip)
        self._apply(None)

    # ------------------------------------------------------------ settings
    def update(self, **changes) -> None:
        new = self.cfg.with_(**changes)
        if new == self.cfg:
            return
        old, self.cfg = self.cfg, new
        self._apply(old)
        log.info("settings: %s", ", ".join(f"{k} {getattr(old, k)} -> {getattr(new, k)}"
                                           for k in changes if getattr(old, k) != getattr(new, k)))
        self._save_timer.start()
        self.changed.emit(new)

    def _apply(self, old: C.Config | None) -> None:
        cfg = self.cfg
        self.hover.logic.set_dwell_ms(cfg.dwell_ms)
        if self.stage is not None:
            self.stage.set_fx(cfg.fx / 100)
            self.stage.set_fps(cfg.fps)
            if cfg.style == "random":
                if old is None or old.style != "random":
                    # build all three now, so a random pick never stalls a hover
                    QTimer.singleShot(0, self.stage.warm)
            else:
                self.stage.set_style(cfg.style)

    def save_now(self) -> None:
        self._save_timer.stop()
        try:
            C.save(self.cfg, self.save_path)
        except OSError:
            log.exception("could not save settings")

    def set_paused(self, paused: bool) -> None:
        if paused == self.paused:
            return
        self.paused = paused
        self.hover.set_paused(paused)        # hides what is showing
        if paused:
            self.hover.stop()                # no polling at all while paused
        else:
            self.hover.start()
        log.info("paused" if paused else "resumed")
        self.paused_changed.emit(paused)

    def pick_style(self) -> str:
        if self.cfg.style == "random":
            return self.rng.choice(C.STYLES)
        return self.cfg.style

    # ------------------------------------------------------------ hover
    def on_show(self, ev: Show) -> None:
        r = ev.item.rect
        mon = self.monitor_at((r.left + r.right) // 2, (r.top + r.bottom) // 2)
        geo = stage_geometry(r, mon.work, self.cfg.size)
        if self.stage is not None:
            self.last_style = self.pick_style()
            self.stage.set_style(self.last_style)
            note = self.stage.show(ev.item, geo)
        elif self.box is not None:
            note = f"placement delta {self.box.show_for(ev.item.name, geo)}px"
        else:
            note = ""
        log.info("SHOW  %r icon %s on %s %s%% -> stage %s%s (%s)%s", ev.item.name, r, mon.device,
                 mon.scale_percent, geo.window, " object moved " + geo.shifted if geo.shifted else "",
                 note, "  [" + ev.detail + "]" if "scan" in ev.detail else "")

    def on_hide(self, ev: Hide) -> None:
        if self.stage is not None:
            self.stage.hide()
        elif self.box is not None:
            self.box.hide()
        log.info("HIDE  %r: %s", ev.item.name, ev.reason)

    def on_skip(self, ev: Skip) -> None:
        log.info("skip  %s%s", ev.reason, "  [" + ev.detail + "]" if ev.detail else "")

    def close(self) -> None:
        if self._save_timer.isActive():
            self.save_now()
        self.hover.stop()
        if self.stage is not None:
            self.stage.close()
