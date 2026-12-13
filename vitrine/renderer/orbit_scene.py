"""Orbit: a gently rocking plaque in front of two inclined satellite paths."""
import math

from .gem_scene import BackdropScene
from .timeline import GemFrame, GemTimeline


class OrbitTimeline(GemTimeline):
    def frame(self, now: float, fx: float = 1.0) -> GemFrame:
        # Keep the name facing the viewer, including during an early retract.
        frame = self._frame(now)
        frame.yaw = 0.30 * math.sin(1.2 * frame.tau) * frame.p
        frame.tilt = (0.12 + 0.06 * math.cos(1.5 * frame.tau)) * frame.p
        return frame


class OrbitScene(BackdropScene):
    shader = "orbit.frag"
    variant_count = 4  # ringed giant, ocean world, lava world, eclipse
    tint = (0.42, 0.72, 1.0)
