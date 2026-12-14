"""Interface language: Chinese source texts, English translations, live switching."""
from __future__ import annotations

import ast
import random
from pathlib import Path

import pytest

from vitrine import config as C
from vitrine import i18n

ROOT = Path(__file__).resolve().parent.parent


def tr_literals():
    """Every string literal passed to tr(...) or SettingsWindow._t(...) in the app."""
    files = list((ROOT / "vitrine").rglob("*.py")) + [ROOT / "main.py"]
    for path in files:
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not isinstance(node, ast.Call):
                continue
            if getattr(node.func, "id", "") == "tr" and node.args:
                arg = node.args[0]                               # tr("...")
            elif getattr(node.func, "attr", "") == "_t" and len(node.args) == 2:
                arg = node.args[1]                               # self._t(widget, "...")
            else:
                continue
            if isinstance(arg, ast.Constant):
                yield path.name, arg.value


def test_every_text_has_an_english_translation():
    from vitrine import settings_ui as S
    found = list(tr_literals())
    assert len(found) > 35
    missing = [(f, t) for f, t in found if t not in i18n.EN]
    labels = [*S.SIZE_LABELS.values(), *S.NAME_SIZE_LABELS.values(), *S.NAME_PLATE_LABELS.values(),
              S.LANGUAGE_LABELS[""]]
    missing += [("settings_ui.py", t) for t in labels if t not in i18n.EN]
    assert not missing
    assert set(i18n.STYLE_LABELS["en"]) == set(i18n.STYLE_LABELS["zh"]) == set(C.STYLE_CHOICES)


def test_tr_formats_and_falls_back():
    assert i18n.tr("{s:.1f} 秒", s=1.25) == "1.2 秒"
    i18n.set_language("en")
    assert i18n.tr("{s:.1f} 秒", s=1.25) == "1.2 s" and i18n.tr("30 fps") == "30 fps"
    assert i18n.style_label("card") == "Card Draw"
    i18n.set_language("xx")
    assert i18n.language() == "zh"


def test_language_setting_validates_and_follows_the_system(tmp_path, monkeypatch):
    assert C.Config().language == "" and C.Config.from_dict({"language": "fr"}).language == ""
    cfg = C.Config(language="en")
    C.save(cfg, tmp_path / "c.json")
    assert C.load(tmp_path / "c.json") == cfg
    assert i18n.resolve("zh") == "zh"
    monkeypatch.setattr(i18n, "system_language", lambda: "en")
    assert i18n.resolve("") == "en"


@pytest.fixture
def parts(tmp_path):
    from test_app import MON, Env, FakeStage
    from test_settings_ui import FakeAutostart
    from vitrine.app import AppController
    from vitrine.hover import HoverController
    from vitrine.settings_ui import SettingsWindow
    from vitrine.tray import Tray
    hover = HoverController(env=Env())
    ctl = AppController(C.Config(), hover, stage=FakeStage(), save_path=tmp_path / "c.json",
                        rng=random.Random(1), monitor_at=lambda x, y: MON)
    w = SettingsWindow(ctl, None, autostart_mod=FakeAutostart())
    tray = Tray(ctl)
    yield ctl, w, tray
    hover.stop()


def test_switching_language_retranslates_everything_live(parts):
    ctl, w, tray = parts
    assert w.windowTitle() == "Vitrine 设置" and tray.pause_action.text() == "暂停"
    w.language_group.button(2).click()                       # English
    assert ctl.cfg.language == "en" and i18n.language() == "en"
    assert w.windowTitle() == "Vitrine Settings"
    assert w.note.text() == "Changes are saved automatically"
    assert w.name_box.text() == "Show file names on icons"
    assert w.size_group.button(0).text() == "Small" and w.name_size_group.button(1).text() == "Normal"
    assert w.style_heading.text() == "Gem Stand · this style only"
    assert w.dwell_label.text() == "0.6 s" and w.preview_button.text() == "Replay"
    assert w.gallery.title.text() == "Display style" and "Hologram" in w.gallery.buttons["holo"].text()
    assert tray.pause_action.text() == "Pause" and tray.style_menu.title() == "Style"
    assert tray.style_actions["random"].text() == "Random (7)"
    texts = [wd.text() for wd, _ in w._texts]
    assert not [t for t in texts if any("一" <= c <= "鿿" for c in t) and t != "中文"]
    w.language_group.button(1).click()                       # 中文
    assert w.windowTitle() == "Vitrine 设置" and w.size_group.button(0).text() == "小"
    assert tray.quit_action.text() == "退出" and w.language_group.checkedId() == 1


def test_english_system_starts_in_english(parts, monkeypatch):
    ctl, w, tray = parts
    monkeypatch.setattr(i18n, "system_language", lambda: "en")
    ctl.update(language="en")
    ctl.update(language="")                                   # follow the (English) system
    assert i18n.language() == "en" and w.windowTitle() == "Vitrine Settings"
    assert w.language_group.checkedId() == 0
