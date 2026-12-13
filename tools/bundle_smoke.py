"""Check a built dist/Vitrine on a relocated copy, with a clean environment.

Standard library only (does not import vitrine): copies the bundle to a temp
folder, gives it an empty APPDATA, a PATH with only Windows on it and its own
single-instance name, then:

  1. the exe has its version resource and no Python/venv paths leak in;
  2. it starts, writes "running:" with a real GL stage to its log, and a
     second start makes it open the settings; `--quit` ends it with code 0;
  3. when OpenGL cannot be set up (simulated with VITRINE_SIMULATE_GL_FAILURE)
     it falls back to the 2D stage;
  4. `--no-gl` (the 2D fallback) starts and quits;
  5. no ERROR / CRITICAL / Traceback lines in any of the logs.

This does not stand in for the plan's "clean Windows" check (a PC that never
had Python): it only makes sure the bundle does not lean on this machine's.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
import time
import uuid
from pathlib import Path

TEST_RUN_KEY = rf"Software\VitrineBundleTest{os.getpid()}\Run"
ERROR_LINE = re.compile(r"^\S+ \S+ (ERROR|CRITICAL) ")


def clean_env(home: Path, **extra: str) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items()
           if not k.upper().startswith(("PYTHON", "PYINSTALLER", "_PYI", "QT_", "PYSIDE", "VITRINE"))
           and k.upper() not in ("VIRTUAL_ENV", "CONDA_PREFIX")}
    windows = os.environ.get("SystemRoot", r"C:\Windows")
    (home / "AppData" / "Roaming").mkdir(parents=True, exist_ok=True)
    env.update(USERPROFILE=str(home), APPDATA=str(home / "AppData" / "Roaming"),
               PATH=os.pathsep.join((str(Path(windows) / "System32"), windows)),
               VITRINE_INSTANCE=f"VitrineBundle-{uuid.uuid4().hex}",
               # never let the relocated copy re-point the real autostart entry at itself
               VITRINE_AUTOSTART_KEY=TEST_RUN_KEY)
    env.update(extra)
    return env


def wait_for(pred, timeout: float, what: str):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        v = pred()
        if v:
            return v
        time.sleep(0.2)
    raise RuntimeError(f"timed out waiting for {what}")


def log_text(home: Path) -> str:
    p = home / "AppData" / "Roaming" / "Vitrine" / "logs" / "vitrine.log"
    try:
        return p.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def run_once(exe: Path, home: Path, args: list[str], expect: str, **extra: str) -> str:
    env = clean_env(home, **extra)
    proc = subprocess.Popen([str(exe), *args], env=env, cwd=str(home))
    try:
        wait_for(lambda: "running:" in log_text(home), 60, f"{' '.join(args) or 'start'} to be running")
        text = log_text(home)
        if expect not in text:
            raise RuntimeError(f"expected {expect!r} in the log of {args}:\n{text[-2000:]}")
        second = subprocess.run([str(exe)], env=env, cwd=str(home), timeout=30)
        if second.returncode != 0:
            raise RuntimeError(f"second start exited with {second.returncode}")
        wait_for(lambda: "command from another start: 'settings'" in log_text(home), 10, "the settings command")
        q = subprocess.run([str(exe), "--quit"], env=env, cwd=str(home), timeout=30)
        if q.returncode != 0:
            raise RuntimeError(f"--quit exited with {q.returncode}")
        code = proc.wait(timeout=20)
        if code != 0:
            raise RuntimeError(f"Vitrine exited with {code}")
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=10)
    text = log_text(home)
    bad = [l for l in text.splitlines() if ERROR_LINE.match(l) or l.startswith("Traceback")]
    if bad:
        raise RuntimeError("errors in the log:\n" + "\n".join(bad[:20]))
    return text


def real_autostart() -> str | None:
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run") as k:
            return str(winreg.QueryValueEx(k, "Vitrine")[0])
    except FileNotFoundError:
        return None


def drop_test_key() -> None:
    import winreg
    parent = TEST_RUN_KEY.rsplit("\\", 1)[0]
    for sub in (TEST_RUN_KEY, parent):
        try:
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, sub)
        except OSError:
            pass


def check_bundle(bundle: Path, evidence: Path) -> list[tuple[str, str]]:
    results: list[tuple[str, str]] = []
    if evidence.exists():
        shutil.rmtree(evidence)
    evidence.mkdir(parents=True)
    with tempfile.TemporaryDirectory(prefix="vitrine-bundle-", ignore_cleanup_errors=True) as tmp:
        tmp = Path(tmp)
        copy = tmp / "Vitrine"
        shutil.copytree(bundle, copy)
        exe = copy / "Vitrine.exe"
        data = exe.read_bytes()
        if "Vitrine".encode("utf-16-le") not in data or b"VS_VERSION_INFO" not in data.replace(b"\x00", b""):
            raise RuntimeError("no version resource in Vitrine.exe")
        results.append(("version resource", "present"))
        real_before = real_autostart()
        import winreg
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, TEST_RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
            winreg.SetValueEx(k, "Vitrine", 0, winreg.REG_SZ, r'"C:\moved-away\Vitrine.exe"')
        for marker in (b".venv", str(Path(bundle).resolve().parent.parent).encode()):
            hits = [p.relative_to(copy).as_posix() for p in copy.rglob("*.txt") if marker in p.read_bytes()]
            if hits:
                raise RuntimeError(f"build paths in {hits[:5]}")

        for name, args, expect, extra in (
            ("3D stage", [], "stage ready:", {}),
            ("no OpenGL -> 2D", [], "stage: 2D (OpenGL not available)", {"VITRINE_SIMULATE_GL_FAILURE": "1"}),
            ("2D stage (--no-gl)", ["--no-gl"], "stage: 2D", {}),
        ):
            home = tmp / f"home-{len(results)}"
            text = run_once(exe, home, args, expect, **extra)
            (evidence / f"{name.split()[0].lower()}-{len(results)}.log").write_text(text, encoding="utf-8")
            line = next((l for l in text.splitlines() if "stage ready:" in l or "stage: 2D" in l), "")
            results.append((name, line.split(": ", 2)[-1][:120]))
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, TEST_RUN_KEY) as k:
            now = str(winreg.QueryValueEx(k, "Vitrine")[0])
        if now != f'"{exe}"':
            raise RuntimeError(f"autostart was not re-pointed at the exe: {now}")
        results.append(("autostart re-pointed after a move", now))
        if real_autostart() != real_before:
            raise RuntimeError("the real autostart entry changed during the check")
        results.append(("real autostart entry", "untouched"))
        drop_test_key()
    return results
