"""Offscreen OpenGL 3.3 core rendering with Qt, read back as a QImage.

Pipeline (plan 1, "上屏方式"): render into an FBO with premultiplied alpha,
read it back, and let a translucent top-level widget paint the QImage.
The GL context is created once and kept across show/hide.
"""
from __future__ import annotations

import re
from pathlib import Path

import numpy as np
from PySide6.QtGui import QImage, QOffscreenSurface, QOpenGLContext, QSurfaceFormat
from PySide6.QtOpenGL import (
    QOpenGLFramebufferObject,
    QOpenGLFramebufferObjectFormat,
    QOpenGLShader,
    QOpenGLShaderProgram,
    QOpenGLTexture,
    QOpenGLTimerQuery,
    QOpenGLVertexArrayObject,
)

SHADER_DIR = Path(__file__).resolve().parent / "shaders"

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
GL_TEXTURE_2D = 0x0DE1
GL_TEXTURE0 = 0x84C0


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

    def close(self) -> None:
        """Free GL objects while the context is still alive (avoids a crash at exit)."""
        if self.ctx.makeCurrent(self.surface):
            self.fbo = None
            self.ctx.doneCurrent()


# ------------------------------------------------------------------ helpers
_INCLUDE = re.compile(r'^\s*#include\s+"([^"]+)"\s*$', re.M)


def shader_source(name: str) -> str:
    """Read a shader from renderer/shaders, expanding `#include "file"` lines."""
    text = (SHADER_DIR / name).read_text(encoding="utf-8")
    return _INCLUDE.sub(lambda m: shader_source(m.group(1)), text)


def build_program(vert: str, frag: str) -> QOpenGLShaderProgram:
    """Compile and link a program from two shader files."""
    prog = QOpenGLShaderProgram()
    for kind, name in ((QOpenGLShader.ShaderTypeBit.Vertex, vert), (QOpenGLShader.ShaderTypeBit.Fragment, frag)):
        if not prog.addShaderFromSourceCode(kind, shader_source(name)):
            raise GLInitError(f"{name}: {prog.log()}")
    if not prog.link():
        raise GLInitError(f"link {vert}+{frag}: {prog.log()}")
    return prog


class FullscreenTriangle:
    """One triangle covering the viewport; the vertex shader makes it from gl_VertexID."""

    def __init__(self, gl) -> None:
        self.gl = gl
        self.vao = QOpenGLVertexArrayObject()
        self.vao.create()

    def draw(self) -> None:
        self.vao.bind()
        self.gl.glDrawArrays(GL_TRIANGLES, 0, 3)
        self.vao.release()


def render_target(width: int, height: int) -> QOpenGLFramebufferObject:
    """Single-sample RGBA8 colour target with no depth (ray-marched passes)."""
    fmt = QOpenGLFramebufferObjectFormat()
    fmt.setAttachment(QOpenGLFramebufferObject.Attachment.NoAttachment)
    fmt.setInternalTextureFormat(GL_RGBA8)
    fmt.setSamples(0)
    fbo = QOpenGLFramebufferObject(width, height, fmt)
    if not fbo.isValid():
        raise GLInitError(f"render target {width}x{height} is not valid")
    return fbo


def float_texture(data: np.ndarray, mipmaps: bool = False) -> QOpenGLTexture:
    """Upload an (H, W) or (H, W, 4) float array as R16F / RGBA16F; row 0 is v = 0."""
    data = np.ascontiguousarray(data, dtype=np.float32)
    h, w = data.shape[:2]
    rgba = data.ndim == 3
    tex = QOpenGLTexture(QOpenGLTexture.Target.Target2D)
    tex.setFormat(QOpenGLTexture.TextureFormat.RGBA16F if rgba else QOpenGLTexture.TextureFormat.R16F)
    tex.setSize(w, h)
    tex.setMipLevels(tex.maximumMipLevels() if mipmaps else 1)
    tex.allocateStorage()
    tex.setData(QOpenGLTexture.PixelFormat.RGBA if rgba else QOpenGLTexture.PixelFormat.Red,
                QOpenGLTexture.PixelType.Float32, data.tobytes())
    if mipmaps:
        tex.generateMipMaps()
        tex.setMinificationFilter(QOpenGLTexture.Filter.LinearMipMapLinear)
    else:
        tex.setMinificationFilter(QOpenGLTexture.Filter.Linear)
    tex.setMagnificationFilter(QOpenGLTexture.Filter.Linear)
    tex.setWrapMode(QOpenGLTexture.WrapMode.ClampToEdge)
    return tex


class GpuTimer:
    """GL_TIME_ELAPSED around a block of GL calls (plan S3: log the frame's GPU time)."""

    def __init__(self) -> None:
        self.q = QOpenGLTimerQuery()
        self.ok = self.q.create()
        self.last_ms = 0.0

    def begin(self) -> None:
        if self.ok:
            self.q.begin()

    def end(self) -> float:
        """Stop and wait for the result (blocks until the GPU has finished)."""
        if self.ok:
            self.q.end()
            self.last_ms = self.q.waitForResult() / 1e6
        return self.last_ms


def qimage_to_rgba(img: QImage) -> np.ndarray:
    """QImage -> (H, W, 4) uint8 premultiplied RGBA, top row first."""
    img = img.convertToFormat(QImage.Format.Format_RGBA8888_Premultiplied)
    w, h = img.width(), img.height()
    buf = np.frombuffer(img.constBits(), dtype=np.uint8, count=img.sizeInBytes())
    return buf.reshape(h, img.bytesPerLine())[:, :w * 4].reshape(h, w, 4).copy()
