"""Native Windows Win32 helpers for borderless Dear ImGui desktop windows.

Key guarantees (strictly verified on Windows 11):
- Explicit AppUserModelID before window creation for custom taskbar icons.
- FindWindowW with current-PID EnumWindows fallback.
- Native Win11 rounded corners + drop shadow via DwmSetWindowAttribute(33, 2).
- Window/taskbar icons from PNG (in-memory HICON via CreateDIBSection +
  CreateIconIndirect, zero Pillow dependency) OR multi-size .ico (LoadImageW).
- Non-modal GetCursorPos / GetWindowRect / SetWindowPos for titlebar dragging
  and 8-way border resizing (NEVER uses WM_NCLBUTTONDOWN modal loops, which
  swallow WM_LBUTTONUP and break GLFW/ImGui input).
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import os
import sys

_IS_WIN = sys.platform == "win32"

_WM_SETICON = 0x0080
_ICON_SMALL = 0
_ICON_BIG = 1
_IMAGE_ICON = 1
_LR_LOADFROMFILE = 0x0010
_LR_DEFAULTSIZE = 0x0040
_SW_MAXIMIZE = 3
_SW_MINIMIZE = 6
_SW_RESTORE = 9
_DWMWA_WINDOW_CORNER_PREFERENCE = 33
_DWMWCP_ROUND = 2
_SWP_NOSIZE = 0x0001
_SWP_NOZORDER = 0x0004
_SWP_NOACTIVATE = 0x0010
_VK_LBUTTON = 0x01
_SM_CXSMICON = 49
_SM_CYSMICON = 50
_SM_CXICON = 11
_SM_CYICON = 12
_GCLP_HICON = -14
_GCLP_HICONSM = -34
_BI_RGB = 0
_DIB_RGB_COLORS = 0


class _BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD),
        ("biWidth", wintypes.LONG),
        ("biHeight", wintypes.LONG),
        ("biPlanes", wintypes.WORD),
        ("biBitCount", wintypes.WORD),
        ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD),
        ("biXPelsPerMeter", wintypes.LONG),
        ("biYPelsPerMeter", wintypes.LONG),
        ("biClrUsed", wintypes.DWORD),
        ("biClrImportant", wintypes.DWORD),
    ]


class _BITMAPINFO(ctypes.Structure):
    _fields_ = [
        ("bmiHeader", _BITMAPINFOHEADER),
        ("bmiColors", wintypes.DWORD * 3),
    ]


class _ICONINFO(ctypes.Structure):
    _fields_ = [
        ("fIcon", wintypes.BOOL),
        ("xHotspot", wintypes.DWORD),
        ("yHotspot", wintypes.DWORD),
        ("hbmMask", wintypes.HBITMAP),
        ("hbmColor", wintypes.HBITMAP),
    ]


def set_windows_app_id(app_id: str) -> None:
    """Assign an explicit AppUserModelID so the Windows taskbar shows our custom icon."""
    if not _IS_WIN or not app_id:
        return
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(str(app_id))
    except Exception:
        pass


def find_app_hwnd(window_title: str = "") -> int:
    """Find the native Win32 HWND belonging to our current process / window title."""
    if not _IS_WIN:
        return 0
    try:
        user32 = ctypes.windll.user32
        user32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
        user32.FindWindowW.restype = wintypes.HWND
        if window_title:
            hwnd = user32.FindWindowW(None, window_title)
            if hwnd:
                return int(hwnd)

        # Fallback: enumerate visible top-level windows belonging to current PID
        my_pid = os.getpid()
        found = [0]
        enum_proc_t = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

        def _cb(h, _lp):
            pid = wintypes.DWORD(0)
            user32.GetWindowThreadProcessId(h, ctypes.byref(pid))
            if pid.value == my_pid and user32.IsWindowVisible(h):
                found[0] = int(h)
                return False
            return True

        user32.EnumWindows(enum_proc_t(_cb), 0)
        if found[0]:
            return found[0]
        return int(user32.GetActiveWindow() or 0)
    except Exception:
        return 0


def apply_win11_rounded_corners(hwnd: int) -> None:
    """Enable native Windows 11 rounded corners + drop shadow on a borderless window."""
    if not _IS_WIN or not hwnd:
        return
    try:
        dwmapi = ctypes.windll.dwmapi
        pref = ctypes.c_int(_DWMWCP_ROUND)
        dwmapi.DwmSetWindowAttribute(
            wintypes.HWND(hwnd),
            wintypes.DWORD(_DWMWA_WINDOW_CORNER_PREFERENCE),
            ctypes.byref(pref),
            ctypes.sizeof(pref),
        )
    except Exception:
        pass


def _rgba_array_to_hicon(rgba_arr) -> int:
    """Create a Win32 HICON directly from a (H, W, 4) uint8 RGBA numpy array (zero Pillow)."""
    if not _IS_WIN or rgba_arr is None:
        return 0
    try:
        h, w = int(rgba_arr.shape[0]), int(rgba_arr.shape[1])
        if w <= 0 or h <= 0:
            return 0
        # Convert RGBA -> BGRA contiguous bytes for Win32 32-bit top-down DIB
        bgra = rgba_arr[:, :, [2, 1, 0, 3]].tobytes()

        gdi32 = ctypes.windll.gdi32
        user32 = ctypes.windll.user32

        bmi = _BITMAPINFO()
        bmi.bmiHeader.biSize = ctypes.sizeof(_BITMAPINFOHEADER)
        bmi.bmiHeader.biWidth = w
        bmi.bmiHeader.biHeight = -h  # negative = top-down DIB
        bmi.bmiHeader.biPlanes = 1
        bmi.bmiHeader.biBitCount = 32
        bmi.bmiHeader.biCompression = _BI_RGB

        bits_ptr = ctypes.c_void_p()
        gdi32.CreateDIBSection.argtypes = [
            wintypes.HDC, ctypes.POINTER(_BITMAPINFO), wintypes.UINT,
            ctypes.POINTER(ctypes.c_void_p), wintypes.HANDLE, wintypes.DWORD,
        ]
        gdi32.CreateDIBSection.restype = wintypes.HBITMAP
        hbm_color = gdi32.CreateDIBSection(
            None, ctypes.byref(bmi), _DIB_RGB_COLORS, ctypes.byref(bits_ptr), None, 0
        )
        if not hbm_color or not bits_ptr.value:
            return 0

        ctypes.memmove(bits_ptr.value, bgra, len(bgra))

        gdi32.CreateBitmap.argtypes = [
            ctypes.c_int, ctypes.c_int, wintypes.UINT, wintypes.UINT, ctypes.c_void_p
        ]
        gdi32.CreateBitmap.restype = wintypes.HBITMAP
        hbm_mask = gdi32.CreateBitmap(w, h, 1, 1, None)

        icon_info = _ICONINFO()
        icon_info.fIcon = True
        icon_info.xHotspot = 0
        icon_info.yHotspot = 0
        icon_info.hbmMask = hbm_mask
        icon_info.hbmColor = hbm_color

        user32.CreateIconIndirect.argtypes = [ctypes.POINTER(_ICONINFO)]
        user32.CreateIconIndirect.restype = wintypes.HICON
        hicon = user32.CreateIconIndirect(ctypes.byref(icon_info))

        gdi32.DeleteObject(hbm_color)
        if hbm_mask:
            gdi32.DeleteObject(hbm_mask)
        return int(hicon or 0)
    except Exception:
        return 0


def decode_image_rgba(path: str):
    """Decode PNG/JPG/BMP to a (H, W, 4) uint8 numpy RGBA array using imgui-bundle's stb_image."""
    if not path or not os.path.isfile(path):
        return None
    try:
        from imgui_bundle import hello_imgui

        with open(path, "rb") as f:
            raw = f.read()
        arr = hello_imgui.load_image_data_from_encoded_data(raw, 4)
        if arr is not None and getattr(arr, "ndim", 0) == 3 and arr.shape[2] == 4:
            return arr
    except Exception:
        pass
    return None


def destroy_icons(handles: list[int]) -> None:
    """Release Win32 HICON handles cleanly on exit."""
    if not _IS_WIN or not handles:
        return
    try:
        user32 = ctypes.windll.user32
        user32.DestroyIcon.argtypes = [wintypes.HICON]
        user32.DestroyIcon.restype = wintypes.BOOL
        for h in handles:
            if h:
                user32.DestroyIcon(wintypes.HICON(h))
    except Exception:
        pass


def apply_win32_window_icon(
    window_title: str = "",
    icon_path: str = "",
    ico_path: str = "",
    icon_handles_out: list[int] | None = None,
) -> int:
    """Apply Win11 rounded corners + window/taskbar icon (from .png or .ico).

    Supports:
    - ``ico_path`` (or ``icon_path`` ending in ``.ico``): native multi-size LoadImageW.
    - ``icon_path`` ending in ``.png`` (preferred unified format): decoded via
      imgui-bundle's built-in stb_image and converted in-memory to Win32 HICON
      with zero Pillow dependency.

    Returns the discovered HWND (or 0 if window is not mapped yet).
    """
    if not _IS_WIN:
        return 0
    hwnd = find_app_hwnd(window_title)
    if not hwnd:
        return 0

    apply_win11_rounded_corners(hwnd)

    # Resolve .ico vs .png preference
    resolved_ico = ico_path if (ico_path and os.path.isfile(ico_path)) else ""
    if not resolved_ico and icon_path and icon_path.lower().endswith(".ico") and os.path.isfile(icon_path):
        resolved_ico = icon_path
    resolved_png = (
        icon_path
        if (icon_path and not icon_path.lower().endswith(".ico") and os.path.isfile(icon_path))
        else ""
    )

    try:
        user32 = ctypes.windll.user32
        user32.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        user32.SendMessageW.restype = ctypes.c_ssize_t

        h_small = 0
        h_big = 0

        if resolved_ico:
            user32.LoadImageW.argtypes = [
                wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT,
                ctypes.c_int, ctypes.c_int, wintypes.UINT,
            ]
            user32.LoadImageW.restype = wintypes.HANDLE
            sm_x = user32.GetSystemMetrics(_SM_CXSMICON) or 16
            sm_y = user32.GetSystemMetrics(_SM_CYSMICON) or 16
            bg_x = user32.GetSystemMetrics(_SM_CXICON) or 48
            bg_y = user32.GetSystemMetrics(_SM_CYICON) or 48
            h_small = int(user32.LoadImageW(None, resolved_ico, _IMAGE_ICON, sm_x, sm_y, _LR_LOADFROMFILE) or 0)
            h_big = int(user32.LoadImageW(None, resolved_ico, _IMAGE_ICON, bg_x, bg_y, _LR_LOADFROMFILE | _LR_DEFAULTSIZE) or 0)
        elif resolved_png:
            arr = decode_image_rgba(resolved_png)
            if arr is not None:
                h_big = _rgba_array_to_hicon(arr)
                h_small = h_big

        if h_small:
            user32.SendMessageW(wintypes.HWND(hwnd), _WM_SETICON, _ICON_SMALL, h_small)
            if icon_handles_out is not None and h_small not in icon_handles_out:
                icon_handles_out.append(h_small)
        if h_big:
            user32.SendMessageW(wintypes.HWND(hwnd), _WM_SETICON, _ICON_BIG, h_big)
            if icon_handles_out is not None and h_big not in icon_handles_out:
                icon_handles_out.append(h_big)

        # Also update class icon pointers when available
        set_cls = getattr(user32, "SetClassLongPtrW", None) or getattr(user32, "SetClassLongW", None)
        if set_cls is not None:
            set_cls.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
            set_cls.restype = ctypes.c_ssize_t
            if h_big:
                set_cls(wintypes.HWND(hwnd), _GCLP_HICON, h_big)
            if h_small:
                set_cls(wintypes.HWND(hwnd), _GCLP_HICONSM, h_small)
    except Exception:
        pass
    return hwnd


def get_screen_cursor_pos() -> tuple[int, int]:
    """Return the current cursor position ``(x, y)`` in Win32 screen coordinates."""
    if not _IS_WIN:
        return 0, 0
    pt = wintypes.POINT()
    ctypes.windll.user32.GetCursorPos(ctypes.byref(pt))
    return int(pt.x), int(pt.y)


def get_window_rect(hwnd: int) -> tuple[int, int, int, int] | None:
    """Return ``(left, top, width, height)`` of ``hwnd`` in screen coordinates, or ``None``."""
    if not _IS_WIN or not hwnd:
        return None
    rc = wintypes.RECT()
    if ctypes.windll.user32.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(rc)):
        return int(rc.left), int(rc.top), int(rc.right - rc.left), int(rc.bottom - rc.top)
    return None


def set_window_pos(hwnd: int, x: int, y: int) -> None:
    """Move ``hwnd`` to screen coordinates ``(x, y)`` without resizing or activating."""
    if not _IS_WIN or not hwnd:
        return
    try:
        ctypes.windll.user32.SetWindowPos(
            wintypes.HWND(hwnd), None, int(x), int(y), 0, 0,
            _SWP_NOSIZE | _SWP_NOZORDER | _SWP_NOACTIVATE,
        )
    except Exception:
        pass


def set_window_rect(hwnd: int, x: int, y: int, w: int, h: int) -> None:
    """Move and resize ``hwnd`` to ``(x, y, w, h)`` in screen coordinates."""
    if not _IS_WIN or not hwnd:
        return
    try:
        ctypes.windll.user32.SetWindowPos(
            wintypes.HWND(hwnd), None, int(x), int(y), int(w), int(h),
            _SWP_NOZORDER | _SWP_NOACTIVATE,
        )
    except Exception:
        pass


def is_left_mouse_down() -> bool:
    """Return ``True`` if the physical left mouse button is currently pressed."""
    if not _IS_WIN:
        return False
    try:
        return bool(ctypes.windll.user32.GetAsyncKeyState(_VK_LBUTTON) & 0x8000)
    except Exception:
        return False


def minimize_window(hwnd: int) -> None:
    """Minimize the Win32 window ``hwnd``."""
    if not _IS_WIN or not hwnd:
        return
    try:
        ctypes.windll.user32.ShowWindow(wintypes.HWND(hwnd), _SW_MINIMIZE)
    except Exception:
        pass


def is_window_maximized(hwnd: int) -> bool:
    """Return ``True`` if ``hwnd`` is currently maximized."""
    if not _IS_WIN or not hwnd:
        return False
    try:
        return bool(ctypes.windll.user32.IsZoomed(wintypes.HWND(hwnd)))
    except Exception:
        return False


def toggle_maximize_window(hwnd: int) -> None:
    """Toggle ``hwnd`` between maximized and restored states."""
    if not _IS_WIN or not hwnd:
        return
    try:
        user32 = ctypes.windll.user32
        cmd = _SW_RESTORE if user32.IsZoomed(wintypes.HWND(hwnd)) else _SW_MAXIMIZE
        user32.ShowWindow(wintypes.HWND(hwnd), cmd)
    except Exception:
        pass


def get_virtual_screen_bounds() -> tuple[int, int, int, int]:
    """Return (left, top, width, height) of the Windows virtual desktop."""
    if not _IS_WIN:
        return 0, 0, 1920, 1080
    try:
        u = ctypes.windll.user32
        vx = int(u.GetSystemMetrics(76))  # SM_XVIRTUALSCREEN
        vy = int(u.GetSystemMetrics(77))  # SM_YVIRTUALSCREEN
        vw = int(u.GetSystemMetrics(78)) or 1920  # SM_CXVIRTUALSCREEN
        vh = int(u.GetSystemMetrics(79)) or 1080  # SM_CYVIRTUALSCREEN
        return vx, vy, vw, vh
    except Exception:
        return 0, 0, 1920, 1080


# ---------------------------------------------------------------------------
# Chrome / VS Code-style Native Win32 Frameless Window Subclass
# ---------------------------------------------------------------------------
_GWL_STYLE = -16
_GWLP_WNDPROC = -4
_WS_POPUP = 0x80000000
_WS_CAPTION = 0x00C00000
_WS_SYSMENU = 0x00080000
_WS_THICKFRAME = 0x00040000
_WS_MINIMIZEBOX = 0x00020000
_WS_MAXIMIZEBOX = 0x00010000
_SWP_NOMOVE = 0x0002
_SWP_FRAMECHANGED = 0x0020

_WM_GETMINMAXINFO = 0x0024
_WM_NCDESTROY = 0x0082
_WM_NCCALCSIZE = 0x0083
_WM_NCHITTEST = 0x0084

_HTCLIENT = 1
_HTCAPTION = 2
_HTLEFT = 10
_HTRIGHT = 11
_HTTOP = 12
_HTTOPLEFT = 13
_HTTOPRIGHT = 14
_HTBOTTOM = 15
_HTBOTTOMLEFT = 16
_HTBOTTOMRIGHT = 17

_SM_CXSIZEFRAME = 32
_SM_CYSIZEFRAME = 33
_SM_CXPADDEDBORDER = 92
_DWMWA_USE_IMMERSIVE_DARK_MODE = 20

_WNDPROC_T = (
    ctypes.WINFUNCTYPE(
        ctypes.c_ssize_t,
        wintypes.HWND,
        wintypes.UINT,
        ctypes.c_size_t,
        ctypes.c_ssize_t,
    )
    if _IS_WIN
    else None
)


class _MARGINS(ctypes.Structure):
    _fields_ = [
        ("cxLeftWidth", ctypes.c_int),
        ("cxRightWidth", ctypes.c_int),
        ("cyTopHeight", ctypes.c_int),
        ("cyBottomHeight", ctypes.c_int),
    ]


class _NCCALCSIZE_PARAMS(ctypes.Structure):
    _fields_ = [
        ("rgrc", wintypes.RECT * 3),
        ("lppos", ctypes.c_void_p),
    ]


class _MINMAXINFO(ctypes.Structure):
    _fields_ = [
        ("ptReserved", wintypes.POINT),
        ("ptMaxSize", wintypes.POINT),
        ("ptMaxPosition", wintypes.POINT),
        ("ptMinTrackSize", wintypes.POINT),
        ("ptMaxTrackSize", wintypes.POINT),
    ]


def apply_win11_dark_mode_border(hwnd: int, is_dark: bool) -> None:
    """Sync Windows 11 DWM immersive dark mode attribute so the 1px window border matches theme."""
    if not _IS_WIN or not hwnd:
        return
    try:
        dwmapi = ctypes.windll.dwmapi
        val = ctypes.c_int(1 if is_dark else 0)
        dwmapi.DwmSetWindowAttribute(
            wintypes.HWND(hwnd),
            wintypes.DWORD(_DWMWA_USE_IMMERSIVE_DARK_MODE),
            ctypes.byref(val),
            ctypes.sizeof(val),
        )
    except Exception:
        pass


class NativeFramelessWindow:
    """Chrome / VS Code-style native Win32 borderless window subclass.

    Upgrades a GLFW ``WS_POPUP`` borderless HWND to a standard overlapped frame
    (``WS_CAPTION | WS_THICKFRAME | WS_MAXIMIZEBOX | WS_MINIMIZEBOX | WS_SYSMENU``)
    while stripping the standard Win32 titlebar via ``WM_NCCALCSIZE`` and routing
    custom titlebar drag zones & 8-way resize borders via ``WM_NCHITTEST``.

    Benefits:
    - Full native Windows Aero Snap (``Win+Up/Down/Left/Right``, drag-to-edge dock,
      drag-to-top maximize, tear-off unmaximize, ``Win+Z`` Snap Layouts).
    - Native double-click maximize/restore and taskbar animations.
    - Native 8-way border resizing with OS cursors and ``WM_GETMINMAXINFO`` min size.
    - Zero GLFW/ImGui mouse-stuck bugs because ``WM_NCHITTEST`` intercepts drags
      before ``WM_LBUTTONDOWN`` ever reaches GLFW.
    """

    def __init__(self, min_size: tuple[int, int] = (680, 480), resize_margin: int = 7) -> None:
        self.hwnd: int = 0
        self.min_size: tuple[int, int] = (int(min_size[0]), int(min_size[1]))
        self.resize_margin: int = int(resize_margin)
        self.caption_rects: list[tuple[float, float, float, float]] = []
        self._vp_size: tuple[float, float] = (0.0, 0.0)
        self._orig_wndproc: int = 0
        self._wndproc_cb = None
        self._installed: bool = False

    @property
    def active(self) -> bool:
        """Return ``True`` if the Win32 WndProc subclass is currently installed."""
        return self._installed and bool(self.hwnd)

    def update_caption_rects(
        self,
        rects: list[tuple[float, float, float, float]],
        vp_size: tuple[float, float],
    ) -> None:
        """Update draggable titlebar rectangles (in ImGui viewport coordinates) each frame."""
        self.caption_rects = rects
        self._vp_size = (float(vp_size[0]), float(vp_size[1]))

    def install(self, hwnd: int, is_dark: bool = True) -> bool:
        """Install the Win32 frameless WndProc subclass and enable Aero Snap styles on ``hwnd``."""
        if not _IS_WIN or not hwnd or self._installed:
            return self._installed
        try:
            user32 = ctypes.windll.user32
            dwmapi = ctypes.windll.dwmapi

            get_wl = getattr(user32, "GetWindowLongPtrW", None) or user32.GetWindowLongW
            set_wl = getattr(user32, "SetWindowLongPtrW", None) or user32.SetWindowLongW
            get_wl.argtypes = [wintypes.HWND, ctypes.c_int]
            get_wl.restype = ctypes.c_ssize_t
            set_wl.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
            set_wl.restype = ctypes.c_ssize_t
            user32.CallWindowProcW.argtypes = [
                ctypes.c_void_p,
                wintypes.HWND,
                wintypes.UINT,
                ctypes.c_size_t,
                ctypes.c_ssize_t,
            ]
            user32.CallWindowProcW.restype = ctypes.c_ssize_t

            self.hwnd = int(hwnd)

            # 1. Install WndProc subclass BEFORE changing style so WM_NCCALCSIZE is caught immediately
            self._wndproc_cb = _WNDPROC_T(self._wndproc)
            cb_addr = ctypes.cast(self._wndproc_cb, ctypes.c_void_p).value
            orig = int(set_wl(wintypes.HWND(hwnd), _GWLP_WNDPROC, cb_addr))
            if not orig:
                self._wndproc_cb = None
                self.hwnd = 0
                return False
            self._orig_wndproc = orig
            self._installed = True

            # 2. Switch from WS_POPUP to overlapped frame supporting Aero Snap & Win+Up/Down/Left/Right
            style = int(get_wl(wintypes.HWND(hwnd), _GWL_STYLE))
            new_style = (
                (style & ~_WS_POPUP)
                | _WS_CAPTION
                | _WS_THICKFRAME
                | _WS_MAXIMIZEBOX
                | _WS_MINIMIZEBOX
                | _WS_SYSMENU
            )
            set_wl(wintypes.HWND(hwnd), _GWL_STYLE, new_style)

            # 3. Preserve DWM drop shadow + Win11 rounded corners + theme-matched border
            margins = _MARGINS(0, 0, 1, 0)
            try:
                dwmapi.DwmExtendFrameIntoClientArea(wintypes.HWND(hwnd), ctypes.byref(margins))
            except Exception:
                pass
            apply_win11_rounded_corners(hwnd)
            apply_win11_dark_mode_border(hwnd, is_dark)

            # 4. Force Windows to re-run WM_NCCALCSIZE and apply the new frame
            user32.SetWindowPos(
                wintypes.HWND(hwnd),
                None,
                0,
                0,
                0,
                0,
                _SWP_FRAMECHANGED | _SWP_NOMOVE | _SWP_NOSIZE | _SWP_NOZORDER | _SWP_NOACTIVATE,
            )
            return True
        except Exception:
            self.uninstall()
            return False

    def uninstall(self) -> None:
        """Restore the original Win32 WndProc and detach from ``hwnd``."""
        if not _IS_WIN or not self._installed:
            self._installed = False
            self._wndproc_cb = None
            return
        try:
            if self.hwnd and self._orig_wndproc:
                user32 = ctypes.windll.user32
                set_wl = getattr(user32, "SetWindowLongPtrW", None) or user32.SetWindowLongW
                set_wl.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
                set_wl.restype = ctypes.c_ssize_t
                set_wl(wintypes.HWND(self.hwnd), _GWLP_WNDPROC, self._orig_wndproc)
        except Exception:
            pass
        self._installed = False
        self._orig_wndproc = 0
        self._wndproc_cb = None
        self.hwnd = 0

    def _frame_thickness(self, hwnd: int) -> tuple[int, int]:
        user32 = ctypes.windll.user32
        get_dpi = getattr(user32, "GetDpiForWindow", None)
        get_sm_dpi = getattr(user32, "GetSystemMetricsForDpi", None)
        if get_dpi is not None and get_sm_dpi is not None:
            try:
                dpi = int(get_dpi(wintypes.HWND(hwnd))) or 96
                pad = int(get_sm_dpi(_SM_CXPADDEDBORDER, dpi))
                fx = int(get_sm_dpi(_SM_CXSIZEFRAME, dpi)) + pad
                fy = int(get_sm_dpi(_SM_CYSIZEFRAME, dpi)) + pad
                return fx, fy
            except Exception:
                pass
        pad = int(user32.GetSystemMetrics(_SM_CXPADDEDBORDER))
        fx = int(user32.GetSystemMetrics(_SM_CXSIZEFRAME)) + pad
        fy = int(user32.GetSystemMetrics(_SM_CYSIZEFRAME)) + pad
        return fx, fy

    def _wndproc(self, hwnd: int, msg: int, wparam: int, lparam: int) -> int:
        user32 = ctypes.windll.user32
        orig = self._orig_wndproc
        try:
            if msg == _WM_NCDESTROY:
                self.uninstall()
                if orig:
                    return int(user32.CallWindowProcW(ctypes.c_void_p(orig), hwnd, msg, wparam, lparam))
                return 0

            if msg == _WM_NCCALCSIZE:
                if wparam and lparam:
                    if user32.IsZoomed(hwnd):
                        params = ctypes.cast(lparam, ctypes.POINTER(_NCCALCSIZE_PARAMS)).contents
                        fx, fy = self._frame_thickness(hwnd)
                        params.rgrc[0].left += fx
                        params.rgrc[0].right -= fx
                        params.rgrc[0].top += fy
                        params.rgrc[0].bottom -= fy
                return 0

            if msg == _WM_GETMINMAXINFO and lparam:
                ret = int(user32.CallWindowProcW(ctypes.c_void_p(orig), hwnd, msg, wparam, lparam)) if orig else 0
                mmi = ctypes.cast(lparam, ctypes.POINTER(_MINMAXINFO)).contents
                mmi.ptMinTrackSize.x = max(mmi.ptMinTrackSize.x, self.min_size[0])
                mmi.ptMinTrackSize.y = max(mmi.ptMinTrackSize.y, self.min_size[1])
                return ret

            if msg == _WM_NCHITTEST:
                sx = ctypes.c_short(lparam & 0xFFFF).value
                sy = ctypes.c_short((lparam >> 16) & 0xFFFF).value
                rc = wintypes.RECT()
                if user32.GetWindowRect(hwnd, ctypes.byref(rc)):
                    maximized = bool(user32.IsZoomed(hwnd))
                    if not maximized:
                        m = self.resize_margin
                        on_l = sx < rc.left + m
                        on_r = sx >= rc.right - m
                        on_t = sy < rc.top + m
                        on_b = sy >= rc.bottom - m
                        if on_t and on_l:
                            return _HTTOPLEFT
                        if on_t and on_r:
                            return _HTTOPRIGHT
                        if on_b and on_l:
                            return _HTBOTTOMLEFT
                        if on_b and on_r:
                            return _HTBOTTOMRIGHT
                        if on_l:
                            return _HTLEFT
                        if on_r:
                            return _HTRIGHT
                        if on_t:
                            return _HTTOP
                        if on_b:
                            return _HTBOTTOM

                    # Map screen coords to client coords (and viewport coords if DPI-scaled)
                    if self.caption_rects:
                        pt = wintypes.POINT(sx, sy)
                        if user32.ScreenToClient(hwnd, ctypes.byref(pt)):
                            cx, cy = float(pt.x), float(pt.y)
                            crc = wintypes.RECT()
                            vp_w, vp_h = self._vp_size
                            if vp_w > 0.0 and vp_h > 0.0 and user32.GetClientRect(hwnd, ctypes.byref(crc)):
                                cw = float(crc.right - crc.left)
                                ch = float(crc.bottom - crc.top)
                                if cw > 0.0 and ch > 0.0:
                                    cx = cx * (vp_w / cw)
                                    cy = cy * (vp_h / ch)
                            for x0, y0, x1, y1 in self.caption_rects:
                                if x0 <= cx <= x1 and y0 <= cy <= y1:
                                    return _HTCAPTION
                return _HTCLIENT
        except Exception:
            pass

        if orig:
            return int(user32.CallWindowProcW(ctypes.c_void_p(orig), hwnd, msg, wparam, lparam))
        return 0
