"""Settings window and tray drive the controller; the preview plays one show with the real GL."""
from __future__ import annotations

import random
import time

import numpy as np
import pytest

from vitrine import config as C
from test_app import MON, FakeStage


class FakeAutostart:
    def __init__(self, fail=False):
        self.on, self.fail, self.calls = False, fail, []

    def is_enabled(self):
        return self.on

    def set_enabled(self, on):
        self.calls.append(on)
        if self.fail:
            raise PermissionError("denied")
        self.on = on


@pytest.fixture
def ctl(tmp_path):
    from test_app import Env
    from vitrine.app import AppController
    from vitrine.hover import HoverController
    hover = HoverController(env=Env())
    c = AppController(C.Config(), hover, stage=FakeStage(), save_path=tmp_path / "c.json",
                      rng=random.Random(1), monitor_at=lambda x, y: MON)
    yield c
    hover.stop()


def test_controls_update_settings(ctl):
    from vitrine.settings_ui import SettingsWindow
    auto = FakeAutostart()
    w = SettingsWindow(ctl, None, autostart_mod=auto)
    w.gallery.buttons["holo"].click()
    w.fx_slider.setValue(30)
    w.dwell_slider.setValue(12)
    w.size_group.button(0).click()
    w.fps_group.button(0).click()
    assert ctl.cfg == C.Config(style="holo", style_fx={"holo": 30}, dwell_ms=1200,
                               style_sizes={"holo": "small"}, fps=30)
    w.gallery.buttons["gem"].click()
    assert w.fx_slider.value() == 100 and w.size_group.checkedId() == 1
    w.gallery.buttons["holo"].click()
    assert w.fx_slider.value() == 30 and w.size_group.checkedId() == 0
    assert ctl.stage.style == "holo" and ctl.stage.fx == pytest.approx(0.3)
    assert w.fx_label.text() == "30%" and w.dwell_label.text() == "1.2 秒"
    w.autostart_box.setChecked(True)
    assert auto.on and auto.calls == [True]
    w.autostart_box.setChecked(False)
    assert not auto.on
    assert not w.preview_button.isEnabled()     # no stage -> no preview
    w.shutdown()


def test_autostart_failure_reverts_the_box(ctl, monkeypatch):
    from PySide6.QtWidgets import QMessageBox
    from vitrine.settings_ui import SettingsWindow
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: None)
    w = SettingsWindow(ctl, None, autostart_mod=FakeAutostart(fail=True))
    w.autostart_box.setChecked(True)
    assert not w.autostart_box.isChecked()


def test_window_follows_tray_changes(ctl):
    from vitrine.settings_ui import SettingsWindow
    from vitrine.tray import Tray
    w = SettingsWindow(ctl, None, autostart_mod=FakeAutostart())
    tray = Tray(ctl)
    tray.style_actions["random"].trigger()
    assert ctl.cfg.style == "random"
    assert w.gallery.buttons["random"].isChecked()
    w.gallery.buttons["card"].click()
    assert tray.style_actions["card"].isChecked()
    tray.pause_action.trigger()
    assert ctl.paused and tray.pause_action.text() == "继续" and "已暂停" in tray.icon.toolTip()
    tray.pause_action.trigger()
    assert not ctl.paused and tray.pause_action.text() == "暂停"


def test_preview_geometry_fits():
    from vitrine.settings_ui import preview_geometry
    g = preview_geometry(680, 620)
    assert g.window.left >= 0 and g.window.top >= 0 and g.window.right <= 680 and g.window.bottom <= 620
    o = g.object_rect
    assert o.left >= 0 and o.top >= 0 and o.right <= 680 and o.bottom <= 620
    assert g.shifted == ""


@pytest.mark.parametrize("style", C.STYLES)
def test_preview_plays_once_with_real_gl(ctl, style, monkeypatch):
    from vitrine import settings_ui as S
    from vitrine.renderer.gl import OffscreenGL, qimage_to_rgba
    monkeypatch.setattr(S, "PREVIEW_HOLD_S", 1.2)

    class GLStage:
        glw = OffscreenGL(16, 16, 0)

    w = S.SettingsWindow(ctl, GLStage(), autostart_mod=FakeAutostart())
    ctl.update(style=style)
    w.play_preview()
    pv = w.preview
    assert pv.playing and pv.style == style
    from PySide6.QtCore import QCoreApplication
    deadline = time.monotonic() + 6
    peak = 0.0
    while pv.playing and time.monotonic() < deadline:
        QCoreApplication.processEvents()
        if pv.image is not None:
            peak = max(peak, float(qimage_to_rgba(pv.image)[..., 3].mean()))
        time.sleep(0.01)
    assert not pv.playing, "preview should stop after one show"
    assert pv.frames > 10 and peak > 5        # something visible was drawn
    assert not pv.timer.isActive()            # idle: no timer
    w.shutdown()
    GLStage.glw.close()


def test_pool_editor_keeps_fixed_style_and_saves(ctl):
    from vitrine.settings_ui import SettingsWindow
    from vitrine.tray import Tray
    tray = Tray(ctl)
    w = SettingsWindow(ctl, None, autostart_mod=FakeAutostart())
    gallery = w.gallery
    gallery.edit.click()
    for key in C.STYLES:
        if key != "orbit":
            gallery.buttons[key].click()
    gallery.buttons["orbit"].click()
    assert gallery.buttons["orbit"].isChecked()
    assert ctl.cfg.random_pool == ("orbit",)
    assert ctl.cfg.style == "gem"
    assert "1 种" in tray.style_actions["random"].text()
    gallery.edit.click()
    gallery.buttons["random"].click()
    assert tray.style_actions["random"].isChecked()
    ctl.save_now()
    assert C.load(ctl.save_path) == ctl.cfg
    gallery.edit.click()
    gallery.buttons["random"].click()
    assert ctl.cfg.random_pool == C.STYLES
    assert not w.preview_button.isEnabled()
    w.shutdown()


def test_gallery_preview_respects_pool_and_stops_on_close(ctl):
    from PySide6.QtCore import Qt
    from vitrine.settings_ui import SettingsWindow
    from vitrine.renderer.gl import OffscreenGL
    gl = OffscreenGL(16, 16, 0)
    from types import SimpleNamespace
    w = SettingsWindow(ctl, SimpleNamespace(glw=gl), autostart_mod=FakeAutostart())
    w.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    try:
        w.show()
        ctl.update(random_pool=("gem", "orbit"))
        w.gallery.buttons["random"].click()
        pv = w.preview
        first = pv.style
        assert pv.playing and first in ctl.cfg.random_pool
        w.preview_button.click()
        assert pv.style != first and pv.style in ctl.cfg.random_pool
        w.gallery.edit.click()
        w.gallery.buttons[pv.style].click()
        assert pv.style == first and ctl.cfg.random_pool == (first,)
        w.gallery.buttons["card"].click()
        old_size, timeline = pv.geo.u, pv.timeline
        ctl.update(size="large", fps=30, fx=65)
        assert pv.geo.u > old_size and pv.timer.interval() == 33
        assert pv.timeline is timeline and pv.style == first and pv.fx == 0.65
        pv.stop()
        w.fx_slider.setValue(45)
        assert pv.playing and pv.style == first and pv.fx == 0.45
        w.size_group.button(0).click()
        assert pv.preview_size == "small"
        w.preview_button.click()
        assert pv.style == "card" and pv.fx == 0.65 and pv.preview_size == "large"
        w.preview_button.click()
        assert pv.style == first and pv.fx == 0.45 and pv.preview_size == "small"
        assert w.fx_slider.value() == 45 and w.size_group.checkedId() == 0
        w.close()
        assert not pv.playing and not pv.timer.isActive() and not w.gallery.editing
    finally:
        w.shutdown()
        gl.close()


def test_file_name_controls(ctl):
    from vitrine.renderer import name_label as N
    from vitrine.settings_ui import SettingsWindow
    w = SettingsWindow(ctl, None, autostart_mod=FakeAutostart())
    assert w.name_box.isChecked() and w.name_size_group.checkedId() == 1
    w.name_size_group.button(2).click()
    w.name_plate_group.button(1).click()
    assert (ctl.cfg.name_size, ctl.cfg.name_plate) == ("large", True)
    assert N.STYLE == N.NameStyle(True, 1.25, True)
    w.name_box.setChecked(False)
    assert not ctl.cfg.name_show and not N.STYLE.show
    assert not any(row.isEnabled() for row in w.name_rows)
    ctl.update(name_show=True, name_size="medium", name_plate=False)   # e.g. another window
    assert w.name_box.isChecked() and w.name_plate_group.checkedId() == 0
    assert all(row.isEnabled() for row in w.name_rows) and N.STYLE == N.NameStyle()


def test_name_change_replays_preview_on_a_named_document(ctl, monkeypatch):
    from vitrine import settings_ui as S
    w = S.SettingsWindow(ctl, None, autostart_mod=FakeAutostart())
    played = []

    class Preview:
        sample, playing, fx, preview_size, geo = "brand", False, 1.0, "medium", object()
        def play(self, style, fx, fps): played.append((style, self.sample))
        def set_fx(self, fx): pass
        def set_size(self, size): pass
        def stop(self): pass

    w.preview = Preview()
    monkeypatch.setattr(w, "isVisible", lambda: True)
    w.name_size_group.button(0).click()
    assert played == [("gem", "doc")] and "文件名示例" in w.preview_title.text()
    w.closeEvent(type("Ev", (), {"ignore": lambda self: None})())
    assert w.preview.sample == "brand"
    doc = S.sample_document_rgba(64)
    assert doc.shape == (64, 64, 4) and doc[32, 32, 3] == 255 and doc[2, 2, 3] == 0
