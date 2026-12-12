"""3D gem display-stand prototype for desktop icons (offline render, numpy SDF raymarcher)."""
import numpy as np, math, os, sys
from PIL import Image, ImageDraw, ImageFilter, ImageFont
from multiprocessing import Pool

OUT = "/home/user/icon-stand/frames"
W, H = 800, 500
FPS = 30
DUR = 8.0
NF = int(FPS * DUR)
FONT = "/usr/share/fonts/opentype/inter/Inter-Medium.otf"
FONT_B = "/usr/share/fonts/opentype/inter/Inter-Bold.otf"

def srgb2lin(c): return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)
def lin2srgb(c):
    c = np.clip(c, 0, 1)
    return np.where(c <= 0.0031308, c * 12.92, 1.055 * c ** (1 / 2.4) - 0.055)
def smooth(a, b, x):
    t = np.clip((x - a) / (b - a), 0, 1); return t * t * (3 - 2 * t)

# ---------------------------------------------------------------- sample icon
def make_icon(size=256):
    S = size * 4
    yy, xx = np.mgrid[0:S, 0:S] / S
    t = (xx * 0.55 + yy * 0.45)
    c0 = np.array([0.42, 0.25, 1.0]); c1 = np.array([0.95, 0.35, 0.75]); c2 = np.array([1.0, 0.72, 0.30])
    col = np.where(t[..., None] < 0.5, c0 + (c1 - c0) * (t[..., None] / 0.5), c1 + (c2 - c1) * ((t[..., None] - 0.5) / 0.5))
    # soft top light
    col = col + 0.18 * np.exp(-((xx - 0.3) ** 2 + (yy - 0.15) ** 2) / 0.08)[..., None]
    img = Image.fromarray((np.clip(col, 0, 1) * 255).astype(np.uint8)).convert("RGBA")
    mask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, S - 1, S - 1], radius=int(S * 0.17), fill=255)
    img.putalpha(mask)
    d = ImageDraw.Draw(img)
    # glyph: four-point star + small star + orbit arc
    cx, cy, r = S * 0.47, S * 0.52, S * 0.30
    pts = []
    for k in range(8):
        a = k * math.pi / 4 - math.pi / 2
        rr = r if k % 2 == 0 else r * 0.28
        pts.append((cx + rr * math.cos(a), cy + rr * math.sin(a)))
    d.polygon(pts, fill=(255, 255, 255, 255))
    cx2, cy2, r2 = S * 0.74, S * 0.27, S * 0.09
    pts = []
    for k in range(8):
        a = k * math.pi / 4 - math.pi / 2
        rr = r2 if k % 2 == 0 else r2 * 0.3
        pts.append((cx2 + rr * math.cos(a), cy2 + rr * math.sin(a)))
    d.polygon(pts, fill=(255, 255, 255, 235))
    d.arc([S * 0.12, S * 0.62, S * 0.88, S * 0.98], 200, 340, fill=(255, 255, 255, 170), width=int(S * 0.025))
    return img.resize((size, size), Image.LANCZOS)

ICON = make_icon(256)
TEX = np.asarray(ICON).astype(np.float32) / 255.0
TEX_RGB = srgb2lin(TEX[..., :3]) * TEX[..., 3:4]  # premultiplied linear
TEX_A = TEX[..., 3]

def sample_tex(u, v):
    u = np.clip(u, 0.0, 1.0) * 255.0; v = np.clip(v, 0.0, 1.0) * 255.0
    x0 = np.floor(u).astype(int); y0 = np.floor(v).astype(int)
    x1 = np.minimum(x0 + 1, 255); y1 = np.minimum(y0 + 1, 255)
    fx = (u - x0)[:, None]; fy = (v - y0)[:, None]
    c = (TEX_RGB[y0, x0] * (1 - fx) * (1 - fy) + TEX_RGB[y0, x1] * fx * (1 - fy) +
         TEX_RGB[y1, x0] * (1 - fx) * fy + TEX_RGB[y1, x1] * fx * fy)
    a = (TEX_A[y0, x0] * (1 - fx[:, 0]) * (1 - fy[:, 0]) + TEX_A[y0, x1] * fx[:, 0] * (1 - fy[:, 0]) +
         TEX_A[y1, x0] * (1 - fx[:, 0]) * fy[:, 0] + TEX_A[y1, x1] * fx[:, 0] * fy[:, 0])
    return c, a

# ---------------------------------------------------------------- SDF badge
HT = 0.17    # half thickness
RC = 0.34    # corner radius (matches icon)
EB = 0.11    # bevel rounding

def sdf(p):
    e = EB
    q = np.abs(p[:, :2]) - (1.0 - e) + (RC - e)
    d2 = np.sqrt((np.maximum(q, 0) ** 2).sum(1)) + np.minimum(q.max(1), 0) - (RC - e)
    wz = np.abs(p[:, 2]) - (HT - e)
    m0 = np.maximum(d2, 0); m1 = np.maximum(wz, 0)
    return np.minimum(np.maximum(d2, wz), 0) + np.sqrt(m0 * m0 + m1 * m1) - e

def normal(p):
    h = 1e-3
    k = np.array([[1, -1, -1], [-1, -1, 1], [-1, 1, -1], [1, 1, 1]], dtype=np.float64)
    n = np.zeros_like(p)
    for kk in k:
        n += kk * sdf(p + kk * h)[:, None]
    return n / np.linalg.norm(n, axis=1, keepdims=True)

def env(d):
    x, y, z = d[:, 0], d[:, 1], d[:, 2]
    base = np.array([0.015, 0.02, 0.05]) + np.array([0.09, 0.11, 0.20]) * smooth(-0.3, 1.0, y)[:, None]
    c = base
    c = c + np.array([2.6, 2.6, 2.7]) * smooth(0.72, 0.9, y)[:, None]
    az = np.arctan2(x, z)
    band = (smooth(-0.35, 0.0, y) * smooth(0.85, 0.5, y))[:, None]
    for a, w, col in [(-1.05, 0.09, (3.2, 3.4, 3.8)), (1.15, 0.07, (3.8, 3.0, 2.2)),
                      (2.6, 0.10, (0.6, 2.2, 3.2)), (-2.4, 0.06, (2.4, 1.2, 3.2)), (0.35, 0.035, (1.4, 1.4, 1.5))]:
        dd = np.angle(np.exp(1j * (az - a)))
        c = c + np.array(col) * np.exp(-(dd / w) ** 2)[:, None] * band
    c = c + np.array([0.08, 0.45, 0.65]) * smooth(-0.15, -0.6, y)[:, None]
    return c

def rot(yaw, tilt):
    cy, sy = math.cos(yaw), math.sin(yaw)
    ct, st = math.cos(tilt), math.sin(tilt)
    Ry = np.array([[cy, 0, sy], [0, 1, 0], [-sy, 0, cy]])
    Rx = np.array([[1, 0, 0], [0, ct, -st], [0, st, ct]])
    return Rx @ Ry

GS = 440          # gem layer render res (2x supersample of 220)
VW = 1.75          # half view width in world units at object plane
CAMD = 6.0

_yy, _xx = np.mgrid[0:GS, 0:GS]
_U = ((_xx + 0.5) / GS * 2 - 1).ravel(); _V = (1 - (_yy + 0.5) / GS * 2).ravel()
_D = np.stack([_U * VW / CAMD, _V * VW / CAMD, -np.ones_like(_U)], 1)
_D /= np.linalg.norm(_D, axis=1, keepdims=True)

def render_gem(yaw, tilt, sweep=None):
    R = rot(yaw, tilt); RT = R.T
    o_w = np.array([0, 0, CAMD])
    o = RT @ o_w
    d = _D @ RT.T
    N = d.shape[0]
    # bounding sphere
    b = (o * d).sum(1); cc = o @ o - 1.45 ** 2
    disc = b * b - cc
    idx = np.nonzero(disc > 0)[0]
    t = -b[idx] - np.sqrt(disc[idx])
    tmax = -b[idx] + np.sqrt(disc[idx])
    hit_idx = []; hit_t = []
    act = np.arange(len(idx))
    for _ in range(90):
        if act.size == 0: break
        p = o + d[idx[act]] * t[act, None]
        dist = sdf(p)
        h = dist < 4e-4
        if h.any():
            hit_idx.append(idx[act[h]]); hit_t.append(t[act[h]])
        t[act] += dist
        keep = (~h) & (t[act] < tmax[act])
        act = act[keep]
    col = np.zeros((N, 3)); alpha = np.zeros(N)
    if hit_idx:
        hi = np.concatenate(hit_idx); ht = np.concatenate(hit_t)
        p = o + d[hi] * ht[:, None]
        n = normal(p)
        v = -d[hi]
        nv = np.clip((n * v).sum(1), 0, 1)
        r = 2 * nv[:, None] * n - v
        r_w = r @ R.T
        L = RT @ (np.array([-0.55, 0.75, 0.75]) / np.linalg.norm([-0.55, 0.75, 0.75]))
        L2 = RT @ (np.array([0.8, -0.1, 0.6]) / np.linalg.norm([0.8, -0.1, 0.6]))
        diff = np.clip(n @ L, 0, 1); diff2 = np.clip(n @ L2, 0, 1)
        hv = v + L; hv /= np.linalg.norm(hv, axis=1, keepdims=True)
        spec = np.clip((n * hv).sum(1), 0, 1) ** 90
        wf = smooth(0.80, 0.97, n[:, 2]); wb = smooth(0.80, 0.97, -n[:, 2])
        ws = 1 - wf - wb
        uf = (p[:, 0] + 1) / 2; vf = (1 - p[:, 1]) / 2
        ub = (1 - p[:, 0]) / 2
        tf, af = sample_tex(uf, vf)
        tb, ab = sample_tex(ub, vf)
        edge, _ = sample_tex(uf * 0.92 + 0.04, vf * 0.92 + 0.04)
        F = 0.05 + 0.95 * (1 - nv) ** 5
        E = env(r_w)
        front = tf * (0.30 + 0.95 * diff + 0.25 * diff2)[:, None] + tf * 0.12 + (F * 0.9)[:, None] * E + spec[:, None] * 2.0
        back = tb * 0.75 * (0.30 + 0.95 * diff + 0.25 * diff2)[:, None] + (F * 0.9)[:, None] * E + spec[:, None] * 2.0
        metal = edge * 0.55 + 0.45 * np.array([0.9, 0.92, 1.0])
        side = metal * E * (0.35 + 0.65 * F)[:, None] * 1.1 + edge * (0.10 + 0.35 * diff)[:, None] + spec[:, None] * 3.0
        c = front * wf[:, None] + back * wb[:, None] + side * ws[:, None]
        if sweep is not None:  # diagonal glint band across the face (local coords)
            s = p[:, 0] * 0.7 + p[:, 1] * 0.7
            band = np.exp(-((s - sweep) / 0.14) ** 2) * 1.6 + np.exp(-((s - sweep - 0.3) / 0.04) ** 2) * 1.2
            c = c + band[:, None] * (wf + wb)[:, None] * np.array([1.0, 1.0, 1.0])
        col[hi] = c; alpha[hi] = 1.0
    col = col.reshape(GS, GS, 3); alpha = alpha.reshape(GS, GS)
    # tone map (filmic-ish), to sRGB
    col = 1 - np.exp(-col * 1.9)
    rgb = lin2srgb(col)
    prem = rgb * alpha[..., None]
    prem = prem.reshape(GS // 2, 2, GS // 2, 2, 3).mean((1, 3))
    a = alpha.reshape(GS // 2, 2, GS // 2, 2).mean((1, 3))
    return prem, a   # premultiplied sRGB, 220x220

# ---------------------------------------------------------------- desktop
def wallpaper():
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float64)
    x = xx / W; y = yy / H
    c = np.array([0.01, 0.03, 0.12]) + np.array([0.04, 0.10, 0.28]) * (x * 0.6 + (1 - y) * 0.4)[..., None]
    cx0, cy0 = 0.66, 0.58
    for k in range(9):
        a = -1.35 + k * 0.34
        cx = cx0 + 0.16 * math.cos(a); cy = cy0 + 0.16 * math.sin(a) * W / H * 0.6
        ca, sa = math.cos(a), math.sin(a)
        dx = x - cx; dy = (y - cy) * H / W
        u = dx * ca + dy * sa; v = -dx * sa + dy * ca
        r = (u / 0.22) ** 2 + (v / 0.075) ** 2
        alpha = smooth(1.0, 0.85, r) * 0.42
        shade = 0.45 + 0.55 * smooth(-0.07, 0.07, v) + 0.35 * smooth(0.6, 1.0, r)
        pc = np.array([0.10, 0.32, 0.95]) * shade[..., None] + np.array([0.15, 0.25, 0.3]) * (k / 9)
        c = c * (1 - alpha[..., None]) + pc * alpha[..., None]
    g = np.exp(-(((x - cx0) / 0.10) ** 2 + ((y - cy0) / 0.14) ** 2))
    c = c + g[..., None] * np.array([0.15, 0.30, 0.55])
    img = Image.fromarray((np.clip(c, 0, 1) * 255).astype(np.uint8))
    return img.filter(ImageFilter.GaussianBlur(2.5))

def generic_icon(kind, size=48):
    S = size * 4
    im = Image.new("RGBA", (S, S), (0, 0, 0, 0)); d = ImageDraw.Draw(im)
    if kind == "bin":
        d.rounded_rectangle([S*.24, S*.22, S*.76, S*.92], radius=S*.08, fill=(200, 215, 235, 235), outline=(240, 245, 255, 255), width=6)
        d.rounded_rectangle([S*.18, S*.14, S*.82, S*.24], radius=S*.04, fill=(225, 235, 250, 255))
        for xx in (0.38, 0.5, 0.62):
            d.line([S*xx, S*.34, S*xx, S*.82], fill=(130, 150, 180, 255), width=8)
    elif kind == "folder":
        d.rounded_rectangle([S*.06, S*.18, S*.5, S*.40], radius=S*.06, fill=(230, 170, 40, 255))
        d.rounded_rectangle([S*.06, S*.28, S*.94, S*.86], radius=S*.08, fill=(252, 205, 75, 255))
    elif kind == "pc":
        d.rounded_rectangle([S*.08, S*.14, S*.92, S*.70], radius=S*.06, fill=(30, 40, 60, 255), outline=(200, 210, 230, 255), width=8)
        d.rectangle([S*.14, S*.20, S*.86, S*.64], fill=(40, 120, 220, 255))
        d.rectangle([S*.42, S*.70, S*.58, S*.82], fill=(190, 200, 215, 255))
        d.rounded_rectangle([S*.28, S*.80, S*.72, S*.88], radius=S*.03, fill=(210, 220, 235, 255))
    elif kind == "notes":
        d.rounded_rectangle([S*.12, S*.08, S*.88, S*.92], radius=S*.14, fill=(255, 214, 64, 255))
        for k in range(4):
            d.line([S*.26, S*(.34+k*.14), S*.74, S*(.34+k*.14)], fill=(140, 100, 10, 255), width=9)
    elif kind == "music":
        d.rounded_rectangle([S*.08, S*.08, S*.92, S*.92], radius=S*.2, fill=(240, 70, 110, 255))
        d.ellipse([S*.26, S*.58, S*.46, S*.76], fill="white"); d.ellipse([S*.56, S*.50, S*.76, S*.68], fill="white")
        d.polygon([(S*.40, S*.66), (S*.46, S*.66), (S*.46, S*.32), (S*.76, S*.24), (S*.76, S*.58), (S*.70, S*.58), (S*.70, S*.31), (S*.40, S*.38)], fill="white")
    elif kind == "term":
        d.rounded_rectangle([S*.08, S*.12, S*.92, S*.88], radius=S*.12, fill=(28, 30, 40, 255), outline=(90, 95, 120, 255), width=6)
        d.line([(S*.24, S*.38), (S*.40, S*.50), (S*.24, S*.62)], fill=(120, 230, 140, 255), width=14)
        d.line([S*.46, S*.64, S*.70, S*.64], fill=(220, 220, 230, 255), width=12)
    elif kind == "globe":
        d.ellipse([S*.08, S*.08, S*.92, S*.92], fill=(30, 140, 240, 255))
        d.ellipse([S*.08, S*.08, S*.92, S*.92], outline="white", width=8)
        d.ellipse([S*.32, S*.08, S*.68, S*.92], outline="white", width=7)
        d.line([S*.08, S*.5, S*.92, S*.5], fill="white", width=7)
        d.line([S*.15, S*.3, S*.85, S*.3], fill="white", width=6); d.line([S*.15, S*.7, S*.85, S*.7], fill="white", width=6)
    elif kind == "game":
        d.rounded_rectangle([S*.08, S*.08, S*.92, S*.92], radius=S*.2, fill=(40, 200, 150, 255))
        d.rounded_rectangle([S*.18, S*.36, S*.82, S*.70], radius=S*.16, fill="white")
        d.rectangle([S*.30, S*.50, S*.42, S*.56], fill=(40, 200, 150, 255)); d.rectangle([S*.33, S*.47, S*.39, S*.59], fill=(40, 200, 150, 255))
        d.ellipse([S*.60, S*.46, S*.68, S*.54], fill=(240, 80, 110, 255)); d.ellipse([S*.68, S*.54, S*.76, S*.62], fill=(240, 180, 60, 255))
    return im.resize((size, size), Image.LANCZOS)

CELL_W, CELL_H = 78, 84
COLS = [(14, ["bin", "pc", "folder", "notes", "globe"], ["Recycle Bin", "This PC", "Projects", "Notes", "Browser"]),
        (14 + 82, ["music", "term", "AURORA", "game"], ["Music", "Terminal", "Aurora", "Games"])]
TARGET = (1, 2)   # column, row

def cell_rect(ci, ri):
    x = COLS[ci][0]; y = 10 + ri * 94
    return x, y, x + CELL_W, y + CELL_H

def draw_desktop(hover=False, ghost=0.0):
    img = wallpaper().convert("RGBA")
    font = ImageFont.truetype(FONT, 12)
    for ci, (x0, kinds, labels) in enumerate(COLS):
        for ri, (k, lab) in enumerate(zip(kinds, labels)):
            x, y, x2, y2 = cell_rect(ci, ri)
            if hover and (ci, ri) == TARGET:
                hl = Image.new("RGBA", img.size, (0, 0, 0, 0))
                ImageDraw.Draw(hl).rounded_rectangle([x, y, x2, y2], radius=4, fill=(255, 255, 255, 34), outline=(255, 255, 255, 60))
                img = Image.alpha_composite(img, hl)
            ic = ICON.resize((48, 48), Image.LANCZOS) if k == "AURORA" else generic_icon(k)
            if (ci, ri) == TARGET and ghost > 0:
                a = np.asarray(ic).copy(); a[..., 3] = (a[..., 3] * (1 - 0.65 * ghost)).astype(np.uint8)
                ic = Image.fromarray(a)
            img.alpha_composite(ic, (x + (CELL_W - 48) // 2, y + 6))
            tl = Image.new("RGBA", img.size, (0, 0, 0, 0)); td = ImageDraw.Draw(tl)
            tw = td.textlength(lab, font=font)
            td.text((x + (CELL_W - tw) / 2 + 1, y + 60), lab, font=font, fill=(0, 0, 0, 200))
            tl = tl.filter(ImageFilter.GaussianBlur(1.2))
            td = ImageDraw.Draw(tl); td.text((x + (CELL_W - tw) / 2, y + 59), lab, font=font, fill=(255, 255, 255, 255))
            img = Image.alpha_composite(img, tl)
    return img

def cursor_img():
    S = 4
    pts = [(0, 0), (0, 17), (4, 13), (7, 20), (9.5, 19), (6.6, 12.4), (12, 12.4)]
    im = Image.new("RGBA", (16 * S, 24 * S), (0, 0, 0, 0)); d = ImageDraw.Draw(im)
    pp = [(1 + x * S, 1 + y * S) for x, y in pts]
    d.polygon(pp, fill=(255, 255, 255, 255), outline=(0, 0, 0, 255), width=S)
    im = im.resize((16, 24), Image.LANCZOS)
    sh = Image.new("RGBA", im.size, (0, 0, 0, 0)); sh.putalpha(im.getchannel("A").point(lambda v: v * 0.35))
    out = Image.new("RGBA", (20, 28), (0, 0, 0, 0)); out.alpha_composite(sh.filter(ImageFilter.GaussianBlur(1.2)), (2, 2)); out.alpha_composite(im, (0, 0))
    return out

# ---------------------------------------------------------------- effects
def add_glow_ellipse(buf, cx, cy, rx, ry, phase, strength):
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float64)
    dx = (xx - cx) / rx; dy = (yy - cy) / ry
    rho = np.sqrt(dx * dx + dy * dy)
    ang = np.arctan2(dy, dx)
    ring = np.exp(-((rho - 1) / 0.07) ** 2) * 1.5
    halo = np.exp(-((rho - 1) / 0.35) ** 2) * 0.85
    disc = np.where(rho < 1, 0.18 + 0.18 * rho, 0)
    arc = 0.55 + 0.45 * np.cos(ang - phase) ** 8 * 2.0
    front = 0.75 + 0.25 * np.sin(ang)          # nearer (bottom) half brighter
    cyan = np.array([0.30, 0.80, 1.00]); white = np.array([0.85, 0.97, 1.0])
    add = (ring * arc * front)[..., None] * white * 0.9 + (halo * front)[..., None] * cyan + disc[..., None] * cyan * 0.6
    # light column
    col = np.clip(1 - np.abs(dx) * 0.95, 0, 1) ** 2 * np.exp(-np.clip(cy - yy, 0, None) / 110.0) * (yy < cy) * 0.24
    add = add + col[..., None] * cyan
    # expanding ripple rings
    for k in range(2):
        q = ((phase / 2.2) / 1.4 + k * 0.5) % 1.0
        rr = 1.0 + q * 0.9
        add = add + (np.exp(-((rho - rr) / 0.05) ** 2) * (1 - q) ** 2 * 0.9 * front)[..., None] * cyan
    buf += add * strength

YY, XX = np.mgrid[0:H, 0:W].astype(np.float64)
def rays(buf, cx, cy, tau, k):
    dx = XX - cx; dy = YY - cy
    r = np.sqrt(dx * dx + dy * dy) + 1e-6
    a = np.arctan2(dy, dx)
    pat = (np.cos(a * 7 + tau * 0.8) ** 2) ** 6 + 0.7 * (np.cos(a * 11 - tau * 1.1) ** 2) ** 10
    fall = np.exp(-r / 85.0) * smooth(30, 70, r)
    core = np.exp(-(r / 70.0) ** 2) * 0.35
    g = (pat * fall * 0.55 + core) * k
    buf += g[..., None] * np.array([0.55, 0.80, 1.0])

def bloom(buf):
    bright = np.clip(buf - 0.72, 0, None) * 1.8
    im = Image.fromarray((np.clip(bright, 0, 1) * 255).astype(np.uint8))
    b1 = np.asarray(im.filter(ImageFilter.GaussianBlur(5))).astype(np.float64) / 255
    b2 = np.asarray(im.filter(ImageFilter.GaussianBlur(16))).astype(np.float64) / 255
    buf += b1 * 0.7 + b2 * 0.9

def shadow(buf, cx, cy, rx, ry, k):
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float64)
    g = np.exp(-(((xx - cx) / rx) ** 2 + ((yy - cy) / ry) ** 2) * 1.6)
    buf *= (1 - 0.55 * k * g)[..., None]

def backdrop(buf, cx, cy, k):
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float64)
    g = np.exp(-(((xx - cx) / 150) ** 2 + ((yy - cy) / 150) ** 2))
    buf *= (1 - 0.45 * k * g)[..., None]

def star(buf, x, y, size, color, inten):
    r = int(size * 4) + 2
    x0, y0 = int(x) - r, int(y) - r
    if x0 < 0 or y0 < 0 or x0 + 2 * r + 1 > W or y0 + 2 * r + 1 > H: return
    yy, xx = np.mgrid[0:2 * r + 1, 0:2 * r + 1].astype(np.float64)
    dx = xx + x0 - x; dy = yy + y0 - y
    s = size
    a = np.exp(-(dx / (0.18 * s)) ** 2) * np.exp(-np.abs(dy) / s) + np.exp(-(dy / (0.18 * s)) ** 2) * np.exp(-np.abs(dx) / s)
    a += 1.2 * np.exp(-(dx * dx + dy * dy) / (0.5 * s * s))
    buf[y0:y0 + 2 * r + 1, x0:x0 + 2 * r + 1] += a[..., None] * np.array(color) * inten

rng = np.random.default_rng(7)
SPARK = [dict(a=rng.uniform(0, 2 * math.pi), R=rng.uniform(0.75, 1.1), ph=rng.uniform(0, 1), life=rng.uniform(1.6, 2.6),
              size=rng.uniform(2.8, 6.8), col=[(1, 1, 1), (0.6, 0.9, 1.0), (1.0, 0.85, 0.55), (0.95, 0.7, 1.0)][rng.integers(0, 4)])
         for _ in range(34)]

def ease_out_back(x, s=1.5):
    x = x - 1; return x * x * ((s + 1) * x + s) + 1
def ease_in_out(x): return x * x * (3 - 2 * x)

# ---------------------------------------------------------------- timeline
T_ARRIVE, T_DWELL, T_POP, T_LEAVE, T_RET = 1.0, 0.6, 0.5, 6.4, 0.35
DESK_HOVER = None; DESK_IDLE = None; DESK_GHOST = None
CUR = None

def frame(i):
    global DESK_HOVER, DESK_IDLE, DESK_GHOST, CUR
    if DESK_IDLE is None:
        DESK_IDLE = np.asarray(draw_desktop(False).convert("RGB")).astype(np.float64) / 255
        DESK_HOVER = np.asarray(draw_desktop(True).convert("RGB")).astype(np.float64) / 255
        DESK_GHOST = np.asarray(draw_desktop(True, ghost=1.0).convert("RGB")).astype(np.float64) / 255
        CUR = cursor_img()
    t = i / FPS
    x, y, x2, y2 = cell_rect(*TARGET)
    icx, icy = (x + x2) / 2, y + 6 + 24
    # cursor path
    start = np.array([520.0, 430.0]); tgt = np.array([icx + 6, icy + 4]); away = np.array([430.0, 330.0])
    if t < T_ARRIVE: c = start + (tgt - start) * ease_in_out(t / T_ARRIVE)
    elif t < T_LEAVE: c = tgt
    else: c = tgt + (away - tgt) * ease_in_out(min(1, (t - T_LEAVE) / 0.6))
    inside = (x <= c[0] <= x2) and (y <= c[1] <= y2)
    t_pop0 = T_ARRIVE + T_DWELL
    # show progress p (0..1)
    if t < t_pop0: p = 0.0; phase = "idle"
    elif t < t_pop0 + T_POP: p = (t - t_pop0) / T_POP; phase = "pop"
    elif t < T_LEAVE + 0.05: p = 1.0; phase = "show"
    elif t < T_LEAVE + 0.05 + T_RET: p = 1 - (t - T_LEAVE - 0.05) / T_RET; phase = "ret"
    else: p = 0.0; phase = "idle"
    ghost = 0.0
    if phase != "idle": ghost = min(1, p * 2) if phase != "ret" else p
    base = DESK_GHOST * ghost + (DESK_HOVER if inside else DESK_IDLE) * (1 - ghost)
    buf = base.copy()
    if phase != "idle":
        tau = t - t_pop0
        om = 2 * math.pi / 3.6
        th = om * (tau - 0.35 * (1 - math.exp(-tau / 0.35)))
        yaw = th - 0.35 * math.sin(2 * th)
        if phase == "ret":
            tr = T_LEAVE + 0.05 - t_pop0
            th0 = om * (tr - 0.35 * (1 - math.exp(-tr / 0.35))); y0 = th0 - 0.35 * math.sin(2 * th0)
            yt = math.ceil(y0 / math.pi) * math.pi
            yaw = yt + (y0 - yt) * ease_in_out(p)
        tilt = 0.20 + 0.07 * math.sin(2 * math.pi * tau / 3.1)
        if phase == "pop": tilt *= ease_in_out(p);
        if phase == "ret": tilt *= p
        bob = 4 * math.sin(2 * math.pi * tau / 2.2) * (p if phase != "show" else 1)
        if phase == "pop": s = ease_out_back(p); k = ease_in_out(p)
        else: s = ease_in_out(p); k = p
        scx, scy = icx, icy - 40
        gx = icx + (scx - icx) * s; gy = icy + (scy - icy) * s + bob
        scale = (48 / (220 / VW)) + (1 - 48 / (220 / VW)) * s
        sweep = None
        if phase in ("pop", "show"):
            q = (tau % 1.8) / 0.8
            if q < 1: sweep = -2.2 + 4.4 * q
        prem, a = render_gem(yaw, tilt, sweep)
        ring_y = scy + 80
        backdrop(buf, scx, scy + 10, k)
        rays(buf, gx, gy, tau, k)
        shadow(buf, scx, ring_y, 58 * (0.35 + 0.65 * abs(math.cos(yaw))) * (0.4 + 0.6 * k), 11, k * (1 - abs(bob) / 30))
        add_glow_ellipse(buf, scx, ring_y, 72 * (0.5 + 0.5 * ease_out_back(min(1, p * 1.1))), 19 * (0.5 + 0.5 * k), tau * 2.2, k)
        # sparkles behind
        sp_front = []
        for sp in SPARK:
            life = ((tau / sp["life"]) + sp["ph"]) % 1.0
            ang = sp["a"] + tau * 0.7
            sx = scx + math.cos(ang) * 82 * sp["R"]
            sy = ring_y - 10 - life * 130 + math.sin(ang) * 16
            inten = 1.5 * math.sin(life * math.pi) ** 2 * (0.6 + 0.4 * math.sin(tau * 9 + sp["ph"] * 20)) * k
            item = (sx, sy, sp["size"] * (0.6 + 0.6 * math.sin(life * math.pi)), sp["col"], inten)
            (sp_front if math.sin(ang) > 0 else []).append(item)
            if math.sin(ang) <= 0: star(buf, *item[:3], item[3], item[4] * 0.6)
        # gem composite
        size = max(8, int(round(220 * scale)))
        P = Image.fromarray((np.clip(np.concatenate([prem, a[..., None]], 2), 0, 1) * 255).astype(np.uint8), "RGBA")
        P = P.resize((size, size), Image.LANCZOS)
        arr = np.asarray(P).astype(np.float64) / 255
        ox, oy = int(round(gx - size / 2)), int(round(gy - size / 2))
        sl_y = slice(max(0, oy), min(H, oy + size)); sl_x = slice(max(0, ox), min(W, ox + size))
        sub = arr[sl_y.start - oy: sl_y.stop - oy, sl_x.start - ox: sl_x.stop - ox]
        fade = min(1, p * 4) if phase == "pop" else 1.0
        buf[sl_y, sl_x] = buf[sl_y, sl_x] * (1 - sub[..., 3:4] * fade) + sub[..., :3] * fade
        for item in sp_front: star(buf, *item[:3], item[3], item[4])
        # glint on brightest rim spot
        lum = sub[..., :3].mean(2) * sub[..., 3]
        if lum.size and k > 0.6:
            jy, jx = np.unravel_index(np.argmax(lum), lum.shape)
            m = lum[jy, jx]
            if m > 0.75:
                g = (m - 0.75) / 0.25
                star(buf, sl_x.start + jx, sl_y.start + jy, 4 + 20 * g, (1, 1, 1), 1.4 * g * k)
        bloom(buf)
    img = Image.fromarray((np.clip(buf, 0, 1) * 255).astype(np.uint8)).convert("RGBA")
    img.alpha_composite(CUR, (int(c[0]), int(c[1])))
    img.convert("RGB").save(f"{OUT}/f{i:04d}.png")
    return i

if __name__ == "__main__":
    os.makedirs(OUT, exist_ok=True)
    ICON.save("/home/user/icon-stand/sample_icon.png")
    frames = [int(a) for a in sys.argv[1:]] if len(sys.argv) > 1 else range(NF)
    with Pool(4) as pool:
        for _ in pool.imap_unordered(frame, frames): pass
