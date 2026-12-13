"""Transparent, always-on-top, click-through overlay window.

S0 minimum: the window plus a GL-rendered spinning colour cube, so we can
check click-through, taskbar / Alt-Tab hiding, and CPU cost.

Run the demo:
    .venv\\Scripts\\python -m vitrine.overlay            # spin 20 s, idle 20 s, twice
    .venv\\Scripts\\python -m vitrine.overlay --spin 0   # spin until Ctrl+C
"""
from __future__ import annotations

import argparse
import ctypes
import math
import os
import signal
import sys
import time
from ctypes import wintypes
from dataclasses import dataclass

import numpy as np
from PySide6.QtCore import QPoint, QRect, QRectF, Qt, QTimer
from PySide6.QtGui import (
    QColor,
    QFont,
    QGuiApplication,
    QImage,
    QMatrix4x4,
    QPainter,
    QPen,
    QVector3D,
)
from PySide6.QtOpenGL import (
    QOpenGLBuffer,
    QOpenGLShader,
    QOpenGLShaderProgram,
    QOpenGLVertexArrayObject,
)
from PySide6.QtWidgets import QApplication, QWidget

from vitrine.desktop import Rect
from vitrine.renderer.gl import (
    GL_CULL_FACE,
    GL_DEPTH_TEST,
    GL_FLOAT,
    GL_TRIANGLES,
    OffscreenGL,
)

# --- Win32 extended styles ------------------------------------------------

_user32 = ctypes.WinDLL("user32", use_last_error=True)
_user32.GetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
_user32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
_user32.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
_user32.SetWindowLongPtrW.restype = ctypes.c_ssize_t
_user32.SetWindowPos.argtypes = [
    wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.UINT
]
_user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
_user32.GetWindow.argtypes = [wintypes.HWND, wintypes.UINT]
_user32.GetWindow.restype = wintypes.HWND

GWL_EXSTYLE = -20
WS_EX_TRANSPARENT = 0x00000020
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_LAYERED = 0x00080000
WS_EX_NOACTIVATE = 0x08000000
CLICK_THROUGH_EX = WS_EX_TRANSPARENT | WS_EX_LAYERED | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW

SWP_NOSIZE, SWP_NOMOVE, SWP_NOACTIVATE, SWP_FRAMECHANGED = 0x1, 0x2, 0x10, 0x20


def apply_click_through(hwnd: int) -> int:
    """Add the click-through / no-activate / tool-window ex styles. Returns the new ex style."""
    ex = _user32.GetWindowLongPtrW(hwnd, GWL_EXSTYLE)
    if ex & CLICK_THROUGH_EX != CLICK_THROUGH_EX:
        _user32.SetWindowLongPtrW(hwnd, GWL_EXSTYLE, ex | CLICK_THROUGH_EX)
        _user32.SetWindowPos(hwnd, None, 0, 0, 0, 0,
                             SWP_NOSIZE | SWP_NOMOVE | SWP_NOACTIVATE | SWP_FRAMECHANGED)
    return _user32.GetWindowLongPtrW(hwnd, GWL_EXSTYLE)


def window_rect_physical(hwnd: int) -> QRect:
    r = wintypes.RECT()
    _user32.GetWindowRect(hwnd, ctypes.byref(r))
    return QRect(r.left, r.top, r.right - r.left, r.bottom - r.top)


def _rect_delta(got: QRect, want: Rect) -> int:
    return max(abs(got.x() - want.left), abs(got.y() - want.top),
               abs(got.x() + got.width() - want.right), abs(got.y() + got.height() - want.bottom))


# --- coordinates ----------------------------------------------------------

def screen_at_physical(x: int, y: int):
    """The QScreen containing physical point (x, y).

    On Windows Qt keeps each screen's origin at its native position and scales
    only the extent, so a screen covers [origin, origin + size * dpr).
    """
    for s in QGuiApplication.screens():
        g, dpr = s.geometry(), s.devicePixelRatio()
        if g.x() <= x < g.x() + g.width() * dpr and g.y() <= y < g.y() + g.height() * dpr:
            return s
    return QGuiApplication.primaryScreen()


def physical_to_logical(x: int, y: int) -> QPoint:
    s = screen_at_physical(x, y)
    g, dpr = s.geometry(), s.devicePixelRatio()
    return QPoint(round(g.x() + (x - g.x()) / dpr), round(g.y() + (y - g.y()) / dpr))


def physical_rect_to_logical(left: int, top: int, right: int, bottom: int) -> QRect:
    s = screen_at_physical((left + right) // 2, (top + bottom) // 2)
    g, dpr = s.geometry(), s.devicePixelRatio()
    lx = g.x() + (left - g.x()) / dpr
    ly = g.y() + (top - g.y()) / dpr
    return QRect(round(lx), round(ly), round((right - left) / dpr), round((bottom - top) / dpr))


# --- stage placement (plan 3.1 #6) ----------------------------------------
#
# All in physical px, in units of u = the icon image size. Ratios come from
# proto_v2.py, where u = 48: object centre 40 px above the icon centre,
# base ring 80 px below the object centre, object ~2.6 u.
#
# The stage is the area the effects really use (rays and the spotlight fade
# out toward its edges). Near a screen edge only the OBJECT is kept on screen:
# the stage window is clipped to the work area instead of pushing the whole
# stage (and the object with it) away from the icon.

ICON_OF_RECT = 0.70        # icon image height / UIA item rect height (icon + label)
ICON_TOP_PAD = 0.125       # icon image top, below the item rect top, in u
OBJ_ABOVE_ICON = 40 / 48   # object centre above icon centre, in u
RING_BELOW_OBJ = 80 / 48   # ring centre below object centre, in u
OBJECT_SIZE = 2.6          # object size, in u
STAGE_HALF_W = 200 / 48    # stage extent around the object centre, in u
STAGE_UP = 190 / 48        # (sparkles reach ~105 above, rays/backdrop fade by ~190)
STAGE_DOWN = 180 / 48      # (ring + ripples reach ~120 below)
OBJ_KEEP = 96 / 48         # the object (any pose) fits within this radius, in u
SIZE_SCALE = {"small": 0.8, "medium": 1.0, "large": 1.25}


@dataclass(frozen=True)
class StageGeometry:
    window: Rect                 # stage window = stage clipped to the work area, physical px
    stage: Rect                  # full stage, physical px (may extend past the screen)
    obj_center: tuple[int, int]  # where the object rests, physical px
    ring_y: int                  # physical px
    u: float                     # icon size, physical px (after size scale)
    icon: Rect                   # item rect it was computed for
    icon_center: tuple[int, int] # where the pop starts, physical px
    shifted: str                 # object nudged to stay on screen: "", "down", "up", "side", ...

    @property
    def object_rect(self) -> Rect:
        h = self.u * OBJECT_SIZE / 2
        cx, cy = self.obj_center
        return Rect(round(cx - h), round(cy - h), round(cx + h), round(cy + h))

    @property
    def f(self) -> float:
        """Real px per prototype px."""
        return self.u / 48.0


def stage_geometry(item: Rect, work: Rect, size: str = "medium") -> StageGeometry:
    """Where the object and the stage window go for an icon."""
    u_icon = item.height * ICON_OF_RECT
    u = u_icon * SIZE_SCALE.get(size, 1.0)
    icx = (item.left + item.right) / 2
    icy = item.top + u_icon * (ICON_TOP_PAD + 0.5)
    ocx, ocy = icx, icy - OBJ_ABOVE_ICON * u

    # keep only the object on screen, as close to its spot as possible
    keep = OBJ_KEEP * u
    shifted = []
    if ocy - keep < work.top:
        ocy = work.top + keep
        shifted.append("down")
    elif ocy + keep > work.bottom:
        ocy = work.bottom - keep
        shifted.append("up")
    if ocx - keep < work.left or ocx + keep > work.right:
        ocx = min(max(ocx, work.left + keep), work.right - keep)
        shifted.append("side")

    stage = Rect(round(ocx - STAGE_HALF_W * u), round(ocy - STAGE_UP * u),
                 round(ocx + STAGE_HALF_W * u), round(ocy + STAGE_DOWN * u))
    window = Rect(max(stage.left, work.left), max(stage.top, work.top),
                  min(stage.right, work.right), min(stage.bottom, work.bottom))
    return StageGeometry(
        window=window,
        stage=stage,
        obj_center=(round(ocx), round(ocy)),
        ring_y=round(ocy + RING_BELOW_OBJ * u),
        u=u,
        icon=item,
        icon_center=(round(icx), round(icy)),
        shifted="+".join(shifted),
    )


# --- overlay window -------------------------------------------------------

class OverlayWindow(QWidget):
    """Frameless, translucent, top-most, input-transparent widget that paints a QImage."""

    def __init__(self) -> None:
        super().__init__(
            None,
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowTransparentForInput
            | Qt.WindowType.WindowDoesNotAcceptFocus
            | Qt.WindowType.NoDropShadowWindowHint,
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._image: QImage | None = None
        self.ex_style = 0

    def showEvent(self, event) -> None:  # noqa: N802 (Qt naming)
        super().showEvent(event)
        self.ex_style = apply_click_through(int(self.winId()))

    def place_physical(self, r: Rect) -> int:
        """Show the window exactly on physical rect `r`.

        Qt geometry is logical; convert, show, then read the real rect back.
        If Qt landed off by more than 1 px (mixed-DPI edge cases), fix it with
        SetWindowPos in physical px. Returns the remaining worst delta.
        """
        self.setGeometry(physical_rect_to_logical(r.left, r.top, r.right, r.bottom))
        if not self.isVisible():
            self.show()
        hwnd = int(self.winId())
        delta = _rect_delta(window_rect_physical(hwnd), r)
        if delta > 1:
            _user32.SetWindowPos(hwnd, None, r.left, r.top, r.width, r.height, SWP_NOACTIVATE)
            delta = _rect_delta(window_rect_physical(hwnd), r)
        self.last_delta = delta
        return delta

    def set_image(self, image: QImage | None) -> None:
        self._image = image
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        if self._image is None:
            return
        p = QPainter(self)
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)   # a 0.75x render (S8)
        if self._image.devicePixelRatio() != 1.0:
            # rendered at physical size with the screen's DPR set: paint 1:1
            p.fillRect(self.rect(), Qt.GlobalColor.transparent)
            p.drawImage(QPoint(0, 0), self._image)
        else:
            p.drawImage(self.rect(), self._image)
        p.end()


# --- S1 debug box ---------------------------------------------------------

class DebugBox(OverlayWindow):
    """Stand-in for the 3D stage: stage outline, object box, ring, icon rect, name."""

    def __init__(self) -> None:
        super().__init__()
        self.geo: StageGeometry | None = None
        self.name = ""
        self.last_delta = 0

    def show_for(self, name: str, geo: StageGeometry) -> int:
        self.name, self.geo = name, geo
        delta = self.place_physical(geo.window)
        self.update()
        return delta

    def paintEvent(self, _event) -> None:  # noqa: N802
        geo = self.geo
        if geo is None:
            return
        win = geo.window
        k = self.width() / max(win.width, 1)   # physical -> logical, inside this window

        def lx(x: float) -> float:
            return (x - win.left) * k

        def ly(y: float) -> float:
            return (y - win.top) * k

        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
        p.fillRect(self.rect(), QColor(60, 90, 220, 38))
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
        pen = QPen(QColor(140, 170, 255, 200), 1, Qt.PenStyle.DashLine)
        p.setPen(pen)
        p.drawRect(QRectF(0.5, 0.5, self.width() - 1, self.height() - 1))

        # base ring
        u = geo.u
        p.setPen(QPen(QColor(90, 230, 255, 220), 2))
        p.setBrush(QColor(90, 230, 255, 40))
        rw, rh = 3.0 * u * k, 0.8 * u * k
        p.drawEllipse(QRectF(lx(geo.obj_center[0]) - rw / 2, ly(geo.ring_y) - rh / 2, rw, rh))

        # object box
        o = geo.object_rect
        p.setPen(QPen(QColor(255, 140, 210, 240), 2))
        p.setBrush(QColor(255, 120, 200, 90))
        p.drawRoundedRect(QRectF(lx(o.left), ly(o.top), o.width * k, o.height * k), 0.3 * u * k, 0.3 * u * k)

        # the icon's UIA rect
        ic = geo.icon
        p.setPen(QPen(QColor(255, 220, 60, 230), 1.5))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRect(QRectF(lx(ic.left), ly(ic.top), ic.width * k, ic.height * k))

        # name + numbers
        f = QFont(self.font())
        f.setPointSizeF(11)
        f.setBold(True)
        p.setFont(f)
        box = QRectF(lx(o.left) - 40, ly(o.top), o.width * k + 80, o.height * k)
        p.setPen(QColor(0, 0, 0, 200))
        p.drawText(box.translated(1, 1), Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap, self.name)
        p.setPen(QColor(255, 255, 255))
        p.drawText(box, Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap, self.name)
        f.setBold(False)
        f.setPointSizeF(8)
        p.setFont(f)
        info = (f"u={u:.0f}px  dpr={self.devicePixelRatioF():g}  "
                f"delta={self.last_delta}px{'  shifted ' + geo.shifted if geo.shifted else ''}")
        p.setPen(QColor(230, 235, 255, 230))
        p.drawText(QRectF(4, 4, self.width() - 8, 20), Qt.AlignmentFlag.AlignLeft, info)
        p.end()


# --- S0 demo: spinning cube ----------------------------------------------

_VERT = """
#version 330 core
layout(location = 0) in vec3 a_pos;
layout(location = 1) in vec3 a_col;
layout(location = 2) in vec3 a_nrm;
uniform mat4 u_mvp;
uniform mat4 u_model;
out vec3 v_col;
out vec3 v_nrm;
void main() {
    v_col = a_col;
    v_nrm = mat3(u_model) * a_nrm;
    gl_Position = u_mvp * vec4(a_pos, 1.0);
}
"""

_FRAG = """
#version 330 core
in vec3 v_col;
in vec3 v_nrm;
out vec4 frag;
void main() {
    vec3 L = normalize(vec3(-0.55, 0.75, 0.75));
    float d = max(dot(normalize(v_nrm), L), 0.0);
    vec3 c = v_col * (0.35 + 0.75 * d);
    frag = vec4(c, 1.0);   // opaque, so premultiplied == straight
}
"""


def _cube_vertices() -> np.ndarray:
    faces = [  # normal, colour
        ((0, 0, 1), (0.95, 0.35, 0.55)),
        ((0, 0, -1), (0.35, 0.75, 0.95)),
        ((1, 0, 0), (0.98, 0.78, 0.30)),
        ((-1, 0, 0), (0.55, 0.90, 0.55)),
        ((0, 1, 0), (0.75, 0.55, 0.98)),
        ((0, -1, 0), (0.98, 0.60, 0.30)),
    ]
    out = []
    for n, col in faces:
        n = np.array(n, dtype=np.float32)
        # two tangent axes for this face, ordered so the winding is CCW from outside
        u = np.array([n[1], n[2], n[0]], dtype=np.float32)
        v = np.cross(n, u)
        corners = [n + s * u + t * v for s, t in ((-1, -1), (1, -1), (1, 1), (-1, -1), (1, 1), (-1, 1))]
        for c in corners:
            out.append([*(c * 0.5), *col, *n])
    return np.array(out, dtype=np.float32)


class SpinningCube:
    def __init__(self, glw: OffscreenGL) -> None:
        self.glw = glw
        glw.make_current()
        self.prog = QOpenGLShaderProgram()
        if not self.prog.addShaderFromSourceCode(QOpenGLShader.ShaderTypeBit.Vertex, _VERT):
            raise RuntimeError(self.prog.log())
        if not self.prog.addShaderFromSourceCode(QOpenGLShader.ShaderTypeBit.Fragment, _FRAG):
            raise RuntimeError(self.prog.log())
        if not self.prog.link():
            raise RuntimeError(self.prog.log())

        data = _cube_vertices()
        self.count = len(data)
        self.vao = QOpenGLVertexArrayObject()
        self.vao.create()
        self.vao.bind()
        self.vbo = QOpenGLBuffer(QOpenGLBuffer.Type.VertexBuffer)
        self.vbo.create()
        self.vbo.bind()
        self.vbo.allocate(data.tobytes(), data.nbytes)
        stride = 9 * 4
        for loc, off in ((0, 0), (1, 12), (2, 24)):
            self.prog.enableAttributeArray(loc)
            self.prog.setAttributeBuffer(loc, GL_FLOAT, off, 3, stride)
        self.vao.release()
        self.vbo.release()

    def render(self, t: float) -> QImage:
        glw, g = self.glw, self.glw.gl
        glw.begin()
        g.glEnable(GL_DEPTH_TEST)
        g.glEnable(GL_CULL_FACE)

        model = QMatrix4x4()
        model.translate(0.0, 0.05 * math.sin(t * 2.0), 0.0)
        model.rotate(20.0, 1.0, 0.0, 0.0)
        model.rotate(math.degrees(t * 1.6), 0.0, 1.0, 0.0)
        model.rotate(math.degrees(t * 0.7), 1.0, 0.0, 0.0)
        view = QMatrix4x4()
        view.lookAt(QVector3D(0, 0, 3.2), QVector3D(0, 0, 0), QVector3D(0, 1, 0))
        proj = QMatrix4x4()
        proj.perspective(35.0, glw.width / glw.height, 0.1, 20.0)

        self.prog.bind()
        self.prog.setUniformValue("u_mvp", proj * view * model)
        self.prog.setUniformValue("u_model", model)
        self.vao.bind()
        g.glDrawArrays(GL_TRIANGLES, 0, self.count)
        self.vao.release()
        self.prog.release()
        return glw.end()


class CpuMeter:
    """Process CPU usage between calls (all threads), like Task Manager's CPU column."""

    def __init__(self) -> None:
        self.cores = os.cpu_count() or 1
        self.reset()

    def reset(self) -> None:
        self._wall = time.perf_counter()
        self._cpu = time.process_time()

    def sample(self) -> tuple[float, float]:
        """Returns (% of one core, % of whole machine) and restarts the window."""
        wall, cpu = time.perf_counter(), time.process_time()
        dw = max(wall - self._wall, 1e-6)
        one_core = 100.0 * (cpu - self._cpu) / dw
        self._wall, self._cpu = wall, cpu
        return one_core, one_core / self.cores


class CubeDemo:
    def __init__(self, args: argparse.Namespace) -> None:
        self.args = args
        self.win = OverlayWindow()

        # Place the window (logical size) at a physical position.
        size = args.size
        lp = physical_to_logical(*args.pos) if args.pos else None
        if lp is None:
            work = QGuiApplication.primaryScreen().availableGeometry()
            lp = QPoint(work.x() + 20, work.y() + 20)
        self.win.setGeometry(lp.x(), lp.y(), size[0], size[1])
        dpr = (self.win.screen() or QGuiApplication.primaryScreen()).devicePixelRatio()
        px_w, px_h = round(size[0] * dpr), round(size[1] * dpr)

        self.glw = OffscreenGL(px_w, px_h, samples=4)
        print(self.glw.info())
        self.cube = SpinningCube(self.glw)

        self.timer = QTimer()
        self.timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.timer.setInterval(1000 // args.fps)
        self.timer.timeout.connect(self._tick)

        self.report = QTimer()
        self.report.setInterval(2000)
        self.report.timeout.connect(self._report)

        self.cpu = CpuMeter()
        self.t0 = time.perf_counter()
        self.frames = 0
        self.frame_ms = 0.0
        self.cycle = 0
        self.spinning = False

    # phases
    def start(self) -> None:
        self.report.start()
        self._spin()

    def _spin(self) -> None:
        self.spinning = True
        self.cycle += 1
        self.win.show()
        self._reset_stats()
        hwnd = int(self.win.winId())
        print(f"[cycle {self.cycle}] SPIN  window logical {self.win.geometry().getRect()} "
              f"physical {window_rect_physical(hwnd).getRect()} ex_style=0x{self.win.ex_style:08X}")
        self.timer.start()
        QTimer.singleShot(500, self._check_click_through)
        if self.args.spin > 0:
            QTimer.singleShot(int(self.args.spin * 1000), self._idle)

    def _check_click_through(self) -> None:
        """WindowFromPoint skips click-through windows: the centre must hit what is below."""
        from vitrine import desktop

        hwnd = int(self.win.winId())
        r = window_rect_physical(hwnd)
        cx, cy = r.x() + r.width() // 2, r.y() + r.height() // 2
        hit = desktop.window_from_point(cx, cy)
        owner = _user32.GetWindow(hwnd, 4)  # GW_OWNER
        ex = _user32.GetWindowLongPtrW(hwnd, GWL_EXSTYLE)
        print(f"  check: WindowFromPoint(centre) -> {desktop.class_name(hit)!r} "
              f"({'passes through' if hit != hwnd else 'BLOCKED by overlay'}); "
              f"TOOLWINDOW={'y' if ex & WS_EX_TOOLWINDOW else 'n'} "
              f"NOACTIVATE={'y' if ex & WS_EX_NOACTIVATE else 'n'} "
              f"TRANSPARENT={'y' if ex & WS_EX_TRANSPARENT else 'n'} "
              f"owner={'0x%X' % owner if owner else 'none'}")

    def _idle(self) -> None:
        self.spinning = False
        self.timer.stop()
        self.win.hide()           # GL context is kept
        self._reset_stats()
        print(f"[cycle {self.cycle}] IDLE  render loop stopped, window hidden")
        QTimer.singleShot(int(self.args.idle * 1000), self._next)

    def _next(self) -> None:
        if self.cycle >= self.args.cycles:
            print("done")
            QApplication.quit()
        else:
            self._spin()

    # per frame
    def _tick(self) -> None:
        t_start = time.perf_counter()
        img = self.cube.render(time.perf_counter() - self.t0)
        self.win.set_image(img)
        self.frame_ms += (time.perf_counter() - t_start) * 1000.0
        self.frames += 1

    def _reset_stats(self) -> None:
        self.cpu.reset()
        self.frames, self.frame_ms = 0, 0.0
        self._stats_t = time.perf_counter()

    def _report(self) -> None:
        one, total = self.cpu.sample()
        dt = time.perf_counter() - self._stats_t
        state = "SPIN" if self.spinning else "IDLE"
        extra = ""
        if self.spinning and self.frames:
            extra = f" | {self.frames / dt:5.1f} fps, render+readback {self.frame_ms / self.frames:4.2f} ms"
        print(f"  {state}  CPU {total:5.2f}% of machine ({one:5.1f}% of one core, {self.cpu.cores} cores){extra}")
        self.frames, self.frame_ms = 0, 0.0
        self._stats_t = time.perf_counter()


def _parse_pair(s: str) -> tuple[int, int]:
    a, b = s.split(",")
    return int(a), int(b)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="S0 overlay demo: click-through spinning GL cube")
    ap.add_argument("--spin", type=float, default=20.0, help="seconds spinning per cycle (0 = forever)")
    ap.add_argument("--idle", type=float, default=20.0, help="seconds idle (hidden) per cycle")
    ap.add_argument("--cycles", type=int, default=2)
    ap.add_argument("--fps", type=int, default=60, choices=(30, 60))
    ap.add_argument("--pos", type=_parse_pair, default=None,
                    help="window top-left in physical px, e.g. 20,20 (default: primary work area +20,+20)")
    ap.add_argument("--size", type=_parse_pair, default=(450, 520), help="logical size w,h")
    args = ap.parse_args(argv)

    app = QApplication.instance() or QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    signal.signal(signal.SIGINT, lambda *_: app.quit())
    keepalive = QTimer()       # lets Python see Ctrl+C while Qt's loop runs
    keepalive.start(250)
    keepalive.timeout.connect(lambda: None)

    demo = CubeDemo(args)
    demo.start()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
