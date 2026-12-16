"""Hidden-window visual screenshot testing utility (zero Pillow dependency)."""

from __future__ import annotations

import os
import struct
import zlib
from typing import Callable

from imgui_bundle import hello_imgui


def save_rgba_png(path: str, img_array) -> str:
    """Save an (H, W, 3) or (H, W, 4) uint8 numpy array to a PNG file using stdlib zlib."""
    h, w = int(img_array.shape[0]), int(img_array.shape[1])
    channels = int(img_array.shape[2]) if img_array.ndim == 3 else 1
    if channels == 3:
        color_type = 2  # RGB
        raw_rows = img_array.tobytes()
        stride = w * 3
    elif channels == 4:
        color_type = 6  # RGBA
        raw_rows = img_array.tobytes()
        stride = w * 4
    else:
        raise ValueError(f"Unsupported image shape: {img_array.shape}")

    # Prepend filter byte 0 to each scanline
    filtered = bytearray((stride + 1) * h)
    for y in range(h):
        dst = y * (stride + 1)
        src = y * stride
        filtered[dst] = 0
        filtered[dst + 1 : dst + 1 + stride] = raw_rows[src : src + stride]

    def _chunk(tag: bytes, payload: bytes) -> bytes:
        crc = zlib.crc32(tag + payload) & 0xFFFFFFFF
        return struct.pack(">I", len(payload)) + tag + payload + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", w, h, 8, color_type, 0, 0, 0)
    idat = zlib.compress(bytes(filtered), level=6)
    png = b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", idat) + _chunk(b"IEND", b"")

    parent = os.path.dirname(os.path.abspath(path))
    if parent:
        os.makedirs(parent, exist_ok=True)
    with open(path, "wb") as f:
        f.write(png)
    return path


def run_screenshot_test(
    app_factory: Callable[[], object],
    output_path: str,
    *,
    theme: str | None = None,
    frames: int = 4,
    on_frame=None,
) -> str:
    """Run a DesktopApp hidden for ``frames`` frames and save its final PNG screenshot."""
    app = app_factory()
    app.run(hidden=True, smoke_frames=max(2, int(frames)), force_theme=theme, on_frame=on_frame)
    img = hello_imgui.final_app_window_screenshot()
    return save_rgba_png(output_path, img)
