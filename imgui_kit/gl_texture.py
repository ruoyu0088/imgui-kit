"""Zero-dependency OpenGL 2D RGBA texture backed by Windows opengl32.dll.

Works without PyOpenGL and without Pillow:
- update_from_rgba(raw_bytes, width, height): direct raw RGBA8 upload
- update_from_file(path): decodes PNG/JPG/BMP via imgui-bundle's built-in stb_image
- update_from_pil(pil_img): duck-typed convenience helper for apps already using PIL
"""

from __future__ import annotations

import ctypes
from .win32 import decode_image_rgba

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


class GLTexture:
    """Lightweight OpenGL 2D RGBA texture backed by ctypes.windll.opengl32."""

    def __init__(self, nearest: bool = False):
        self._gl = ctypes.windll.opengl32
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
        self.tex_id: int = int(tex.value)
        self.width: int = 0
        self.height: int = 0
        filt = _GL_NEAREST if nearest else _GL_LINEAR

        self._gl.glBindTexture(_GL_TEXTURE_2D, self.tex_id)
        self._gl.glTexParameteri(_GL_TEXTURE_2D, _GL_TEXTURE_MIN_FILTER, filt)
        self._gl.glTexParameteri(_GL_TEXTURE_2D, _GL_TEXTURE_MAG_FILTER, filt)
        self._gl.glTexParameteri(_GL_TEXTURE_2D, _GL_TEXTURE_WRAP_S, _GL_CLAMP_TO_EDGE)
        self._gl.glTexParameteri(_GL_TEXTURE_2D, _GL_TEXTURE_WRAP_T, _GL_CLAMP_TO_EDGE)

    def update_from_rgba(self, raw: bytes, width: int, height: int) -> None:
        """Upload tightly packed RGBA8 bytes."""
        if not self.tex_id or width <= 0 or height <= 0:
            return
        self._gl.glBindTexture(_GL_TEXTURE_2D, self.tex_id)
        self._gl.glPixelStorei(_GL_UNPACK_ALIGNMENT, 1)
        if width != self.width or height != self.height:
            self.width, self.height = int(width), int(height)
            self._gl.glTexImage2D(
                _GL_TEXTURE_2D, 0, _GL_RGBA, self.width, self.height, 0,
                _GL_RGBA, _GL_UNSIGNED_BYTE, raw,
            )
        else:
            self._gl.glTexSubImage2D(
                _GL_TEXTURE_2D, 0, 0, 0, self.width, self.height,
                _GL_RGBA, _GL_UNSIGNED_BYTE, raw,
            )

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
        """Release the underlying OpenGL texture handle."""
        if self.tex_id:
            tex = ctypes.c_uint(self.tex_id)
            try:
                self._gl.glDeleteTextures(1, ctypes.byref(tex))
            except Exception:
                pass
            self.tex_id = 0
            self.width = 0
            self.height = 0
