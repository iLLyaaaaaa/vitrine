"""One QApplication for the whole run (widgets need it, not a QGuiApplication).

Created before any test module asks for `QGuiApplication.instance() or ...`.
"""
import os
import sys

from PySide6.QtWidgets import QApplication

os.environ.setdefault("VITRINE_INSTANCE", f"VitrineTest{os.getpid()}")
_APP = QApplication.instance() or QApplication(sys.argv[:1])
