"""Tests for DesktopApp single-instance guard and system tray features."""

from __future__ import annotations

import sys
import tempfile
import unittest
import uuid
from pathlib import Path

from imgui_kit import DesktopApp, SingleInstanceGuard, SystemTrayIcon, destroy_icons
from imgui_kit.win32 import _make_default_tray_hicon


class ShellFeaturesTests(unittest.TestCase):
    def _make_app(self, **kwargs) -> DesktopApp:
        tmp = tempfile.mkdtemp()
        self.addCleanup(lambda: Path(tmp).exists() and [p.unlink() for p in Path(tmp).glob("*")] and Path(tmp).rmdir())
        return DesktopApp(
            app_id=f"ImGuiKit.Test.{uuid.uuid4().hex[:8]}",
            title="Test App",
            settings_path=str(Path(tmp) / "settings.json"),
            **kwargs,
        )

    def test_tray_implies_single_instance_coupling(self) -> None:
        app_default = self._make_app()
        self.assertFalse(app_default.single_instance)
        self.assertFalse(app_default.minimize_to_tray)
        self.assertFalse(app_default.close_to_tray)

        app_single = self._make_app(single_instance=True)
        self.assertTrue(app_single.single_instance)
        self.assertFalse(app_single.minimize_to_tray)
        self.assertFalse(app_single.close_to_tray)

        app_tray = self._make_app(minimize_to_tray=True)
        self.assertTrue(app_tray.minimize_to_tray)
        self.assertTrue(app_tray.single_instance)

        app_tray_explicit_false = self._make_app(minimize_to_tray=True, single_instance=False)
        self.assertTrue(app_tray_explicit_false.minimize_to_tray)
        self.assertTrue(app_tray_explicit_false.single_instance)

        app_close_tray = self._make_app(close_to_tray=True)
        self.assertTrue(app_close_tray.close_to_tray)
        self.assertTrue(app_close_tray.single_instance)

    def test_runtime_set_minimize_to_tray_enables_single_instance(self) -> None:
        app = self._make_app()
        app._hidden = True  # avoid touching real OS mutex/tray in unit test
        self.assertFalse(app.single_instance)
        app.set_minimize_to_tray(True)
        self.assertTrue(app.minimize_to_tray)
        self.assertTrue(app.single_instance)
        app.set_minimize_to_tray(False)
        self.assertFalse(app.minimize_to_tray)
        self.assertTrue(app.single_instance)

    @unittest.skipUnless(sys.platform == "win32", "Win32 mutex test requires Windows")
    def test_single_instance_guard_mutex_and_message_id(self) -> None:
        app_id = f"ImGuiKit.UnitTest.Single.{uuid.uuid4().hex}"
        g1 = SingleInstanceGuard(app_id)
        g2 = SingleInstanceGuard(app_id)
        try:
            self.assertGreater(g1.activate_message_id, 0)
            self.assertEqual(g1.activate_message_id, g2.activate_message_id)

            self.assertTrue(g1.acquire())
            self.assertTrue(g1.is_primary)
            self.assertFalse(g2.acquire())
            self.assertFalse(g2.is_primary)

            g1.release()
            self.assertFalse(g1.is_primary)
            self.assertTrue(g2.acquire())
            self.assertTrue(g2.is_primary)
        finally:
            g1.release()
            g2.release()

    @unittest.skipUnless(sys.platform == "win32", "Win32 HICON test requires Windows")
    def test_default_tray_hicon_creation_and_cleanup(self) -> None:
        hicon = _make_default_tray_hicon()
        self.assertGreater(hicon, 0)
        destroy_icons([hicon])

        tray = SystemTrayIcon(tooltip_text="Test Tray")
        self.assertFalse(tray.active)
        tray.destroy()


if __name__ == "__main__":
    unittest.main()
