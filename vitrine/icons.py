"""Desktop item enumeration and 256 px icon fetch.

S0 scope: enumerate the desktop namespace and fetch each item's icon via
IShellItemImageFactory as straight-alpha RGBA. Cropping, shape detection,
distance fields and the LRU cache come in S2.
"""
from __future__ import annotations

import ctypes
from ctypes import POINTER, byref, c_int, c_void_p, sizeof, wintypes
from dataclasses import dataclass

import comtypes
import numpy as np
from comtypes import COMMETHOD, GUID, HRESULT, IUnknown

_shell32 = ctypes.WinDLL("shell32")
_gdi32 = ctypes.WinDLL("gdi32")
_user32 = ctypes.WinDLL("user32")

SIIGBF_RESIZETOFIT = 0x00
SIIGBF_BIGGERSIZEOK = 0x01
SIIGBF_ICONONLY = 0x04


class SIZE(ctypes.Structure):
    _fields_ = [("cx", ctypes.c_long), ("cy", ctypes.c_long)]


class IShellItemImageFactory(IUnknown):
    _iid_ = GUID("{bcc18b79-ba16-442f-80c4-8a59c30c463b}")
    _methods_ = [
        COMMETHOD([], HRESULT, "GetImage",
                  (["in"], SIZE, "size"),
                  (["in"], c_int, "flags"),
                  (["out"], POINTER(wintypes.HBITMAP), "phbm")),
    ]


_shell32.SHCreateItemFromParsingName.argtypes = [
    wintypes.LPCWSTR, c_void_p, POINTER(GUID), POINTER(POINTER(IShellItemImageFactory))
]
_shell32.SHCreateItemFromParsingName.restype = HRESULT


class BITMAP(ctypes.Structure):
    _fields_ = [
        ("bmType", wintypes.LONG), ("bmWidth", wintypes.LONG), ("bmHeight", wintypes.LONG),
        ("bmWidthBytes", wintypes.LONG), ("bmPlanes", wintypes.WORD), ("bmBitsPixel", wintypes.WORD),
        ("bmBits", c_void_p),
    ]


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG), ("biHeight", wintypes.LONG),
        ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", wintypes.LONG),
        ("biYPelsPerMeter", wintypes.LONG), ("biClrUsed", wintypes.DWORD), ("biClrImportant", wintypes.DWORD),
    ]


_gdi32.GetObjectW.argtypes = [c_void_p, c_int, c_void_p]
_gdi32.GetDIBits.argtypes = [c_void_p, c_void_p, wintypes.UINT, wintypes.UINT, c_void_p, c_void_p, wintypes.UINT]
_gdi32.DeleteObject.argtypes = [c_void_p]
_user32.GetDC.argtypes = [c_void_p]
_user32.GetDC.restype = c_void_p
_user32.ReleaseDC.argtypes = [c_void_p, c_void_p]


@dataclass(frozen=True)
class ShellEntry:
    display_name: str     # SHGDN_NORMAL, what the desktop label shows (no ".lnk")
    parsing_name: str     # SHGDN_FORPARSING, a path or "::{CLSID}"


@dataclass
class IconImage:
    rgba: np.ndarray              # (H, W, 4) uint8, straight alpha
    was_premultiplied: bool
    content_bbox: tuple[int, int, int, int] | None   # (x0, y0, x1, y1) of alpha > 0

    @property
    def size(self) -> tuple[int, int]:
        return self.rgba.shape[1], self.rgba.shape[0]

    @property
    def content_size(self) -> int:
        if not self.content_bbox:
            return 0
        x0, y0, x1, y1 = self.content_bbox
        return max(x1 - x0, y1 - y0)


def enumerate_desktop() -> list[ShellEntry]:
    """Items of the merged desktop view (user + public desktop + virtual folders)."""
    from win32com.shell import shell, shellcon

    desktop = shell.SHGetDesktopFolder()
    flags = shellcon.SHCONTF_FOLDERS | shellcon.SHCONTF_NONFOLDERS
    out: list[ShellEntry] = []
    enum = desktop.EnumObjects(0, flags)
    if enum is None:
        return out
    for pidl in enum:
        name = desktop.GetDisplayNameOf(pidl, shellcon.SHGDN_NORMAL)
        parse = desktop.GetDisplayNameOf(pidl, shellcon.SHGDN_FORPARSING)
        out.append(ShellEntry(name, parse))
    return out


def fetch_icon(parsing_name: str, size: int = 256) -> IconImage:
    """Icon of a shell item at `size` px (icon only, never a thumbnail)."""
    factory = POINTER(IShellItemImageFactory)()
    _shell32.SHCreateItemFromParsingName(
        parsing_name, None, byref(IShellItemImageFactory._iid_), byref(factory)
    )
    hbm = factory.GetImage(SIZE(size, size), SIIGBF_ICONONLY | SIIGBF_BIGGERSIZEOK)
    try:
        return _hbitmap_to_icon(hbm)
    finally:
        _gdi32.DeleteObject(hbm)


def _hbitmap_to_icon(hbm) -> IconImage:
    bm = BITMAP()
    _gdi32.GetObjectW(hbm, sizeof(BITMAP), byref(bm))
    w, h = bm.bmWidth, abs(bm.bmHeight)

    bih = BITMAPINFOHEADER()
    bih.biSize = sizeof(BITMAPINFOHEADER)
    bih.biWidth, bih.biHeight = w, -h          # top-down
    bih.biPlanes, bih.biBitCount = 1, 32
    buf = (ctypes.c_ubyte * (w * h * 4))()
    hdc = _user32.GetDC(None)
    try:
        if _gdi32.GetDIBits(hdc, hbm, 0, h, buf, byref(bih), 0) != h:
            raise OSError("GetDIBits failed")
    finally:
        _user32.ReleaseDC(None, hdc)

    bgra = np.frombuffer(buf, dtype=np.uint8).reshape(h, w, 4)
    return bgra_to_icon(bgra, has_alpha=bm.bmBitsPixel == 32)


def bgra_to_icon(bgra: np.ndarray, has_alpha: bool = True) -> IconImage:
    """BGRA pixels (straight or premultiplied) -> straight-alpha RGBA IconImage."""
    rgba = bgra[..., [2, 1, 0, 3]].copy()
    a = rgba[..., 3]

    if not has_alpha or a.max() == 0:   # no alpha channel at all
        rgba[..., 3] = 255
        premul = False
    else:
        premul = bool((rgba[..., :3].max(axis=2) <= a).all()) and a.min() < 255
        if premul:
            af = a.astype(np.float32)
            safe = np.where(af > 0, af, 1.0)
            rgb = rgba[..., :3].astype(np.float32) * (255.0 / safe[..., None])
            rgba[..., :3] = np.clip(rgb + 0.5, 0, 255).astype(np.uint8)
            rgba[a == 0, :3] = 0

    ys, xs = np.nonzero(rgba[..., 3] > 0)
    bbox = (int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1) if len(xs) else None
    return IconImage(rgba, premul, bbox)


def init_com() -> None:
    comtypes.CoInitialize()
