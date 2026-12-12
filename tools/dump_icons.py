"""Export every desktop icon as a 256 px PNG with alpha.

    .venv\\Scripts\\python tools\\dump_icons.py            # -> out\\icons\\
    .venv\\Scripts\\python tools\\dump_icons.py --out D:\\tmp\\icons --size 256
    .venv\\Scripts\\python tools\\dump_icons.py --sdf      # + out\\icons\\sdf\\ previews

Also writes out\\icons\\index.txt: one line per icon with size, real content
size (alpha bounding box), whether the source was premultiplied, and whether
the name matches an icon UIA sees on the desktop right now.

--sdf runs every icon through the S2 pipeline (crop, shape, distance field,
cache) and writes out\\icons\\sdf\\<name>.png: left the cropped icon on a
checkerboard with the shape outline in red, right the signed distance field
(blue inside, orange outside, a band every 8 px, white on the outline).
sdf_sheet.png puts them all on one page and sdf_index.txt lists kind, IoU,
outline deviation, source size, miss time and the cache-hit time.
"""
from __future__ import annotations

import argparse
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import numpy as np  # noqa: E402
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
    ap.add_argument("--sdf", action="store_true",
                    help="also run the S2 pipeline and write distance-field previews to <out>\\sdf")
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
    if args.sdf:
        fail += dump_sdf(entries, all_entries, args.out / "sdf")
    return 0 if fail == 0 else 1


# ------------------------------------------------------------------ --sdf
def _checker(n: int, cell: int = 16) -> np.ndarray:
    yy, xx = np.mgrid[0:n, 0:n] // cell
    v = np.where((yy + xx) % 2 == 0, 60, 80).astype(np.uint8)
    return np.dstack([v, v, v])


def sdf_colours(field: np.ndarray) -> np.ndarray:
    """Distance field -> RGB preview (Inigo Quilez style)."""
    d = field.astype(np.float32)                       # [-1, 1] units; 1 px = 2/256
    px = d * 128.0
    col = np.where(d[..., None] > 0, np.array([0.95, 0.6, 0.3]), np.array([0.45, 0.7, 1.0]))
    col = col * (1.0 - np.exp(-4.0 * np.abs(d)))[..., None]
    col = col * (0.75 + 0.25 * np.cos(2 * np.pi * px / 8.0))[..., None]
    edge = np.clip(1.0 - np.abs(px) / 1.5, 0.0, 1.0)[..., None]
    col = col * (1 - edge) + edge
    return (np.clip(col, 0, 1) * 255).astype(np.uint8)


def preview(asset: icons.IconAsset) -> np.ndarray:
    n = asset.rgba.shape[0]
    a = asset.rgba[..., 3:4].astype(np.float32) / 255.0
    left = (_checker(n) * (1 - a) + asset.rgba[..., :3] * a).astype(np.uint8)
    f = asset.field()
    outline = np.abs(f * 128.0) < 0.9
    left[outline] = (255, 40, 40)
    return np.concatenate([left, sdf_colours(f)], axis=1)


def dump_sdf(entries, all_entries, out: Path) -> int:
    out.mkdir(parents=True, exist_ok=True)
    lib = icons.IconLibrary(enumerate_fn=lambda: list(all_entries))
    seen: dict[str, int] = {}
    used: set[str] = set()
    tiles, lines, worst_hit, fail = [], [], 0.0, 0
    print(f"\n--sdf: S2 pipeline for {len(entries)} icons -> {out}")
    for e in entries:
        occ = seen.get(e.display_name, 0)
        seen[e.display_name] = occ + 1
        t0 = time.perf_counter()
        try:
            asset = lib.get(e.display_name, occ)
        except Exception as ex:
            fail += 1
            print(f"FAIL  {e.display_name!r}: {ex}")
            continue
        miss_ms = (time.perf_counter() - t0) * 1000
        t1 = time.perf_counter()
        again = lib.get(e.display_name, occ)
        hit_ms = (time.perf_counter() - t1) * 1000
        worst_hit = max(worst_hit, hit_ms)
        if asset is None:
            continue
        assert again is asset
        base = safe_filename(e.display_name)
        fname, n = base, 2
        while fname.lower() in used:
            fname, n = f"{base} ({n})", n + 1
        used.add(fname.lower())
        img = preview(asset)
        Image.fromarray(img, "RGB").save(out / f"{fname}.png")
        tiles.append(img)
        fit = asset.fit
        line = (f"{asset.kind:5s} iou={fit.iou if fit else 0:.3f} dev={fit.deviation if fit else 0:.3f} "
                f"holes={fit.hole_area if fit else 0:.3f} "
                f"corner={fit.box.corner_ratio if fit else 0:.2f} src={asset.source_size:3d}px"
                f"{' SMALL' if asset.small_source else '      '} "
                f"miss={miss_ms:5.1f}ms (fetch {asset.fetch_ms:4.1f} + process {asset.process_ms:4.1f}) "
                f"hit={hit_ms * 1000:6.1f}us  {e.display_name}")
        print(line)
        lines.append(line)

    if tiles:
        cols = 6
        th = tiles[0].shape[0] // 2
        small = [np.asarray(Image.fromarray(t).resize((t.shape[1] // 2, th), Image.LANCZOS)) for t in tiles]
        rows = (len(small) + cols - 1) // cols
        sheet = np.full((rows * (th + 4), cols * (th * 2 + 4), 3), 24, np.uint8)
        for i, t in enumerate(small):
            r, c = divmod(i, cols)
            sheet[r * (th + 4):r * (th + 4) + th, c * (th * 2 + 4):c * (th * 2 + 4) + th * 2] = t
        Image.fromarray(sheet).save(out.parent / "sdf_sheet.png")
    kinds = {k: sum(1 for ln in lines if ln.startswith(k)) for k in ("box", "sdf", "empty")}
    summary = (f"{len(lines)} icons: {kinds['box']} analytic box, {kinds['sdf']} distance field, "
               f"{kinds['empty']} empty; slowest cache hit {worst_hit * 1000:.0f} us; "
               f"cache {lib.cache.hits} hits / {lib.cache.misses} misses")
    lines.append(summary)
    (out.parent / "sdf_index.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n" + summary)
    print(f"previews -> {out}, sheet -> {out.parent / 'sdf_sheet.png'}")
    return fail


if __name__ == "__main__":
    raise SystemExit(main())
