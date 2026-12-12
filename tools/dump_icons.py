"""Export every desktop icon as a 256 px PNG with alpha.

    .venv\\Scripts\\python tools\\dump_icons.py            # -> out\\icons\\
    .venv\\Scripts\\python tools\\dump_icons.py --out D:\\tmp\\icons --size 256

Also writes out\\icons\\index.txt: one line per icon with size, real content
size (alpha bounding box), whether the source was premultiplied, and whether
the name matches an icon UIA sees on the desktop right now.
"""
from __future__ import annotations

import argparse
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from PIL import Image  # noqa: E402

from vitrine import desktop, icons  # noqa: E402


def safe_filename(name: str) -> str:
    s = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip(" .")
    return s[:80] or "unnamed"


def main(argv: list[str] | None = None) -> int:
    if not sys.stdout.isatty():
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", type=Path, default=ROOT / "out" / "icons")
    ap.add_argument("--size", type=int, default=256)
    ap.add_argument("--all", action="store_true",
                    help="also export namespace items not shown on the desktop (Libraries, Downloads, ...)")
    args = ap.parse_args(argv)

    desktop.enable_per_monitor_dpi()
    icons.init_com()
    args.out.mkdir(parents=True, exist_ok=True)

    shown: set[str] = set()
    lv = desktop.find_desktop_listview()
    if lv:
        shown = {it.name for it in desktop.list_items(lv)}
    print(f"desktop ListView: {hex(lv) if lv else 'not found'}, UIA sees {len(shown)} icons")

    all_entries = icons.enumerate_desktop()
    names_in_ns = {e.display_name for e in all_entries}
    entries = all_entries if (args.all or not shown) else [e for e in all_entries if e.display_name in shown]
    print(f"shell namespace: {len(all_entries)} items, exporting {len(entries)}\n")
    lines = []
    used: set[str] = set()
    ok = fail = 0
    for e in entries:
        base = safe_filename(e.display_name)
        fname, n = base, 2
        while fname.lower() in used:
            fname, n = f"{base} ({n})", n + 1
        used.add(fname.lower())
        t0 = time.perf_counter()
        try:
            img = icons.fetch_icon(e.parsing_name, args.size)
        except Exception as ex:  # keep going, report at the end
            fail += 1
            line = f"FAIL  {e.display_name!r}: {ex}"
            print(line)
            lines.append(line)
            continue
        ms = (time.perf_counter() - t0) * 1000
        path = args.out / f"{fname}.png"
        Image.fromarray(img.rgba, "RGBA").save(path)
        ok += 1
        w, h = img.size
        a = img.rgba[..., 3]
        note = "  (small source, S2 will upscale)" if img.content_size < 96 else ""
        line = (f"OK    {w}x{h} content {img.content_size:3d}px "
                f"alpha[min {a.min():3d} max {a.max():3d}] "
                f"premul={'y' if img.was_premultiplied else 'n'} "
                f"on_desktop={'y' if e.display_name in shown else 'n'} "
                f"{ms:5.1f} ms  {e.display_name}{note}")
        print(line)
        lines.append(line)

    missing = sorted(shown - names_in_ns)
    for m in missing:
        line = f"MISS  shown on desktop but not matched by display name: {m!r}"
        print(line)
        lines.append(line)

    (args.out / "index.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"\n{ok} exported, {fail} failed, {len(missing)} unmatched -> {args.out}")
    return 0 if fail == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
