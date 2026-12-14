"""The running app: config + hover + stage, and the knobs tray/settings turn.

Every change goes through `AppController.update(...)`: it takes effect right
away (fx and frame rate even on a stage that is showing; style, size and
dwell from the next hover) and is saved to config.json a moment later.
Command-line overrides (--fx 50 ...) live only for this run: they are never
written to config.json, not even when another setting is changed and saved;
changing an overridden setting by hand drops its override.
Random avoids consecutive repeats whenever the pool allows it.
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
                 rng: random.Random | None = None, monitor_at=desktop.monitor_at,
                 overrides: dict | None = None) -> None:
        super().__init__()
        self.saved = cfg.validated()          # what goes into config.json
        self.overrides = dict(overrides or {})  # this run only (command line)
        self.cfg = self._effective(self.saved, self.overrides)   # what is in effect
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
        self._warm_timer = QTimer(self)
        self._warm_timer.setSingleShot(True)
        self._warm_timer.timeout.connect(self._warm_pool)
        self._apply(None)

    def _warm_pool(self) -> None:
        if self.stage is not None and self.cfg.style == "random":
            self.stage.warm(self.cfg.random_pool)

    # ------------------------------------------------------------ settings
    @staticmethod
    def _effective(saved: C.Config, overrides: dict) -> C.Config:
        # CLI flags temporarily mask all styles for just the specified field.
        flags = overrides.copy()
        if "fx" in flags:
            flags["style_fx"] = {}
        if "size" in flags:
            flags["style_sizes"] = {}
        return saved.with_(**flags)

    def update(self, *, for_style: str | None = None, **changes) -> None:
        edited = set(changes)
        if for_style is not None:
            if for_style not in C.STYLES or edited - {"fx", "size"}:
                raise ValueError("Only fx and size can be edited for a concrete style")
            if "fx" in changes:
                changes["style_fx"] = {**self.saved.style_fx, for_style: changes.pop("fx")}
            if "size" in changes:
                changes["style_sizes"] = {**self.saved.style_sizes, for_style: changes.pop("size")}
        saved = self.saved.with_(**changes)
        dropped = [k for k in edited if k in self.overrides]
        overrides = {k: v for k, v in self.overrides.items() if k not in edited}
        new = self._effective(saved, overrides)
        if saved == self.saved and new == self.cfg and not dropped:
            return
        if dropped:
            log.info("command-line override of %s replaced by the setting", ", ".join(dropped))
        old, self.cfg, self.overrides = self.cfg, new, overrides
        if saved != self.saved:
            self.saved = saved
            self._save_timer.start()
        if new != old:
            self._apply(old)
            log.info("settings: %s", ", ".join(f"{k} {getattr(old, k)} -> {getattr(new, k)}"
                                               for k in changes if getattr(old, k) != getattr(new, k)))
            self.changed.emit(new)

    def _apply(self, old: C.Config | None) -> None:
        cfg = self.cfg
        self.hover.logic.set_dwell_ms(cfg.dwell_ms)
        from . import i18n
        from .renderer import name_label
        i18n.set_language(i18n.resolve(cfg.language))
        name_label.set_style(name_label.NameStyle(cfg.name_show, C.NAME_SCALES[cfg.name_size],
                                                  cfg.name_plate))
        if self.stage is not None:
            active = getattr(self.stage, "timeline", None) is not None
            target = self.last_style if active or cfg.style == "random" else cfg.style
            self.stage.set_fx(cfg.display_for(target)[0] / 100)
            self.stage.set_fps(cfg.fps)
            if cfg.style == "random":
                if old is None or old.style != "random" or old.random_pool != cfg.random_pool:
                    self._warm_timer.start(0)
            else:
                self.stage.set_style(cfg.style)

    def replace_stage(self, stage) -> None:
        """Swap in another stage (the 2D one when the GL stage keeps failing)."""
        if self.stage is not None:
            self.stage.hide()
        self.stage = stage
        self._apply(None)

    def save_now(self) -> None:
        self._save_timer.stop()
        try:
            C.save(self.saved, self.save_path)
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

    def pick_style(self, after: str = "") -> str:
        """Choose from the pool, skipping the last pick when possible."""
        if self.cfg.style == "random":
            pool = self.cfg.random_pool
            return self.rng.choice([s for s in pool if s != after] or pool)
        return self.cfg.style

    # ------------------------------------------------------------ hover
    def on_show(self, ev: Show) -> None:
        r = ev.item.rect
        mon = self.monitor_at((r.left + r.right) // 2, (r.top + r.bottom) // 2)
        self.last_style = self.pick_style(after=self.last_style)
        fx, size = self.cfg.display_for(self.last_style)
        geo = stage_geometry(r, mon.work, size)
        if self.stage is not None:
            self.stage.set_fx(fx / 100)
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
        self._warm_timer.stop()
        if self._save_timer.isActive():
            self.save_now()
        self.hover.stop()
        if self.stage is not None:
            self.stage.close()
