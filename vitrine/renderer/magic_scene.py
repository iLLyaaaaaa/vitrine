"""Summon a front-facing icon from a stationary, rotating magic circle."""
import math

from .gem_scene import BackdropScene
from .timeline import GemFrame, GemTimeline, POP_SCALE0, ease_in_out


class MagicTimeline(GemTimeline):
    def frame(self, now: float, fx: float = 1.0) -> GemFrame:
        frame = self._frame(now)
        # Use the same progress curve in both directions, even on early exit.
        lift = ease_in_out(frame.p)
        frame.s = lift
        frame.scale = POP_SCALE0 + (1.0 - POP_SCALE0) * lift
        frame.k = lift
        frame.bob = -5.0 * math.sin(2.1 * frame.tau) * lift
        frame.yaw = (0.19 * math.sin(1.45 * frame.tau) + 0.62 * (1.0 - lift)) * lift
        frame.tilt = (0.10 + 0.06 * math.sin(1.9 * frame.tau)) * lift
        return frame


class MagicScene(BackdropScene):
    shader = "magic.frag"
    variant_count = 3  # violet/gold, frost, rose
    tint = (1.0, 0.56, 0.22)
    follow_object = False
