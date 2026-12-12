"""Offscreen-render the 3D icon object as an animation, for visual checks.

    .venv\\Scripts\\python tools\\render_gif.py                       # sample icon, turntable + comparison
    .venv\\Scripts\\python tools\\render_gif.py --desktop app         # a desktop icon by its label
    .venv\\Scripts\\python tools\\render_gif.py --icon some.png --size 330

    .venv\\Scripts\\python tools\\render_gif.py --style gem           # S4: the whole gem stand

--style gem writes to out\\render\\ (or --out):
  gem_compare.mp4 / .gif        left: docs\\prototype\\gem-stand-v2.mp4, right: Vitrine on the
                                video's first frame, same hover timeline (Show 1.6 s, Hide 6.45 s)
  gem_compare_stills.png        the same at six moments (pop, show, turn, retract)
  gem_fx000/050/100.gif         effect strength 0 / 50 / 100 %, plus gem_fx_side_by_side.gif
  gem_fx_compare.png            the three strengths at two moments
  gem_wallpapers.png            one frame over black, white, grey, pastel and the desktop
  <name>_gem_gpu.txt            frame timings + count of invalid premultiplied pixels

--style object (default, S3) writes:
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


def video_frames(times: list[float] | None = None) -> tuple[list[np.ndarray], float] | None:
    """Full RGB frames of the prototype video (all of them when `times` is None)."""
    if not PROTO_VIDEO.exists():
        return None
    cap = cv2.VideoCapture(str(PROTO_VIDEO))
    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    out = []
    if times is None:
        while True:
            ok, f = cap.read()
            if not ok:
                break
            out.append(cv2.cvtColor(f, cv2.COLOR_BGR2RGB))
    else:
        for t in times:
            cap.set(cv2.CAP_PROP_POS_FRAMES, round(t * fps))
            ok, f = cap.read()
            if not ok:
                break
            out.append(cv2.cvtColor(f, cv2.COLOR_BGR2RGB))
    cap.release()
    return out, fps


# --- S4: the whole gem stand ------------------------------------------------
# prototype geometry (proto_v2.py, icon = 48 px): icon centre (135, 228),
# object (135, 188), ring 80 px below; hover Show at 1.6 s, Hide at 6.45 s
PROTO_ICON = (135, 228)
PROTO_HIDE_AT = 6.45
GEM_CROP = (0, 20, 360, 400)        # x0, y0, x1, y1 of the 800 x 500 frame shown in GIFs


def proto_scene(width: int, height: int, f: float = 1.0):
    """SceneGeometry for the prototype layout, with the live stage size constants."""
    from vitrine import overlay
    from vitrine.renderer.gem_scene import SceneGeometry
    ox, oy = PROTO_CENTER
    st = (ox - overlay.STAGE_HALF_W * 48, oy - overlay.STAGE_UP * 48,
          ox + overlay.STAGE_HALF_W * 48, oy + overlay.STAGE_DOWN * 48)
    win = (max(0, round(st[0])), max(0, round(st[1])), min(width, round(st[2])), min(height, round(st[3])))
    geo = SceneGeometry(win[2] - win[0], win[3] - win[1], f,
                        (PROTO_ICON[0] - win[0], PROTO_ICON[1] - win[1]),
                        (ox - win[0], oy - win[1]), oy + 80 - win[1],
                        (st[0] - win[0], st[1] - win[1], st[2] - win[0], st[3] - win[1]))
    return geo, win


def premultiplied_violations(img: np.ndarray) -> int:
    """Pixels whose colour exceeds alpha (invalid premultiplied -> fringes)."""
    return int((img[..., :3].max(axis=2).astype(np.int16) > img[..., 3].astype(np.int16) + 1).sum())


def render_gem(args, asset: icons.IconAsset, name: str) -> int:
    from vitrine.renderer.gem_scene import GemScene, backdrop_for_luminance
    from vitrine.renderer.gl import OffscreenGL, qimage_to_rgba
    from vitrine.renderer.timeline import GemTimeline

    vid = video_frames()
    if vid is None:
        log.warning("docs\\prototype\\gem-stand-v2.mp4 not found: using a plain dark background")
        protos, vfps = [dark_background(800)[:500]], 30.0
    else:
        protos, vfps = vid
    desk = protos[0]                         # frame 0: the desktop before anything happens
    H, W = desk.shape[:2]
    geo, win = proto_scene(W, H)
    out = args.out
    gpu, cpu, bad = [], [], 0

    glw = OffscreenGL(16, 16, 0)
    log.info("%s", glw.info())
    sc = GemScene(glw)
    sc.set_icon(asset)

    def run(fx: float, times: list[float], measure: bool = False, backdrop: float = 1.0) -> list[np.ndarray]:
        """Hover timeline at the prototype's times; returns RGBA stage layers."""
        nonlocal bad
        tl = GemTimeline()
        layers = []
        started = False
        for t in times:
            if not started and t >= PROTO_POP_AT:
                tl.start(PROTO_POP_AT)
                started = True
            if started and t >= PROTO_HIDE_AT and not tl.retracting:
                tl.retract(PROTO_HIDE_AT)
            if not started or tl.done(t):
                layers.append(None)
                continue
            t0 = time.perf_counter()
            img = qimage_to_rgba(sc.render(tl.frame(t, fx), geo, fx, measure=measure, backdrop=backdrop))
            if measure:
                gpu.append(sc.last_gpu_ms)
                cpu.append((time.perf_counter() - t0) * 1000)
            bad += premultiplied_violations(img)
            layers.append(img)
        return layers

    def on(bg: np.ndarray, layer) -> np.ndarray:
        return bg.copy() if layer is None else over(layer, bg, win[0], win[1])

    def crop(img: np.ndarray) -> np.ndarray:
        x0, y0, x1, y1 = GEM_CROP
        return img[y0:y1, x0:x1]

    gif_every = max(1, round(args.fps / 15))
    try:
        # ---- side by side with the prototype video, its whole length
        n = len(protos) if vid else round(args.seconds * args.fps)
        times = [i / vfps for i in range(n)]
        layers = run(1.0, times, measure=True)
        frames = []
        for i, layer in enumerate(layers):
            mine = on(desk, layer)
            gap = np.full((H, 6, 3), 255, np.uint8)
            frames.append(np.concatenate([protos[min(i, len(protos) - 1)], gap, mine], axis=1))
        mp4 = out / "gem_compare.mp4"
        write_video(frames, mp4, round(vfps))
        print(f"compare    -> {mp4}  (left: prototype video, right: Vitrine)")
        if not args.no_gif:
            gif = [np.concatenate([crop(f[:, :W]), np.full((GEM_CROP[3] - GEM_CROP[1], 6, 3), 255, np.uint8),
                                   crop(f[:, W + 6:])], axis=1) for f in frames[::gif_every]]
            write_gif(gif, out / "gem_compare.gif", round(vfps / gif_every))
            print(f"compare    -> {out / 'gem_compare.gif'}")
        # stills: prototype | Vitrine at key moments
        keys = [1.75, 2.2, 3.0, 4.1, 6.5, 6.65]
        rows = []
        for t in keys:
            i = min(round(t * vfps), len(frames) - 1)
            rows.append(np.concatenate([crop(frames[i][:, :W]), np.full((GEM_CROP[3] - GEM_CROP[1], 6, 3), 255, np.uint8),
                                        crop(frames[i][:, W + 6:])], axis=1))
        Image.fromarray(np.concatenate(rows, axis=0)).save(out / "gem_compare_stills.png")
        print(f"stills     -> {out / 'gem_compare_stills.png'}  (t = {', '.join(map(str, keys))} s)")

        # ---- effect strength 0 / 50 / 100 %
        t_fx = [i / 15 for i in range(round(1.4 * 15), round(7.0 * 15))]
        sets = {}
        for pct in (0, 50, 100):
            sets[pct] = [crop(on(desk, l)) for l in run(pct / 100, t_fx)]
            if not args.no_gif:
                write_gif(sets[pct], out / f"gem_fx{pct:03d}.gif", 15)
        if not args.no_gif:
            gap = np.full((GEM_CROP[3] - GEM_CROP[1], 6, 3), 255, np.uint8)
            trio = [np.concatenate([sets[0][i], gap, sets[50][i], gap, sets[100][i]], axis=1)
                    for i in range(len(t_fx))]
            write_gif(trio, out / "gem_fx_side_by_side.gif", 15)
            print(f"fx         -> {out / 'gem_fx000.gif'}, gem_fx050.gif, gem_fx100.gif, gem_fx_side_by_side.gif")
        pick = [round((t - t_fx[0]) * 15) for t in (2.2, 3.4)]
        gap = np.full((GEM_CROP[3] - GEM_CROP[1], 6, 3), 255, np.uint8)
        sheet = np.concatenate([np.concatenate([sets[0][j], gap, sets[50][j], gap, sets[100][j]], axis=1)
                                for j in pick], axis=0)
        Image.fromarray(sheet).save(out / "gem_fx_compare.png")
        print(f"fx stills  -> {out / 'gem_fx_compare.png'}  (columns: 0 %, 50 %, 100 %)")

        # ---- wallpapers: does the glow stay clean on bright and dark?
        # (the live stage samples the wallpaper and dims less on bright ones)
        h, w = geo.height, geo.width
        yy, xx = np.mgrid[0:h, 0:w]
        walls = {
            "black": np.zeros((h, w, 3), np.uint8),
            "white": np.full((h, w, 3), 255, np.uint8),
            "grey": np.full((h, w, 3), 128, np.uint8),
            "pastel": np.stack([235 - 30 * yy / h, 215 + 25 * xx / w, 240 - 20 * xx / w], -1).astype(np.uint8),
            "desktop": desk[win[1]:win[3], win[0]:win[2]],
        }
        tiles, notes = [], []
        for wname, bg in walls.items():
            lum = float((bg.astype(np.float32) / 255 @ np.array([0.2126, 0.7152, 0.0722])).mean())
            bd = backdrop_for_luminance(lum)
            layer = run(1.0, [PROTO_POP_AT + 0.4, 3.0], backdrop=bd)[-1]
            tiles.append(over(layer, bg, 0, 0))
            notes.append(f"{wname} lum {lum:.2f} -> backdrop {bd:.2f}")
        top = np.concatenate([np.concatenate([t, np.full((h, 4, 3), 255, np.uint8)], 1) for t in tiles], 1)
        # bottom row: the layer's alpha, and 3x zooms of the ring edge on white and black
        a = np.repeat(layer[..., 3:4], 3, axis=2)
        ry, rx = geo.ring_y, geo.obj[0] + 75
        z = lambda im: cv2.resize(im[ry - 25:ry + 25, rx - 40:rx + 40], (240, 150), interpolation=cv2.INTER_NEAREST)
        zooms = np.concatenate([z(tiles[1]), np.full((150, 4, 3), 255, np.uint8), z(tiles[0])], 1)
        bottom = np.zeros((max(h, 150), top.shape[1], 3), np.uint8) + 40
        bottom[:h, :w] = a
        bottom[:150, w + 4:w + 4 + zooms.shape[1]] = zooms
        Image.fromarray(np.concatenate([top, bottom], 0)).save(out / "gem_wallpapers.png")
        print(f"wallpapers -> {out / 'gem_wallpapers.png'}  (black, white, grey, pastel, desktop; "
              f"bottom: alpha on the desktop + ring edge zoomed on white / black)")
        print("             " + "; ".join(notes))
    finally:
        sc.close()
        glw.close()

    g, c = np.array(gpu), np.array(cpu)
    summary = (f"gem stage {geo.width}x{geo.height} px, {len(g)} frames: GPU avg {g.mean():.3f} ms, "
               f"p95 {np.percentile(g, 95):.3f}, max {g.max():.3f} ms; render + readback avg {c.mean():.2f} ms, "
               f"max {c.max():.2f} ms; invalid premultiplied pixels: {bad}")
    (out / f"{name}_gem_gpu.txt").write_text(summary + "\n", encoding="utf-8")
    log.info("%s", summary)
    print(summary)
    return 0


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
    ap.add_argument("--style", choices=("object", "gem"), default="object",
                    help="object: the 3D object alone (S3); gem: the whole gem stand with effects (S4)")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")

    from PySide6.QtGui import QGuiApplication
    app = QGuiApplication.instance() or QGuiApplication(sys.argv)  # noqa: F841
    from vitrine.renderer.gl import OffscreenGL, qimage_to_rgba
    from vitrine.renderer.object import ObjectRenderer

    asset = load_asset(args)
    name = safe_name(asset.name if args.desktop else Path(args.icon).stem)
    args.out.mkdir(parents=True, exist_ok=True)
    if args.style == "gem":
        return render_gem(args, asset, name)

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
