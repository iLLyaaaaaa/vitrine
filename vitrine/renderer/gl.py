"""Offscreen OpenGL 3.3 core rendering with Qt, read back as a QImage.

Pipeline (plan 1, "上屏方式"): render into an FBO with premultiplied alpha,
read it back, and let a translucent top-level widget paint the QImage.
The GL context is created once and kept across show/hide.
"""
from __future__ import annotations

from PySide6.QtGui import QImage, QOffscreenSurface, QOpenGLContext, QSurfaceFormat
from PySide6.QtOpenGL import QOpenGLFramebufferObject, QOpenGLFramebufferObjectFormat

# GL enums (PySide6 does not export GL constants)
GL_DEPTH_BUFFER_BIT = 0x00000100
GL_COLOR_BUFFER_BIT = 0x00004000
GL_TRIANGLES = 0x0004
GL_DEPTH_TEST = 0x0B71
GL_CULL_FACE = 0x0B44
GL_BLEND = 0x0BE2
GL_ONE = 1
GL_ONE_MINUS_SRC_ALPHA = 0x0303
GL_FLOAT = 0x1406
GL_RGBA8 = 0x8058
GL_RENDERER = 0x1F01
GL_VERSION = 0x1F02


class GLInitError(RuntimeError):
    pass


def surface_format() -> QSurfaceFormat:
    fmt = QSurfaceFormat()
    fmt.setRenderableType(QSurfaceFormat.RenderableType.OpenGL)
    fmt.setVersion(3, 3)
    fmt.setProfile(QSurfaceFormat.OpenGLContextProfile.CoreProfile)
    fmt.setAlphaBufferSize(8)
    fmt.setDepthBufferSize(24)
    return fmt


class OffscreenGL:
    """An offscreen GL context plus one FBO of a given pixel size."""

    def __init__(self, width: int, height: int, samples: int = 4) -> None:
        self.ctx = QOpenGLContext()
        self.ctx.setFormat(surface_format())
        if not self.ctx.create():
            raise GLInitError("QOpenGLContext.create() failed")
        got = self.ctx.format()
        if (got.majorVersion(), got.minorVersion()) < (3, 3):
            raise GLInitError(f"OpenGL 3.3 needed, got {got.majorVersion()}.{got.minorVersion()}")

        self.surface = QOffscreenSurface()
        self.surface.setFormat(got)
        self.surface.create()
        if not self.surface.isValid():
            raise GLInitError("QOffscreenSurface is not valid")

        self.make_current()
        self.gl = self.ctx.functions()
        self.samples = samples
        self.fbo: QOpenGLFramebufferObject | None = None
        self.resize(width, height)

    # -- context ---------------------------------------------------------
    def make_current(self) -> None:
        if not self.ctx.makeCurrent(self.surface):
            raise GLInitError("makeCurrent failed")

    def done_current(self) -> None:
        self.ctx.doneCurrent()

    def info(self) -> str:
        self.make_current()
        f = self.ctx.format()
        renderer = self.gl.glGetString(GL_RENDERER)
        version = self.gl.glGetString(GL_VERSION)
        return f"GL {f.majorVersion()}.{f.minorVersion()} core | {renderer} | {version}"

    # -- framebuffer -----------------------------------------------------
    def resize(self, width: int, height: int) -> None:
        self.make_current()
        fmt = QOpenGLFramebufferObjectFormat()
        fmt.setAttachment(QOpenGLFramebufferObject.Attachment.CombinedDepthStencil)
        fmt.setInternalTextureFormat(GL_RGBA8)
        fmt.setSamples(self.samples)
        self.fbo = QOpenGLFramebufferObject(width, height, fmt)
        if not self.fbo.isValid():
            raise GLInitError("FBO is not valid")
        self.width, self.height = width, height

    def begin(self) -> None:
        """Bind the FBO and clear it to fully transparent."""
        self.make_current()
        self.fbo.bind()
        g = self.gl
        g.glViewport(0, 0, self.width, self.height)
        g.glClearColor(0.0, 0.0, 0.0, 0.0)
        g.glClear(GL_COLOR_BUFFER_BIT | GL_DEPTH_BUFFER_BIT)

    def end(self) -> QImage:
        """Unbind and read back. The image is premultiplied-alpha, top row first."""
        self.fbo.release()
        return self.fbo.toImage(True)
