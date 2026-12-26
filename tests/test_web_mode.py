"""Tests for imgui-kit WebGL2 remote UI bridge (access control, virtual GLTexture, web-only smoke)."""

from __future__ import annotations

import socket
import unittest

from imgui_kit.gl_texture import GLTexture, configure_web_texture_bridge, get_cached_textures
from imgui_kit.web import (
    COMP_NONE,
    COMP_ZSTD_SHUFFLE,
    WebBridge,
    check_web_access,
    resolve_compress_mode,
    resolve_web_bind_host,
)


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


class WebModeTests(unittest.TestCase):
    def test_bind_host_and_access_policy(self) -> None:
        # No token -> bind loopback only; external IPs rejected
        self.assertEqual(resolve_web_bind_host(None, None), "127.0.0.1")
        self.assertTrue(check_web_access(remote="127.0.0.1", web_token=None, provided_token=None))
        self.assertTrue(check_web_access(remote="::1", web_token=None, provided_token=None))
        self.assertFalse(check_web_access(remote="192.168.1.42", web_token=None, provided_token=None))
        self.assertFalse(check_web_access(remote="10.0.0.8", web_token="", provided_token="anything"))

        # With token -> bind 0.0.0.0 by default; requires exact token match
        self.assertEqual(resolve_web_bind_host(None, "my-secret"), "0.0.0.0")
        self.assertTrue(check_web_access(remote="192.168.1.42", web_token="my-secret", provided_token="my-secret"))
        self.assertFalse(check_web_access(remote="192.168.1.42", web_token="my-secret", provided_token="wrong"))
        self.assertFalse(check_web_access(remote="127.0.0.1", web_token="my-secret", provided_token=None))

    def test_virtual_gl_texture_and_observer(self) -> None:
        events: list[tuple[str, int, int, int, bool, int]] = []

        def _obs(op: str, tid: int, w: int, h: int, nearest: bool, raw: bytes) -> None:
            events.append((op, tid, w, h, nearest, len(raw)))

        configure_web_texture_bridge(virtual_mode=True, cache_enabled=True, observer=_obs)
        try:
            tex = GLTexture(nearest=True)
            self.assertGreaterEqual(tex.tex_id, 0x100000)
            tex.update_from_rgba(b"\xff\x00\x00\xff" * 4, 2, 2)
            self.assertEqual((tex.width, tex.height), (2, 2))
            cached = get_cached_textures()
            self.assertIn(tex.tex_id, cached)
            self.assertEqual(cached[tex.tex_id][:3], (2, 2, True))
            self.assertEqual(events[-1], ("create", tex.tex_id, 2, 2, True, 16))

            tid = tex.tex_id
            tex.destroy()
            self.assertEqual(tex.tex_id, 0)
            self.assertNotIn(tid, get_cached_textures())
            self.assertEqual(events[-1], ("destroy", tid, 0, 0, True, 0))
        finally:
            configure_web_texture_bridge(virtual_mode=False, cache_enabled=False, observer=None)

    def test_compress_mode_resolution_and_zstd_shuffle_roundtrip(self) -> None:
        from imgui_bundle import imgui
        from imgui_kit.web import _zstd_compress_fn

        self.assertEqual(resolve_compress_mode("none"), "none")
        self.assertEqual(resolve_compress_mode("raw"), "none")
        if _zstd_compress_fn is None:
            self.skipTest("zstd backend not available on this Python version")
        self.assertEqual(resolve_compress_mode("zstd"), "zstd")

        ctx = imgui.create_context()
        try:
            io = imgui.get_io()
            io.set_ini_filename("")
            io.display_size = (600, 300)
            io.delta_time = 1.0 / 60.0
            io.backend_flags |= imgui.BackendFlags_.renderer_has_textures
            for _ in range(2):
                imgui.new_frame()
                imgui.begin("w")
                for i in range(10):
                    imgui.text_unformatted(f"Row {i}: Hello Zstd Shuffle")
                imgui.end()
                imgui.render()
            dd = imgui.get_draw_data()
            bridge = WebBridge(title="t", mirror_mode=False)
            _, pkts = bridge.serialize_draw_data(dd, modes={"none", "zstd"})
            self.assertEqual(pkts["none"][1], COMP_NONE)
            self.assertEqual(pkts["zstd"][1], COMP_ZSTD_SHUFFLE)
            self.assertLess(len(pkts["zstd"]), len(pkts["none"]) // 2)
        finally:
            imgui.destroy_context(ctx)

    def test_demo_app_web_only_headless_smoke(self) -> None:
        from imgui_kit.demo import ImGuiKitDemoApp

        port = _free_port()
        app = ImGuiKitDemoApp(initial_theme="nord", initial_lang="zh")
        # Full showcase app running in headless web-only mode for 3 frames (zero OS window / GL context)
        app.run(web_port=port, web_host="127.0.0.1", web_only=True, smoke_frames=3)
        self.assertFalse(app.is_web_only)
        self.assertIsNone(app.web_url)

    def test_web_only_rapid_compress_mode_reconnects(self) -> None:
        """Simulate rapidly switching ?compress=zstd / none / lz4 across reconnects."""
        import asyncio
        import aiohttp
        from imgui_kit.demo import ImGuiKitDemoApp

        async def _run() -> None:
            port = _free_port()
            app = ImGuiKitDemoApp(initial_theme="dark", initial_lang="zh")
            server_task = asyncio.create_task(
                app.run_async(web_port=port, web_host="127.0.0.1", web_only=True)
            )
            # Wait briefly for aiohttp server to listen
            for _ in range(40):
                if app.web_url is not None:
                    break
                await asyncio.sleep(0.05)
            try:
                async with aiohttp.ClientSession() as sess:
                    for mode in ("zstd", "none", "lz4", "zstd", "none", "zstd"):
                        async with sess.ws_connect(f"http://127.0.0.1:{port}/ws?compress={mode}") as ws:
                            await ws.send_json({"t": "rs", "w": 800, "h": 600, "dpr": 1})
                            got_frame = False
                            for _ in range(10):
                                msg = await asyncio.wait_for(ws.receive(), timeout=2.0)
                                if msg.type == aiohttp.WSMsgType.BINARY and msg.data and msg.data[0] == 2:
                                    got_frame = True
                                    break
                            self.assertTrue(got_frame, f"Did not receive frame after switching to compress={mode}")
                            # Simulate clicking and immediately disconnecting mid-click
                            await ws.send_json({"t": "mb", "b": 0, "d": True})
            finally:
                app.request_exit()
                await asyncio.wait_for(server_task, timeout=5.0)

        asyncio.run(_run())

    def test_mirror_mode_pointer_arbitration_when_desktop_focused(self) -> None:
        """Web mouse clicks must work even when focused GLFW overwrites io.mouse_pos every frame."""
        from imgui_bundle import imgui

        ctx = imgui.create_context()
        try:
            io = imgui.get_io()
            io.set_ini_filename("")
            io.display_size = imgui.ImVec2(600, 300)
            io.delta_time = 1.0 / 60.0
            io.backend_flags |= imgui.BackendFlags_.renderer_has_textures

            bridge = WebBridge(title="mirror-test", mirror_mode=True)
            clicked = False
            btn_center: tuple[float, float] | None = None

            def step(desktop_pos: tuple[float, float], desktop_click: bool = False) -> tuple[float, float]:
                nonlocal clicked, btn_center
                # Simulate HelloImGui frame order:
                # 1. pre_new_frame -> bridge.drain_inputs()
                bridge.drain_inputs()
                # 2. ImGui_ImplGlfw_NewFrame() -> polls desktop cursor every frame while focused
                io.add_mouse_pos_event(desktop_pos[0], desktop_pos[1])
                if desktop_click:
                    io.add_mouse_button_event(0, True)
                # 3. ImGui::NewFrame()
                imgui.new_frame()
                # 4. post_new_frame -> bridge.apply_post_new_frame_pointer()
                bridge.apply_post_new_frame_pointer()
                pos = (float(io.mouse_pos.x), float(io.mouse_pos.y))
                # 5. show_gui()
                imgui.set_next_window_pos(imgui.ImVec2(0, 0))
                imgui.set_next_window_size(imgui.ImVec2(600, 300))
                imgui.begin("MirrorWindow")
                if imgui.button("TargetBtn", imgui.ImVec2(140, 40)):
                    clicked = True
                rmin = imgui.get_item_rect_min()
                rmax = imgui.get_item_rect_max()
                btn_center = ((rmin.x + rmax.x) * 0.5, (rmin.y + rmax.y) * 0.5)
                imgui.end()
                imgui.render()
                if desktop_click:
                    io.add_mouse_button_event(0, False)
                return pos

            desktop_pos = (520.0, 260.0)
            # Frame 0-1: desktop owns pointer, baseline desktop cursor recorded
            p0 = step(desktop_pos)
            self.assertAlmostEqual(p0[0], 520.0, delta=0.5)
            self.assertIsNotNone(btn_center)
            assert btn_center is not None

            # Frame 2: Web moves cursor onto button while desktop cursor stays still at (520, 260)
            bridge._input_queue.append({"t": "mm", "x": btn_center[0], "y": btn_center[1]})
            p2 = step(desktop_pos)
            self.assertEqual(bridge._pointer_owner, "web")
            self.assertAlmostEqual(p2[0], btn_center[0], delta=0.5)
            self.assertAlmostEqual(p2[1], btn_center[1], delta=0.5)

            # Frame 3: Web presses left mouse button (no mm this frame!)
            bridge._input_queue.append({"t": "mb", "b": 0, "d": True})
            p3 = step(desktop_pos)
            self.assertEqual(bridge._pointer_owner, "web")
            self.assertAlmostEqual(p3[0], btn_center[0], delta=0.5)

            # Frame 4: Web releases left mouse button -> button click must fire!
            bridge._input_queue.append({"t": "mb", "b": 0, "d": False})
            step(desktop_pos)
            self.assertTrue(clicked, "Web button click should trigger even when focused GLFW polls stationary desktop cursor")

            # Frame 5: Physical desktop mouse moves -> desktop immediately regains ownership
            new_desktop = (480.0, 240.0)
            p5 = step(new_desktop)
            self.assertEqual(bridge._pointer_owner, "desktop")
            self.assertAlmostEqual(p5[0], 480.0, delta=0.5)
            self.assertAlmostEqual(p5[1], 240.0, delta=0.5)

            # Frame 6-7: Web retakes ownership, then desktop clicks without moving -> desktop regains ownership
            bridge._input_queue.append({"t": "mm", "x": btn_center[0], "y": btn_center[1]})
            step(new_desktop)
            self.assertEqual(bridge._pointer_owner, "web")
            p7 = step(new_desktop, desktop_click=True)
            self.assertEqual(bridge._pointer_owner, "desktop")
            self.assertAlmostEqual(p7[0], 480.0, delta=0.5)
        finally:
            imgui.destroy_context(ctx)


if __name__ == "__main__":
    unittest.main()
