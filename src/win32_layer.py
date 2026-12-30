"""Windows Win32 desktop layer, Z-order, DWM blur, global hotkey, and startup helpers.

Key Windows 11 24H2 / 25H2 Discovery & Fix:
- On Windows 11 24H2/25H2 ("Raised Desktop"), Progman has WS_EX_NOREDIRECTIONBITMAP
  and hosts SHELLDLL_DefView (WS_EX_LAYERED via LWA_ALPHA) + WorkerW as direct children.
- Reparenting a Qt WA_TranslucentBackground window (which uses UpdateLayeredWindow)
  into Progman fails to composite and permanently corrupts its UpdateLayeredWindow
  surface when later detached back to top-level.
- Solution:
  1. The interactive main window ALWAYS stays a clean top-level window (never SetParent
     into Progman) for `topmost` and `above_icons` modes.
  2. For `below_icons` (wallpaper layer behind desktop icons), a dedicated non-ULW
     child window (`WS_EX_LAYERED` + `SetLayeredWindowAttributes(LWA_ALPHA)` +
     `CreateRoundRectRgn` + 1px DWM surface-commit nudge) is attached directly inside
     Progman right behind SHELLDLL_DefView (or into WorkerW on legacy Win10/Win11 <=23H2).
"""

from __future__ import annotations

import ctypes
import sys
from ctypes import wintypes
from dataclasses import dataclass
from typing import Optional, Tuple

IS_WINDOWS = sys.platform == "win32"

if IS_WINDOWS:
    import winreg

    user32 = ctypes.windll.user32
    dwmapi = ctypes.windll.dwmapi
    gdi32 = ctypes.windll.gdi32
    kernel32 = ctypes.windll.kernel32

    LONG_PTR = ctypes.c_ssize_t
    ULONG_PTR = ctypes.c_size_t

    user32.GetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.GetWindowLongPtrW.restype = LONG_PTR
    user32.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, LONG_PTR]
    user32.SetWindowLongPtrW.restype = LONG_PTR

    user32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
    user32.FindWindowW.restype = wintypes.HWND
    user32.FindWindowExW.argtypes = [wintypes.HWND, wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR]
    user32.FindWindowExW.restype = wintypes.HWND
    user32.GetParent.argtypes = [wintypes.HWND]
    user32.GetParent.restype = wintypes.HWND
    user32.GetAncestor.argtypes = [wintypes.HWND, ctypes.c_uint]
    user32.GetAncestor.restype = wintypes.HWND
    user32.GetDesktopWindow.argtypes = []
    user32.GetDesktopWindow.restype = wintypes.HWND
    user32.GetWindow.argtypes = [wintypes.HWND, ctypes.c_uint]
    user32.GetWindow.restype = wintypes.HWND
    user32.SetParent.argtypes = [wintypes.HWND, wintypes.HWND]
    user32.SetParent.restype = wintypes.HWND
    user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    user32.GetWindowRect.restype = wintypes.BOOL
    user32.ScreenToClient.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.POINT)]
    user32.ScreenToClient.restype = wintypes.BOOL
    user32.SetWindowPos.argtypes = [
        wintypes.HWND,
        wintypes.HWND,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_uint,
    ]
    user32.SetWindowPos.restype = wintypes.BOOL
    user32.SendMessageTimeoutW.argtypes = [
        wintypes.HWND,
        ctypes.c_uint,
        wintypes.WPARAM,
        wintypes.LPARAM,
        ctypes.c_uint,
        ctypes.c_uint,
        ctypes.POINTER(ULONG_PTR),
    ]
    user32.SendMessageTimeoutW.restype = LONG_PTR
    gdi32.CreateRoundRectRgn.argtypes = [ctypes.c_int] * 6
    gdi32.CreateRoundRectRgn.restype = wintypes.HRGN
    gdi32.DeleteObject.argtypes = [wintypes.HANDLE]
    gdi32.DeleteObject.restype = wintypes.BOOL
    user32.SetWindowRgn.argtypes = [wintypes.HWND, wintypes.HRGN, wintypes.BOOL]
    user32.SetWindowRgn.restype = ctypes.c_int
    user32.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_uint, ctypes.c_uint]
    user32.RegisterHotKey.restype = wintypes.BOOL
    user32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.UnregisterHotKey.restype = wintypes.BOOL
    user32.IsWindow.argtypes = [wintypes.HWND]
    user32.IsWindow.restype = wintypes.BOOL
    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    user32.IsWindowVisible.restype = wintypes.BOOL
    user32.SetLayeredWindowAttributes.argtypes = [wintypes.HWND, wintypes.COLORREF, wintypes.BYTE, wintypes.DWORD]
    user32.SetLayeredWindowAttributes.restype = wintypes.BOOL
    user32.InvalidateRect.argtypes = [wintypes.HWND, ctypes.c_void_p, wintypes.BOOL]
    user32.InvalidateRect.restype = wintypes.BOOL
    user32.UpdateWindow.argtypes = [wintypes.HWND]
    user32.UpdateWindow.restype = wintypes.BOOL

    EnumWindowsProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    user32.EnumWindows.argtypes = [EnumWindowsProc, wintypes.LPARAM]
    user32.EnumWindows.restype = wintypes.BOOL

    GWL_STYLE = -16
    GWL_EXSTYLE = -20
    GWLP_HWNDPARENT = -8
    GA_PARENT = 1
    GW_HWNDNEXT = 2
    GW_OWNER = 4

    WS_POPUP = 0x80000000
    WS_CHILD = 0x40000000
    WS_VISIBLE = 0x10000000
    WS_CLIPSIBLINGS = 0x04000000

    WS_EX_TOPMOST = 0x00000008
    WS_EX_TRANSPARENT = 0x00000020
    WS_EX_TOOLWINDOW = 0x00000080
    WS_EX_LAYERED = 0x00080000
    WS_EX_NOACTIVATE = 0x08000000
    WS_EX_NOREDIRECTIONBITMAP = 0x00200000

    LWA_COLORKEY = 0x00000001
    LWA_ALPHA = 0x00000002

    HWND_TOP = 0
    HWND_BOTTOM = 1
    HWND_TOPMOST = -1
    HWND_NOTOPMOST = -2

    SWP_NOSIZE = 0x0001
    SWP_NOMOVE = 0x0002
    SWP_NOZORDER = 0x0004
    SWP_NOACTIVATE = 0x0010
    SWP_FRAMECHANGED = 0x0020
    SWP_SHOWWINDOW = 0x0040

    SMTO_NORMAL = 0x0000

    WCA_ACCENT_POLICY = 19
    ACCENT_DISABLED = 0
    ACCENT_ENABLE_BLURBEHIND = 3
    ACCENT_ENABLE_ACRYLICBLURBEHIND = 4

    WM_HOTKEY = 0x0312
    MOD_ALT = 0x0001
    MOD_CONTROL = 0x0002
    MOD_SHIFT = 0x0004
    MOD_WIN = 0x0008
    MOD_NOREPEAT = 0x4000

    class ACCENT_POLICY(ctypes.Structure):
        _fields_ = [
            ("AccentState", ctypes.c_int),
            ("AccentFlags", ctypes.c_int),
            ("GradientColor", ctypes.c_uint32),
            ("AnimationId", ctypes.c_int),
        ]

    class WINDOWCOMPOSITIONATTRIBDATA(ctypes.Structure):
        _fields_ = [
            ("Attribute", ctypes.c_int),
            ("Data", ctypes.c_void_p),
            ("SizeOfData", ctypes.c_size_t),
        ]

    try:
        _SetWindowCompositionAttribute = user32.SetWindowCompositionAttribute
        _SetWindowCompositionAttribute.argtypes = [
            wintypes.HWND,
            ctypes.POINTER(WINDOWCOMPOSITIONATTRIBDATA),
        ]
        _SetWindowCompositionAttribute.restype = wintypes.BOOL
    except AttributeError:
        _SetWindowCompositionAttribute = None


def enable_dpi_awareness() -> None:
    if not IS_WINDOWS:
        return
    try:
        user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    except Exception:
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except Exception:
            try:
                user32.SetProcessDPIAware()
            except Exception:
                pass


@dataclass
class DesktopShellHandles:
    progman: int = 0
    defview: int = 0
    defview_host: int = 0
    workerw: int = 0
    is_raised_desktop: bool = False


def discover_desktop_shell() -> DesktopShellHandles:
    """Discover Progman, SHELLDLL_DefView, and WorkerW handles across Win10 & Win11 24H2/25H2."""
    if not IS_WINDOWS:
        return DesktopShellHandles()

    progman = user32.FindWindowW("Progman", None)
    if not progman:
        return DesktopShellHandles()

    result = ULONG_PTR(0)
    user32.SendMessageTimeoutW(progman, 0x052C, 0x0D, 0x01, SMTO_NORMAL, 1000, ctypes.byref(result))

    progman_ex = user32.GetWindowLongPtrW(progman, GWL_EXSTYLE)
    direct_defview = user32.FindWindowExW(progman, None, "SHELLDLL_DefView", None)
    direct_workerw = user32.FindWindowExW(progman, direct_defview, "WorkerW", None) or user32.FindWindowExW(
        progman, None, "WorkerW", None
    )

    if direct_defview and ((progman_ex & WS_EX_NOREDIRECTIONBITMAP) or direct_workerw):
        return DesktopShellHandles(
            progman=int(progman or 0),
            defview=int(direct_defview or 0),
            defview_host=int(progman or 0),
            workerw=int(direct_workerw or 0),
            is_raised_desktop=True,
        )

    if not direct_defview:
        user32.SendMessageTimeoutW(progman, 0x052C, 0, 0, SMTO_NORMAL, 1000, ctypes.byref(result))

    found_defview = 0
    found_host = 0
    found_workerw = 0

    def _enum_cb(top_hwnd: int, _lparam: int) -> bool:
        nonlocal found_defview, found_host, found_workerw
        dv = user32.FindWindowExW(top_hwnd, None, "SHELLDLL_DefView", None)
        if dv:
            found_defview = int(dv or 0)
            found_host = int(top_hwnd or 0)
            found_workerw = int(user32.FindWindowExW(None, top_hwnd, "WorkerW", None) or 0)
            return False
        return True

    user32.EnumWindows(EnumWindowsProc(_enum_cb), 0)
    return DesktopShellHandles(
        progman=int(progman or 0),
        defview=int(found_defview or direct_defview or 0),
        defview_host=int(found_host or progman or 0),
        workerw=int(found_workerw or direct_workerw or 0),
        is_raised_desktop=False,
    )


def get_window_screen_rect(hwnd: int) -> Optional[Tuple[int, int, int, int]]:
    if not IS_WINDOWS or not hwnd:
        return None
    rc = wintypes.RECT()
    if user32.GetWindowRect(hwnd, ctypes.byref(rc)):
        return rc.left, rc.top, rc.right - rc.left, rc.bottom - rc.top
    return None


def screen_to_parent_client(parent_hwnd: int, x: int, y: int) -> Tuple[int, int]:
    pt = wintypes.POINT(x, y)
    user32.ScreenToClient(parent_hwnd, ctypes.byref(pt))
    return pt.x, pt.y


def apply_top_level_zorder(
    hwnd: int,
    *,
    always_on_top: bool,
    screen_rect: Optional[Tuple[int, int, int, int]] = None,
) -> str:
    """Configure a top-level interactive window as `topmost` or `above_icons` (never WS_CHILD)."""
    if not IS_WINDOWS or not hwnd:
        return "topmost" if always_on_top else "above_icons"

    flags = SWP_SHOWWINDOW | SWP_FRAMECHANGED | SWP_NOACTIVATE
    if always_on_top:
        user32.SetWindowLongPtrW(hwnd, GWLP_HWNDPARENT, 0)
        if screen_rect:
            x, y, w, h = screen_rect
            user32.SetWindowPos(hwnd, HWND_TOPMOST, x, y, w, h, flags)
        else:
            user32.SetWindowPos(hwnd, HWND_TOPMOST, 0, 0, 0, 0, flags | SWP_NOMOVE | SWP_NOSIZE)
        return "topmost"

    handles = discover_desktop_shell()
    owner = handles.defview_host or handles.progman
    if owner and user32.IsWindow(owner):
        user32.SetWindowLongPtrW(hwnd, GWLP_HWNDPARENT, owner)
    else:
        user32.SetWindowLongPtrW(hwnd, GWLP_HWNDPARENT, 0)

    if screen_rect:
        x, y, w, h = screen_rect
        user32.SetWindowPos(hwnd, HWND_NOTOPMOST, x, y, w, h, flags)
    else:
        user32.SetWindowPos(hwnd, HWND_NOTOPMOST, 0, 0, 0, 0, flags | SWP_NOMOVE | SWP_NOSIZE)
    return "above_icons"


def embed_lwa_child_below_icons(
    child_hwnd: int,
    *,
    x_px: int,
    y_px: int,
    w_px: int,
    h_px: int,
    corner_radius_px: int,
    opacity: float,
) -> Tuple[bool, int]:
    """Attach a non-ULW QWidget (using LWA_ALPHA) strictly below desktop icons and above wallpaper.

    Returns (success, target_parent_hwnd).
    Crucially performs a 1px DWM surface-commit nudge so Windows 11 24H2/25H2 Progman
    immediately allocates and composites the layered child surface.
    """
    if not IS_WINDOWS or not child_hwnd:
        return False, 0

    handles = discover_desktop_shell()
    if handles.is_raised_desktop and handles.progman and handles.defview:
        target_parent = handles.progman
        insert_after = handles.defview
    elif handles.workerw and user32.IsWindow(handles.workerw):
        target_parent = handles.workerw
        insert_after = HWND_TOP
    else:
        return False, 0

    ex = user32.GetWindowLongPtrW(child_hwnd, GWL_EXSTYLE)
    user32.SetWindowLongPtrW(child_hwnd, GWL_EXSTYLE, ex | WS_EX_LAYERED | WS_EX_TOOLWINDOW)

    alpha_byte = max(64, min(255, int(round(opacity * 255))))
    if not user32.SetLayeredWindowAttributes(child_hwnd, 0, alpha_byte, LWA_ALPHA):
        return False, 0

    st = user32.GetWindowLongPtrW(child_hwnd, GWL_STYLE)
    user32.SetWindowLongPtrW(child_hwnd, GWL_STYLE, (st & ~WS_POPUP) | WS_CHILD | WS_VISIBLE | WS_CLIPSIBLINGS)

    cur_anc = int(user32.GetAncestor(child_hwnd, GA_PARENT) or 0)
    if cur_anc != target_parent:
        user32.SetParent(child_hwnd, target_parent)
        if user32.GetAncestor(child_hwnd, GA_PARENT) != target_parent:
            return False, 0

    cx, cy = screen_to_parent_client(target_parent, x_px, y_px)

    if corner_radius_px > 0 and w_px > 0 and h_px > 0:
        rgn = gdi32.CreateRoundRectRgn(0, 0, w_px + 1, h_px + 1, corner_radius_px * 2, corner_radius_px * 2)
        if rgn:
            user32.SetWindowRgn(child_hwnd, rgn, True)

    flags = SWP_SHOWWINDOW | SWP_NOACTIVATE | SWP_FRAMECHANGED
    # 1px DWM surface-commit nudge guarantees Win11 24H2/25H2 Progman composites the child immediately
    user32.SetWindowPos(child_hwnd, insert_after, cx, cy, max(1, w_px + 1), max(1, h_px), flags)
    if not user32.SetWindowPos(child_hwnd, insert_after, cx, cy, max(1, w_px), max(1, h_px), SWP_SHOWWINDOW | SWP_NOACTIVATE):
        return False, 0
    user32.InvalidateRect(child_hwnd, None, True)
    user32.UpdateWindow(child_hwnd)
    return True, target_parent


def detach_lwa_child(child_hwnd: int) -> None:
    if not IS_WINDOWS or not child_hwnd:
        return
    desktop = int(user32.GetDesktopWindow() or 0)
    anc = int(user32.GetAncestor(child_hwnd, GA_PARENT) or 0)
    if anc and anc != desktop:
        user32.SetParent(child_hwnd, 0)
    st = user32.GetWindowLongPtrW(child_hwnd, GWL_STYLE)
    user32.SetWindowLongPtrW(child_hwnd, GWL_STYLE, (st & ~WS_CHILD) | WS_POPUP)


def is_embedded_child_alive(child_hwnd: int, expected_parent: int) -> bool:
    if not IS_WINDOWS or not child_hwnd or not expected_parent:
        return False
    anc = int(user32.GetAncestor(child_hwnd, GA_PARENT) or 0)
    return bool(anc == expected_parent and user32.IsWindow(anc))


class DesktopLayerController:
    """Tracks current logical desktop layer mode and manages top-level Z-order cleanly."""

    def __init__(self) -> None:
        self._current_mode: str = "topmost"  # topmost | above_icons | below_icons
        self._mirror_parent: int = 0

    @property
    def current_mode(self) -> str:
        return self._current_mode

    @property
    def is_below_icons(self) -> bool:
        return self._current_mode == "below_icons"

    def apply_top_level(
        self,
        main_hwnd: int,
        *,
        always_on_top: bool,
        screen_rect: Optional[Tuple[int, int, int, int]] = None,
    ) -> str:
        self._current_mode = apply_top_level_zorder(
            main_hwnd, always_on_top=always_on_top, screen_rect=screen_rect
        )
        self._mirror_parent = 0
        return self._current_mode

    def apply_below_icons(
        self,
        mirror_hwnd: int,
        *,
        x_px: int,
        y_px: int,
        w_px: int,
        h_px: int,
        corner_radius_px: int,
        opacity: float,
    ) -> bool:
        ok, parent = embed_lwa_child_below_icons(
            mirror_hwnd,
            x_px=x_px,
            y_px=y_px,
            w_px=w_px,
            h_px=h_px,
            corner_radius_px=corner_radius_px,
            opacity=opacity,
        )
        if ok:
            self._current_mode = "below_icons"
            self._mirror_parent = parent
        return ok

    def is_mirror_alive(self, mirror_hwnd: int) -> bool:
        return is_embedded_child_alive(mirror_hwnd, self._mirror_parent)


def set_acrylic_backdrop(
    hwnd: int,
    *,
    enabled: bool,
    dark: bool = False,
    alpha: float = 0.85,
    corner_radius_px: int = 0,
    width_px: int = 0,
    height_px: int = 0,
) -> None:
    """Apply subtle Windows 11 DWM blur behind a top-level rounded glass window."""
    if not IS_WINDOWS or not hwnd or _SetWindowCompositionAttribute is None:
        return

    accent = ACCENT_POLICY()
    if enabled:
        accent.AccentState = ACCENT_ENABLE_BLURBEHIND
        accent.AccentFlags = 0
        a_byte = max(0x10, min(0xE0, int(alpha * 255)))
        accent.GradientColor = (a_byte << 24) | (0x001E1C1C if dark else 0x00FCF9F8)
        accent.AnimationId = 0
    else:
        accent.AccentState = ACCENT_DISABLED
        accent.AccentFlags = 0
        accent.GradientColor = 0
        accent.AnimationId = 0

    data = WINDOWCOMPOSITIONATTRIBDATA()
    data.Attribute = WCA_ACCENT_POLICY
    data.Data = ctypes.cast(ctypes.pointer(accent), ctypes.c_void_p)
    data.SizeOfData = ctypes.sizeof(accent)
    try:
        _SetWindowCompositionAttribute(hwnd, ctypes.byref(data))
    except Exception:
        pass

    try:
        if enabled and width_px > 0 and height_px > 0 and corner_radius_px > 0:
            rgn = gdi32.CreateRoundRectRgn(
                0, 0, width_px + 1, height_px + 1, corner_radius_px * 2, corner_radius_px * 2
            )
            if rgn:
                user32.SetWindowRgn(hwnd, rgn, True)
        else:
            user32.SetWindowRgn(hwnd, None, True)
    except Exception:
        pass


def parse_hotkey_string(hotkey: str) -> Optional[Tuple[int, int]]:
    if not IS_WINDOWS or not hotkey:
        return None
    parts = [p.strip().upper() for p in hotkey.split("+") if p.strip()]
    if not parts:
        return None
    mods = MOD_NOREPEAT
    key_part = parts[-1]
    for mod in parts[:-1]:
        if mod in ("CTRL", "CONTROL"):
            mods |= MOD_CONTROL
        elif mod == "ALT":
            mods |= MOD_ALT
        elif mod == "SHIFT":
            mods |= MOD_SHIFT
        elif mod in ("WIN", "META", "SUPER"):
            mods |= MOD_WIN

    vk = 0
    if len(key_part) == 1 and ("A" <= key_part <= "Z" or "0" <= key_part <= "9"):
        vk = ord(key_part)
    elif key_part.startswith("F") and key_part[1:].isdigit():
        fnum = int(key_part[1:])
        if 1 <= fnum <= 12:
            vk = 0x70 + (fnum - 1)
    elif key_part == "SPACE":
        vk = 0x20
    if not vk:
        return None
    return mods, vk


def register_global_hotkey(hwnd: int, hotkey_id: int, hotkey_str: str) -> bool:
    if not IS_WINDOWS or not hwnd:
        return False
    parsed = parse_hotkey_string(hotkey_str)
    if not parsed:
        return False
    mods, vk = parsed
    user32.UnregisterHotKey(hwnd, hotkey_id)
    return bool(user32.RegisterHotKey(hwnd, hotkey_id, mods, vk))


def unregister_global_hotkey(hwnd: int, hotkey_id: int) -> None:
    if not IS_WINDOWS or not hwnd:
        return
    user32.UnregisterHotKey(hwnd, hotkey_id)


def set_launch_at_startup(enabled: bool, app_name: str, command: str) -> bool:
    if not IS_WINDOWS:
        return False
    run_key_path = r"Software\Microsoft\Windows\CurrentVersion\Run"
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, run_key_path, 0, winreg.KEY_SET_VALUE) as key:
            if enabled:
                winreg.SetValueEx(key, app_name, 0, winreg.REG_SZ, command)
            else:
                try:
                    winreg.DeleteValue(key, app_name)
                except FileNotFoundError:
                    pass
        return True
    except OSError:
        return False
