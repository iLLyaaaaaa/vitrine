"""Card draw timeline (docs/prototype/styles.py card_frame()).

rise 0.45 s face down (ease-out-back from the icon) -> charge 0.6 s (tremble,
purple light drawn in) -> flip 0.4 s (overshoot); half way through the flip a
white flash, a shockwave and confetti, then the rating stars pop in one by
one; after that a gentle sway with a glint sweep every 2 s. Retract 0.4 s.

Units: seconds and proto px (48 px icon), like timeline.py. Particle and star
positions are relative to the card's current centre.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

from .styles import card as C
from .timeline import Star, ease_in_out, ease_out_back

CONFETTI_COLOURS = [(1, 0.85, 0.4), (1, 1, 0.9), (1, 0.6, 0.9), (0.6, 0.9, 1)]


@dataclass(frozen=True)
class Confetti:
    x: float
    vx: float
    vy: float
    size: float
    col: tuple[float, float, float]
    ph: float


@dataclass(frozen=True)
class Infall:
    a: float
    r: float
    size: float


def make_particles(seed: int = 11) -> tuple[list[Confetti], list[Infall]]:
    """The prototype's 46 confetti and 24 in-falling sparks, same seed, same draw order."""
    rng = np.random.default_rng(seed)
    conf = []
    for _ in range(C.N_CONFETTI):
        x = rng.uniform(-1, 1)
        vx = rng.uniform(-60, 60)
        vy = rng.uniform(-170, -60)
        size = rng.uniform(2.5, 6)
        col = CONFETTI_COLOURS[int(rng.integers(0, 4))]
        ph = rng.uniform(0, 6)
        conf.append(Confetti(float(x), float(vx), float(vy), float(size), col, float(ph)))
    infall = []
    for _ in range(C.N_INFALL):
        a = rng.uniform(0, 6.28)
        r = rng.uniform(80, 150)
        size = rng.uniform(2, 4)
        infall.append(Infall(float(a), float(r), float(size)))
    return conf, infall


CONFETTI, INFALL = make_particles()


@dataclass(frozen=True)
class RatingStar:
    x: float          # proto px from the stage object centre
    y: float          # proto px from the card centre
    size: float       # proto px
    scale: float      # pop-in scale 0..~1.2 (ease-out-back)
    glow: float       # tiny sparkle on it, 0..0.5


@dataclass
class CardFrame:
    phase: str               # "pop" | "show" | "ret" | "done"
    p: float                 # show progress 0..1
    tau: float               # time since the rise started
    yaw: float
    tilt: float
    bob: float               # proto px
    s: float                 # position blend icon -> stage
    k: float                 # timeline strength 0..1
    scale: float             # card scale (POP_SCALE0 .. 1)
    fade: float              # card opacity
    sweep: float | None
    charge: float            # 0..1 through the charge (1 after it)
    flipped: bool            # the face is up (gold light instead of purple)
    burst: float | None      # s since the burst (flash / shockwave / confetti), None before / on retract
    back_stars: list[Star] = field(default_factory=list)     # behind the card (in-falling sparks)
    front_stars: list[Star] = field(default_factory=list)    # confetti
    rating: list[RatingStar] = field(default_factory=list)

    @property
    def visible(self) -> bool:
        return self.phase != "done"


def card_yaw(tau: float) -> float:
    """Face down until the flip (trembling while charging), flip with overshoot, then sway."""
    t_flip0 = C.T_RISE + C.T_CHARGE
    if tau < t_flip0:
        yaw = math.pi
        if tau > C.T_RISE:
            q = (tau - C.T_RISE) / C.T_CHARGE
            yaw += 0.06 * q * math.sin(tau * 60)
        return yaw
    if tau < t_flip0 + C.T_FLIP:
        q = (tau - t_flip0) / C.T_FLIP
        return math.pi * (1 - ease_out_back(q, 1.2))
    return C.SWAY * math.sin((tau - t_flip0 - C.T_FLIP) * C.SWAY_RATE)


def infall_stars(tau: float, q: float, k: float, count: int) -> list[Star]:
    out = []
    if tau < C.T_RISE:
        return out
    for pt in INFALL[:count]:
        rr = pt.r * (1 - ((tau - C.T_RISE) * 1.6 + pt.a / 6.28) % 1.0)
        out.append(Star(rr * math.cos(pt.a), rr * math.sin(pt.a) * 0.8, pt.size, (0.8, 0.7, 1.0),
                        0.9 * q * k, False))
    return out


def confetti_stars(burst: float, tau: float, k: float, count: int) -> list[Star]:
    out = []
    tt = burst % 3.0 if burst > 3.0 else burst
    life = max(0.0, 1 - tt / 2.2) * min(1.0, tt / 0.3)
    for cf in CONFETTI[:count]:
        x = cf.x * 70 + cf.vx * tt
        y = cf.vy * tt + 90 * tt * tt
        inten = 1.3 * life * (0.6 + 0.4 * math.sin(tau * 12 + cf.ph)) * k
        out.append(Star(x, y, cf.size, cf.col, inten, True))
    return out


def rating_stars(burst: float, scale: float, shrink: float, count: int) -> list[RatingStar]:
    out = []
    centre = (count - 1) / 2
    for j in range(count):
        q = (burst - C.STAR_DELAY - j * C.STAR_STEP) / C.STAR_POP
        if q <= 0:
            continue
        sc = ease_out_back(min(1.0, q), 2.2) * shrink
        if sc <= 0.05:
            continue
        y = -(C.CARD_HALF_PX * scale + C.STAR_ABOVE + C.STAR_SIZE / 2) + abs(j - centre) * 4
        out.append(RatingStar((j - centre) * C.STAR_GAP, y, C.STAR_SIZE, sc,
                              0.5 * math.exp(-max(0.0, q - 1) * 3)))
    return out


class CardTimeline:
    """rise -> charge -> flip -> show, then retract (0.4 s); wall-clock seconds."""

    def __init__(self, rarity: C.Rarity = C.UR) -> None:
        self.rarity = rarity
        self.t_pop: float | None = None
        self.t_ret: float | None = None
        self._p_at_ret = 1.0
        self._burst_at_ret: float | None = None

    def start(self, now: float) -> None:
        self.t_pop, self.t_ret = now, None

    def retract(self, now: float) -> None:
        if self.t_pop is None or self.t_ret is not None:
            return
        f = self._frame(now)
        self.t_ret = now
        self._p_at_ret = max(f.p, 1e-3)
        self._burst_at_ret = f.burst

    @property
    def retracting(self) -> bool:
        return self.t_ret is not None

    def done(self, now: float) -> bool:
        return self.t_pop is None or (self.t_ret is not None and self._frame(now).phase == "done")

    def frame(self, now: float, fx: float = 1.0) -> CardFrame:
        f = self._frame(now)
        if not f.visible:
            return f
        fx = max(0.0, min(1.0, fx))
        if not f.flipped and f.phase != "ret":
            f.back_stars = infall_stars(f.tau, f.charge, f.k * fx, round(C.N_INFALL * fx))
        if f.burst is not None:
            f.front_stars = confetti_stars(f.burst, f.tau, f.k * fx, round(C.N_CONFETTI * fx))
        # rating stars stay (they are part of the card's show, not an effect); they shrink on retract
        burst = f.burst if f.burst is not None else (self._burst_at_ret if f.phase == "ret" else None)
        if burst is not None:
            shrink = f.p / self._p_at_ret if f.phase == "ret" else 1.0
            f.rating = rating_stars(burst, f.scale, shrink, self.rarity.stars)
        return f

    def _frame(self, now: float) -> CardFrame:
        if self.t_pop is None:
            return CardFrame("done", 0, 0, 0, 0, 0, 0, 0, C.POP_SCALE0, 0, None, 0, False, None)
        tau = now - self.t_pop
        if self.t_ret is not None:
            p = self._p_at_ret - (now - self.t_ret) / C.T_RET
            if p <= 0:
                return CardFrame("done", 0, tau, 0, 0, 0, 0, 0, C.POP_SCALE0, 0, None, 0, False, None)
            phase = "ret"
        elif tau < C.T_RISE:
            p, phase = tau / C.T_RISE, "pop"
        else:
            p, phase = 1.0, "show"

        if phase == "pop":
            s, k = ease_out_back(p), ease_in_out(p)
        elif phase == "ret":
            s, k = ease_in_out(p), p
        else:
            s, k = 1.0, 1.0
        yaw = card_yaw(max(tau, 0.0))
        if phase == "ret":
            yaw *= p / self._p_at_ret
        tilt = 0.12 + 0.04 * math.sin(tau * 1.9)
        bob = 4 * math.sin(tau * 2.6) * k
        scale = C.POP_SCALE0 + (1 - C.POP_SCALE0) * s
        fade = min(1.0, p * 4) if phase == "pop" else 1.0
        charge = 0.0 if tau < C.T_RISE else min(1.0, (tau - C.T_RISE) / C.T_CHARGE)
        # An exit during charging must not trigger the golden reveal.
        reveal_time = (self.t_ret - self.t_pop) if self.t_ret is not None else tau
        flipped = reveal_time >= C.T_FLIPPED
        burst = tau - C.T_BURST
        burst = burst if burst >= 0 and phase != "ret" else None
        sweep = None
        t_face = tau - (C.T_RISE + C.T_CHARGE + C.T_FLIP)
        if phase != "ret":
            sweep = C.sweep_at(t_face)
        return CardFrame(phase, p, tau, yaw, tilt, bob, s, k, scale, fade, sweep, charge, flipped, burst)
