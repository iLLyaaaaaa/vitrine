"""Crystal ball: the plaque drifts independently inside a fixed glass globe."""
import math

from .gem_scene import BackdropScene
from .timeline import GemFrame, GemTimeline, POP_SCALE0, ease_in_out


class CrystalTimeline(GemTimeline):
    def frame(self, now: float, fx: float = 1.0) -> GemFrame:
        frame = self._frame(now)
        lift = ease_in_out(frame.p)
        frame.s = lift
        frame.k = lift
        frame.scale = POP_SCALE0 + (1.0 - POP_SCALE0) * lift
        frame.fade = min(1.0, 4.0 * frame.p)
        frame.bob = -4.0 * math.sin(1.85 * frame.tau) * lift
        frame.yaw = 0.32 * math.sin(1.12 * frame.tau) * lift
        frame.tilt = (0.09 + 0.07 * math.cos(1.85 * frame.tau)) * lift
        return frame


class CrystalScene(BackdropScene):
    shader = "crystal.frag"
    tint = (0.41, 0.86, 1.0)
    follow_object = False
