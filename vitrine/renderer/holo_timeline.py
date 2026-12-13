"""Hologram timeline (docs/prototype/styles.py holo_frame(), v2).

pop 0.8 s: the projector lights up and the icon is printed from the bottom
up with a bright scan edge -> show: a uniform turn every 5 s, a slight bob,
faint scan lines, a ±2 % flicker, and exactly one glitch (0.08 s, at 3.6 s)
-> retract 0.4 s: the icon shrinks into the base.

Units: seconds and proto px (48 px icon), like timeline.py. The hologram
does not fly from the icon: it appears at its place above it (prototype).
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

from .styles import holo as H
from .timeline import ease_in_out


@dataclass(frozen=True)
class DataBit:
    x: float
    ph: float
    sp: float


def make_data(seed: int = 5) -> list[DataBit]:
    """The prototype's 26 data particles, same seed, same draw order."""
    rng = np.random.default_rng(seed)
    out = []
    for _ in range(H.N_DATA):
        x = rng.uniform(-1, 1)
        ph = rng.uniform(0, 1)
        sp = rng.uniform(0.5, 1.0)
        out.append(DataBit(float(x), float(ph), float(sp)))
    return out


DATA = make_data()


@dataclass(frozen=True)
class GlitchBand:
    y0: float         # layer row (proto px, top = 0)
    h: float
    shift: float      # proto px


def glitch_bands(dt: float) -> list[GlitchBand]:
    """The rows shifted `dt` s into the glitch: a fresh pick every 10 ms (prototype)."""
    rng = np.random.default_rng(int(dt * 100) + 1)
    out = []
    for _ in range(H.GLITCH_BANDS):
        y0 = int(rng.integers(0, 200))
        h = int(rng.integers(3, 10))
        sh = int(rng.integers(-H.GLITCH_SHIFT, H.GLITCH_SHIFT + 1))
        out.append(GlitchBand(float(y0), float(h), float(sh)))
    return out


@dataclass
class HoloFrame:
    phase: str               # "pop" | "show" | "ret" | "done"
    p: float
    tau: float
    yaw: float
    tilt: float
    bob: float               # proto px
    k: float                 # effect strength 0..1
    base_k: float            # projector disc darkening 0..1
    scale: float             # layer scale (shrinks on retract)
    lift: float              # 0..1: 1 = at its place, 0 = sunk into the base (retract)
    flicker: float
    reveal: float | None     # printed down to this layer row (proto px), None = whole
    glitch: list[GlitchBand] | None
    data: list[tuple[float, float, float]] = field(default_factory=list)  # x, y (proto px from object), intensity

    @property
    def visible(self) -> bool:
        return self.phase != "done"


def flicker_at(tau: float) -> float:
    return 1.0 - H.FLICKER + H.FLICKER * math.sin(tau * 37) * math.sin(tau * 13)


def data_bits(tau: float, k: float, count: int, gy: float) -> list[tuple[float, float, float]]:
    """Particles rising from the base to the beam top; y relative to the object centre at rest."""
    base_y, top_y = H.BASE_BELOW, gy - H.BEAM_ABOVE
    out = []
    for d in DATA[:count]:
        q = (tau * 0.35 * d.sp + d.ph) % 1.0
        y = base_y - q * (base_y - top_y)
        x = d.x * (30 + 45 * q)
        out.append((x, y, math.sin(q * math.pi) * k * 0.9))
    return out


class HoloTimeline:
    """pop (0.8 s) -> show -> retract (0.4 s); wall-clock seconds."""

    def __init__(self) -> None:
        self.t_pop: float | None = None
        self.t_ret: float | None = None
        self._p_at_ret = 1.0
        self._reveal_at_ret = None

    def start(self, now: float) -> None:
        self.t_pop, self.t_ret = now, None

    def retract(self, now: float) -> None:
        if self.t_pop is None or self.t_ret is not None:
            return
        f = self._frame(now)
        self.t_ret = now
        # retracting mid-projection collapses what is there, from its strength
        self._p_at_ret = max(f.k, 1e-3)
        self._reveal_at_ret = f.reveal

    @property
    def retracting(self) -> bool:
        return self.t_ret is not None

    def done(self, now: float) -> bool:
        return self.t_pop is None or (self.t_ret is not None and self._frame(now).phase == "done")

    def frame(self, now: float, fx: float = 1.0) -> HoloFrame:
        f = self._frame(now)
        if f.visible:
            fx = max(0.0, min(1.0, fx))
            f.data = data_bits(f.tau, f.k * fx, round(H.N_DATA * fx), f.bob)
        return f

    def _frame(self, now: float) -> HoloFrame:
        if self.t_pop is None:
            return HoloFrame("done", 0, 0, 0, 0, 0, 0, 0, 1, 1, 1, None, None)
        tau = now - self.t_pop
        if self.t_ret is not None:
            p = self._p_at_ret - (now - self.t_ret) / H.T_RET
            if p <= 0:
                return HoloFrame("done", 0, tau, 0, 0, 0, 0, 0, 1, 1, 1, None, None)
            phase = "ret"
        elif tau < H.T_POP:
            p, phase = tau / H.T_POP, "pop"
        else:
            p, phase = 1.0, "show"

        if phase == "pop":
            k = ease_in_out(min(1.0, p * 1.6))
            base_k = min(1.0, p * 3)
            reveal = 220.0 * (1 - ease_in_out(min(1.0, p * 1.2)))
        elif phase == "show":
            k, base_k, reveal = 1.0, 1.0, None
        else:
            k, base_k, reveal = p, p, self._reveal_at_ret
        yaw = 2 * math.pi / H.TURN_PERIOD * tau
        bob = H.BOB_PX * math.sin(tau * H.BOB_RATE)
        lift = 1.0 if phase != "ret" else p / self._p_at_ret
        scale = 0.4 + 0.6 * lift
        glitch = None
        dt = tau - H.GLITCH_AT
        if phase != "ret" and 0 <= dt < H.GLITCH_LEN:
            glitch = glitch_bands(dt)
        return HoloFrame(phase, p, tau, yaw, H.TILT, bob, k, base_k, scale, lift, flicker_at(tau),
                         reveal, glitch)
