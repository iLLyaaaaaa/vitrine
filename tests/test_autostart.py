"""Autostart writes and removes the Run value (tested on a scratch key, not the real Run key)."""
import os
import winreg

import pytest

from vitrine import autostart as A

KEY = rf"Software\VitrineTest{os.getpid()}\Run"


@pytest.fixture
def key():
    yield KEY
    for sub in (KEY, KEY.rsplit("\\", 1)[0]):
        try:
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, sub)
        except OSError:
            pass


def test_enable_then_disable(key):
    assert not A.is_enabled(key)
    A.set_enabled(True, key)
    assert A.is_enabled(key)
    assert A.read(key) == A.command()
    A.set_enabled(False, key)
    assert not A.is_enabled(key) and A.read(key) is None
    A.disable(key)               # removing twice is fine


def test_command_runs_main_without_a_console():
    cmd = A.command()
    assert cmd.count('"') == 4 and cmd.endswith('main.py"')
    assert "pythonw.exe" in cmd.lower()


def test_refresh_repoints_a_moved_copy(key):
    A.enable('"C:\\old\\pythonw.exe" "C:\\old\\main.py"', key)
    assert A.refresh(key)
    assert A.read(key) == A.command()
    assert not A.refresh(key)
    A.disable(key)
    assert not A.refresh(key) and A.read(key) is None    # off stays off


def test_real_run_key_name():
    assert A.RUN_KEY == r"Software\Microsoft\Windows\CurrentVersion\Run" and A.VALUE_NAME == "Vitrine"
