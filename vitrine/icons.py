"""Desktop icons: name -> shell item -> 256 px icon -> crop, shape, distance field.

Pipeline (plan 3.2):
  1. resolve the desktop label to a shell item (display name, SHGDN_NORMAL)
  2. IShellItemImageFactory::GetImage(256) -> straight-alpha RGBA
  3. crop to the alpha bounding box and scale back to 256 with a 6% margin
  4. shape: close to a rounded rectangle -> analytic box, else a signed
     distance field from the alpha = 0.5 outline
  5. LRU cache of 64 entries keyed by name + file modification time

Coordinates of the box and the distance field share one space: the 256 px
image spans [-1, 1] on both axes, +y pointing down (image rows).
"""
from __future__ import annotations

import ctypes
import logging
import os
import time
from collections import OrderedDict
from ctypes import POINTER, byref, c_int, c_void_p, sizeof, wintypes
from dataclasses import dataclass, field
from typing import Callable

import comtypes
import cv2
import numpy as np
from comtypes import COMMETHOD, GUID, HRESULT, IUnknown

log = logging.getLogger("vitrine.icons")

_shell32 = ctypes.WinDLL("shell32")
_gdi32 = ctypes.WinDLL("gdi32")
_user32 = ctypes.WinDLL("user32")

SIIGBF_RESIZETOFIT = 0x00
SIIGBF_BIGGERSIZEOK = 0x01
SIIGBF_ICONONLY = 0x04
SIIGBF_THUMBNAILONLY = 0x08

# what kind of desktop item: decides thumbnail vs icon (and, with has_generic_icon, whether the name is printed on it)
APP_EXTENSIONS = {".lnk", ".url", ".exe", ".appref-ms", ".msc", ".bat", ".cmd", ".com", ".scr", ".pif"}
THUMB_CATEGORIES = ("folder", "document")
SAME_AS_ICON = 4.0     # mean |difference| (0-255) below which a folder "thumbnail" is just its icon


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


MEDIA_EXTENSIONS = frozenset(
    ".jpg .jpeg .jfif .png .gif .bmp .tif .tiff .webp .heic .heif .avif .ico .svg .raw .dng .cr2 .nef .arw "
    ".psd .mp4 .m4v .mov .avi .mkv .wmv .webm .flv .mpg .mpeg .3gp .ts .m2ts".split())


def is_media(parsing_name: str) -> bool:
    """A picture or a video: its thumbnail is the content itself."""
    return os.path.splitext(parsing_name)[1].lower() in MEDIA_EXTENSIONS


def item_category(parsing_name: str) -> str:
    """"virtual" (This PC, Recycle Bin...), "folder", "app" (shortcuts, programs) or "document"."""
    if parsing_name.startswith("::"):
        return "virtual"
    if os.path.isdir(parsing_name):
        return "folder"
    if os.path.splitext(parsing_name)[1].lower() in APP_EXTENSIONS:
        return "app"
    return "document"


def shortcut_target(path: str) -> tuple[str, bool] | None:
    """(target path, has its own icon) of a .lnk, or None if it cannot be read."""
    try:
        import pythoncom
        from win32com.shell import shell
        link = pythoncom.CoCreateInstance(shell.CLSID_ShellLink, None, pythoncom.CLSCTX_INPROC_SERVER,
                                          shell.IID_IShellLink)
        link.QueryInterface(pythoncom.IID_IPersistFile).Load(path, 0)
        target = os.path.expandvars(link.GetPath(shell.SLGP_RAWPATH)[0] or "")
        icon_file = link.GetIconLocation()[0]
    except Exception:
        log.debug("cannot read shortcut %r", path, exc_info=True)
        return None
    return target, bool(icon_file)


def has_generic_icon(parsing_name: str, category: str) -> bool:
    """True when the item wears a system file-type icon (folder, .txt, .docx, .pdf...)
    or a thumbnail rather than an icon of its own, so its name is what tells it apart.

    Folders and documents always do; apps and virtual items (This PC, Recycle
    Bin) have their own icons. A shortcut counts by its target: one to a folder
    or a document, without a custom icon, looks just like that folder or document.
    """
    if category in THUMB_CATEGORIES:
        return True
    if category != "app" or os.path.splitext(parsing_name)[1].lower() != ".lnk":
        return False
    hit = shortcut_target(parsing_name)
    if hit is None:
        return False
    target, own_icon = hit
    if own_icon or not target:
        return False
    return item_category(target) in THUMB_CATEGORIES


def _get_image(parsing_name: str, size: int, flags: int) -> IconImage:
    factory = POINTER(IShellItemImageFactory)()
    _shell32.SHCreateItemFromParsingName(
        parsing_name, None, byref(IShellItemImageFactory._iid_), byref(factory)
    )
    hbm = factory.GetImage(SIZE(size, size), flags)
    try:
        return _hbitmap_to_icon(hbm)
    finally:
        _gdi32.DeleteObject(hbm)


def _premul_small(img: IconImage, n: int = 64) -> np.ndarray:
    rgba = cv2.resize(img.rgba, (n, n), interpolation=cv2.INTER_AREA).astype(np.float32)
    rgba[..., :3] *= rgba[..., 3:4] / 255.0
    return rgba


def fetch_thumbnail(parsing_name: str, category: str, size: int = 256) -> IconImage | None:
    """The item's real thumbnail (photo, page preview, folder with its contents), or None.

    Folders without previewable contents still get a "thumbnail" that is just
    the plain folder; that counts as none, so the caller can show the name.
    """
    try:
        thumb = _get_image(parsing_name, size, SIIGBF_THUMBNAILONLY)
    except Exception:            # COMError: no thumbnail handler, empty item, offline...
        return None
    if thumb.content_bbox is None:
        return None
    if category == "folder":
        try:
            icon = _get_image(parsing_name, size, SIIGBF_ICONONLY | SIIGBF_BIGGERSIZEOK)
        except Exception:
            return thumb
        diff = float(np.abs(_premul_small(thumb) - _premul_small(icon)).mean())
        if diff < SAME_AS_ICON:
            return None
    return thumb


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


def icon_from_rgba(rgba: np.ndarray) -> IconImage:
    """Straight-alpha RGBA (e.g. a PNG) -> IconImage."""
    rgba = np.ascontiguousarray(rgba[..., :4], dtype=np.uint8)
    bgra = rgba[..., [2, 1, 0, 3]]
    img = bgra_to_icon(bgra, has_alpha=True)
    img.was_premultiplied = False      # PNGs are straight; don't guess
    img.rgba = rgba.copy()
    return img


# ===================================================================== crop
ICON_SIZE = 256
CROP_ALPHA = 16        # alpha counted as content when cropping (0-255)
FIT_MARGIN = 0.06      # margin on each side after fitting
SMALL_SOURCE = 96      # content smaller than this gets a log line (it will look soft)
SPECK_AREA = 4         # components this small are noise, not content


def content_bbox(alpha: np.ndarray, threshold: int = CROP_ALPHA) -> tuple[int, int, int, int] | None:
    """Bounding box (x0, y0, x1, y1) of the real content.

    Ignores specks and faint frames: some icons (Sandboxie) put a small image
    inside a barely visible hairline frame that spans the whole canvas. A
    component counts as such a frame when it covers most of the canvas, is
    mostly hollow, and is either thin or faint.
    """
    h, w = alpha.shape
    mask = (alpha >= threshold).astype(np.uint8)
    n, labels, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
    keep: list[int] = []
    for i in range(1, n):
        x, y, bw, bh, area = stats[i]
        if area < SPECK_AREA:
            continue
        if bw >= 0.75 * w and bh >= 0.75 * h and area < 0.3 * bw * bh:
            comp = labels == i
            faint = int(alpha[comp].max()) < 128
            thick = cv2.distanceTransform(comp.astype(np.uint8), cv2.DIST_L2, 3).max()
            if faint or thick <= 4:
                continue
        keep.append(i)
    if not keep:
        return None
    x0 = min(stats[i][0] for i in keep)
    y0 = min(stats[i][1] for i in keep)
    x1 = max(stats[i][0] + stats[i][2] for i in keep)
    y1 = max(stats[i][1] + stats[i][3] for i in keep)
    return int(x0), int(y0), int(x1), int(y1)


@dataclass
class Fitted:
    rgba: np.ndarray                     # (ICON_SIZE, ICON_SIZE, 4) uint8, straight alpha
    source_size: int                     # longest side of the content before scaling
    scale: float
    placed: tuple[int, int, int, int]    # where the content landed (x0, y0, x1, y1)


def crop_and_fit(rgba: np.ndarray, size: int = ICON_SIZE, margin: float = FIT_MARGIN) -> Fitted:
    """Crop to the content and scale it (keeping aspect) into `size` with `margin`.

    Resampling runs on premultiplied colour so transparent pixels don't bleed
    dark fringes; upscaling uses bicubic, downscaling area averaging.
    """
    bbox = content_bbox(rgba[..., 3])
    if bbox is None:
        return Fitted(np.zeros((size, size, 4), np.uint8), 0, 1.0, (0, 0, 0, 0))
    x0, y0, x1, y1 = bbox
    src = rgba[y0:y1, x0:x1].astype(np.float32) / 255.0
    cw, ch = x1 - x0, y1 - y0
    longest = max(cw, ch)
    box = size * (1.0 - 2.0 * margin)
    s = box / longest
    nw, nh = max(1, round(cw * s)), max(1, round(ch * s))

    prem = src.copy()
    prem[..., :3] *= prem[..., 3:4]
    interp = cv2.INTER_AREA if s < 1.0 else cv2.INTER_CUBIC
    res = np.clip(cv2.resize(prem, (nw, nh), interpolation=interp), 0.0, 1.0)
    a = res[..., 3:4]
    rgb = np.where(a > 1e-4, res[..., :3] / np.maximum(a, 1e-4), 0.0)
    out_px = np.concatenate([np.clip(rgb, 0, 1), a], axis=2)

    out = np.zeros((size, size, 4), np.uint8)
    ox, oy = (size - nw) // 2, (size - nh) // 2
    out[oy:oy + nh, ox:ox + nw] = (out_px * 255.0 + 0.5).astype(np.uint8)
    out[out[..., 3] == 0, :3] = 0
    return Fitted(out, longest, s, (ox, oy, ox + nw, oy + nh))


# ==================================================================== shape
SHAPE_ALPHA = 128      # outline threshold (alpha 0.5)
BOX_IOU = 0.93         # plan 3.2: IoU above this -> analytic rounded box
BOX_MAX_DEV = 0.035    # ...and no part of the outline strays further than this
                       # (fraction of the box's longest side) - catches folder tabs
HOLE_AREA = 0.004      # a transparent hole larger than this (fraction of the shape) -> not a box
SDF_BLUR_PX = 1.0      # plan 3.2: 1 px Gaussian before storing


@dataclass(frozen=True)
class RoundedBox:
    cx: float           # centre, [-1, 1] space
    cy: float
    hx: float           # half extents
    hy: float
    r: float            # corner radius (<= min(hx, hy))

    def sdf(self, x: np.ndarray, y: np.ndarray) -> np.ndarray:
        qx = np.abs(x - self.cx) - (self.hx - self.r)
        qy = np.abs(y - self.cy) - (self.hy - self.r)
        outside = np.hypot(np.maximum(qx, 0.0), np.maximum(qy, 0.0))
        return outside + np.minimum(np.maximum(qx, qy), 0.0) - self.r

    @property
    def corner_ratio(self) -> float:
        """r / min half extent: 0 = sharp square, 1 = full round (circle / stadium)."""
        return self.r / min(self.hx, self.hy)


def pixel_grid(size: int = ICON_SIZE) -> tuple[np.ndarray, np.ndarray]:
    """[-1, 1] coordinates of pixel centres."""
    c = (np.arange(size, dtype=np.float32) + 0.5) / size * 2.0 - 1.0
    return np.meshgrid(c, c)


@dataclass
class ShapeFit:
    box: RoundedBox
    iou: float
    deviation: float      # worst outline mismatch, fraction of the box's longest side
    hole_area: float      # transparent holes inside the shape, fraction of its area
    is_box: bool


def fit_rounded_box(mask: np.ndarray) -> ShapeFit | None:
    """Best rounded rectangle for a binary mask (box from its bounding box,
    corner radius by searching the IoU)."""
    ys, xs = np.nonzero(mask)
    if len(xs) == 0:
        return None
    size = mask.shape[0]
    px = 2.0 / size
    x0, x1 = xs.min() * px - 1.0, (xs.max() + 1) * px - 1.0
    y0, y1 = ys.min() * px - 1.0, (ys.max() + 1) * px - 1.0
    cx, cy, hx, hy = (x0 + x1) / 2, (y0 + y1) / 2, (x1 - x0) / 2, (y1 - y0) / 2

    def scorer(res: int):
        m = mask if res == size else (
            cv2.resize(mask.astype(np.float32), (res, res), interpolation=cv2.INTER_AREA) >= 0.5)
        gx, gy = pixel_grid(res)
        area = m.sum()

        def iou_for(ratio: float) -> tuple[float, RoundedBox, np.ndarray]:
            b = RoundedBox(cx, cy, hx, hy, ratio * min(hx, hy))
            d = b.sdf(gx, gy)
            inside = d <= 0
            inter = np.logical_and(inside, m).sum()
            return inter / (area + inside.sum() - inter), b, d
        return iou_for

    # coarse search at 64 px, refine at 128, final numbers at full size
    coarse = scorer(64)
    _, r0 = max((coarse(r)[0], r) for r in np.linspace(0.0, 1.0, 21))
    fine = scorer(128)
    _, ratio = max((fine(r)[0], r) for r in np.linspace(max(0.0, r0 - 0.05), min(1.0, r0 + 0.05), 11))
    iou, box, d = scorer(size)(ratio)

    wrong = np.logical_xor(d <= 0, mask)
    # how far the mismatching pixels are from the box outline; 1 px is antialias noise
    dev_px = (np.abs(d[wrong]).max() / px) if wrong.any() else 0.0
    deviation = max(0.0, dev_px - 1.0) / (size * max(hx, hy))

    holes = _hole_area(mask) / mask.sum()
    is_box = iou > BOX_IOU and deviation <= BOX_MAX_DEV and holes <= HOLE_AREA
    return ShapeFit(box, float(iou), float(deviation), float(holes), bool(is_box))


def _hole_area(mask: np.ndarray) -> int:
    """Background pixels not connected to the canvas border."""
    bg = (~mask).astype(np.uint8)
    n, labels, stats, _ = cv2.connectedComponentsWithStats(bg, connectivity=4)
    h, w = mask.shape
    total = 0
    for i in range(1, n):
        x, y, bw, bh, a = stats[i]
        if x > 0 and y > 0 and x + bw < w and y + bh < h:
            total += int(a)
    return total


def signed_distance(mask: np.ndarray, blur_px: float = SDF_BLUR_PX) -> np.ndarray:
    """Signed distance in [-1, 1] units (negative inside), float32.

    The outline sits halfway between an inside and an outside pixel, hence the
    0.5 px offsets.
    """
    m = mask.astype(np.uint8)
    din = cv2.distanceTransform(m, cv2.DIST_L2, cv2.DIST_MASK_PRECISE)
    dout = cv2.distanceTransform(1 - m, cv2.DIST_L2, cv2.DIST_MASK_PRECISE)
    d = np.where(m > 0, -(din - 0.5), dout - 0.5).astype(np.float32)
    if blur_px > 0:
        d = cv2.GaussianBlur(d, (0, 0), blur_px, borderType=cv2.BORDER_REPLICATE)
    return d * (2.0 / mask.shape[0])


def edge_colour(rgba: np.ndarray, mask: np.ndarray, width_px: int = 6) -> tuple[float, float, float]:
    """Mean straight RGB (0-1) of the band just inside the outline (gem side metal)."""
    din = cv2.distanceTransform(mask.astype(np.uint8), cv2.DIST_L2, 3)
    band = (din > 0) & (din <= width_px)
    if not band.any():
        return (0.75, 0.75, 0.78)
    w = rgba[..., 3][band].astype(np.float32)
    rgb = rgba[..., :3][band].astype(np.float32)
    m = (rgb * w[:, None]).sum(0) / max(w.sum(), 1.0) / 255.0
    return (float(m[0]), float(m[1]), float(m[2]))


# ==================================================================== asset
@dataclass
class IconAsset:
    name: str
    rgba: np.ndarray                  # (256, 256, 4) uint8 straight alpha, cropped + fitted
    kind: str                         # "box" (analytic) | "sdf" (texture) | "empty"
    box: RoundedBox | None            # best rounded box (always set unless empty)
    fit: ShapeFit | None
    sdf: np.ndarray | None            # (256, 256) float16 for kind == "sdf"
    inscribed: float                  # deepest inside distance, [-1, 1] units (bevel scale)
    edge_rgb: tuple[float, float, float]
    source_size: int                  # content size before fitting, px
    process_ms: float = 0.0
    fetch_ms: float = 0.0
    category: str = "app"             # see item_category()
    thumbnail: bool = False           # rgba is the item's thumbnail, not its icon
    media: bool = False               # ...and that thumbnail is the picture or video itself
    generic: bool = False             # see has_generic_icon()

    @property
    def wants_label(self) -> bool:
        """Folders, documents and shortcuts to them: system icons or thumbnails, which
        say little about which item it is, so the name printed on the face does. A page
        preview or a folder's contents preview still gets the name; a photo's or a video's own
        thumbnail does not (the picture already looks like nothing else)."""
        return self.generic and not self.media

    @property
    def small_source(self) -> bool:
        return 0 < self.source_size < SMALL_SOURCE

    def field(self) -> np.ndarray:
        """Signed distance over the 256 grid as float32, whichever kind (for previews)."""
        if self.sdf is not None:
            return self.sdf.astype(np.float32)
        if self.box is not None:
            return self.box.sdf(*pixel_grid(self.rgba.shape[0])).astype(np.float32)
        return np.ones(self.rgba.shape[:2], np.float32)


def process_icon(img: IconImage, name: str = "") -> IconAsset:
    """Crop, fit and analyse one icon (pure; no Windows calls)."""
    t0 = time.perf_counter()
    fitted = crop_and_fit(img.rgba)
    mask = fitted.rgba[..., 3] >= SHAPE_ALPHA
    if not mask.any():
        return IconAsset(name, fitted.rgba, "empty", None, None, None, 0.0, (0.75, 0.75, 0.78),
                         fitted.source_size, (time.perf_counter() - t0) * 1000)
    if 0 < fitted.source_size < SMALL_SOURCE:
        log.info("small source icon %r: content %d px upscaled x%.1f (will look soft)",
                 name, fitted.source_size, fitted.scale)
    fit = fit_rounded_box(mask)
    sdf = None
    if fit.is_box:
        inscribed = min(fit.box.hx, fit.box.hy)
    else:
        f = signed_distance(mask)
        inscribed = float(-f.min())
        sdf = f.astype(np.float16)
    return IconAsset(
        name=name, rgba=fitted.rgba, kind="box" if fit.is_box else "sdf", box=fit.box, fit=fit,
        sdf=sdf, inscribed=inscribed, edge_rgb=edge_colour(fitted.rgba, mask),
        source_size=fitted.source_size, process_ms=(time.perf_counter() - t0) * 1000,
    )


# ==================================================================== cache
CACHE_SIZE = 64


class LRUCache:
    def __init__(self, maxsize: int = CACHE_SIZE):
        self.maxsize = maxsize
        self._d: OrderedDict = OrderedDict()
        self.hits = self.misses = 0

    def get(self, key):
        try:
            v = self._d[key]
        except KeyError:
            self.misses += 1
            return None
        self._d.move_to_end(key)
        self.hits += 1
        return v

    def put(self, key, value) -> None:
        self._d[key] = value
        self._d.move_to_end(key)
        while len(self._d) > self.maxsize:
            self._d.popitem(last=False)

    def __len__(self) -> int:
        return len(self._d)

    def __contains__(self, key) -> bool:
        return key in self._d


def file_mtime(parsing_name: str) -> int:
    """Modification time (ns) of a file-system item, 0 for virtual ones (::{CLSID})."""
    try:
        return os.stat(parsing_name).st_mtime_ns
    except (OSError, ValueError):
        return 0


@dataclass
class IconLibrary:
    """Desktop label -> processed IconAsset, cached.

    Duplicate labels (the same name on user and public desktop) are told apart
    by `occurrence`: the k-th icon with that name in UIA order maps to the k-th
    shell item with that name (plan 3.2).
    """
    enumerate_fn: Callable[[], list[ShellEntry]] = field(default=lambda: enumerate_desktop())
    fetch_fn: Callable[[str], IconImage] = field(default=lambda p: fetch_icon(p, ICON_SIZE))
    mtime_fn: Callable[[str], int] = field(default=lambda p: file_mtime(p))
    cache: LRUCache = field(default_factory=LRUCache)
    category_fn: Callable[[str], str] = field(default=lambda p: item_category(p))
    thumb_fn: Callable[[str, str], IconImage | None] = field(
        default=lambda p, cat: fetch_thumbnail(p, cat, ICON_SIZE))
    generic_fn: Callable[[str, str], bool] = field(default=lambda p, cat: has_generic_icon(p, cat))

    def __post_init__(self):
        self._by_name: dict[str, list[ShellEntry]] | None = None
        self.refreshes = 0

    def refresh(self) -> None:
        by: dict[str, list[ShellEntry]] = {}
        for e in self.enumerate_fn():
            by.setdefault(e.display_name, []).append(e)
        self._by_name = by
        self.refreshes += 1

    def resolve(self, name: str, occurrence: int = 0) -> ShellEntry | None:
        fresh = self._by_name is None
        if fresh:
            self.refresh()
        hits = self._by_name.get(name)
        if not hits and not fresh:      # icon added or renamed since the last enumeration
            self.refresh()
            hits = self._by_name.get(name)
        if not hits:
            return None
        return hits[min(occurrence, len(hits) - 1)]

    def get(self, name: str, occurrence: int = 0) -> IconAsset | None:
        entry = self.resolve(name, occurrence)
        if entry is None:
            log.warning("no shell item for desktop label %r", name)
            return None
        key = (entry.display_name, entry.parsing_name, self.mtime_fn(entry.parsing_name))
        asset = self.cache.get(key)
        if asset is not None:
            return asset
        t0 = time.perf_counter()
        category = self.category_fn(entry.parsing_name)
        img = None
        if category in THUMB_CATEGORIES:
            try:
                img = self.thumb_fn(entry.parsing_name, category)
            except Exception:
                log.debug("thumbnail failed for %r", name, exc_info=True)
        thumbnail = img is not None
        if img is None:
            img = self.fetch_fn(entry.parsing_name)
        fetch_ms = (time.perf_counter() - t0) * 1000
        asset = process_icon(img, entry.display_name)
        asset.fetch_ms = fetch_ms
        asset.category, asset.thumbnail = category, thumbnail
        asset.media = thumbnail and category == "document" and is_media(entry.parsing_name)
        try:
            asset.generic = bool(self.generic_fn(entry.parsing_name, category))
        except Exception:
            log.debug("generic-icon check failed for %r", name, exc_info=True)
            asset.generic = category in THUMB_CATEGORIES
        self.cache.put(key, asset)
        return asset
