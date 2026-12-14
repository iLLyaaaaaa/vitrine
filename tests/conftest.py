"""One QApplication for the whole run (widgets need it, not a QGuiApplication).

Created before any test module asks for `QGuiApplication.instance() or ...`.
"""
import os
import sys

from PySide6.QtWidgets import QApplication

os.environ.setdefault("VITRINE_INSTANCE", f"VitrineTest{os.getpid()}")
_APP = QApplication.instance() or QApplication(sys.argv[:1])


import pytest


@pytest.fixture(autouse=True)
def _chinese_system(monkeypatch):
    """Tests see a Chinese system locale (the texts they check are Chinese),
    whatever the machine's own; tests of English switch explicitly."""
    from vitrine import i18n
    monkeypatch.setattr(i18n, "system_language", lambda: "zh")
    monkeypatch.setattr(i18n, "_lang", "zh")
