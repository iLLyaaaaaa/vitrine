"""Offscreen-render the 3D icon object as an animation, for visual checks.

    .venv\\Scripts\\python tools\\render_gif.py                       # sample icon, turntable + comparison
    .venv\\Scripts\\python tools\\render_gif.py --desktop app         # a desktop icon by its label
    .venv\\Scripts\\python tools\\render_gif.py --icon some.png --size 330

S3 scope: only the object on its turntable (no stage effects yet).

Writes to out\\render\\ (or --out):
  <name>_turntable.mp4 / .gif   8 s turntable over a dark background
  <name>_poses.png              six fixed poses side by side
  compare_gem.mp4 / .gif        left: docs\\prototype\\gem-stand-v2.mp4 around the
                                object, right: this renderer, same timeline
                                (show phase only, where the prototype has no pop
                                or retract scaling). Made for the sample icon.
  <name>_gpu.txt                GPU time per frame (GL_TIME_ELAPSED)
"""
from __future__ import annotations

import argparse
import logging
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import cv2  # noqa: E402
import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402

from vitrine import icons  # noqa: E402
from vitrine.renderer import timeline  # noqa: E402
from vitrine.renderer.styles import gem  # noqa: E402

log = logging.getLogger("vitrine.render_gif")

PROTO_DIR = ROOT / "docs" / "prototype"
PROTO_VIDEO = PROTO_DIR / "gem-stand-v2.mp4"
SAMPLE_ICON = PROTO_DIR / "sample_icon.png"
# prototype timeline (proto_v2.py): object pops at 1.6 s, fully shown 2.1 - 6.45 s,
# centred at (135, 188) in the 800 x 500 video
PROTO_POP_AT, PROTO_SHOW = 1.6, (2.1, 6.4)
PROTO_CENTER = (135, 188)
CROP = 240


def over(prem: np.ndarray, bg: np.ndarray, x: int, y: int) -> np.ndarray:
    """Composite a premultiplied RGBA layer onto an RGB background at (x, y) (top-left)."""
    out = bg.astype(np.float32).copy()
    h, w = prem.shape[:2]
    x0, y0 = max(0, x), max(0, y)
    x1, y1 = min(out.shape[1], x + w), min(out.shape[0], y + h)
    if x1 <= x0 or y1 <= y0:
        return out.astype(np.uint8)
    p = prem[y0 - y:y1 - y, x0 - x:x1 - x].astype(np.float32)
    a = p[..., 3:4] / 255.0
    out[y0:y1, x0:x1] = p[..., :3] + out[y0:y1, x0:x1] * (1.0 - a)
    return np.clip(out + 0.5, 0, 255).astype(np.uint8)


def dark_background(n: int) -> np.ndarray:
    yy, xx = np.mgrid[0:n, 0:n] / n
    c = np.array([8, 14, 34]) + np.array([20, 40, 90]) * (xx * 0.6 + (1 - yy) * 0.4)[..., None]
    return c.astype(np.uint8)


def write_video(frames: list[np.ndarray], path: Path, fps: int) -> None:
    h, w = frames[0].shape[:2]
    vw = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), fps, (w, h))
    for f in frames:
        vw.write(cv2.cvtColor(f, cv2.COLOR_RGB2BGR))
    vw.release()


def write_gif(frames: list[np.ndarray], path: Path, fps: int) -> None:
    ims = [Image.fromarray(f) for f in frames]
    ims[0].save(path, save_all=True, append_images=ims[1:], duration=round(1000 / fps), loop=0,
                optimize=False, disposal=2)


def proto_frames(times: list[float]) -> list[np.ndarray] | None:
    if not PROTO_VIDEO.exists():
        return None
    cap = cv2.VideoCapture(str(PROTO_VIDEO))
    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    out = []
    cx, cy = PROTO_CENTER
    for t in times:
        cap.set(cv2.CAP_PROP_POS_FRAMES, round(t * fps))
        ok, f = cap.read()
        if not ok:
            return None
        f = cv2.cvtColor(f, cv2.COLOR_BGR2RGB)
        out.append(f[cy - CROP // 2:cy + CROP // 2, cx - CROP // 2:cx + CROP // 2])
    cap.release()
    return out


def load_asset(args) -> icons.IconAsset:
    if args.desktop:
        icons.init_com()
        lib = icons.IconLibrary()
        a = lib.get(args.desktop)
        if a is None:
            raise SystemExit(f"no desktop icon labelled {args.desktop!r}")
        return a
    path = Path(args.icon)
    if not path.exists():
        raise SystemExit(f"icon not found: {path}")
    rgba = np.asarray(Image.open(path).convert("RGBA"))
    return icons.process_icon(icons.icon_from_rgba(rgba), path.stem)


def safe_name(s: str) -> str:
    import re
    return re.sub(r'[<>:"/\\|?*\x00-\x1f ]', "_", s).strip("._")[:60] or "icon"


def main(argv: list[str] | None = None) -> int:
    if not sys.stdout.isatty():
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    src = ap.add_mutually_exclusive_group()
    src.add_argument("--icon", default=str(SAMPLE_ICON), help="PNG icon (default: prototype sample icon)")
    src.add_argument("--desktop", help="desktop icon label, fetched through the S2 pipeline")
    ap.add_argument("--out", type=Path, default=ROOT / "out" / "render")
    ap.add_argument("--size", type=int, default=220, help="object layer size in px (prototype: 220)")
    ap.add_argument("--seconds", type=float, default=8.0)
    ap.add_argument("--fps", type=int, default=30)
    ap.add_argument("--no-compare", action="store_true")
    ap.add_argument("--no-gif", action="store_true")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")

    from PySide6.QtGui import QGuiApplication
    app = QGuiApplication.instance() or QGuiApplication(sys.argv)  # noqa: F841
    from vitrine.renderer.gl import OffscreenGL, qimage_to_rgba
    from vitrine.renderer.object import ObjectRenderer

    asset = load_asset(args)
    name = safe_name(asset.name if args.desktop else Path(args.icon).stem)
    args.out.mkdir(parents=True, exist_ok=True)

    glw = OffscreenGL(16, 16, 0)
    log.info("%s", glw.info())
    r = ObjectRenderer(glw)
    r.set_icon(asset)
    log.info("icon %r: shape=%s bevel=%.3f k=%.3f source %d px",
             asset.name, asset.kind, r.shape.bevel, r.shape.k, asset.source_size)

    def frame(tau: float, size: int) -> tuple[np.ndarray, float, float]:
        yaw, tilt, bob = timeline.turntable(max(tau, 0.0))
        t0 = time.perf_counter()
        img = qimage_to_rgba(r.render(size, yaw, tilt, gem.sweep_at(tau)))
        return img, bob, (time.perf_counter() - t0) * 1000

    gpu: list[float] = []
    cpu: list[float] = []
    try:
        # ---- turntable
        n = round(args.seconds * args.fps)
        pad = args.size // 6
        bg = dark_background(args.size + 2 * pad)
        frames = []
        for i in range(n):
            img, bob, ms = frame(i / args.fps, args.size)
            gpu.append(r.last_gpu_ms)
            cpu.append(ms)
            frames.append(over(img, bg, pad, pad + round(bob)))
        mp4 = args.out / f"{name}_turntable.mp4"
        write_video(frames, mp4, args.fps)
        print(f"turntable -> {mp4}")
        if not args.no_gif:
            write_gif(frames, mp4.with_suffix(".gif"), args.fps)
            print(f"turntable -> {mp4.with_suffix('.gif')}")

        # ---- fixed poses
        poses = [(0.0, 0.0), (0.6, 0.2), (1.2, 0.2), (1.57, 0.2), (2.4, 0.25), (3.14, 0.2)]
        tiles = []
        for yaw, tilt in poses:
            img = qimage_to_rgba(r.render(args.size, yaw, tilt))
            tiles.append(over(img, dark_background(args.size), 0, 0))
        Image.fromarray(np.concatenate(tiles, axis=1)).save(args.out / f"{name}_poses.png")
        print(f"poses     -> {args.out / f'{name}_poses.png'}")

        # ---- comparison with the prototype video (sample icon only)
        if not args.no_compare and not args.desktop and Path(args.icon) == SAMPLE_ICON:
            times = [PROTO_SHOW[0] + k / args.fps
                     for k in range(round((PROTO_SHOW[1] - PROTO_SHOW[0]) * args.fps))]
            protos = proto_frames(times)
            first = proto_frames([0.0])
            if protos is None or first is None:
                print("compare   -> skipped (docs\\prototype\\gem-stand-v2.mp4 not found)")
            else:
                cmp_frames = []
                for t, pf in zip(times, protos):
                    img, bob, _ = frame(t - PROTO_POP_AT, 220)
                    off = (CROP - 220) // 2
                    mine = over(img, first[0], off, off + round(bob))
                    gap = np.full((CROP, 6, 3), 255, np.uint8)
                    cmp_frames.append(np.concatenate([pf, gap, mine], axis=1))
                cmp = args.out / "compare_gem.mp4"
                write_video(cmp_frames, cmp, args.fps)
                print(f"compare   -> {cmp}  (left: prototype video, right: this renderer)")
                if not args.no_gif:
                    write_gif(cmp_frames, cmp.with_suffix(".gif"), args.fps)
                    print(f"compare   -> {cmp.with_suffix('.gif')}")
    finally:
        r.close()
        glw.close()

    g = np.array(gpu)
    c = np.array(cpu)
    summary = (f"{len(g)} frames at {args.size} px (ray march at {args.size * 2} px): "
               f"GPU avg {g.mean():.3f} ms, p95 {np.percentile(g, 95):.3f} ms, max {g.max():.3f} ms; "
               f"render + readback on CPU avg {c.mean():.2f} ms, max {c.max():.2f} ms")
    log.info("%s", summary)
    (args.out / f"{name}_gpu.txt").write_text(
        summary + "\n" + "\n".join(f"{i:4d} {x:.4f}" for i, x in enumerate(g)) + "\n", encoding="utf-8")
    print(summary)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
