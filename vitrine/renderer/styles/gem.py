"""Gem stand style parameters (plan 3.4, proto_v2.py)."""
from __future__ import annotations

HALF_THICKNESS = 0.17     # HT
CORNER_RADIUS = 0.34      # RC of the prototype badge (real icons use their fitted radius)
BEVEL = 0.11              # EB, scaled down for shapes with thin bodies
SWEEP_PERIOD = 1.8        # s between glint sweeps
SWEEP_DURATION = 0.8      # s one sweep takes


def sweep_at(tau: float) -> float | None:
    """Glint band position at show time `tau`, None between sweeps."""
    q = (tau % SWEEP_PERIOD) / SWEEP_DURATION
    return -2.2 + 4.4 * q if q < 1.0 else None
