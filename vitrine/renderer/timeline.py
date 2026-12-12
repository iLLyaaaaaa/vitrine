"""Motion curves copied from the prototype (proto_v2.py frame()).

Units: seconds, and "proto px" = pixels of the prototype, where the icon is
48 px. Multiply proto px by u / 48 for real pixels.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

TURN_PERIOD = 3.6          # s per revolution
TILT_BASE, TILT_SWING, TILT_PERIOD = 0.20, 0.07, 3.1
BOB_PX, BOB_PERIOD = 4.0, 2.2
T_POP, T_RET = 0.5, 0.35   # plan 3.4: pop 0.5 s (ease-out-back), retract 0.35 s

VW = 1.75                  # prototype gem layer: half view width (world units)
LAYER_PX = 220             # prototype gem layer size at full scale, proto px
POP_SCALE0 = 48 / (LAYER_PX / VW)   # object scale when it sits on the icon (icon size)


def ease_out_back(x: float, s: float = 1.5) -> float:
    x -= 1.0
    return x * x * ((s + 1) * x + s) + 1


def ease_in_out(x: float) -> float:
    return x * x * (3 - 2 * x)


def turntable_theta(tau: float) -> float:
    """Spin angle with the prototype's soft start (0.35 s)."""
    om = 2 * math.pi / TURN_PERIOD
    return om * (tau - 0.35 * (1 - math.exp(-tau / 0.35)))


def turntable_yaw(tau: float) -> float:
    th = turntable_theta(tau)
    return th - 0.35 * math.sin(2 * th)        # lingers on the front and the back


def turntable(tau: float) -> tuple[float, float, float]:
    """(yaw, tilt, bob_px) at show time `tau` seconds: yaw = th - 0.35 sin 2th,
    tilt 0.20 +- 0.07, bob +-4 px."""
    yaw = turntable_yaw(tau)
    tilt = TILT_BASE + TILT_SWING * math.sin(2 * math.pi * tau / TILT_PERIOD)
    bob = BOB_PX * math.sin(2 * math.pi * tau / BOB_PERIOD)
    return yaw, tilt, bob


# ------------------------------------------------------------------ sparkles
SPARK_COLOURS = [(1, 1, 1), (0.6, 0.9, 1.0), (1.0, 0.85, 0.55), (0.95, 0.7, 1.0)]


@dataclass(frozen=True)
class Spark:
    a: float
    R: float
    ph: float
    life: float
    size: float
    col: tuple[float, float, float]


def make_sparks(n: int = 34, seed: int = 7) -> list[Spark]:
    """The prototype's 34 sparkles, drawn in the same order from the same seed."""
    rng = np.random.default_rng(seed)
    out = []
    for _ in range(n):
        a = rng.uniform(0, 2 * math.pi)
        R = rng.uniform(0.75, 1.1)
        ph = rng.uniform(0, 1)
        life = rng.uniform(1.6, 2.6)
        size = rng.uniform(2.8, 6.8)
        col = SPARK_COLOURS[int(rng.integers(0, 4))]
        out.append(Spark(float(a), float(R), float(ph), float(life), float(size), col))
    return out


SPARKS = make_sparks()


@dataclass(frozen=True)
class Star:
    x: float            # proto px, relative to the stage object centre (x) / ring (y)
    y: float
    size: float
    col: tuple[float, float, float]
    inten: float
    front: bool


def sparkle_stars(tau: float, k: float, count: int = len(SPARKS)) -> list[Star]:
    """Sparkle positions at show time `tau`; x relative to the object centre,
    y relative to the base ring, in proto px."""
    out = []
    for sp in SPARKS[:count]:
        life = ((tau / sp.life) + sp.ph) % 1.0
        ang = sp.a + tau * 0.7
        sx = math.cos(ang) * 82 * sp.R
        sy = -10 - life * 130 + math.sin(ang) * 16
        inten = 1.5 * math.sin(life * math.pi) ** 2 * (0.6 + 0.4 * math.sin(tau * 9 + sp.ph * 20)) * k
        front = math.sin(ang) > 0
        out.append(Star(sx, sy, sp.size * (0.6 + 0.6 * math.sin(life * math.pi)), sp.col,
                        inten if front else inten * 0.6, front))
    return out


# ------------------------------------------------------------------ gem timeline
@dataclass
class GemFrame:
    """Everything one frame needs, in proto px relative to the stage geometry."""
    phase: str              # "pop" | "show" | "ret" | "done"
    p: float                # show progress 0..1
    tau: float              # time since the pop started
    yaw: float
    tilt: float
    bob: float              # proto px
    s: float                # position blend icon -> stage (with overshoot on pop)
    k: float                # effect strength from the timeline (0..1)
    scale: float            # object scale (POP_SCALE0 .. 1)
    fade: float             # object opacity
    sweep: float | None
    ring_grow: float        # ease_out_back(min(1, p * 1.1)) for the base ring
    stars: list[Star] = field(default_factory=list)

    @property
    def visible(self) -> bool:
        return self.phase != "done"


class GemTimeline:
    """pop (0.5 s) -> show -> retract (0.35 s), driven by wall-clock seconds."""

    def __init__(self) -> None:
        self.t_pop: float | None = None
        self.t_ret: float | None = None
        self._p_at_ret = 1.0
        self._yaw_at_ret = 0.0
        self._tilt_at_ret = 0.0

    def start(self, now: float) -> None:
        self.t_pop, self.t_ret = now, None

    def retract(self, now: float) -> None:
        if self.t_pop is None or self.t_ret is not None:
            return
        f = self._frame(now)
        self.t_ret = now
        self._p_at_ret = max(f.p, 1e-3)
        self._yaw_at_ret = f.yaw
        self._tilt_at_ret = f.tilt

    @property
    def retracting(self) -> bool:
        return self.t_ret is not None

    def done(self, now: float) -> bool:
        return self.t_pop is None or (self.t_ret is not None and self._frame(now).phase == "done")

    def frame(self, now: float, fx: float = 1.0) -> GemFrame:
        f = self._frame(now)
        if f.visible:
            from .styles import gem
            n = round(len(SPARKS) * max(0.0, min(1.0, fx)))
            f.stars = sparkle_stars(f.tau, f.k * fx, n)
            f.sweep = gem.sweep_at(f.tau) if f.phase in ("pop", "show") else None
        return f

    def _frame(self, now: float) -> GemFrame:
        if self.t_pop is None:
            return GemFrame("done", 0, 0, 0, 0, 0, 0, 0, POP_SCALE0, 0, None, 0)
        tau = now - self.t_pop
        if self.t_ret is not None:
            p = self._p_at_ret - (now - self.t_ret) / T_RET
            if p <= 0:
                return GemFrame("done", 0, tau, 0, 0, 0, 0, 0, POP_SCALE0, 0, None, 0)
            phase = "ret"
        elif tau < T_POP:
            p, phase = tau / T_POP, "pop"
        else:
            p, phase = 1.0, "show"

        yaw, tilt, bob = turntable(max(tau, 0.0))
        if phase == "ret":
            # turn on to the nearest k*pi (front or back) while sinking back
            y0 = self._yaw_at_ret
            yt = math.ceil(y0 / math.pi) * math.pi
            q = p / self._p_at_ret
            yaw = yt + (y0 - yt) * ease_in_out(q)
            tilt = self._tilt_at_ret * q
        elif phase == "pop":
            tilt *= ease_in_out(p)
        if phase != "show":
            bob *= p
        if phase == "pop":
            s, k = ease_out_back(p), ease_in_out(p)
        else:
            s, k = ease_in_out(p), p
        scale = POP_SCALE0 + (1 - POP_SCALE0) * s
        fade = min(1.0, p * 4) if phase == "pop" else 1.0
        return GemFrame(phase, p, tau, yaw, tilt, bob, s, k, scale, fade, None,
                        ease_out_back(min(1.0, p * 1.1)))
