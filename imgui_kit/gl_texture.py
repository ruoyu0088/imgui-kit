"""Zero-dependency OpenGL 2D RGBA texture backed by Windows opengl32.dll.

Works without PyOpenGL and without Pillow:
- update_from_rgba(raw_bytes, width, height): direct raw RGBA8 upload
- update_from_file(path): decodes PNG/JPG/BMP via imgui-bundle's built-in stb_image
- update_from_pil(pil_img): duck-typed convenience helper for apps already using PIL

Also supports optional WebGL2 remote mirroring and pure-headless virtual textures
(activated automatically by ``DesktopApp`` when ``web_port`` is configured).
"""

from __future__ import annotations

import ctypes
import ctypes.util
import sys
from typing import Callable

from .win32 import decode_image_rgba


def _load_opengl_lib():
    if sys.platform == "win32":
        return ctypes.windll.opengl32
    if sys.platform == "darwin":
        return ctypes.CDLL("/System/Library/Frameworks/OpenGL.framework/OpenGL")
    lib_name = ctypes.util.find_library("GL") or "libGL.so.1"
    return ctypes.CDLL(lib_name)

_GL_TEXTURE_2D = 0x0DE1
_GL_RGBA = 0x1908
_GL_UNSIGNED_BYTE = 0x1401
_GL_TEXTURE_MIN_FILTER = 0x2801
_GL_TEXTURE_MAG_FILTER = 0x2800
_GL_TEXTURE_WRAP_S = 0x2802
_GL_TEXTURE_WRAP_T = 0x2803
_GL_LINEAR = 0x2601
_GL_NEAREST = 0x2600
_GL_CLAMP_TO_EDGE = 0x812F
_GL_UNPACK_ALIGNMENT = 0x0CF5

# High texture ID range reserved for headless virtual textures so they never
# collide with Dear ImGui's internal ImTextureData IDs (1, 2, ...).
_VIRTUAL_TEX_ID_BASE = 0x100000
_virtual_mode: bool = False
_cache_enabled: bool = False
_next_virtual_id: int = _VIRTUAL_TEX_ID_BASE
# tex_id -> (width, height, nearest, raw_rgba_bytes)
_cached_textures: dict[int, tuple[int, int, bool, bytes]] = {}
# observer(op: "create"|"destroy", tex_id, width, height, nearest, raw_bytes)
_texture_observer: Callable[[str, int, int, int, bool, bytes], None] | None = None


def configure_web_texture_bridge(
    *,
    virtual_mode: bool = False,
    cache_enabled: bool = False,
    observer: Callable[[str, int, int, int, bool, bytes], None] | None = None,
) -> None:
    """Configure optional virtual/mirrored texture tracking for WebGL2 remote rendering."""
    global _virtual_mode, _cache_enabled, _texture_observer, _next_virtual_id
    _virtual_mode = bool(virtual_mode)
    _cache_enabled = bool(cache_enabled or virtual_mode)
    _texture_observer = observer
    if not _cache_enabled:
        _cached_textures.clear()
    if not _virtual_mode:
        _next_virtual_id = _VIRTUAL_TEX_ID_BASE


def get_cached_textures() -> dict[int, tuple[int, int, bool, bytes]]:
    """Return a shallow snapshot of cached ``GLTexture`` RGBA payloads for newly connected Web clients."""
    return dict(_cached_textures)


class GLTexture:
    """Lightweight OpenGL 2D RGBA texture backed by ctypes.windll.opengl32.

    Automatically switches to a pure-memory virtual texture when ``DesktopApp``
    runs in headless ``web_only`` mode, and mirrors RGBA updates to WebGL2
    clients when ``web_port`` is active.
    """

    def __init__(self, nearest: bool = False):
        global _next_virtual_id
        self.nearest: bool = bool(nearest)
        self._is_virtual: bool = _virtual_mode
        self.width: int = 0
        self.height: int = 0

        if self._is_virtual:
            self._gl = None
            self.tex_id: int = _next_virtual_id
            _next_virtual_id += 1
            return

        self._gl = _load_opengl_lib()
        self._gl.glGenTextures.argtypes = [ctypes.c_int, ctypes.POINTER(ctypes.c_uint)]
        self._gl.glDeleteTextures.argtypes = [ctypes.c_int, ctypes.POINTER(ctypes.c_uint)]
        self._gl.glBindTexture.argtypes = [ctypes.c_uint, ctypes.c_uint]
        self._gl.glTexParameteri.argtypes = [ctypes.c_uint, ctypes.c_uint, ctypes.c_int]
        self._gl.glPixelStorei.argtypes = [ctypes.c_uint, ctypes.c_int]
        self._gl.glTexImage2D.argtypes = [
            ctypes.c_uint, ctypes.c_int, ctypes.c_int,
            ctypes.c_int, ctypes.c_int, ctypes.c_int,
            ctypes.c_uint, ctypes.c_uint, ctypes.c_void_p,
        ]
        self._gl.glTexSubImage2D.argtypes = [
            ctypes.c_uint, ctypes.c_int, ctypes.c_int, ctypes.c_int,
            ctypes.c_int, ctypes.c_int,
            ctypes.c_uint, ctypes.c_uint, ctypes.c_void_p,
        ]

        tex = ctypes.c_uint(0)
        self._gl.glGenTextures(1, ctypes.byref(tex))
        self.tex_id = int(tex.value)
        filt = _GL_NEAREST if self.nearest else _GL_LINEAR

        self._gl.glBindTexture(_GL_TEXTURE_2D, self.tex_id)
        self._gl.glTexParameteri(_GL_TEXTURE_2D, _GL_TEXTURE_MIN_FILTER, filt)
        self._gl.glTexParameteri(_GL_TEXTURE_2D, _GL_TEXTURE_MAG_FILTER, filt)
        self._gl.glTexParameteri(_GL_TEXTURE_2D, _GL_TEXTURE_WRAP_S, _GL_CLAMP_TO_EDGE)
        self._gl.glTexParameteri(_GL_TEXTURE_2D, _GL_TEXTURE_WRAP_T, _GL_CLAMP_TO_EDGE)

    def update_from_rgba(self, raw: bytes, width: int, height: int) -> None:
        """Upload tightly packed RGBA8 bytes."""
        if not self.tex_id or width <= 0 or height <= 0:
            return
        w, h = int(width), int(height)
        if not self._is_virtual and self._gl is not None:
            self._gl.glBindTexture(_GL_TEXTURE_2D, self.tex_id)
            self._gl.glPixelStorei(_GL_UNPACK_ALIGNMENT, 1)
            if w != self.width or h != self.height:
                self.width, self.height = w, h
                self._gl.glTexImage2D(
                    _GL_TEXTURE_2D, 0, _GL_RGBA, self.width, self.height, 0,
                    _GL_RGBA, _GL_UNSIGNED_BYTE, raw,
                )
            else:
                self._gl.glTexSubImage2D(
                    _GL_TEXTURE_2D, 0, 0, 0, self.width, self.height,
                    _GL_RGBA, _GL_UNSIGNED_BYTE, raw,
                )
        else:
            self.width, self.height = w, h

        if _cache_enabled:
            raw_bytes = raw if isinstance(raw, bytes) else bytes(raw)
            _cached_textures[self.tex_id] = (w, h, self.nearest, raw_bytes)
            if _texture_observer is not None:
                _texture_observer("create", self.tex_id, w, h, self.nearest, raw_bytes)

    def update_from_array(self, rgba_arr) -> None:
        """Upload a (H, W, 4) uint8 numpy RGBA array."""
        h, w = int(rgba_arr.shape[0]), int(rgba_arr.shape[1])
        self.update_from_rgba(rgba_arr.tobytes(), w, h)

    def update_from_file(self, path: str) -> bool:
        """Load PNG/JPG/BMP from disk via imgui-bundle's built-in stb_image (zero Pillow)."""
        arr = decode_image_rgba(path)
        if arr is None:
            return False
        self.update_from_array(arr)
        return True

    def update_from_pil(self, img) -> None:
        """Duck-typed convenience upload from a PIL.Image (no Pillow import required)."""
        rgba = img if getattr(img, "mode", None) == "RGBA" else img.convert("RGBA")
        w, h = rgba.size
        self.update_from_rgba(rgba.tobytes(), w, h)

    def destroy(self) -> None:
        """Release the underlying OpenGL or virtual texture handle."""
        if self.tex_id:
            tid = self.tex_id
            if not self._is_virtual and self._gl is not None:
                tex = ctypes.c_uint(tid)
                try:
                    self._gl.glDeleteTextures(1, ctypes.byref(tex))
                except Exception:
                    pass
            if _cache_enabled:
                _cached_textures.pop(tid, None)
                if _texture_observer is not None:
                    _texture_observer("destroy", tid, 0, 0, self.nearest, b"")
            self.tex_id = 0
            self.width = 0
            self.height = 0
