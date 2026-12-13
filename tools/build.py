r"""Build dist\Vitrine\Vitrine.exe (PyInstaller onedir, like Shion) and check it.

    .venv\Scripts\python tools\build.py              # build + check
    .venv\Scripts\python tools\build.py --check-only # check the existing dist\Vitrine

Installs the pinned build tools (requirements-build.txt) when they are
missing, draws the app icon into build\vitrine.ico, runs PyInstaller with a
PATH that holds only Python and Windows (so DLLs of other programs on PATH
cannot sneak into the bundle), writes build\size-report.json, then runs
tools\bundle_smoke.py on a copy of the bundle in a temp folder with a clean
environment. End users need no Python: copy the whole dist\Vitrine folder.
"""
from __future__ import annotations

import argparse
import json
import os
import struct
import subprocess
import sys
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def app_version() -> str:
    text = (ROOT / "vitrine" / "__init__.py").read_text(encoding="utf-8")
    for line in text.splitlines():
        if line.startswith("__version__"):
            return line.split("=", 1)[1].strip().strip("\"'")
    raise RuntimeError("no __version__ in vitrine/__init__.py")


def windows_version_info():
    """Version resource of Vitrine.exe, from vitrine.__version__."""
    from PyInstaller.utils.win32.versioninfo import (
        FixedFileInfo, StringFileInfo, StringStruct, StringTable, VarFileInfo, VarStruct, VSVersionInfo)

    v = app_version()
    fixed = tuple(int(part) for part in v.split(".")) + (0,)
    return VSVersionInfo(
        ffi=FixedFileInfo(filevers=fixed, prodvers=fixed, mask=0x3f, flags=0,
                          OS=0x40004, fileType=1, subtype=0, date=(0, 0)),
        kids=[StringFileInfo([StringTable("040904B0", [
            StringStruct("CompanyName", "iLLyaaaaaa"),
            StringStruct("FileDescription", "Vitrine"),
            StringStruct("FileVersion", v),
            StringStruct("InternalName", "Vitrine"),
            StringStruct("LegalCopyright", "Copyright (c) 2026 iLLyaaaaaa"),
            StringStruct("OriginalFilename", "Vitrine.exe"),
            StringStruct("ProductName", "Vitrine"),
            StringStruct("ProductVersion", v),
        ])]), VarFileInfo([VarStruct("Translation", [0x0409, 1200])])])


def write_icon(path: Path) -> None:
    """The brand picture (vitrine/brand.py) as a multi-size .ico."""
    import numpy as np
    from PIL import Image
    from PySide6.QtGui import QGuiApplication

    from vitrine import brand

    app = QGuiApplication.instance() or QGuiApplication([])  # noqa: F841 (QPainter needs it)
    big = Image.fromarray(np.asarray(brand.icon_rgba(256)), "RGBA")
    path.parent.mkdir(parents=True, exist_ok=True)
    big.save(path, format="ICO", sizes=[(n, n) for n in (16, 20, 24, 32, 40, 48, 64, 128, 256)])


def build_environment() -> dict[str, str]:
    env = {k: v for k, v in os.environ.items()
           if k.upper() not in ("PYTHONPATH", "PYTHONHOME", "QML2_IMPORT_PATH")
           and not k.upper().startswith(("QT_", "PYSIDE", "VITRINE_"))}
    windows = Path(os.environ.get("SystemRoot", r"C:\Windows"))
    env["PATH"] = os.pathsep.join(map(str, (
        Path(sys.executable).parent, Path(sys.base_prefix), windows / "System32", windows)))
    return env


def pinned() -> list[tuple[str, str]]:
    out = []
    for line in (ROOT / "requirements-build.txt").read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            name, want = line.split("==")
            out.append((name, want))
    return out


def size_report(bundle: Path) -> dict:
    files = sorted((p for p in bundle.rglob("*") if p.is_file()), key=lambda p: p.stat().st_size, reverse=True)
    total = sum(p.stat().st_size for p in files)
    groups: dict[str, int] = {}
    for p in files:
        rel = p.relative_to(bundle)
        g = "/".join(rel.parts[:2]) if len(rel.parts) > 2 else rel.as_posix()
        groups[g] = groups.get(g, 0) + p.stat().st_size

    def ver(name):
        try:
            return version(name)
        except PackageNotFoundError:
            return None
    return {"bytes": total, "MB": round(total / 1e6, 2), "files": len(files),
            "largest": [{"path": p.relative_to(bundle).as_posix(), "bytes": p.stat().st_size} for p in files[:12]],
            "groups": dict(sorted(groups.items(), key=lambda kv: kv[1], reverse=True)),
            "versions": {n: ver(n) for n in ("PyInstaller", "pyinstaller-hooks-contrib", "PySide6", "numpy",
                                              "opencv-python-headless", "pillow", "comtypes", "pywin32")},
            "app_version": app_version()}


def main() -> int:
    ap = argparse.ArgumentParser(description="Build and check dist/Vitrine")
    ap.add_argument("--check-only", action="store_true")
    args = ap.parse_args()
    if os.name != "nt" or struct.calcsize("P") != 8:
        ap.error("needs 64-bit Windows Python")
    build = ROOT / "build"
    build.mkdir(exist_ok=True)
    bundle = ROOT / "dist" / "Vitrine"
    try:
        if not args.check_only:
            def ok(name, want):
                try:
                    return version(name) == want
                except PackageNotFoundError:
                    return False
            if not all(ok(n, w) for n, w in pinned()):
                print("Installing pinned build tools ... (build/dependencies.log)", flush=True)
                with (build / "dependencies.log").open("wb") as log:
                    subprocess.run([sys.executable, "-m", "pip", "install", "-r",
                                    str(ROOT / "requirements-build.txt")], cwd=ROOT,
                                   stdout=log, stderr=subprocess.STDOUT, check=True)
            write_icon(build / "vitrine.ico")
            print("Building dist/Vitrine/Vitrine.exe ... (build/pyinstaller.log)", flush=True)
            with (build / "pyinstaller.log").open("wb") as log:
                subprocess.run([sys.executable, "-m", "PyInstaller", "--clean", "--noconfirm",
                                "--distpath", str(ROOT / "dist"), "--workpath", str(build / "pyinstaller"),
                                str(ROOT / "Vitrine.spec")], cwd=ROOT, stdout=log,
                               stderr=subprocess.STDOUT, env=build_environment(), check=True)
        if not (bundle / "Vitrine.exe").is_file():
            raise FileNotFoundError(bundle / "Vitrine.exe")
        report = size_report(bundle)
        (build / "size-report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(f"Bundle: {report['MB']} MB, {report['files']} files (build/size-report.json)", flush=True)
        from tools.bundle_smoke import check_bundle
        print("Checking a relocated copy with a clean environment ...", flush=True)
        result = check_bundle(bundle, build / "bundle-check")
        for name, detail in result:
            print(f"  ok  {name}: {detail}", flush=True)
        print(f"PASS: {len(result)} checks (build/bundle-check)", flush=True)
        return 0
    except Exception as ex:
        print(f"Build/check failed: {ex}\nSee build/*.log and build/bundle-check.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
