"""Hologram style parameters (plan 3.4, docs/prototype/styles.py, hologram part, v2).

v2 only: the icon keeps its own colours with a light blue tint, nearly
opaque; faint scan lines; one short glitch per show.
"""
from __future__ import annotations

# object: a thin plate in the icon's own outline (the prototype's slab is the
# sample icon's rounded square; real icons keep their shape, like the gem)
HALF_THICKNESS = 0.06
EDGE_ROUND = 0.04
CYAN = (0.25, 0.85, 1.0)        # tint / rim, linear (object)
FACE_GAIN = 0.55                # icon colour x 0.55 ...
TINT_BASE, TINT_LUM = 0.07, 0.25   # ... + cyan x (0.07 + 0.25 lum)
ALPHA = 0.93                    # face alpha (+ 0.07 lum, rim and sides up to 1)
EXPOSURE = 1.25                 # 1 - exp(-c * 1.25)

# layer post (proto px of the 220 px layer)
SCAN_PERIOD = 3.2               # scan line period
SCAN_DEPTH = 0.07               # 7 %
BAND_GAIN = 0.35                # the bright band moving up the layer
BAND_SPEED = 70.0               # proto px / s
BAND_WIDTH = 8.0
FLICKER = 0.02                  # +-2 %

# glitch: once per show, short
GLITCH_AT = 3.6                 # s after the pop starts (prototype)
GLITCH_LEN = 0.08               # s
GLITCH_BANDS = 3                # rows shifted
GLITCH_SHIFT = 6                # +-px (proto)
GLITCH_SPLIT = 2.0              # RGB split, proto px

# motion
T_POP = 0.8                     # projection (reveal from the bottom)
T_RET = 0.4                     # collapse into the base
TURN_PERIOD = 5.0               # s per turn, uniform
TILT = 0.06
BOB_PX, BOB_RATE = 3.0, 2.2

# projector, beam, rings (proto px, relative to the object centre at rest)
BASE_BELOW = 96.0               # projector disc centre below the object
BASE_R = (44.0, 11.0)
BEAM_ABOVE = 92.0               # beam top above the object centre
BEAM_W = (36.0, 52.0)           # half width at the base, + widening at the top
BEAM_GAIN = 0.42
RINGS = ((52.0, 84.0, 1.2), (-10.0, 92.0, -0.8), (-70.0, 70.0, 1.6))   # y offset, radius, speed
RING_GAIN = 0.8
BACKDROP_DOWN = 20.0            # spotlight centre below the object
BACKDROP_GAIN = 1.2

N_DATA = 26                     # data particles rising in the beam
COLOR = (0.30, 0.85, 1.0)       # effects cyan
