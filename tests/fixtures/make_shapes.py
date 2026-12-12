"""Generate the sample icons used by tests/test_icons.py.

    .venv\\Scripts\\python tests\\fixtures\\make_shapes.py

All shapes are drawn here (no third-party art), 4x supersampled for clean
antialiased edges, and saved as 256 px straight-alpha PNGs next to this file.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parent
S = 256
K = 4                                   # supersampling


def _gradient(size: int, c0, c1) -> Image.Image:
    t = np.linspace(0.0, 1.0, size)[None, :, None] * 0.6 + np.linspace(0.0, 1.0, size)[:, None, None] * 0.4
    col = np.array(c0) * (1 - t) + np.array(c1) * t
    return Image.fromarray(col.astype(np.uint8), "RGB").convert("RGBA")


def _finish(mask: Image.Image, c0=(110, 70, 250), c1=(250, 120, 180), size: int = S) -> Image.Image:
    img = _gradient(size * K, c0, c1)
    img.putalpha(mask)
    return img.resize((size, size), Image.LANCZOS)


def rounded_square() -> Image.Image:
    """Like the prototype badge: full-size square, corner radius 17% of the side."""
    m = Image.new("L", (S * K, S * K), 0)
    pad = int(S * K * 0.06)
    ImageDraw.Draw(m).rounded_rectangle([pad, pad, S * K - pad - 1, S * K - pad - 1],
                                        radius=int((S * K - 2 * pad) * 0.17), fill=255)
    return _finish(m)


def folder() -> Image.Image:
    """Folder silhouette: body plus a tab on the top left."""
    m = Image.new("L", (S * K, S * K), 0)
    d = ImageDraw.Draw(m)
    u = S * K / 256
    d.rounded_rectangle([20 * u, 40 * u, 140 * u, 100 * u], radius=14 * u, fill=255)       # tab
    d.polygon([(110 * u, 40 * u), (150 * u, 40 * u), (170 * u, 70 * u), (110 * u, 70 * u)], fill=255)
    d.rounded_rectangle([20 * u, 66 * u, 236 * u, 220 * u], radius=16 * u, fill=255)       # body
    return _finish(m, (240, 180, 60), (250, 210, 110))


def circle() -> Image.Image:
    m = Image.new("L", (S * K, S * K), 0)
    pad = int(S * K * 0.08)
    ImageDraw.Draw(m).ellipse([pad, pad, S * K - pad - 1, S * K - pad - 1], fill=255)
    return _finish(m, (40, 160, 240), (80, 220, 200))


def holed() -> Image.Image:
    """Rounded square with a large transparent round hole (a ring-like badge)."""
    m = Image.new("L", (S * K, S * K), 0)
    d = ImageDraw.Draw(m)
    pad = int(S * K * 0.06)
    d.rounded_rectangle([pad, pad, S * K - pad - 1, S * K - pad - 1], radius=int(S * K * 0.15), fill=255)
    r = S * K * 0.22
    c = S * K / 2
    d.ellipse([c - r, c - r, c + r, c + r], fill=0)
    return _finish(m, (60, 200, 120), (30, 120, 200))


def small48() -> Image.Image:
    """An old-style icon: a 48 px picture centred on an empty 256 canvas."""
    inner = rounded_square().resize((48, 48), Image.LANCZOS)
    out = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    out.alpha_composite(inner, ((S - 48) // 2, (S - 48) // 2))
    return out


def faint_frame() -> Image.Image:
    """Small picture inside a barely visible full-canvas hairline frame (like Sandboxie's)."""
    out = small48()
    frame = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    ImageDraw.Draw(frame).rounded_rectangle([2, 2, S - 3, S - 3], radius=6,
                                            outline=(120, 120, 120, 70), width=3)
    frame.alpha_composite(out)
    return frame


def solid_red() -> Image.Image:
    """Opaque red rounded square: resampling must not darken its edge."""
    m = Image.new("L", (S * K, S * K), 0)
    ImageDraw.Draw(m).rounded_rectangle([200, 300, S * K - 201, S * K - 301], radius=80, fill=255)
    img = Image.new("RGBA", (S * K, S * K), (255, 0, 0, 255))
    img.putalpha(m)
    return img.resize((S, S), Image.LANCZOS)


SHAPES = {
    "rounded_square": rounded_square,
    "folder": folder,
    "circle": circle,
    "holed": holed,
    "small48": small48,
    "faint_frame": faint_frame,
    "solid_red": solid_red,
}


def main() -> None:
    for name, fn in SHAPES.items():
        fn().save(HERE / f"{name}.png")
        print("wrote", HERE / f"{name}.png")


if __name__ == "__main__":
    main()
