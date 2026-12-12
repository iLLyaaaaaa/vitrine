"""Motion curves copied from the prototype (proto_v2.py frame()).

S3 has only the turntable; pop / show / retract come in S4.
"""
from __future__ import annotations

import math

TURN_PERIOD = 3.6          # s per revolution
TILT_BASE, TILT_SWING, TILT_PERIOD = 0.20, 0.07, 3.1
BOB_PX, BOB_PERIOD = 4.0, 2.2


def ease_out_back(x: float, s: float = 1.5) -> float:
    x -= 1.0
    return x * x * ((s + 1) * x + s) + 1


def ease_in_out(x: float) -> float:
    return x * x * (3 - 2 * x)


def turntable_theta(tau: float) -> float:
    """Spin angle with the prototype's soft start (0.35 s)."""
    om = 2 * math.pi / TURN_PERIOD
    return om * (tau - 0.35 * (1 - math.exp(-tau / 0.35)))


def turntable(tau: float) -> tuple[float, float, float]:
    """(yaw, tilt, bob_px) at show time `tau` seconds: yaw = th - 0.35 sin 2th,
    tilt 0.20 +- 0.07, bob +-4 px."""
    th = turntable_theta(tau)
    yaw = th - 0.35 * math.sin(2 * th)
    tilt = TILT_BASE + TILT_SWING * math.sin(2 * math.pi * tau / TILT_PERIOD)
    bob = BOB_PX * math.sin(2 * math.pi * tau / BOB_PERIOD)
    return yaw, tilt, bob
