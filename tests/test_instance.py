"""Single instance, and the process really ends on quit (runs main.py for real, with GL)."""
from __future__ import annotations

import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def _env(tmp_path):
    env = dict(os.environ)
    env["VITRINE_HOME"] = str(tmp_path)
    env["VITRINE_INSTANCE"] = f"VitrineE2E{os.getpid()}"
    env["PYTHONIOENCODING"] = "utf-8"
    return env


def _run(args, env, timeout=20):
    return subprocess.run([sys.executable, str(ROOT / "main.py"), *args], env=env, cwd=ROOT,
                          capture_output=True, text=True, encoding="utf-8", timeout=timeout)


def test_second_start_opens_settings_and_quit_ends_the_first(tmp_path):
    env = _env(tmp_path)
    first = subprocess.Popen([sys.executable, str(ROOT / "main.py"), "--style", "random"], env=env, cwd=ROOT,
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8")
    lines: list[str] = []
    reader = threading.Thread(target=lambda: lines.extend(iter(first.stdout.readline, "")), daemon=True)
    reader.start()
    try:
        deadline = time.monotonic() + 30
        while not any("running:" in s for s in lines):
            assert first.poll() is None, "".join(lines)
            assert time.monotonic() < deadline, "".join(lines)
            time.sleep(0.1)

        second = _run([], env)
        assert second.returncode == 0 and "sent 'settings'" in second.stdout
        deadline = time.monotonic() + 5
        while not any("command from a second start: settings" in s for s in lines):
            assert time.monotonic() < deadline, "".join(lines)
            time.sleep(0.05)

        t0 = time.monotonic()
        q = _run(["--quit"], env)
        assert q.returncode == 0 and "sent 'quit'" in q.stdout
        code = first.wait(timeout=15)
        took = time.monotonic() - t0
    finally:
        if first.poll() is None:
            first.kill()
    reader.join(2)
    text = "".join(lines)
    assert code == 0, text               # no crash on the way out
    assert "quitting" in text and took < 10
    assert (tmp_path / "logs" / "vitrine.log").exists()


def test_quit_without_a_running_vitrine(tmp_path):
    r = _run(["--quit"], _env(tmp_path))
    assert r.returncode == 0 and "not running" in r.stdout


def test_quit_right_after_settings_with_the_gl_notice_open(tmp_path):
    """S8: the 2D fallback with its notice, settings open, then quit.

    The packaged exe used to hang here with quit() (Qt 6 asks windows to close
    first and the settings window refuses); main.py now uses exit(0). From the
    source the hang does not show, so tools/bundle_smoke.py is what catches it."""
    env = _env(tmp_path)
    env["VITRINE_SIMULATE_GL_FAILURE"] = "1"
    first = subprocess.Popen([sys.executable, str(ROOT / "main.py")], env=env, cwd=ROOT,
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8")
    lines: list[str] = []
    reader = threading.Thread(target=lambda: lines.extend(iter(first.stdout.readline, "")), daemon=True)
    reader.start()
    try:
        deadline = time.monotonic() + 30
        while not any("running:" in s for s in lines):
            assert first.poll() is None, "".join(lines)
            assert time.monotonic() < deadline, "".join(lines)
            time.sleep(0.1)
        assert _run([], env).returncode == 0
        assert _run(["--quit"], env).returncode == 0
        code = first.wait(timeout=15)
    finally:
        if first.poll() is None:
            first.kill()
    reader.join(2)
    text = "".join(lines)
    assert code == 0, text
    assert "stage: 2D (OpenGL not available)" in text and "quitting" in text
