"""Style 2 (card draw) and style 3 (hologram) prototypes. Reuses helpers from proto.py."""
import numpy as np, math, os, sys
from PIL import Image, ImageDraw, ImageFilter, ImageFont
from multiprocessing import Pool
import proto as P
from proto import (W, H, FPS, smooth, lin2srgb, srgb2lin, env, rot, star, backdrop, shadow, bloom,
                   cell_rect, TARGET, ease_out_back, ease_in_out, ICON, XX, YY, FONT_B)

T_ARRIVE, T_DWELL, T_LEAVE, T_RET = 1.0, 0.6, 6.6, 0.4
DUR = 8.2
NF = int(FPS * DUR)

# ---------------------------------------------------------------- generic texture
class Tex:
    def __init__(self, img):
        a = np.asarray(img.convert("RGBA")).astype(np.float32) / 255
        self.rgb = srgb2lin(a[..., :3]) * a[..., 3:4]; self.a = a[..., 3]
        self.h, self.w = self.a.shape
    def __call__(self, u, v):
        u = np.clip(u, 0, 1) * (self.w - 1); v = np.clip(v, 0, 1) * (self.h - 1)
        x0 = np.floor(u).astype(int); y0 = np.floor(v).astype(int)
        x1 = np.minimum(x0 + 1, self.w - 1); y1 = np.minimum(y0 + 1, self.h - 1)
        fx = (u - x0)[:, None]; fy = (v - y0)[:, None]
        R = self.rgb
        return (R[y0, x0] * (1 - fx) * (1 - fy) + R[y0, x1] * fx * (1 - fy) + R[y1, x0] * (1 - fx) * fy + R[y1, x1] * fx * fy)

# ---------------------------------------------------------------- generic slab raymarcher
GS = 440
def make_rays(vw, camd=6.0):
    yy, xx = np.mgrid[0:GS, 0:GS]
    U = ((xx + 0.5) / GS * 2 - 1).ravel(); V = (1 - (yy + 0.5) / GS * 2).ravel()
    D = np.stack([U * vw / camd, V * vw / camd, -np.ones_like(U)], 1)
    return D / np.linalg.norm(D, axis=1, keepdims=True)

def slab_sdf(p, bx, by, ht, rc, e):
    q0 = np.abs(p[:, 0]) - (bx - e) + (rc - e); q1 = np.abs(p[:, 1]) - (by - e) + (rc - e)
    d2 = np.sqrt(np.maximum(q0, 0) ** 2 + np.maximum(q1, 0) ** 2) + np.minimum(np.maximum(q0, q1), 0) - (rc - e)
    wz = np.abs(p[:, 2]) - (ht - e)
    m0 = np.maximum(d2, 0); m1 = np.maximum(wz, 0)
    return np.minimum(np.maximum(d2, wz), 0) + np.sqrt(m0 * m0 + m1 * m1) - e

def march(D, yaw, tilt, geo, camd=6.0):
    R = rot(yaw, tilt); RT = R.T
    o = RT @ np.array([0, 0, camd]); d = D @ RT.T
    rb = math.hypot(geo[0], geo[1]) + geo[2] + 0.05
    b = (o * d).sum(1); cc = o @ o - rb ** 2; disc = b * b - cc
    idx = np.nonzero(disc > 0)[0]
    t = -b[idx] - np.sqrt(disc[idx]); tmax = -b[idx] + np.sqrt(disc[idx])
    hi_l, ht_l = [], []
    act = np.arange(len(idx))
    for _ in range(90):
        if act.size == 0: break
        p = o + d[idx[act]] * t[act, None]
        dist = slab_sdf(p, *geo)
        h = dist < 4e-4
        if h.any(): hi_l.append(idx[act[h]]); ht_l.append(t[act[h]])
        t[act] += dist
        act = act[(~h) & (t[act] < tmax[act])]
    if not hi_l: return None
    hi = np.concatenate(hi_l); tt = np.concatenate(ht_l)
    p = o + d[hi] * tt[:, None]
    k = np.array([[1, -1, -1], [-1, -1, 1], [-1, 1, -1], [1, 1, 1]], dtype=np.float64)
    n = sum(kk * slab_sdf(p + kk * 1e-3, *geo)[:, None] for kk in k)
    n /= np.linalg.norm(n, axis=1, keepdims=True)
    v = -d[hi]
    nv = np.clip((n * v).sum(1), 0, 1)
    r = 2 * nv[:, None] * n - v
    return dict(hi=hi, p=p, n=n, v=v, nv=nv, r_w=r @ R.T, R=R, RT=RT)

def finish(col, alpha, expo=1.9):
    col = col.reshape(GS, GS, 3); alpha = alpha.reshape(GS, GS)
    rgb = lin2srgb(1 - np.exp(-col * expo))
    prem = (rgb * alpha[..., None]).reshape(GS // 2, 2, GS // 2, 2, 3).mean((1, 3))
    a = alpha.reshape(GS // 2, 2, GS // 2, 2).mean((1, 3))
    return prem, a

def hue(x):
    x = x % 1.0
    return np.clip(np.stack([np.abs(x * 6 - 3) - 1, 2 - np.abs(x * 6 - 2), 2 - np.abs(x * 6 - 4)], -1), 0, 1)

# ================================================================ STYLE 2: CARD DRAW
CBX, CBY = 0.70, 1.0
CGEO = (CBX, CBY, 0.035, 0.10, 0.03)
CVW = 1.42
CD = make_rays(CVW)

def gold_grad(d, box, vertical=True):
    x0, y0, x1, y1 = box
    for i in range(int(y1 - y0)):
        t = i / max(1, (y1 - y0))
        c = 0.5 + 0.5 * math.cos(t * math.pi * 3)
        col = (int(170 + 85 * c), int(120 + 85 * c), int(40 + 60 * c), 255)
        d.line([x0, y0 + i, x1, y0 + i], fill=col)

def card_front_img():
    w, h = 560, 800
    yy, xx = np.mgrid[0:h, 0:w] / np.array([h, w])[:, None, None]
    r = np.sqrt((xx - 0.5) ** 2 + ((yy - 0.42) * 1.2) ** 2)
    bg = np.array([0.65, 0.40, 0.85]) * np.exp(-r * r / 0.05)[..., None] + np.array([0.28, 0.06, 0.42]) * (1 - r)[..., None]
    ang = np.arctan2(yy - 0.42, xx - 0.5)
    bg = bg + (np.cos(ang * 12) ** 16)[..., None] * np.exp(-r / 0.35)[..., None] * np.array([0.5, 0.4, 0.2])
    img = Image.fromarray((np.clip(bg, 0, 1) * 255).astype(np.uint8)).convert("RGBA")
    # frame: gold outer, inner thin line
    fr = Image.new("RGBA", (w, h), (0, 0, 0, 0)); fd = ImageDraw.Draw(fr)
    gold_grad(fd, (0, 0, w, h))
    m = Image.new("L", (w, h), 0); md = ImageDraw.Draw(m)
    md.rounded_rectangle([0, 0, w - 1, h - 1], radius=70, fill=255)
    md.rounded_rectangle([30, 30, w - 31, h - 31], radius=48, fill=0)
    img.paste(fr, (0, 0), m)
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([42, 42, w - 43, h - 43], radius=40, outline=(255, 235, 170, 255), width=4)
    # icon
    ic = ICON.resize((330, 330), Image.LANCZOS)
    glow = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    ImageDraw.Draw(glow).ellipse([w / 2 - 210, 140, w / 2 + 210, 560], fill=(255, 220, 170, 60))
    img = Image.alpha_composite(img, glow.filter(ImageFilter.GaussianBlur(40)))
    img.alpha_composite(ic, ((w - 330) // 2, 180))
    d = ImageDraw.Draw(img)
    # ribbon + name
    rib = Image.new("RGBA", (w, h), (0, 0, 0, 0)); rd = ImageDraw.Draw(rib)
    gold_grad(rd, (60, 600, w - 60, 690))
    rm = Image.new("L", (w, h), 0); ImageDraw.Draw(rm).polygon([(60, 600), (w - 60, 600), (w - 85, 645), (w - 60, 690), (60, 690), (85, 645)], fill=255)
    img.paste(rib, (0, 0), rm)
    d = ImageDraw.Draw(img)
    f = ImageFont.truetype(FONT_B, 54)
    tw = d.textlength("AURORA", font=f)
    d.text(((w - tw) / 2, 612), "AURORA", font=f, fill=(70, 30, 10, 255))
    f2 = ImageFont.truetype(FONT_B, 64)
    for dx, dy in [(-3, 0), (3, 0), (0, -3), (0, 3)]:
        d.text((62 + dx, 62 + dy), "SSR", font=f2, fill=(90, 40, 10, 255))
    d.text((62, 62), "SSR", font=f2, fill=(255, 225, 120, 255))
    return img

def card_back_img():
    w, h = 560, 800
    yy, xx = np.mgrid[0:h, 0:w] / np.array([h, w])[:, None, None]
    r = np.sqrt((xx - 0.5) ** 2 + ((yy - 0.5) * 1.3) ** 2)
    bg = np.array([0.10, 0.08, 0.32]) + np.array([0.25, 0.15, 0.5]) * np.exp(-r * r / 0.08)[..., None]
    diam = ((np.abs(((xx * 14) % 1) - 0.5) + np.abs(((yy * 20) % 1) - 0.5)) < 0.12)
    bg = bg + diam[..., None] * 0.06
    img = Image.fromarray((np.clip(bg, 0, 1) * 255).astype(np.uint8)).convert("RGBA")
    fr = Image.new("RGBA", (w, h), (0, 0, 0, 0)); gold_grad(ImageDraw.Draw(fr), (0, 0, w, h))
    m = Image.new("L", (w, h), 0); md = ImageDraw.Draw(m)
    md.rounded_rectangle([0, 0, w - 1, h - 1], radius=70, fill=255)
    md.rounded_rectangle([26, 26, w - 27, h - 27], radius=50, fill=0)
    md.rounded_rectangle([54, 54, w - 55, h - 55], radius=34, outline=255, width=6)
    md.ellipse([w / 2 - 170, h / 2 - 170, w / 2 + 170, h / 2 + 170], outline=255, width=10)
    md.ellipse([w / 2 - 140, h / 2 - 140, w / 2 + 140, h / 2 + 140], outline=255, width=4)
    pts = []
    for k in range(8):
        a = k * math.pi / 4 - math.pi / 2; rr = 125 if k % 2 == 0 else 32
        pts.append((w / 2 + rr * math.cos(a), h / 2 + rr * math.sin(a)))
    md.polygon(pts, fill=255)
    img.paste(fr, (0, 0), m)
    return img

CF = Tex(card_front_img()); CB = Tex(card_back_img())
_EDGE = Tex(Image.new("RGB", (4, 4), (220, 170, 70)))

def render_card(yaw, tilt, sweep=None, shimmer=1.0):
    h = march(CD, yaw, tilt, CGEO)
    col = np.zeros((GS * GS, 3)); alpha = np.zeros(GS * GS)
    if h is not None:
        p, n, v, nv, RT = h["p"], h["n"], h["v"], h["nv"], h["RT"]
        L = RT @ (np.array([-0.55, 0.75, 0.75]) / np.linalg.norm([-0.55, 0.75, 0.75]))
        diff = np.clip(n @ L, 0, 1)
        hv = v + L; hv /= np.linalg.norm(hv, axis=1, keepdims=True)
        spec = np.clip((n * hv).sum(1), 0, 1) ** 80
        wf = smooth(0.8, 0.97, n[:, 2]); wb = smooth(0.8, 0.97, -n[:, 2]); ws = 1 - wf - wb
        u = (p[:, 0] / CBX + 1) / 2; vv = (1 - p[:, 1] / CBY) / 2
        tf = CF(u, vv); tb = CB(1 - u, vv)
        E = env(h["r_w"]); F = 0.05 + 0.95 * (1 - nv) ** 5
        light = (0.28 + 0.62 * diff)[:, None]
        irid = hue(u * 0.8 + vv * 0.6 + nv * 2.0 + yaw * 0.5) * 0.22 * shimmer
        front = tf * light + tf * 0.06 + F[:, None] * E * 0.8 + spec[:, None] * 1.8 + irid * (0.5 + 0.5 * tf.mean(1, keepdims=True))
        back = tb * light + F[:, None] * E * 0.8 + spec[:, None] * 1.8
        gold = np.array([1.0, 0.76, 0.33])
        side = gold * E * (0.5 + 0.5 * F)[:, None] + gold * 0.25 * diff[:, None] + spec[:, None] * 3
        c = front * wf[:, None] + back * wb[:, None] + side * ws[:, None]
        if sweep is not None:
            s = p[:, 0] * 0.6 + p[:, 1] * 0.8
            band = np.exp(-((s - sweep) / 0.13) ** 2) * 0.7 + np.exp(-((s - sweep - 0.28) / 0.04) ** 2) * 0.6
            c = c + band[:, None] * (wf + wb)[:, None]
        col[h["hi"]] = c; alpha[h["hi"]] = 1
    return finish(col, alpha)

CARD_FACE_H = 220 / CVW * CBY   # px half height at scale 1 -> full height = 2x

def rays_col(buf, cx, cy, tau, k, color, n1=7, n2=11, reach=85.0, amp=0.55):
    dx = XX - cx; dy = YY - cy
    r = np.sqrt(dx * dx + dy * dy) + 1e-6; a = np.arctan2(dy, dx)
    pat = (np.cos(a * n1 + tau * 0.8) ** 2) ** 6 + 0.7 * (np.cos(a * n2 - tau * 1.1) ** 2) ** 10
    g = (pat * np.exp(-r / reach) * smooth(25, 60, r) * amp + np.exp(-(r / 70.0) ** 2) * 0.3) * k
    buf += g[..., None] * np.array(color)

def magic_circle(buf, cx, cy, rx, ry, phase, k, color):
    dx = (XX - cx) / rx; dy = (YY - cy) / ry
    rho = np.sqrt(dx * dx + dy * dy); ang = np.arctan2(dy, dx)
    front = 0.7 + 0.3 * np.sin(ang)
    ring = np.exp(-((rho - 1) / 0.06) ** 2) * 1.4 + np.exp(-((rho - 0.78) / 0.03) ** 2) * (0.5 + 0.5 * (np.cos(ang * 16 + phase * 2) > 0.3))
    halo = np.exp(-((rho - 1) / 0.35) ** 2) * 0.7
    disc = np.where(rho < 1, 0.15, 0)
    buf += ((ring + halo + disc) * front * k)[..., None] * np.array(color)

def star_shape(size, fill_top=(255, 240, 160), fill_bot=(230, 150, 30)):
    S = size * 4
    im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    pts = []
    for k in range(10):
        a = -math.pi / 2 + k * math.pi / 5; rr = S * 0.48 if k % 2 == 0 else S * 0.2
        pts.append((S / 2 + rr * math.cos(a), S / 2 + rr * math.sin(a) + S * 0.03))
    m = Image.new("L", (S, S), 0); ImageDraw.Draw(m).polygon(pts, fill=255)
    g = Image.new("RGBA", (S, S)); gd = ImageDraw.Draw(g)
    for i in range(S):
        t = i / S
        gd.line([0, i, S, i], fill=tuple(int(a + (b - a) * t) for a, b in zip(fill_top, fill_bot)) + (255,))
    im.paste(g, (0, 0), m)
    ImageDraw.Draw(im).polygon(pts, outline=(255, 255, 240, 255), width=max(2, S // 24))
    return im.resize((size, size), Image.LANCZOS)
STAR_IMG = star_shape(64)

def comp_layer(buf, prem, a, gx, gy, scale, fade=1.0, sx=1.0):
    size = max(8, int(round(220 * scale)))
    wsz = max(4, int(round(size * sx)))
    Pm = Image.fromarray((np.clip(np.concatenate([prem, a[..., None]], 2), 0, 1) * 255).astype(np.uint8), "RGBA")
    Pm = Pm.resize((wsz, size), Image.LANCZOS)
    arr = np.asarray(Pm).astype(np.float64) / 255
    ox, oy = int(round(gx - wsz / 2)), int(round(gy - size / 2))
    sy = slice(max(0, oy), min(H, oy + size)); sxs = slice(max(0, ox), min(W, ox + wsz))
    sub = arr[sy.start - oy: sy.stop - oy, sxs.start - ox: sxs.stop - ox]
    buf[sy, sxs] = buf[sy, sxs] * (1 - sub[..., 3:4] * fade) + sub[..., :3] * fade
    return sub, sy, sxs

def paste_rgba(buf, im, cx, cy, alpha=1.0):
    arr = np.asarray(im).astype(np.float64) / 255
    h, w = arr.shape[:2]
    ox, oy = int(round(cx - w / 2)), int(round(cy - h / 2))
    if ox < 0 or oy < 0 or ox + w > W or oy + h > H: return
    a = arr[..., 3:4] * alpha
    buf[oy:oy + h, ox:ox + w] = buf[oy:oy + h, ox:ox + w] * (1 - a) + arr[..., :3] * a

_rng = np.random.default_rng(11)
CONF = [dict(x=_rng.uniform(-1, 1), vx=_rng.uniform(-60, 60), vy=_rng.uniform(-170, -60), size=_rng.uniform(2.5, 6),
             col=[(1, 0.85, 0.4), (1, 1, 0.9), (1, 0.6, 0.9), (0.6, 0.9, 1)][_rng.integers(0, 4)], ph=_rng.uniform(0, 6)) for _ in range(46)]
INFALL = [dict(a=_rng.uniform(0, 6.28), r=_rng.uniform(80, 150), size=_rng.uniform(2, 4)) for _ in range(24)]

class Common:
    desk = None
    @classmethod
    def init(cls):
        if cls.desk is None:
            f = lambda img: np.asarray(img.convert("RGB")).astype(np.float64) / 255
            cls.desk = dict(idle=f(P.draw_desktop(False)), hover=f(P.draw_desktop(True)), ghost=f(P.draw_desktop(True, ghost=1.0)))
            cls.cur = P.cursor_img()

def base_frame(t, p, active):
    Common.init()
    x, y, x2, y2 = cell_rect(*TARGET)
    icx, icy = (x + x2) / 2, y + 30
    start = np.array([520.0, 430.0]); tgt = np.array([icx + 6, icy + 4]); away = np.array([430.0, 330.0])
    if t < T_ARRIVE: c = start + (tgt - start) * ease_in_out(t / T_ARRIVE)
    elif t < T_LEAVE: c = tgt
    else: c = tgt + (away - tgt) * ease_in_out(min(1, (t - T_LEAVE) / 0.6))
    inside = (x <= c[0] <= x2) and (y <= c[1] <= y2)
    ghost = min(1, p * 2) if active else 0
    D = Common.desk
    buf = D["ghost"] * ghost + (D["hover"] if inside else D["idle"]) * (1 - ghost)
    return buf.copy(), c, icx, icy

def phase_of(t, t_pop_len):
    t0 = T_ARRIVE + T_DWELL
    if t < t0: return "idle", 0.0, 0.0
    if t < T_LEAVE + 0.05:
        tau = t - t0
        return ("pop" if tau < t_pop_len else "show"), min(1, tau / t_pop_len), tau
    if t < T_LEAVE + 0.05 + T_RET:
        return "ret", 1 - (t - T_LEAVE - 0.05) / T_RET, t - t0
    return "idle", 0.0, 0.0

def save(buf, c, out, i):
    img = Image.fromarray((np.clip(buf, 0, 1) * 255).astype(np.uint8)).convert("RGBA")
    img.alpha_composite(Common.cur, (int(c[0]), int(c[1])))
    img.convert("RGB").save(f"{out}/f{i:04d}.png")

# card timeline (relative to tau): rise 0.45, charge 0.6, flip 0.4
C_RISE, C_CHARGE, C_FLIP = 0.45, 0.6, 0.4
def card_frame(i):
    out = "/home/user/icon-stand/frames_card"
    t = i / FPS
    ph, p, tau = phase_of(t, C_RISE)
    buf, c, icx, icy = base_frame(t, p if ph != "idle" else 0, ph != "idle")
    if ph != "idle":
        scx, scy = icx, icy - 46
        ring_y = scy + 92
        if ph == "ret": s = ease_in_out(p); k = p
        elif ph == "pop": s = ease_out_back(p); k = ease_in_out(p)
        else: s = 1.0; k = 1.0
        t_flip0 = C_RISE + C_CHARGE
        # yaw: face-down (pi) until flip, then flip to 0 with overshoot, then sway
        if tau < t_flip0:
            yaw = math.pi
            if tau > C_RISE:  # charge tremble
                q = (tau - C_RISE) / C_CHARGE
                yaw += 0.06 * q * math.sin(tau * 60)
        elif tau < t_flip0 + C_FLIP:
            q = (tau - t_flip0) / C_FLIP
            yaw = math.pi * (1 - ease_out_back(q, 1.2))
        else:
            yaw = 0.25 * math.sin((tau - t_flip0 - C_FLIP) * 1.6)
        if ph == "ret":
            yaw = yaw * p
        tilt = 0.12 + 0.04 * math.sin(tau * 1.9)
        bob = 4 * math.sin(tau * 2.6) * k
        gx = icx + (scx - icx) * s; gy = icy + (scy - icy) * s + bob
        scale = (48 / (2 * CARD_FACE_H)) + (1 - 48 / (2 * CARD_FACE_H)) * s
        flipped = tau >= t_flip0 + C_FLIP * 0.5
        burst_t = tau - (t_flip0 + C_FLIP * 0.45)
        sweep = None
        if tau > t_flip0 + C_FLIP:
            q = ((tau - t_flip0 - C_FLIP) % 2.0) / 0.8
            if q < 1: sweep = -2.0 + 4.0 * q
        prem, a = render_card(yaw, tilt, sweep)
        backdrop(buf, scx, scy, k * 1.3)
        # charge aura before flip (purple), gold after
        if not flipped:
            q = 0 if tau < C_RISE else min(1, (tau - C_RISE) / C_CHARGE)
            rays_col(buf, gx, gy, tau * 2, k * (0.25 + 0.75 * q), (0.6, 0.4, 1.0), reach=60 + 40 * q, amp=0.35 + 0.5 * q)
            magic_circle(buf, scx, ring_y, 76 * (0.5 + 0.5 * k), 18 * (0.5 + 0.5 * k), tau * 2, k * (0.5 + 0.5 * q), (0.65, 0.45, 1.0))
            for pt in INFALL:  # particles converging
                if tau < C_RISE: continue
                rr = pt["r"] * (1 - ((tau - C_RISE) * 1.6 + pt["a"] / 6.28) % 1.0)
                star(buf, gx + rr * math.cos(pt["a"]), gy + rr * math.sin(pt["a"]) * 0.8, pt["size"], (0.8, 0.7, 1.0), 0.9 * q)
        else:
            gk = k
            rays_col(buf, gx, gy, tau, gk * 0.9, (1.0, 0.8, 0.4), n1=9, n2=13, reach=105, amp=0.65)
            magic_circle(buf, scx, ring_y, 80, 19, tau * 2, gk, (1.0, 0.78, 0.35))
        # shadow + card
        shadow(buf, scx, ring_y, 46 * (0.3 + 0.7 * abs(math.cos(yaw))) * (0.4 + 0.6 * k), 9, k)
        sub, sy, sxs = comp_layer(buf, prem, a, gx, gy, scale, fade=min(1, p * 4) if ph == "pop" else 1.0)
        # burst flash + shockwave at flip
        if 0 <= burst_t < 1.2 and ph != "ret":
            dx = XX - gx; dy = YY - gy; r = np.sqrt(dx * dx + dy * dy)
            fl = math.exp(-burst_t / 0.07)
            buf += (np.exp(-(r / 85) ** 2) * fl * 1.0)[..., None] * np.array([1.0, 0.95, 0.8])
            sr = 30 + burst_t * 320
            buf += (np.exp(-((r - sr) / 10) ** 2) * (1 - burst_t / 1.2) ** 1.5 * 1.2)[..., None] * np.array([1.0, 0.85, 0.5])
        # confetti sparkles after flip
        if burst_t > 0 and ph != "ret":
            for cf in CONF:
                tt = burst_t % 3.0 if burst_t > 3.0 else burst_t
                fx = gx + cf["x"] * 70 + cf["vx"] * tt
                fy = gy + cf["vy"] * tt + 90 * tt * tt
                life = max(0.0, 1 - tt / 2.2) * min(1.0, tt / 0.3)
                star(buf, fx, fy, cf["size"], cf["col"], 1.3 * life * (0.6 + 0.4 * math.sin(tau * 12 + cf["ph"])) * k)
        # glint
        lum = sub[..., :3].mean(2) * sub[..., 3]
        if lum.size and k > 0.6:
            jy, jx = np.unravel_index(np.argmax(lum), lum.shape); m = lum[jy, jx]
            if m > 0.78:
                g = (m - 0.78) / 0.22
                star(buf, sxs.start + jx, sy.start + jy, 4 + 18 * g, (1, 1, 1), 1.3 * g * k)
        bloom(buf)
        # star rating pops in one by one above the card
        if burst_t > 0.15:
            for j in range(5):
                q = (burst_t - 0.15 - j * 0.11) / 0.3
                if q <= 0: continue
                sc = ease_out_back(min(1, q), 2.2) * (p if ph == "ret" else 1)
                if sc <= 0.05: continue
                sz = max(4, int(24 * sc))
                im = STAR_IMG.resize((sz, sz), Image.LANCZOS)
                xx_ = scx + (j - 2) * 25; yy_ = gy - CARD_FACE_H * scale - 22 + abs(j - 2) * 4
                paste_rgba(buf, im, xx_, yy_)
                star(buf, xx_, yy_, 3, (1, 0.9, 0.6), 0.5 * math.exp(-max(0, q - 1) * 3))
    save(buf, c, out, i)
    return i

# ================================================================ STYLE 3: HOLOGRAM
HGEO = (1.0, 1.0, 0.06, 0.34, 0.04)
HVW = 1.75
HD = make_rays(HVW)
ICON_T = Tex(ICON)

def render_holo(yaw, tilt):
    h = march(HD, yaw, tilt, HGEO)
    col = np.zeros((GS * GS, 3)); alpha = np.zeros(GS * GS)
    if h is not None:
        p, n, nv = h["p"], h["n"], h["nv"]
        wf = smooth(0.8, 0.97, n[:, 2]); wb = smooth(0.8, 0.97, -n[:, 2]); ws = 1 - wf - wb
        u = (p[:, 0] + 1) / 2; vv = (1 - p[:, 1]) / 2
        tf = ICON_T(np.where(n[:, 2] >= 0, u, 1 - u), vv)
        lum = (tf * np.array([0.3, 0.55, 0.15])).sum(1)
        cyan = np.array([0.25, 0.85, 1.0])
        face = tf * 0.55 + cyan * (0.07 + 0.25 * lum)[:, None]
        rim = (1 - nv) ** 2.5
        edge_xy = smooth(0.80, 0.96, np.maximum(np.abs(p[:, 0]), np.abs(p[:, 1])))
        c = face * (wf + wb)[:, None] + cyan * 1.0 * ws[:, None] + cyan * (rim * 0.7 + edge_xy * 0.45)[:, None]
        a = np.clip(0.93 + 0.07 * lum + ws * 0.3 + rim * 0.2, 0, 1)
        col[h["hi"]] = c; alpha[h["hi"]] = a
    return finish(col, alpha, expo=1.25)

GLITCH = [3.6]
_hr = np.random.default_rng(5)
DATA = [dict(x=_hr.uniform(-1, 1), ph=_hr.uniform(0, 1), sp=_hr.uniform(0.5, 1.0)) for _ in range(26)]

def holo_frame(i):
    out = "/home/user/icon-stand/frames_holo"
    t = i / FPS
    H_POP = 0.8
    ph, p, tau = phase_of(t, H_POP)
    buf, c, icx, icy = base_frame(t, p if ph != "idle" else 0, ph != "idle")
    if ph != "idle":
        scx, scy = icx, icy - 50
        base_y = scy + 96
        k = ease_in_out(min(1, p * 1.6)) if ph == "pop" else (1.0 if ph == "show" else p)
        yaw = (2 * math.pi / 5.0) * tau
        tilt = 0.06
        bob = 3 * math.sin(tau * 2.2)
        gy = scy + bob
        # glitch state
        gl = 0.0
        for g0 in GLITCH:
            if 0 <= tau - g0 < 0.08: gl = 1.0
        flick = 0.98 + 0.02 * math.sin(tau * 37) * math.sin(tau * 13)
        backdrop(buf, scx, scy + 20, k * 1.2)
        # projector base (dark disc + cyan rim)
        dx = (XX - scx) / 44; dy = (YY - base_y) / 11
        rho = np.sqrt(dx * dx + dy * dy)
        disc = smooth(1.05, 0.95, rho)
        buf *= (1 - 0.75 * disc * min(1, p * 3 if ph == "pop" else 1) * (k if ph == "ret" else 1))[..., None]
        cyan = np.array([0.30, 0.85, 1.0])
        buf += ((np.exp(-((rho - 1) / 0.08) ** 2) * 1.2 + np.exp(-(rho / 0.35) ** 2) * 1.4 + np.exp(-((rho - 1) / 0.5) ** 2) * 0.3) * k)[..., None] * cyan
        # beam (cone widening upward)
        top_y = gy - 92
        hh = np.clip((base_y - YY) / max(1, base_y - top_y), 0, 1)
        inb = (YY <= base_y) & (YY >= top_y - 10)
        wdt = 36 + 52 * hh
        xr = np.abs(XX - scx) / wdt
        streak = 0.75 + 0.25 * np.sin((XX - scx) * 0.45 + tau * 3) * np.sin((XX - scx) * 0.17 - tau * 2)
        beam = np.clip(1 - xr, 0, 1) ** 1.6 * streak * (0.35 + 0.65 * (1 - hh)) * smooth(top_y - 10, top_y + 30, YY) * inb
        buf += (beam * 0.42 * k * flick)[..., None] * cyan
        # hologram rings (dashed ellipses orbiting)
        for j, (ry_off, rr, sp) in enumerate([(52, 84, 1.2), (-10, 92, -0.8), (-70, 70, 1.6)]):
            ex = (XX - scx) / rr; ey = (YY - (gy + ry_off)) / (rr * 0.18)
            rh = np.sqrt(ex * ex + ey * ey); an = np.arctan2(ey, ex)
            dash = (np.cos(an * (10 + j * 4) + tau * sp * 2) > 0.2).astype(np.float64)
            frontness = 0.5 + 0.5 * np.sin(an)
            buf += (np.exp(-((rh - 1) / 0.035) ** 2) * dash * (0.25 + 0.6 * frontness) * k * 0.8)[..., None] * cyan
        # hologram icon
        prem, a = render_holo(yaw, tilt)
        # scan lines + moving bright band
        yy_l = np.arange(220)[:, None]
        scan = 0.93 + 0.07 * (np.sin(yy_l * 2 * math.pi / 3.2) > 0)
        band_y = (tau * 70) % 260 - 20
        band = 1 + 0.35 * np.exp(-((yy_l - band_y) / 8) ** 2)
        prem = prem * (scan * band)[..., None]
        a = np.clip(a * scan[:, 0:1] * flick * k, 0, 1)
        prem = prem * flick * k
        # reveal from bottom during pop, collapse on retract
        if ph == "pop":
            rv = 220 * (1 - ease_in_out(min(1, p * 1.2)))
            m = (yy_l >= rv).astype(np.float64)
            e = np.exp(-((yy_l - rv) / 2.0) ** 2) * (np.abs(np.arange(220) - 110) < 62)[None, :]
            prem = prem * m[..., None] + e[..., None] * np.array([0.6, 1.0, 1.0]) * 1.5
            a = np.maximum(a * m, e * 0.8)
        # glitch: row band shifts + RGB split
        if gl > 0:
            rr_ = np.random.default_rng(int(tau * 100))
            for _ in range(3):
                y0 = rr_.integers(0, 200); hgt = rr_.integers(3, 10); sh = rr_.integers(-6, 7)
                prem[y0:y0 + hgt] = np.roll(prem[y0:y0 + hgt], sh, axis=1); a[y0:y0 + hgt] = np.roll(a[y0:y0 + hgt], sh, axis=1)
            prem = np.stack([np.roll(prem[..., 0], 2, 1), prem[..., 1], np.roll(prem[..., 2], -2, 1)], -1)
        sx = 1.0
        scale = 1.0 if ph != "ret" else 0.4 + 0.6 * p
        ycen = gy if ph != "ret" else base_y - (base_y - gy) * p
        # additive-style composite (screen): premultiplied over with reduced alpha
        size = int(round(220 * scale))
        Pm = Image.fromarray((np.clip(np.concatenate([prem, a[..., None]], 2), 0, 1) * 255).astype(np.uint8), "RGBA").resize((size, size), Image.LANCZOS)
        arr = np.asarray(Pm).astype(np.float64) / 255
        ox, oy = int(round(scx - size / 2)), int(round(ycen - size / 2))
        sl_y = slice(max(0, oy), min(H, oy + size)); sl_x = slice(max(0, ox), min(W, ox + size))
        sub = arr[sl_y.start - oy: sl_y.stop - oy, sl_x.start - ox: sl_x.stop - ox]
        buf[sl_y, sl_x] = buf[sl_y, sl_x] * (1 - sub[..., 3:4]) + sub[..., :3]
        # data particles rising in beam
        for d_ in DATA:
            q = (tau * 0.35 * d_["sp"] + d_["ph"]) % 1.0
            yy_ = base_y - q * (base_y - top_y)
            xx_ = scx + d_["x"] * (30 + 45 * q)
            inten = math.sin(q * math.pi) * k * 0.9
            x0, y0 = int(xx_), int(yy_)
            if 0 < x0 < W - 3 and 0 < y0 < H - 3:
                buf[y0:y0 + 2, x0:x0 + 2] += inten * cyan * 1.2
        bloom(buf)
    save(buf, c, out, i)
    return i

if __name__ == "__main__":
    which = sys.argv[1]
    fn = card_frame if which == "card" else holo_frame
    os.makedirs(f"/home/user/icon-stand/frames_{which}", exist_ok=True)
    frames = [int(a) for a in sys.argv[2:]] if len(sys.argv) > 2 else range(NF)
    with Pool(4) as pool:
        for _ in pool.imap_unordered(fn, frames): pass
