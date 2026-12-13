"""Card draw style parameters (plan 3.4, docs/prototype/styles.py, card part)."""
from __future__ import annotations

# slab: half width, half height, half thickness, corner radius, edge rounding (world)
from dataclasses import dataclass
import random


@dataclass(frozen=True)
class Rarity:
    label: str
    stars: int
    weight: int
    colour: tuple[float, float, float]


SR = Rarity("SR", 3, 20, (0.55, 0.81, 1.0))
SSR = Rarity("SSR", 4, 25, (1.0, 0.77, 0.32))
UR = Rarity("UR", 5, 30, (0.83, 0.48, 1.0))
SP = Rarity("SP", 6, 25, (1.0, 0.43, 0.66))
RARITIES = (SR, SSR, UR, SP)


def draw_rarity() -> Rarity:
    return random.choices(RARITIES, weights=[r.weight for r in RARITIES])[0]


HALF_W, HALF_H, HALF_THICKNESS = 0.70, 1.0, 0.035
CORNER_RADIUS, EDGE_ROUND = 0.10, 0.03
VW = 1.42                 # half view width of the 220 px card layer (world units)
LAYER_PX = 220            # card layer size at full scale, proto px
CARD_HALF_PX = LAYER_PX / (2 * VW) * HALF_H   # card half height on screen at scale 1, proto px (~77.5)
POP_SCALE0 = 24 / CARD_HALF_PX               # on the icon the card is as tall as the icon (48 proto px)

GOLD = (1.0, 0.76, 0.33)  # side colour, linear
IRID_GAIN = 0.095         # subtle foil on the frame and field
IRID_ON_ICON = 0.0        # preserve the printed icon

# timeline, s (prototype: rise 0.45, charge 0.6, flip 0.4)
T_RISE, T_CHARGE, T_FLIP = 0.45, 0.6, 0.4
T_RET = 0.4
T_FLIPPED = T_RISE + T_CHARGE + T_FLIP * 0.5   # the face shows from here on
T_BURST = T_RISE + T_CHARGE + T_FLIP * 0.45    # flash, shockwave, confetti start
SWAY = 0.25               # rad, gentle sway once the face is up
SWAY_RATE = 1.6           # rad/s of the sway's phase

SWEEP_PERIOD = 2.0        # s between glint sweeps once the face is up
SWEEP_DURATION = 0.8

N_CONFETTI = 46
N_INFALL = 24
STAR_DELAY, STAR_STEP, STAR_POP = 0.15, 0.11, 0.3   # rating stars after the burst, s
STAR_SIZE = 24            # proto px
STAR_GAP = 25             # proto px between rating stars
STAR_ABOVE = 16           # proto px between the card's top and the rating row

PURPLE = (0.6, 0.4, 1.0)        # charge rays
PURPLE_RING = (0.65, 0.45, 1.0)


def sweep_at(t_face: float) -> float | None:
    """Glint band position `t_face` seconds after the flip ended, None between sweeps."""
    if t_face < 0:
        return None
    q = (t_face % SWEEP_PERIOD) / SWEEP_DURATION
    return -2.0 + 4.0 * q if q < 1.0 else None
