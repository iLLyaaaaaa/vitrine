"""Start with Windows: one value under HKCU\\...\\CurrentVersion\\Run.

Per user, no admin rights. The value runs pythonw.exe (no console window)
on main.py, or the packaged exe once S8 freezes the app.
"""
from __future__ import annotations

import logging
import os
import sys
import winreg
from pathlib import Path

log = logging.getLogger(__name__)

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
VALUE_NAME = "Vitrine"


def command() -> str:
    """The command line Windows should run at sign-in."""
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}"'
    exe = Path(sys.executable)
    pyw = exe.with_name("pythonw.exe")
    if pyw.exists():
        exe = pyw
    main = Path(__file__).resolve().parent.parent / "main.py"
    return f'"{exe}" "{main}"'


def read(key: str = RUN_KEY, name: str = VALUE_NAME) -> str | None:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key, 0, winreg.KEY_READ) as k:
            value, _ = winreg.QueryValueEx(k, name)
            return str(value)
    except FileNotFoundError:
        return None


def is_enabled(key: str = RUN_KEY, name: str = VALUE_NAME) -> bool:
    return read(key, name) is not None


def enable(cmd: str | None = None, key: str = RUN_KEY, name: str = VALUE_NAME) -> None:
    cmd = cmd or command()
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, key, 0, winreg.KEY_SET_VALUE) as k:
        winreg.SetValueEx(k, name, 0, winreg.REG_SZ, cmd)
    log.info("autostart on: HKCU\\%s\\%s = %s", key, name, cmd)


def disable(key: str = RUN_KEY, name: str = VALUE_NAME) -> None:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key, 0, winreg.KEY_SET_VALUE) as k:
            winreg.DeleteValue(k, name)
        log.info("autostart off: removed HKCU\\%s\\%s", key, name)
    except FileNotFoundError:
        pass


def set_enabled(on: bool, key: str = RUN_KEY, name: str = VALUE_NAME) -> None:
    if on:
        enable(key=key, name=name)
    else:
        disable(key=key, name=name)


def refresh(key: str = RUN_KEY, name: str = VALUE_NAME) -> bool:
    """If autostart is on but points at another copy/path, point it here. True if rewritten."""
    cur = read(key, name)
    want = command()
    if cur is not None and os.path.normcase(cur) != os.path.normcase(want):
        enable(want, key, name)
        return True
    return False
