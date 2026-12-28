"""Unit tests for copy_image_to_clipboard, InteractiveImageCanvas normalized view sync, and ImageCompareView."""

from __future__ import annotations

import sys
import unittest
from types import SimpleNamespace

import numpy as np
from PIL import Image
from imgui_bundle import ImVec2, imgui

import imgui_kit
from imgui_kit import (
    DARK_THEME,
    ImageCompareView,
    InteractiveImageCanvas,
    copy_image_to_clipboard,
    grab_clipboard_rgb,
    set_ui_context,
)
from imgui_kit.widgets.helpers import _coerce_pil_rgb


def _canvas_center_uv(canvas: InteractiveImageCanvas, avail_w: float, avail_h: float) -> tuple[float, float]:
    """Compute normalized image coordinate (u, v) at the exact center of the given canvas rect."""
    p0 = ImVec2(0.0, 0.0)
    avail = ImVec2(avail_w, avail_h)
    ix, iy, dw, dh, _ = canvas._compute_image_rect(p0, avail)
    cx = avail_w * 0.5
    cy = avail_h * 0.5
    return (cx - ix) / dw, (cy - iy) / dh


class ImageClipboardAndCanvasSyncTests(unittest.TestCase):
    def test_top_level_export_present(self) -> None:
        self.assertIn("copy_image_to_clipboard", imgui_kit.__all__)
        self.assertTrue(hasattr(imgui_kit, "copy_image_to_clipboard"))

    def test_coerce_pil_rgb_formats_and_alpha_compositing(self) -> None:
        # Grayscale HxW
        gray = np.full((8, 12), 100, dtype=np.uint8)
        im_gray = _coerce_pil_rgb(gray)
        self.assertEqual(im_gray.size, (12, 8))
        self.assertEqual(im_gray.getpixel((0, 0)), (100, 100, 100))

        # RGB HxWx3
        rgb = np.zeros((6, 10, 3), dtype=np.uint8)
        rgb[:, :] = (12, 34, 56)
        im_rgb = _coerce_pil_rgb(rgb)
        self.assertEqual(im_rgb.size, (10, 6))
        self.assertEqual(im_rgb.getpixel((3, 2)), (12, 34, 56))

        # RGBA HxWx4 with transparent pixel -> composited onto white (default) or custom bg_color
        rgba = np.zeros((4, 4, 4), dtype=np.uint8)
        rgba[0, 0] = (200, 100, 50, 0)    # fully transparent -> becomes bg_color
        rgba[0, 1] = (200, 100, 50, 255)  # fully opaque -> stays (200, 100, 50)
        im_white = _coerce_pil_rgb(rgba)
        self.assertEqual(im_white.getpixel((0, 0)), (255, 255, 255))
        self.assertEqual(im_white.getpixel((1, 0)), (200, 100, 50))

        im_custom = _coerce_pil_rgb(rgba, bg_color=(10, 20, 30))
        self.assertEqual(im_custom.getpixel((0, 0)), (10, 20, 30))
        self.assertEqual(im_custom.getpixel((1, 0)), (200, 100, 50))

        # PIL.Image input
        pil_in = Image.new("RGBA", (5, 7), (0, 0, 0, 0))
        im_pil = _coerce_pil_rgb(pil_in, bg_color=(240, 241, 242))
        self.assertEqual(im_pil.size, (5, 7))
        self.assertEqual(im_pil.getpixel((2, 3)), (240, 241, 242))

        # Invalid inputs return None / False gracefully
        self.assertIsNone(_coerce_pil_rgb(None))
        self.assertIsNone(_coerce_pil_rgb(np.zeros((0, 0, 3), dtype=np.uint8)))
        self.assertFalse(copy_image_to_clipboard(None))

    @unittest.skipUnless(sys.platform == "win32", "Windows CF_DIB clipboard roundtrip")
    def test_copy_image_to_clipboard_windows_roundtrip(self) -> None:
        import ctypes

        # Test RGB roundtrip
        rgb = np.zeros((24, 36, 3), dtype=np.uint8)
        rgb[:, :18] = (220, 40, 60)
        rgb[:, 18:] = (30, 150, 240)
        ok = copy_image_to_clipboard(rgb)
        if not ok and ctypes.windll.kernel32.GetLastError() == 5:
            self.skipTest("Win32 clipboard write denied (ERROR_ACCESS_DENIED) in restricted session")
        self.assertTrue(ok)
        grabbed = grab_clipboard_rgb()
        self.assertIsNotNone(grabbed)
        assert grabbed is not None
        self.assertEqual(grabbed.shape, (24, 36, 3))
        self.assertEqual(tuple(int(x) for x in grabbed[12, 4]), (220, 40, 60))
        self.assertEqual(tuple(int(x) for x in grabbed[12, 30]), (30, 150, 240))

        # Test RGBA transparency composited onto white
        rgba = np.zeros((16, 16, 4), dtype=np.uint8)
        rgba[:, :] = (0, 0, 0, 0)
        rgba[8:, 8:] = (10, 200, 80, 255)
        self.assertTrue(copy_image_to_clipboard(rgba))
        grabbed_rgba = grab_clipboard_rgb()
        assert grabbed_rgba is not None
        self.assertEqual(grabbed_rgba.shape, (16, 16, 3))
        self.assertEqual(tuple(int(x) for x in grabbed_rgba[2, 2]), (255, 255, 255))
        self.assertEqual(tuple(int(x) for x in grabbed_rgba[12, 12]), (10, 200, 80))

        # Test grayscale roundtrip
        gray = np.full((12, 20), 123, dtype=np.uint8)
        self.assertTrue(copy_image_to_clipboard(gray))
        grabbed_gray = grab_clipboard_rgb()
        assert grabbed_gray is not None
        self.assertEqual(grabbed_gray.shape, (12, 20, 3))
        self.assertEqual(tuple(int(x) for x in grabbed_gray[5, 5]), (123, 123, 123))

    def test_normalized_view_sync_across_different_resolutions_and_canvas_sizes(self) -> None:
        # Canvas A holds 256x256 original; Canvas B holds 1024x1024 (4x super-res)
        c_small = InteractiveImageCanvas("##c_small")
        c_large = InteractiveImageCanvas("##c_large")
        c_small._tex = SimpleNamespace(tex_id=1, width=256, height=256)  # type: ignore[assignment]
        c_large._tex = SimpleNamespace(tex_id=2, width=1024, height=1024)  # type: ignore[assignment]

        # First layout pass on both canvases
        _canvas_center_uv(c_small, 400.0, 300.0)
        _canvas_center_uv(c_large, 400.0, 300.0)

        # Simulate user zoom (3.2x) + pan on small canvas
        c_small.zoom = 3.2
        c_small.pan_x = 84.0
        c_small.pan_y = -52.0
        u_small, v_small = _canvas_center_uv(c_small, 400.0, 300.0)

        # Sync normalized view state to 4x larger image canvas
        state = c_small.get_view_state()
        c_large.set_view_state(*state)
        self.assertFalse(c_large.consume_view_changed())  # programmatic sync must NOT trigger view_changed

        # Same canvas size: centers must match exactly
        u_large_same, v_large_same = _canvas_center_uv(c_large, 400.0, 300.0)
        self.assertAlmostEqual(u_small, u_large_same, places=5)
        self.assertAlmostEqual(v_small, v_large_same, places=5)

        # Different canvas size (e.g. Popout Modal 960x720): center must STILL point to same (u, v)!
        u_large_pop, v_large_pop = _canvas_center_uv(c_large, 960.0, 720.0)
        self.assertAlmostEqual(u_small, u_large_pop, places=5)
        self.assertAlmostEqual(v_small, v_large_pop, places=5)

        # Reverse sync from large canvas back to small canvas
        c_large.zoom = 5.0
        c_large.pan_x = -120.0
        c_large.pan_y = 90.0
        u_rev_src, v_rev_src = _canvas_center_uv(c_large, 960.0, 720.0)
        c_small.set_view_state(*c_large.get_view_state())
        u_rev_dst, v_rev_dst = _canvas_center_uv(c_small, 400.0, 300.0)
        self.assertAlmostEqual(u_rev_src, u_rev_dst, places=5)
        self.assertAlmostEqual(v_rev_src, v_rev_dst, places=5)

    def test_compare_view_preserves_state_and_renders_headless_all_modes(self) -> None:
        ctx = imgui.create_context()
        try:
            io = imgui.get_io()
            io.display_size = ImVec2(1000.0, 700.0)
            io.delta_time = 1.0 / 60.0
            io.backend_flags |= imgui.BackendFlags_.renderer_has_textures
            set_ui_context(theme=DARK_THEME, lang="zh")

            cmp = ImageCompareView("##cmp_test", show_copy_btn=True, show_save_btn=True)
            cmp._before = np.full((64, 64, 4), 120, dtype=np.uint8)
            cmp._after = np.full((256, 256, 4), 200, dtype=np.uint8)
            cmp._canvas._tex = SimpleNamespace(tex_id=1, width=256, height=256)  # type: ignore[assignment]
            cmp._canvas_before._tex = SimpleNamespace(tex_id=2, width=64, height=64)  # type: ignore[assignment]
            cmp._canvas_after._tex = SimpleNamespace(tex_id=3, width=256, height=256)  # type: ignore[assignment]

            # Set a non-trivial normalized view state and verify it survives across modes 0, 1, 2
            cmp._sync_all_views((2.5, 0.12, -0.08))
            for mode in (0, 1, 2):
                cmp._mode = mode
                imgui.new_frame()
                imgui.begin("Host")
                cmp.render(height=280.0, theme=DARK_THEME, lang="zh")
                imgui.end()
                imgui.render()

            z, nx, ny = cmp._canvas_before.get_view_state()
            self.assertAlmostEqual(z, 2.5, places=4)
            self.assertAlmostEqual(nx, 0.12, places=4)
            self.assertAlmostEqual(ny, -0.08, places=4)
        finally:
            imgui.destroy_context(ctx)


if __name__ == "__main__":
    unittest.main()
