"""Win32 / UI Automation helpers for the Windows desktop.

All coordinates here are physical pixels. Call `enable_per_monitor_dpi()` once
at process start when not running under Qt (Qt 6 already sets Per-Monitor-V2).

S0 scope: find the desktop ListView, ask UIA what is under a point, and
describe the monitor (rect, work area, DPI) that contains a point.
The hover state machine itself comes in S1 (hover.py).
"""
from __future__ import annotations

import ctypes
from ctypes import wintypes
from dataclasses import dataclass

user32 = ctypes.WinDLL("user32", use_last_error=True)
shcore = ctypes.WinDLL("shcore", use_last_error=True)

# --- Win32 prototypes -------------------------------------------------------

WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

user32.EnumWindows.argtypes = [WNDENUMPROC, wintypes.LPARAM]
user32.FindWindowExW.argtypes = [wintypes.HWND, wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR]
user32.FindWindowExW.restype = wintypes.HWND
user32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
user32.FindWindowW.restype = wintypes.HWND
user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetParent.argtypes = [wintypes.HWND]
user32.GetParent.restype = wintypes.HWND
user32.IsWindow.argtypes = [wintypes.HWND]
user32.IsWindowVisible.argtypes = [wintypes.HWND]
user32.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
user32.WindowFromPoint.argtypes = [wintypes.POINT]
user32.WindowFromPoint.restype = wintypes.HWND
user32.MonitorFromPoint.argtypes = [wintypes.POINT, wintypes.DWORD]
user32.MonitorFromPoint.restype = wintypes.HMONITOR
user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
user32.GetAsyncKeyState.restype = ctypes.c_short


class MONITORINFOEXW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("rcMonitor", wintypes.RECT),
        ("rcWork", wintypes.RECT),
        ("dwFlags", wintypes.DWORD),
        ("szDevice", wintypes.WCHAR * 32),
    ]


user32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(MONITORINFOEXW)]
shcore.GetDpiForMonitor.argtypes = [
    wintypes.HMONITOR, ctypes.c_int, ctypes.POINTER(wintypes.UINT), ctypes.POINTER(wintypes.UINT)
]

MONITOR_DEFAULTTONEAREST = 2
MONITORINFOF_PRIMARY = 1
MDT_EFFECTIVE_DPI = 0
DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = ctypes.c_void_p(-4)

# UIA control type ids
UIA_EDIT = 50004
UIA_LISTITEM = 50007
UIA_LIST = 50008


@dataclass(frozen=True)
class Rect:
    left: int
    top: int
    right: int
    bottom: int

    @property
    def width(self) -> int:
        return self.right - self.left

    @property
    def height(self) -> int:
        return self.bottom - self.top

    def contains(self, x: int, y: int, pad_x: int = 0) -> bool:
        return self.left - pad_x <= x < self.right + pad_x and self.top <= y < self.bottom

    def __str__(self) -> str:
        return f"({self.left},{self.top})-({self.right},{self.bottom}) {self.width}x{self.height}"


@dataclass(frozen=True)
class MonitorInfo:
    device: str
    rect: Rect
    work: Rect
    primary: bool
    dpi: int

    @property
    def scale_percent(self) -> int:
        return round(self.dpi * 100 / 96)


@dataclass(frozen=True)
class DesktopItem:
    name: str
    rect: Rect          # physical pixels, from UIA BoundingRectangle
    control_type: int


# --- process setup ----------------------------------------------------------

def enable_per_monitor_dpi() -> bool:
    """Make this process Per-Monitor-V2 DPI aware (physical coordinates)."""
    try:
        return bool(user32.SetProcessDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2))
    except AttributeError:  # very old Windows 10
        return shcore.SetProcessDpiAwareness(2) == 0


# --- basic queries ----------------------------------------------------------

def class_name(hwnd) -> str:
    buf = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(hwnd, buf, 256)
    return buf.value


def cursor_pos() -> tuple[int, int]:
    pt = wintypes.POINT()
    user32.GetCursorPos(ctypes.byref(pt))
    return pt.x, pt.y


def window_from_point(x: int, y: int):
    return user32.WindowFromPoint(wintypes.POINT(x, y))


def any_mouse_button_down() -> bool:
    # VK_LBUTTON, VK_RBUTTON, VK_MBUTTON, VK_XBUTTON1, VK_XBUTTON2
    return any(user32.GetAsyncKeyState(vk) & 0x8000 for vk in (0x01, 0x02, 0x04, 0x05, 0x06))


_shell32 = ctypes.WinDLL("shell32")
_shell32.SHQueryUserNotificationState.argtypes = [ctypes.POINTER(ctypes.c_int)]
QUNS_BUSY = 2
QUNS_RUNNING_D3D_FULL_SCREEN = 3
QUNS_PRESENTATION_MODE = 4
_FULLSCREEN_STATES = {QUNS_BUSY, QUNS_RUNNING_D3D_FULL_SCREEN, QUNS_PRESENTATION_MODE}


def notification_state() -> int:
    st = ctypes.c_int(0)
    if _shell32.SHQueryUserNotificationState(ctypes.byref(st)) != 0:
        return 0
    return st.value


user32.GetForegroundWindow.restype = wintypes.HWND
user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
user32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
user32.MonitorFromWindow.restype = wintypes.HMONITOR
_kernel32 = ctypes.WinDLL("kernel32")
_kernel32.OpenProcess.restype = wintypes.HANDLE
_kernel32.QueryFullProcessImageNameW.argtypes = [
    wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)
]
_kernel32.CloseHandle.argtypes = [wintypes.HANDLE]

# The desktop itself covers the whole monitor. When it is in front (after a
# click on the desktop, or Win+D, which activates a WorkerW), it must never
# count as a full-screen app.
DESKTOP_CLASSES = frozenset({"Progman", "WorkerW", "SHELLDLL_DefView", "SysListView32"})


def is_fullscreen(quns: int, fg_class: str, fg_rect: Rect | None, mon_rect: Rect | None) -> bool:
    """Decide "a full-screen app is in front" from raw facts (pure, testable).

    - Desktop in front -> never full screen.
    - Presentation mode -> full screen (no window needed).
    - QUNS busy / D3D full screen -> only if the foreground window really
      covers its monitor; otherwise the shell's guess is not trusted.
    """
    if quns not in _FULLSCREEN_STATES:
        return False
    if fg_class in DESKTOP_CLASSES:
        return False
    if quns == QUNS_PRESENTATION_MODE:
        return True
    if fg_rect is None or mon_rect is None:
        return False
    return (fg_rect.left <= mon_rect.left and fg_rect.top <= mon_rect.top
            and fg_rect.right >= mon_rect.right and fg_rect.bottom >= mon_rect.bottom)


def process_name(hwnd) -> str:
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    h = _kernel32.OpenProcess(0x1000, False, pid.value)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return "?"
    try:
        buf = ctypes.create_unicode_buffer(512)
        n = wintypes.DWORD(512)
        if not _kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(n)):
            return "?"
        return buf.value.rsplit("\\", 1)[-1]
    finally:
        _kernel32.CloseHandle(h)


def fullscreen_check() -> tuple[bool, str]:
    """(is a full-screen app in front, detail for the log)."""
    quns = notification_state()
    if quns not in _FULLSCREEN_STATES:
        return False, f"quns={quns}"
    fg = user32.GetForegroundWindow()
    cls = class_name(fg) if fg else ""
    fg_rect = mon_rect = None
    if fg:
        r = wintypes.RECT()
        user32.GetWindowRect(fg, ctypes.byref(r))
        fg_rect = Rect(r.left, r.top, r.right, r.bottom)
        mi = MONITORINFOEXW()
        mi.cbSize = ctypes.sizeof(MONITORINFOEXW)
        if user32.GetMonitorInfoW(user32.MonitorFromWindow(fg, MONITOR_DEFAULTTONEAREST), ctypes.byref(mi)):
            m = mi.rcMonitor
            mon_rect = Rect(m.left, m.top, m.right, m.bottom)
    result = is_fullscreen(quns, cls, fg_rect, mon_rect)
    detail = f"quns={quns} foreground={cls or '-'} ({process_name(fg) if fg else '-'}) rect={fg_rect}"
    return result, detail


def fullscreen_app_running() -> bool:
    """A full-screen app, D3D game or presentation is in front."""
    return fullscreen_check()[0]


def is_renaming(listview_hwnd: int | None) -> bool:
    """The in-place rename box (an Edit child of the ListView) is open."""
    if not listview_hwnd:
        return False
    edit = user32.FindWindowExW(listview_hwnd, None, "Edit", None)
    return bool(edit) and bool(user32.IsWindowVisible(edit))


def monitor_at(x: int, y: int) -> MonitorInfo:
    hmon = user32.MonitorFromPoint(wintypes.POINT(x, y), MONITOR_DEFAULTTONEAREST)
    mi = MONITORINFOEXW()
    mi.cbSize = ctypes.sizeof(MONITORINFOEXW)
    user32.GetMonitorInfoW(hmon, ctypes.byref(mi))
    dx, dy = wintypes.UINT(), wintypes.UINT()
    if shcore.GetDpiForMonitor(hmon, MDT_EFFECTIVE_DPI, ctypes.byref(dx), ctypes.byref(dy)) != 0:
        dx.value = 96
    r, w = mi.rcMonitor, mi.rcWork
    return MonitorInfo(
        device=mi.szDevice,
        rect=Rect(r.left, r.top, r.right, r.bottom),
        work=Rect(w.left, w.top, w.right, w.bottom),
        primary=bool(mi.dwFlags & MONITORINFOF_PRIMARY),
        dpi=dx.value,
    )


# --- desktop ListView -------------------------------------------------------

def _defview_listview(top) -> int | None:
    defview = user32.FindWindowExW(top, None, "SHELLDLL_DefView", None)
    if not defview:
        return None
    lv = user32.FindWindowExW(defview, None, "SysListView32", None)
    return lv or None


def find_desktop_listview() -> int | None:
    """Return the HWND of the desktop icon ListView.

    It lives under Progman normally, or under a WorkerW when a wallpaper
    slideshow / Wallpaper Engine has re-parented SHELLDLL_DefView.
    """
    progman = user32.FindWindowW("Progman", None)
    if progman:
        lv = _defview_listview(progman)
        if lv:
            return lv

    found: list[int] = []

    @WNDENUMPROC
    def _cb(hwnd, _lparam):
        if class_name(hwnd) == "WorkerW":
            lv = _defview_listview(hwnd)
            if lv:
                found.append(lv)
                return False
        return True

    user32.EnumWindows(_cb, 0)
    return found[0] if found else None


class DesktopListView:
    """Caches the ListView handle and re-finds it when it goes stale."""

    def __init__(self) -> None:
        self._hwnd: int | None = None

    @property
    def hwnd(self) -> int | None:
        if not self._hwnd or not user32.IsWindow(self._hwnd):
            self._hwnd = find_desktop_listview()
        return self._hwnd

    def is_under(self, x: int, y: int) -> bool:
        """Cheap pre-check: is the window under (x, y) the desktop ListView?"""
        lv = self.hwnd
        return bool(lv) and user32.IsWindowVisible(lv) and window_from_point(x, y) == lv


# --- UI Automation ----------------------------------------------------------

_uia = None
_walker = None


def _uia_client():
    global _uia, _walker
    if _uia is None:
        import comtypes
        import comtypes.client

        comtypes.CoInitialize()
        comtypes.client.GetModule("UIAutomationCore.dll")
        from comtypes.gen import UIAutomationClient as UIA  # type: ignore

        _uia = comtypes.client.CreateObject(UIA.CUIAutomation, interface=UIA.IUIAutomation)
        _walker = _uia.ControlViewWalker
    return _uia, _walker


def warm_up_uia() -> None:
    """First UIA call can take 100 ms+; do it once at startup."""
    uia, _ = _uia_client()
    uia.GetRootElement()


def item_at(x: int, y: int, listview_hwnd: int | None = None) -> DesktopItem | None:
    """Ask UIA for the desktop icon under (x, y).

    Returns the ListItem (walking up from child Text/Image elements) whose
    parent is the desktop list, or an Edit element when a rename is in
    progress. Returns None for anything else.
    """
    uia, walker = _uia_client()
    from comtypes.gen import UIAutomationClient as UIA  # type: ignore

    try:
        el = uia.ElementFromPoint(UIA.tagPOINT(x, y))
    except Exception:
        return None
    for _ in range(3):  # ListItem may be up to two levels above the hit element
        if el is None:
            return None
        ct = el.CurrentControlType
        if ct == UIA_EDIT:
            return DesktopItem(el.CurrentName, _rect(el), ct)
        if ct == UIA_LISTITEM:
            parent = walker.GetParentElement(el)
            if parent is not None and _is_desktop_list(parent, listview_hwnd):
                return DesktopItem(el.CurrentName, _rect(el), ct)
            return None
        el = walker.GetParentElement(el)
    return None


def list_items(listview_hwnd: int) -> list[DesktopItem]:
    """All icons currently shown on the desktop, as UIA sees them."""
    uia, _ = _uia_client()
    from comtypes.gen import UIAutomationClient as UIA  # type: ignore

    lst = uia.ElementFromHandle(listview_hwnd)
    cond = uia.CreatePropertyCondition(UIA.UIA_ControlTypePropertyId, UIA_LISTITEM)
    found = lst.FindAll(UIA.TreeScope_Children, cond)
    return [
        DesktopItem(found.GetElement(i).CurrentName, _rect(found.GetElement(i)), UIA_LISTITEM)
        for i in range(found.Length)
    ]


def _is_desktop_list(el, listview_hwnd: int | None) -> bool:
    if el.CurrentControlType != UIA_LIST:
        return False
    if listview_hwnd:
        try:
            return int(el.CurrentNativeWindowHandle or 0) == int(listview_hwnd)
        except Exception:
            pass
    return el.CurrentClassName == "SysListView32"


def _rect(el) -> Rect:
    r = el.CurrentBoundingRectangle
    return Rect(r.left, r.top, r.right, r.bottom)
