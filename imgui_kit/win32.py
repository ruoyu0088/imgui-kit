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
import hashlib
import os
import re
import socket
import sys
import tempfile
import threading
from typing import Callable

_IS_WIN = sys.platform == "win32"

if _IS_WIN:
    from ctypes import wintypes
else:
    wintypes = None  # type: ignore[assignment]

_WM_SETICON = 0x0080
_ICON_SMALL = 0
_ICON_BIG = 1
_IMAGE_ICON = 1
_LR_LOADFROMFILE = 0x0010
_LR_DEFAULTSIZE = 0x0040
_SW_HIDE = 0
_SW_SHOW = 5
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


if _IS_WIN:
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

        gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
        gdi32.DeleteObject.restype = wintypes.BOOL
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


_GLFW_MAXIMIZED = 0x00020008
_glfw_lib_cache = None
_x11_lib_cache = None

_X11_EDGE_ACTIONS = {
    "tl": 0,  # _NET_WM_MOVERESIZE_SIZE_TOPLEFT
    "t": 1,   # _NET_WM_MOVERESIZE_SIZE_TOP
    "tr": 2,  # _NET_WM_MOVERESIZE_SIZE_TOPRIGHT
    "r": 3,   # _NET_WM_MOVERESIZE_SIZE_RIGHT
    "br": 4,  # _NET_WM_MOVERESIZE_SIZE_BOTTOMRIGHT
    "b": 5,   # _NET_WM_MOVERESIZE_SIZE_BOTTOM
    "bl": 6,  # _NET_WM_MOVERESIZE_SIZE_BOTTOMLEFT
    "l": 7,   # _NET_WM_MOVERESIZE_SIZE_LEFT
    "": 8,    # _NET_WM_MOVERESIZE_MOVE
}


class _XClientMessageEvent(ctypes.Structure):
    _fields_ = [
        ("type", ctypes.c_int),
        ("serial", ctypes.c_ulong),
        ("send_event", ctypes.c_int),
        ("display", ctypes.c_void_p),
        ("window", ctypes.c_ulong),
        ("message_type", ctypes.c_ulong),
        ("format", ctypes.c_int),
        ("data_l", ctypes.c_long * 5),
        ("_pad", ctypes.c_long * 16),
    ]


def _get_glfw_lib_and_win():
    global _glfw_lib_cache
    try:
        from imgui_bundle import _imgui_bundle, hello_imgui

        addr = int(hello_imgui.get_glfw_window_address() or 0)
        if not addr:
            return None, None
        if _glfw_lib_cache is None:
            _glfw_lib_cache = ctypes.CDLL(_imgui_bundle.__file__)
        return _glfw_lib_cache, ctypes.c_void_p(addr)
    except Exception:
        return None, None


def begin_x11_move_resize(edge: str = "") -> bool:
    """Ask the Linux X11 Window Manager to start native move (``edge=""``) or 8-way resize.

    Sends the standard EWMH ``_NET_WM_MOVERESIZE`` ClientMessage via ``libX11.so.6``
    and GLFW's ``glfwGetX11Display`` / ``glfwGetX11Window`` (zero external deps).
    """
    global _x11_lib_cache
    if _IS_WIN or not sys.platform.startswith("linux"):
        return False
    action = _X11_EDGE_ACTIONS.get(edge)
    if action is None:
        return False
    lib, win = _get_glfw_lib_and_win()
    if lib is None or win is None:
        return False
    if not (hasattr(lib, "glfwGetX11Display") and hasattr(lib, "glfwGetX11Window")):
        return False
    try:
        import ctypes.util

        if _x11_lib_cache is None:
            x11_name = ctypes.util.find_library("X11") or "libX11.so.6"
            _x11_lib_cache = ctypes.CDLL(x11_name)
        x11 = _x11_lib_cache

        lib.glfwGetX11Display.restype = ctypes.c_void_p
        lib.glfwGetX11Window.argtypes = [ctypes.c_void_p]
        lib.glfwGetX11Window.restype = ctypes.c_ulong

        display = lib.glfwGetX11Display()
        xwin = int(lib.glfwGetX11Window(win))
        if not display or not xwin:
            return False

        x11.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
        x11.XDefaultRootWindow.restype = ctypes.c_ulong
        x11.XInternAtom.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int]
        x11.XInternAtom.restype = ctypes.c_ulong
        x11.XQueryPointer.argtypes = [
            ctypes.c_void_p, ctypes.c_ulong,
            ctypes.POINTER(ctypes.c_ulong), ctypes.POINTER(ctypes.c_ulong),
            ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_int),
            ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_int),
            ctypes.POINTER(ctypes.c_uint),
        ]
        x11.XQueryPointer.restype = ctypes.c_int
        x11.XUngrabPointer.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
        x11.XSendEvent.argtypes = [
            ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_long, ctypes.c_void_p
        ]
        x11.XFlush.argtypes = [ctypes.c_void_p]

        root = x11.XDefaultRootWindow(display)
        atom = x11.XInternAtom(display, b"_NET_WM_MOVERESIZE", 0)
        if not root or not atom:
            return False

        r_ret, c_ret = ctypes.c_ulong(), ctypes.c_ulong()
        rx, ry, wx, wy = ctypes.c_int(), ctypes.c_int(), ctypes.c_int(), ctypes.c_int()
        mask = ctypes.c_uint()
        x11.XQueryPointer(
            display, root,
            ctypes.byref(r_ret), ctypes.byref(c_ret),
            ctypes.byref(rx), ctypes.byref(ry),
            ctypes.byref(wx), ctypes.byref(wy),
            ctypes.byref(mask),
        )

        # Release GLFW's implicit pointer grab so the WM can take over seamlessly
        x11.XUngrabPointer(display, 0)

        ev = _XClientMessageEvent()
        ev.type = 33  # ClientMessage
        ev.send_event = 1
        ev.display = display
        ev.window = xwin
        ev.message_type = atom
        ev.format = 32
        ev.data_l[0] = rx.value
        ev.data_l[1] = ry.value
        ev.data_l[2] = action
        ev.data_l[3] = 1  # Button1
        ev.data_l[4] = 1  # Normal application source

        # SubstructureRedirectMask | SubstructureNotifyMask = 0x00180000
        x11.XSendEvent(display, root, 0, 0x00180000, ctypes.byref(ev))
        x11.XFlush(display)
        return True
    except Exception:
        return False


def minimize_window(hwnd: int) -> None:
    """Minimize the native application window (Win32 HWND on Windows, GLFW on Linux/macOS)."""
    if _IS_WIN:
        if not hwnd:
            return
        try:
            ctypes.windll.user32.ShowWindow(wintypes.HWND(hwnd), _SW_MINIMIZE)
        except Exception:
            pass
        return
    lib, win = _get_glfw_lib_and_win()
    if lib is not None and win is not None and hasattr(lib, "glfwIconifyWindow"):
        try:
            lib.glfwIconifyWindow.argtypes = [ctypes.c_void_p]
            lib.glfwIconifyWindow(win)
        except Exception:
            pass


def hide_window(hwnd: int) -> None:
    """Hide the Win32 window ``hwnd`` (removes it from screen and taskbar).

    Synthesizes ``WM_KILLFOCUS`` before ``SW_HIDE`` so GLFW flushes its internal
    ``window->keys[]`` table — preventing held keys (e.g. Enter/Esc that triggered
    the hide) from getting stuck at ``GLFW_PRESS`` and turning the next press into
    ``GLFW_REPEAT`` (which Dear ImGui ignores).
    """
    if not _IS_WIN or not hwnd:
        return
    try:
        u32 = ctypes.windll.user32
        u32.SendMessageW(wintypes.HWND(hwnd), 0x0008, 0, 0)  # WM_KILLFOCUS
        u32.ShowWindow(wintypes.HWND(hwnd), _SW_HIDE)
    except Exception:
        pass


def restore_and_focus_window(hwnd: int) -> None:
    """Show, un-minimize if iconic, and bring ``hwnd`` to the foreground."""
    if not _IS_WIN or not hwnd:
        return
    try:
        user32 = ctypes.windll.user32
        h = wintypes.HWND(hwnd)
        if user32.IsIconic(h):
            user32.ShowWindow(h, _SW_RESTORE)
        else:
            user32.ShowWindow(h, _SW_SHOW)
        user32.BringWindowToTop(h)
        if user32.SetForegroundWindow(h):
            return
        # Fallback: briefly attach to foreground thread's input queue to bypass focus lock
        fg = user32.GetForegroundWindow()
        if fg and int(fg) != int(hwnd):
            fg_tid = user32.GetWindowThreadProcessId(fg, None)
            my_tid = ctypes.windll.kernel32.GetCurrentThreadId()
            if fg_tid and my_tid and fg_tid != my_tid:
                if user32.AttachThreadInput(my_tid, fg_tid, True):
                    try:
                        user32.BringWindowToTop(h)
                        user32.SetForegroundWindow(h)
                    finally:
                        user32.AttachThreadInput(my_tid, fg_tid, False)
    except Exception:
        pass


def is_window_maximized(hwnd: int) -> bool:
    """Return ``True`` if the native application window is currently maximized."""
    if _IS_WIN:
        if not hwnd:
            return False
        try:
            return bool(ctypes.windll.user32.IsZoomed(wintypes.HWND(hwnd)))
        except Exception:
            return False
    lib, win = _get_glfw_lib_and_win()
    if lib is not None and win is not None and hasattr(lib, "glfwGetWindowAttrib"):
        try:
            lib.glfwGetWindowAttrib.argtypes = [ctypes.c_void_p, ctypes.c_int]
            lib.glfwGetWindowAttrib.restype = ctypes.c_int
            return bool(lib.glfwGetWindowAttrib(win, _GLFW_MAXIMIZED))
        except Exception:
            return False
    return False


def toggle_maximize_window(hwnd: int) -> None:
    """Toggle the native application window between maximized and restored states."""
    if _IS_WIN:
        if not hwnd:
            return
        try:
            user32 = ctypes.windll.user32
            cmd = _SW_RESTORE if user32.IsZoomed(wintypes.HWND(hwnd)) else _SW_MAXIMIZE
            user32.ShowWindow(wintypes.HWND(hwnd), cmd)
        except Exception:
            pass
        return
    lib, win = _get_glfw_lib_and_win()
    if lib is not None and win is not None:
        try:
            if is_window_maximized(0):
                if hasattr(lib, "glfwRestoreWindow"):
                    lib.glfwRestoreWindow.argtypes = [ctypes.c_void_p]
                    lib.glfwRestoreWindow(win)
            else:
                if hasattr(lib, "glfwMaximizeWindow"):
                    lib.glfwMaximizeWindow.argtypes = [ctypes.c_void_p]
                    lib.glfwMaximizeWindow(win)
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
_WM_SYSCOMMAND = 0x0112
_SC_MINIMIZE = 0xF020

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


if _IS_WIN:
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
        self._message_handlers: dict[int, Callable[[int, int, int], int | None]] = {}
        self._on_minimize: Callable[[], bool] | None = None

    def set_message_handler(self, msg: int, handler: Callable[[int, int, int], int | None] | None) -> None:
        """Register or remove a custom Win32 message callback ``(hwnd, wparam, lparam) -> result | None``."""
        if not msg:
            return
        if handler is None:
            self._message_handlers.pop(int(msg), None)
        else:
            self._message_handlers[int(msg)] = handler

    def set_on_minimize(self, callback: Callable[[], bool] | None) -> None:
        """Register an ``SC_MINIMIZE`` interceptor returning ``True`` if minimize was handled (e.g. hide to tray)."""
        self._on_minimize = callback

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

            handler = self._message_handlers.get(int(msg))
            if handler is not None:
                handled_ret = handler(int(hwnd), int(wparam), int(lparam))
                if handled_ret is not None:
                    return int(handled_ret)

            if msg == _WM_SYSCOMMAND and (int(wparam) & 0xFFF0) == _SC_MINIMIZE:
                if self._on_minimize is not None and self._on_minimize():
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


# ---------------------------------------------------------------------------
# Single-Instance Guard (Win32 Named Mutex + Registered Broadcast Message)
# ---------------------------------------------------------------------------
_ERROR_ALREADY_EXISTS = 183
_SYNCHRONIZE = 0x00100000
_HWND_BROADCAST = 0xFFFF
_ASFW_ANY = -1


def _sanitize_win32_id(app_id: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", (app_id or "imgui_kit").strip())[:48]
    digest = hashlib.sha256((app_id or "imgui_kit").encode("utf-8")).hexdigest()[:12]
    return f"{cleaned}_{digest}"


def register_window_message(name: str) -> int:
    """Register a system-wide unique Win32 window message ID for cross-process IPC."""
    if not _IS_WIN or not name:
        return 0
    try:
        user32 = ctypes.windll.user32
        user32.RegisterWindowMessageW.argtypes = [wintypes.LPCWSTR]
        user32.RegisterWindowMessageW.restype = wintypes.UINT
        return int(user32.RegisterWindowMessageW(name) or 0)
    except Exception:
        return 0


class SingleInstanceGuard:
    """Ensure only one instance of an ``app_id`` runs per user session.

    - Windows: Win32 ``Local\\`` named mutex + registered broadcast message.
    - Linux/POSIX: ``fcntl.flock`` lock file + Unix domain socket wake signal.
    """

    def __init__(self, app_id: str) -> None:
        self.app_id: str = app_id
        safe = _sanitize_win32_id(app_id)
        self.mutex_name: str = f"Local\\imgui_kit.single.{safe}"
        self.message_name: str = f"imgui_kit.activate.{safe}"
        self.activate_message_id: int = register_window_message(self.message_name)
        self._mutex_handle: int = 0
        self._acquired: bool = False
        # POSIX lock + wake socket
        uid = getattr(os, "getuid", lambda: 0)()
        base_dir = tempfile.gettempdir()
        self._posix_lock_path: str = os.path.join(base_dir, f"imgui_kit.single.{uid}.{safe}.lock")
        self._posix_sock_path: str = os.path.join(base_dir, f"imgui_kit.single.{uid}.{safe}.sock")
        self._posix_lock_fd: int | None = None
        self._posix_sock: socket.socket | None = None
        self._posix_stop: threading.Event = threading.Event()
        self._posix_thread: threading.Thread | None = None
        self._on_activate: Callable[[], None] | None = None

    @property
    def is_primary(self) -> bool:
        """Return ``True`` if this process currently holds the single-instance lock."""
        if _IS_WIN:
            return self._acquired and bool(self._mutex_handle)
        return self._acquired and self._posix_lock_fd is not None

    def set_on_activate(self, callback: Callable[[], None] | None) -> None:
        """Register a callback invoked when a second instance signals wake-up (POSIX)."""
        self._on_activate = callback

    def _start_posix_listener(self) -> None:
        if not hasattr(socket, "AF_UNIX") or self._posix_sock is not None:
            return
        try:
            if os.path.exists(self._posix_sock_path):
                os.unlink(self._posix_sock_path)
            srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            srv.bind(self._posix_sock_path)
            srv.listen(4)
            srv.settimeout(0.25)
            self._posix_sock = srv
            self._posix_stop.clear()

            def _serve() -> None:
                while not self._posix_stop.is_set():
                    try:
                        conn, _ = srv.accept()
                    except socket.timeout:
                        continue
                    except OSError:
                        break
                    try:
                        conn.recv(64)
                    except Exception:
                        pass
                    finally:
                        try:
                            conn.close()
                        except Exception:
                            pass
                    cb = self._on_activate
                    if cb is not None:
                        try:
                            cb()
                        except Exception:
                            pass

            self._posix_thread = threading.Thread(target=_serve, daemon=True)
            self._posix_thread.start()
        except Exception:
            pass

    def acquire(self) -> bool:
        """Attempt to acquire the single-instance lock.

        Returns ``True`` if this is the primary instance, and ``False`` if
        another instance of the same ``app_id`` is already running.
        """
        if not _IS_WIN:
            if self._acquired and self._posix_lock_fd is not None:
                return True
            try:
                import fcntl

                fd = os.open(self._posix_lock_path, os.O_CREAT | os.O_RDWR, 0o600)
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except OSError:
                    os.close(fd)
                    self._acquired = False
                    return False
                self._posix_lock_fd = fd
                self._acquired = True
                self._start_posix_listener()
                return True
            except Exception:
                self._acquired = True
                return True

        if self._acquired and self._mutex_handle:
            return True
        try:
            k32 = ctypes.WinDLL("kernel32", use_last_error=True)
            k32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
            k32.CreateMutexW.restype = wintypes.HANDLE
            k32.CloseHandle.argtypes = [wintypes.HANDLE]
            k32.CloseHandle.restype = wintypes.BOOL

            handle = k32.CreateMutexW(None, False, self.mutex_name)
            err = ctypes.get_last_error()
            if not handle:
                return True
            if err == _ERROR_ALREADY_EXISTS:
                k32.CloseHandle(handle)
                self._mutex_handle = 0
                self._acquired = False
                return False
            self._mutex_handle = int(handle)
            self._acquired = True
            return True
        except Exception:
            self._acquired = True
            return True

    def notify_existing(self, window_title: str = "") -> bool:
        """Signal the already-running instance to restore and focus its window."""
        if not _IS_WIN:
            if not hasattr(socket, "AF_UNIX") or not os.path.exists(self._posix_sock_path):
                return False
            try:
                with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as cli:
                    cli.settimeout(0.5)
                    cli.connect(self._posix_sock_path)
                    cli.sendall(b"ACTIVATE")
                return True
            except Exception:
                return False
        if not self.activate_message_id:
            return False
        try:
            user32 = ctypes.windll.user32
            user32.AllowSetForegroundWindow.argtypes = [wintypes.DWORD]
            user32.AllowSetForegroundWindow.restype = wintypes.BOOL
            user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
            user32.PostMessageW.restype = wintypes.BOOL

            # Permit the primary process to bring itself to the foreground
            user32.AllowSetForegroundWindow(wintypes.DWORD(_ASFW_ANY & 0xFFFFFFFF))
            ok = bool(user32.PostMessageW(wintypes.HWND(_HWND_BROADCAST), self.activate_message_id, 0, 0))

            # Direct fallback if window_title matches (FindWindowW also finds hidden windows)
            if window_title:
                user32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
                user32.FindWindowW.restype = wintypes.HWND
                hwnd = user32.FindWindowW(None, window_title)
                if hwnd:
                    user32.PostMessageW(hwnd, self.activate_message_id, 0, 0)
                    ok = True
            return ok
        except Exception:
            return False

    def release(self) -> None:
        """Release the single-instance lock (Win32 mutex or POSIX flock + socket)."""
        if not _IS_WIN:
            self._posix_stop.set()
            if self._posix_sock is not None:
                try:
                    self._posix_sock.close()
                except Exception:
                    pass
                self._posix_sock = None
            if os.path.exists(self._posix_sock_path):
                try:
                    os.unlink(self._posix_sock_path)
                except OSError:
                    pass
            if self._posix_lock_fd is not None:
                try:
                    import fcntl

                    fcntl.flock(self._posix_lock_fd, fcntl.LOCK_UN)
                except Exception:
                    pass
                try:
                    os.close(self._posix_lock_fd)
                except OSError:
                    pass
                self._posix_lock_fd = None
            self._acquired = False
            return
        if self._mutex_handle:
            try:
                k32 = ctypes.windll.kernel32
                k32.CloseHandle.argtypes = [wintypes.HANDLE]
                k32.CloseHandle.restype = wintypes.BOOL
                k32.CloseHandle(wintypes.HANDLE(self._mutex_handle))
            except Exception:
                pass
            self._mutex_handle = 0
        self._acquired = False


def activate_existing_instance(app_id: str, window_title: str = "") -> bool:
    """Probe whether an instance of ``app_id`` is already running and wake it without holding a lock.

    - Windows: read-only ``OpenMutexW`` probe + broadcast wake message.
    - Linux/POSIX: connects to the existing Unix domain wake socket if present.

    Returns ``True`` if an existing instance was detected and signaled to
    restore/focus, or ``False`` if no running instance was found.
    """
    if not app_id:
        return False
    guard = SingleInstanceGuard(app_id)
    if not _IS_WIN:
        return guard.notify_existing(window_title=window_title)
    try:
        k32 = ctypes.windll.kernel32
        k32.OpenMutexW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
        k32.OpenMutexW.restype = wintypes.HANDLE
        k32.CloseHandle.argtypes = [wintypes.HANDLE]
        k32.CloseHandle.restype = wintypes.BOOL

        handle = k32.OpenMutexW(_SYNCHRONIZE, False, guard.mutex_name)
        if not handle:
            return False
        k32.CloseHandle(handle)
        guard.notify_existing(window_title=window_title)
        return True
    except Exception:
        return False


# ---------------------------------------------------------------------------
# Native Win32 System Tray Icon (Shell_NotifyIconW + Native Popup Menu)
# ---------------------------------------------------------------------------
WM_TRAYICON = 0x8000 + 0x42  # WM_APP + 0x42

_NIM_ADD = 0x00000000
_NIM_MODIFY = 0x00000001
_NIM_DELETE = 0x00000002

_NIF_MESSAGE = 0x00000001
_NIF_ICON = 0x00000002
_NIF_TIP = 0x00000004

_WM_NULL = 0x0000
_WM_CONTEXTMENU = 0x007B
_WM_LBUTTONUP = 0x0202
_WM_LBUTTONDBLCLK = 0x0203
_WM_RBUTTONUP = 0x0205

_MF_STRING = 0x00000000
_MF_SEPARATOR = 0x00000800
_TPM_LEFTALIGN = 0x0000
_TPM_RIGHTBUTTON = 0x0002
_TPM_NONOTIFY = 0x0080
_TPM_RETURNCMD = 0x0100
_IDI_APPLICATION = 32512


if _IS_WIN:
    class _NOTIFYICONDATAW(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.DWORD),
            ("hWnd", wintypes.HWND),
            ("uID", wintypes.UINT),
            ("uFlags", wintypes.UINT),
            ("uCallbackMessage", wintypes.UINT),
            ("hIcon", wintypes.HICON),
            ("szTip", wintypes.WCHAR * 128),
            ("dwState", wintypes.DWORD),
            ("dwStateMask", wintypes.DWORD),
            ("szInfo", wintypes.WCHAR * 256),
            ("uTimeoutOrVersion", wintypes.UINT),
            ("szInfoTitle", wintypes.WCHAR * 64),
            ("dwInfoFlags", wintypes.DWORD),
            ("guidItem", ctypes.c_byte * 16),
            ("hBalloonIcon", wintypes.HICON),
        ]


def _make_default_tray_hicon() -> int:
    """Generate a crisp 32x32 fallback HICON (rounded indigo badge) with zero external deps."""
    if not _IS_WIN:
        return 0
    try:
        w, h = 32, 32
        bgra = bytearray(w * h * 4)
        for y in range(h):
            for x in range(w):
                # Rounded square mask (radius 7)
                dx = max(0, 7 - x, x - (w - 8))
                dy = max(0, 7 - y, y - (h - 8))
                dist2 = dx * dx + dy * dy
                idx = (y * w + x) * 4
                if dist2 <= 49:
                    # Subtle top-left to bottom-right indigo/blue gradient
                    t = (x + y) / float(w + h - 2)
                    r = int(59 + (124 - 59) * t)
                    g = int(130 + (58 - 130) * t)
                    b = int(246 + (237 - 246) * t)
                    a = 255
                    # White centered glyph ("I" + dot) for legibility at 16x16
                    in_bar = (13 <= x <= 18) and (13 <= y <= 24)
                    in_dot = (13 <= x <= 18) and (7 <= y <= 10)
                    if in_bar or in_dot:
                        r, g, b = 255, 255, 255
                    bgra[idx] = b
                    bgra[idx + 1] = g
                    bgra[idx + 2] = r
                    bgra[idx + 3] = a

        gdi32 = ctypes.windll.gdi32
        user32 = ctypes.windll.user32

        bmi = _BITMAPINFO()
        bmi.bmiHeader.biSize = ctypes.sizeof(_BITMAPINFOHEADER)
        bmi.bmiHeader.biWidth = w
        bmi.bmiHeader.biHeight = -h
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
        ctypes.memmove(bits_ptr.value, bytes(bgra), len(bgra))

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

        gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
        gdi32.DeleteObject.restype = wintypes.BOOL
        gdi32.DeleteObject(hbm_color)
        if hbm_mask:
            gdi32.DeleteObject(hbm_mask)
        return int(hicon or 0)
    except Exception:
        return 0


class SystemTrayIcon:
    """Zero-dependency native Win32 notification-area (system tray) icon."""

    def __init__(
        self,
        *,
        tooltip: str = "",
        tooltip_text: str = "imgui-kit",
        on_restore: Callable[[], None] | None = None,
        on_exit: Callable[[], None] | None = None,
        menu_items_provider: Callable[[], list[tuple[str, Callable[[], None]]]] | None = None,
        labels_provider: Callable[[], tuple[str, str]] | None = None,
    ) -> None:
        self.tooltip_text: str = (tooltip or tooltip_text)[:127]
        self._on_restore = on_restore
        self._on_exit = on_exit
        self._menu_items_provider = menu_items_provider
        self._labels_provider = labels_provider
        self._hwnd: int = 0
        self._uid: int = 1
        self._hicon: int = 0
        self._owns_hicon: bool = False
        self._added: bool = False
        self._taskbar_created_msg: int = register_window_message("TaskbarCreated")

    @property
    def active(self) -> bool:
        """Return ``True`` if the tray icon is currently registered with Explorer."""
        return self._added and bool(self._hwnd)

    @property
    def taskbar_created_msg(self) -> int:
        """Win32 ``TaskbarCreated`` message ID used to re-add the icon if Explorer restarts."""
        return self._taskbar_created_msg

    def _resolve_hicon(self, hicon: int) -> int:
        if hicon:
            return int(hicon)
        if self._hicon:
            return self._hicon
        generated = _make_default_tray_hicon()
        if generated:
            self._hicon = generated
            self._owns_hicon = True
            return generated
        try:
            user32 = ctypes.windll.user32
            user32.LoadIconW.argtypes = [wintypes.HINSTANCE, wintypes.LPCWSTR]
            user32.LoadIconW.restype = wintypes.HICON
            return int(user32.LoadIconW(None, ctypes.cast(ctypes.c_void_p(_IDI_APPLICATION), wintypes.LPCWSTR)) or 0)
        except Exception:
            return 0

    def _make_nid(self, hicon: int) -> _NOTIFYICONDATAW:
        nid = _NOTIFYICONDATAW()
        nid.cbSize = ctypes.sizeof(_NOTIFYICONDATAW)
        nid.hWnd = wintypes.HWND(self._hwnd)
        nid.uID = self._uid
        nid.uFlags = _NIF_MESSAGE | _NIF_ICON | _NIF_TIP
        nid.uCallbackMessage = WM_TRAYICON
        nid.hIcon = wintypes.HICON(hicon)
        nid.szTip = self.tooltip_text[:127]
        return nid

    def install(
        self,
        hwnd: int,
        hicon: int = 0,
        tooltip_text: str | None = None,
        *,
        tooltip: str | None = None,
    ) -> bool:
        """Register (or update) the tray icon attached to ``hwnd``."""
        if not _IS_WIN or not hwnd:
            return False
        eff_tip = tooltip if tooltip is not None else tooltip_text
        if eff_tip is not None:
            self.tooltip_text = eff_tip[:127]
        self._hwnd = int(hwnd)
        resolved = self._resolve_hicon(hicon)
        if hicon and self._owns_hicon and self._hicon and self._hicon != hicon:
            destroy_icons([self._hicon])
            self._owns_hicon = False
        self._hicon = resolved
        try:
            shell32 = ctypes.windll.shell32
            shell32.Shell_NotifyIconW.argtypes = [wintypes.DWORD, ctypes.POINTER(_NOTIFYICONDATAW)]
            shell32.Shell_NotifyIconW.restype = wintypes.BOOL
            nid = self._make_nid(resolved)
            op = _NIM_MODIFY if self._added else _NIM_ADD
            ok = bool(shell32.Shell_NotifyIconW(op, ctypes.byref(nid)))
            if not ok and op == _NIM_MODIFY:
                ok = bool(shell32.Shell_NotifyIconW(_NIM_ADD, ctypes.byref(nid)))
            self._added = ok
            return ok
        except Exception:
            return False

    def set_tooltip(self, text: str) -> None:
        """Update the hover tooltip text of the tray icon."""
        self.tooltip_text = (text or "")[:127]
        if self._added and self._hwnd:
            self.install(self._hwnd, self._hicon, self.tooltip_text)

    def handle_taskbar_created(self, _hwnd: int, _wparam: int, _lparam: int) -> int | None:
        """Re-register the tray icon if Windows Explorer restarts."""
        if self._added and self._hwnd:
            self._added = False
            self.install(self._hwnd, self._hicon, self.tooltip_text)
        return None

    def handle_tray_message(self, hwnd: int, _wparam: int, lparam: int) -> int | None:
        """Win32 message handler for ``WM_TRAYICON``."""
        ev = int(lparam) & 0xFFFF
        if ev in (_WM_LBUTTONUP, _WM_LBUTTONDBLCLK):
            if self._on_restore is not None:
                self._on_restore()
            return 0
        if ev in (_WM_RBUTTONUP, _WM_CONTEXTMENU):
            self._show_context_menu(hwnd)
            return 0
        return None

    def _show_context_menu(self, hwnd: int) -> None:
        if not _IS_WIN or not hwnd:
            return
        try:
            user32 = ctypes.windll.user32
            user32.CreatePopupMenu.restype = wintypes.HMENU
            user32.AppendMenuW.argtypes = [wintypes.HMENU, wintypes.UINT, ctypes.c_size_t, wintypes.LPCWSTR]
            user32.AppendMenuW.restype = wintypes.BOOL
            user32.TrackPopupMenu.argtypes = [
                wintypes.HMENU, wintypes.UINT, ctypes.c_int, ctypes.c_int,
                ctypes.c_int, wintypes.HWND, ctypes.c_void_p,
            ]
            user32.TrackPopupMenu.restype = wintypes.BOOL
            user32.DestroyMenu.argtypes = [wintypes.HMENU]
            user32.DestroyMenu.restype = wintypes.BOOL
            user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
            user32.PostMessageW.restype = wintypes.BOOL

            hmenu = user32.CreatePopupMenu()
            if not hmenu:
                return

            from .i18n import t

            show_lbl, exit_lbl = (t("common.show_window"), t("common.exit"))
            if self._labels_provider is not None:
                try:
                    show_lbl, exit_lbl = self._labels_provider()
                except Exception:
                    pass

            actions: dict[int, Callable[[], None]] = {}
            cmd_id = 1001

            user32.AppendMenuW(hmenu, _MF_STRING, cmd_id, show_lbl)
            if self._on_restore is not None:
                actions[cmd_id] = self._on_restore
            cmd_id += 1

            custom_items: list[tuple[str, Callable[[], None]]] = []
            if self._menu_items_provider is not None:
                try:
                    custom_items = list(self._menu_items_provider() or [])
                except Exception:
                    custom_items = []

            if custom_items:
                user32.AppendMenuW(hmenu, _MF_SEPARATOR, 0, None)
                for lbl, cb in custom_items:
                    if lbl == "-":
                        user32.AppendMenuW(hmenu, _MF_SEPARATOR, 0, None)
                    else:
                        user32.AppendMenuW(hmenu, _MF_STRING, cmd_id, str(lbl))
                        if cb is not None:
                            actions[cmd_id] = cb
                        cmd_id += 1

            user32.AppendMenuW(hmenu, _MF_SEPARATOR, 0, None)
            user32.AppendMenuW(hmenu, _MF_STRING, cmd_id, exit_lbl)
            if self._on_exit is not None:
                actions[cmd_id] = self._on_exit

            pt = wintypes.POINT()
            user32.GetCursorPos(ctypes.byref(pt))
            user32.SetForegroundWindow(wintypes.HWND(hwnd))
            selected = int(
                user32.TrackPopupMenu(
                    hmenu,
                    _TPM_LEFTALIGN | _TPM_RIGHTBUTTON | _TPM_RETURNCMD | _TPM_NONOTIFY,
                    pt.x,
                    pt.y,
                    0,
                    wintypes.HWND(hwnd),
                    None,
                )
            )
            user32.PostMessageW(wintypes.HWND(hwnd), _WM_NULL, 0, 0)
            user32.DestroyMenu(hmenu)

            cb = actions.get(selected)
            if cb is not None:
                cb()
        except Exception:
            pass

    def destroy(self) -> None:
        """Remove the tray icon from Windows Explorer and release any generated HICON."""
        if _IS_WIN and self._added and self._hwnd:
            try:
                shell32 = ctypes.windll.shell32
                shell32.Shell_NotifyIconW.argtypes = [wintypes.DWORD, ctypes.POINTER(_NOTIFYICONDATAW)]
                shell32.Shell_NotifyIconW.restype = wintypes.BOOL
                nid = _NOTIFYICONDATAW()
                nid.cbSize = ctypes.sizeof(_NOTIFYICONDATAW)
                nid.hWnd = wintypes.HWND(self._hwnd)
                nid.uID = self._uid
                shell32.Shell_NotifyIconW(_NIM_DELETE, ctypes.byref(nid))
            except Exception:
                pass
        self._added = False
        if self._owns_hicon and self._hicon:
            destroy_icons([self._hicon])
            self._hicon = 0
            self._owns_hicon = False
        self._hwnd = 0


# ---------------------------------------------------------------------------
# Floating / overlay / sidebar / IME Win32 utilities (safe no-ops off Windows)
# ---------------------------------------------------------------------------
_GWL_EXSTYLE_EXT = -20
_WS_EX_TOPMOST_EXT = 0x00000008
_WS_EX_TOOLWINDOW_EXT = 0x00000080
_WS_EX_APPWINDOW_EXT = 0x00040000
_HWND_TOPMOST_EXT = -1
_HWND_NOTOPMOST_EXT = -2
_SWP_NOMOVE_EXT = 0x0002
_SWP_FRAMECHANGED_EXT = 0x0020
_MONITOR_DEFAULTTONEAREST_EXT = 2
_IACE_DEFAULT = 0x0010

if _IS_WIN:
    class _MONITORINFO_EXT(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.DWORD),
            ("rcMonitor", wintypes.RECT),
            ("rcWork", wintypes.RECT),
            ("dwFlags", wintypes.DWORD),
        ]


def set_toolwindow_style(hwnd: int, *, toolwindow: bool = True, topmost: bool = False) -> None:
    """Toggle ``WS_EX_TOOLWINDOW`` (clearing ``WS_EX_APPWINDOW``) and ``WS_EX_TOPMOST``.

    Useful for floating launchers, docked sidebars, and tool overlays so taskbar
    entries and tiling window managers (such as Astur) do not capture the window.
    Safe no-op on non-Windows platforms.
    """
    if not _IS_WIN or not hwnd:
        return
    try:
        user32 = ctypes.windll.user32
        user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
        user32.GetWindowLongW.restype = ctypes.c_long
        user32.SetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_long]
        user32.SetWindowLongW.restype = ctypes.c_long
        user32.SetWindowPos.argtypes = [
            wintypes.HWND,
            wintypes.HWND,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            wintypes.UINT,
        ]
        ex = int(user32.GetWindowLongW(hwnd, _GWL_EXSTYLE_EXT))
        if toolwindow:
            new_ex = (ex | _WS_EX_TOOLWINDOW_EXT) & ~_WS_EX_APPWINDOW_EXT
        else:
            new_ex = (ex & ~_WS_EX_TOOLWINDOW_EXT) | _WS_EX_APPWINDOW_EXT
        if topmost:
            new_ex |= _WS_EX_TOPMOST_EXT
        else:
            new_ex &= ~_WS_EX_TOPMOST_EXT
        if new_ex != ex:
            user32.SetWindowLongW(hwnd, _GWL_EXSTYLE_EXT, new_ex)
        user32.SetWindowPos(
            hwnd,
            wintypes.HWND(_HWND_TOPMOST_EXT if topmost else _HWND_NOTOPMOST_EXT),
            0,
            0,
            0,
            0,
            _SWP_NOMOVE_EXT | _SWP_NOSIZE | _SWP_NOACTIVATE | _SWP_FRAMECHANGED_EXT,
        )
    except Exception:
        pass


def get_active_monitor_work_rect() -> tuple[int, int, int, int]:
    """Return ``(left, top, width, height)`` of the work area on the monitor containing the cursor.

    Falls back to ``(0, 0, 1920, 1080)`` on non-Windows platforms or if the query fails.
    """
    if not _IS_WIN:
        return (0, 0, 1920, 1080)
    try:
        user32 = ctypes.windll.user32
        user32.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
        user32.MonitorFromPoint.argtypes = [wintypes.POINT, wintypes.DWORD]
        user32.MonitorFromPoint.restype = wintypes.HMONITOR
        user32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(_MONITORINFO_EXT)]
        pt = wintypes.POINT()
        user32.GetCursorPos(ctypes.byref(pt))
        hmon = user32.MonitorFromPoint(pt, _MONITOR_DEFAULTTONEAREST_EXT)
        if hmon:
            mi = _MONITORINFO_EXT()
            mi.cbSize = ctypes.sizeof(_MONITORINFO_EXT)
            if user32.GetMonitorInfoW(hmon, ctypes.byref(mi)):
                r = mi.rcWork
                return (int(r.left), int(r.top), int(r.right - r.left), int(r.bottom - r.top))
    except Exception:
        pass
    return (0, 0, 1920, 1080)


def force_focus_window(hwnd: int) -> None:
    """Reliably bring ``hwnd`` to foreground and assign keyboard focus on Windows.

    Uses ``AttachThreadInput`` + ``BringWindowToTop`` + ``SetForegroundWindow`` +
    ``SetActiveWindow`` + ``SetFocus``, with a ``SwitchToThisWindow`` fallback.
    Safe no-op on non-Windows platforms.
    """
    if not _IS_WIN or not hwnd:
        return
    try:
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        user32.GetForegroundWindow.restype = wintypes.HWND
        user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
        user32.GetWindowThreadProcessId.restype = wintypes.DWORD
        user32.AttachThreadInput.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]
        user32.BringWindowToTop.argtypes = [wintypes.HWND]
        user32.SetForegroundWindow.argtypes = [wintypes.HWND]
        user32.SetActiveWindow.argtypes = [wintypes.HWND]
        user32.SetFocus.argtypes = [wintypes.HWND]
        user32.SwitchToThisWindow.argtypes = [wintypes.HWND, wintypes.BOOL]
        kernel32.GetCurrentThreadId.restype = wintypes.DWORD

        fg = int(user32.GetForegroundWindow() or 0)
        cur_tid = int(kernel32.GetCurrentThreadId())
        fg_tid = int(user32.GetWindowThreadProcessId(fg, None)) if fg else 0
        attached = False
        if fg_tid and fg_tid != cur_tid:
            attached = bool(user32.AttachThreadInput(fg_tid, cur_tid, True))
        try:
            user32.BringWindowToTop(hwnd)
            user32.SetForegroundWindow(hwnd)
            user32.SetActiveWindow(hwnd)
            user32.SetFocus(hwnd)
        finally:
            if attached:
                user32.AttachThreadInput(fg_tid, cur_tid, False)
        if int(user32.GetForegroundWindow() or 0) != hwnd:
            try:
                user32.SwitchToThisWindow(hwnd, True)
                user32.SetForegroundWindow(hwnd)
                user32.SetFocus(hwnd)
            except Exception:
                pass
    except Exception:
        pass


def set_window_ime_enabled(hwnd: int, enabled: bool) -> None:
    """Safely enable or disable IME on ``hwnd`` via ``ImmAssociateContextEx``.

    Passing ``enabled=False`` detaches the IME context (``flags=0``) so direct
    English ``WM_CHAR`` events are delivered without freezing TSF input on Win11.
    Passing ``enabled=True`` re-attaches via ``IACE_DEFAULT``. Safe no-op off Windows.
    """
    if not _IS_WIN or not hwnd:
        return
    try:
        imm32 = ctypes.windll.imm32
        imm32.ImmAssociateContextEx.argtypes = [wintypes.HWND, wintypes.HANDLE, wintypes.DWORD]
        imm32.ImmAssociateContextEx.restype = wintypes.BOOL
        imm32.ImmAssociateContextEx(hwnd, 0, _IACE_DEFAULT if enabled else 0)
    except Exception:
        pass


if __name__ == "__main__":
    import argparse

    _parser = argparse.ArgumentParser(
        description="Lightweight Win32 single-instance wake helper (runs without importing imgui_kit/__init__.py)."
    )
    _parser.add_argument("--activate", required=True, metavar="APP_ID", help="Target DesktopApp app_id to probe and wake")
    _parser.add_argument("--title", default="", help="Optional OS window_title fallback for FindWindowW")
    _args = _parser.parse_args()
    raise SystemExit(0 if activate_existing_instance(_args.activate, window_title=_args.title) else 1)
