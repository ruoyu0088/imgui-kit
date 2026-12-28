"""Unit tests for Win32 overlay helpers, vector icons, pinyin/CommandPalette, TomlEditorPanel, and text wrapping."""

from __future__ import annotations

from pathlib import Path
import tempfile
import unittest

from imgui_bundle import imgui

import imgui_kit
from imgui_kit import (
    COLOR_KEYS,
    DARK_THEME,
    ICON_KEYS,
    LIGHT_THEME,
    MIN_SCORE,
    CommandItem,
    CommandPalette,
    DesktopApp,
    TomlEditorPanel,
    TomlFileEntry,
    color_picker_combo,
    draw_gear_icon,
    draw_pin_icon,
    draw_vector_icon,
    force_focus_window,
    fuzzy_pinyin_score,
    get_active_monitor_work_rect,
    icon_picker_combo,
    match_score,
    resolve_semantic_color,
    set_toolwindow_style,
    set_window_ime_enabled,
    wrap_lines_to_width,
    wrapped_tooltip,
)


class KeyDeckExtractedTests(unittest.TestCase):
    def test_top_level_exports_present(self) -> None:
        expected = [
            "set_toolwindow_style",
            "get_active_monitor_work_rect",
            "force_focus_window",
            "set_window_ime_enabled",
            "ICON_KEYS",
            "COLOR_KEYS",
            "resolve_semantic_color",
            "draw_vector_icon",
            "draw_gear_icon",
            "draw_pin_icon",
            "icon_picker_combo",
            "color_picker_combo",
            "fuzzy_pinyin_score",
            "match_score",
            "MIN_SCORE",
            "TomlEditorPanel",
            "TomlFileEntry",
            "wrap_lines_to_width",
            "wrapped_tooltip",
        ]
        for name in expected:
            self.assertIn(name, imgui_kit.__all__, f"{name} missing from imgui_kit.__all__")
            self.assertTrue(hasattr(imgui_kit, name), f"{name} missing from imgui_kit")

    def test_win32_overlay_helpers_safe_noops(self) -> None:
        # Must never raise when hwnd=0 or on any platform
        set_toolwindow_style(0, toolwindow=True, topmost=True)
        set_toolwindow_style(0, toolwindow=False, topmost=False)
        force_focus_window(0)
        set_window_ime_enabled(0, False)
        set_window_ime_enabled(0, True)

        rect = get_active_monitor_work_rect()
        self.assertEqual(len(rect), 4)
        self.assertGreater(rect[2], 0)
        self.assertGreater(rect[3], 0)

    def test_desktop_app_min_size_clear_input_and_restart(self) -> None:
        class _App(DesktopApp):
            def render_body(self) -> None:
                pass

        app = _App(app_id="test_kd_app", title="T", min_size=(640, 480))
        app.set_min_size(320, 360)
        self.assertEqual(app.min_size, (320, 360))
        self.assertEqual(app._native_frameless.min_size, (320, 360))

        # Safe even without active ImGui context
        app.clear_input_state()

        self.assertFalse(app.restart_requested)
        app.request_restart()
        self.assertTrue(app.restart_requested)
        self.assertTrue(app._web_exit_requested)

    def test_vector_icon_registry_and_semantic_colors(self) -> None:
        self.assertGreaterEqual(len(ICON_KEYS), 50)
        self.assertEqual(len(COLOR_KEYS), 12)
        icon_names = [k for k, _ in ICON_KEYS]
        for k in ("gear", "pin", "folder", "mosaic", "undo", "search", "play"):
            self.assertIn(k, icon_names)
            self.assertIn(k, imgui_kit.BUILTIN_ICONS)
        # All ICON_KEYS are backed by the unified BUILTIN_ICONS registry
        for k, _ in ICON_KEYS:
            self.assertIn(k, imgui_kit.BUILTIN_ICONS)
        # Backwards-compatible re-exports from toolbar module
        from imgui_kit.widgets.toolbar import (
            BUILTIN_ICONS as TB_BUILTIN_ICONS,
            IconDrawFn as TB_IconDrawFn,
            draw_builtin_icon as tb_draw_builtin_icon,
        )
        self.assertIs(TB_BUILTIN_ICONS, imgui_kit.BUILTIN_ICONS)
        self.assertIs(tb_draw_builtin_icon, imgui_kit.draw_builtin_icon)
        self.assertIsNotNone(TB_IconDrawFn)

        for key, _ in COLOR_KEYS:
            c_dark = resolve_semantic_color(DARK_THEME, key)
            c_light = resolve_semantic_color(LIGHT_THEME, key)
            self.assertEqual(c_dark.w, 1.0)
            self.assertEqual(c_light.w, 1.0)
        # Unknown key falls back to theme.accent
        self.assertEqual(resolve_semantic_color(DARK_THEME, "unknown_key"), DARK_THEME.accent)

    def test_fuzzy_pinyin_score_and_command_palette(self) -> None:
        import imgui_kit.pinyin as py_mod

        # Direct ASCII & camelCase fuzzy matching (always works regardless of pypinyin)
        self.assertGreaterEqual(match_score("copyname", "cm_CopyFullNamesToClip"), MIN_SCORE)
        self.assertEqual(match_score("xyz", "hello"), 0)
        self.assertGreaterEqual(fuzzy_pinyin_score("copy", "Copy File"), 70)

        # Graceful degradation when pypinyin is unavailable
        old_lazy = py_mod.lazy_pinyin
        try:
            py_mod.lazy_pinyin = None  # type: ignore[assignment]
            py_mod._pinyin_forms.cache_clear()
            self.assertGreaterEqual(fuzzy_pinyin_score("hello", "Hello World"), 70)
            self.assertEqual(fuzzy_pinyin_score("sb", "鼠标设置"), 0)
        finally:
            py_mod.lazy_pinyin = old_lazy
            py_mod._pinyin_forms.cache_clear()

        # When pypinyin IS installed, verify full pinyin, initials, and fuzzy pinyin
        if py_mod.lazy_pinyin is not None:
            self.assertGreaterEqual(fuzzy_pinyin_score("shubiao", "鼠标设置"), MIN_SCORE)
            self.assertGreaterEqual(fuzzy_pinyin_score("sb", "鼠标设置"), 80)
            self.assertGreaterEqual(fuzzy_pinyin_score("subiao", "鼠标设置"), MIN_SCORE)  # sh/s fuzzy
            self.assertGreaterEqual(fuzzy_pinyin_score("lanya", "蓝牙设备"), MIN_SCORE)

            # Cross-syllable [aei]ng + vowel regression tests
            s_wangge_short = fuzzy_pinyin_score("wange", "网格")
            s_wange_e = fuzzy_pinyin_score("wange", "网额")
            s_wan_e = fuzzy_pinyin_score("wange", "万额")
            s_wangge_long = fuzzy_pinyin_score("wange", "推送仪表盘: 赛博四宫格 / 网格排版")
            self.assertGreaterEqual(s_wangge_short, 90)
            self.assertGreaterEqual(s_wange_e, 90)  # exact full_py = "wange"
            self.assertGreater(s_wangge_short, s_wan_e)  # fuzzy cand1 (0.90) > cand2 (0.88)
            self.assertGreaterEqual(s_wangge_long, 70)
            # Same fuzzy tie-break: shan+gan (cand1=0.90) > shang+an (cand2=0.88)
            self.assertGreater(fuzzy_pinyin_score("sangan", "山干"), fuzzy_pinyin_score("sangan", "商案"))

            self.assertGreaterEqual(fuzzy_pinyin_score("wangge", "网格"), 90)
            self.assertGreaterEqual(fuzzy_pinyin_score("fanan", "方案"), 85)
            self.assertGreaterEqual(fuzzy_pinyin_score("fangan", "方案"), 90)
            self.assertGreaterEqual(fuzzy_pinyin_score("fenge", "风格"), 85)
            self.assertGreaterEqual(fuzzy_pinyin_score("shange", "山歌"), 85)
            self.assertGreaterEqual(fuzzy_pinyin_score("pinge", "品格"), 85)

        cmds = [
            CommandItem("c1", "打开字体设置", lambda: None, category="系统", shortcut="Ctrl+F"),
            CommandItem("c2", "Copy Full Path", lambda: None, category="File", shortcut="Ctrl+C"),
            CommandItem("c3", "切换暗黑主题", lambda: None, category="外观"),
        ]
        pal = CommandPalette(commands=cmds, pinyin_search=True)
        self.assertEqual([c.id for c in pal.filter_commands("copy")], ["c2"])
        self.assertEqual([c.id for c in pal.filter_commands("fullpath")], ["c2"])
        if py_mod.lazy_pinyin is not None:
            self.assertIn("c1", [c.id for c in pal.filter_commands("ziti")])
            self.assertIn("c3", [c.id for c in pal.filter_commands("ahzt")])

        pal_plain = CommandPalette(commands=cmds, pinyin_search=False)
        self.assertEqual([c.id for c in pal_plain.filter_commands("copy")], ["c2"])
        self.assertEqual(pal_plain.filter_commands("fullpath"), [])

    def test_toml_editor_panel_scan_validate_and_save(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "app.toml").write_text('name = "demo"\ncount = 1\n', encoding="utf-8")
            sub = root / "extra"
            sub.mkdir()
            (sub / "rules.toml").write_text('[rules]\nenabled = true\n', encoding="utf-8")
            (root / "ignored.toml").write_text("x = 1\n", encoding="utf-8")

            saved_paths: list[Path] = []
            toasts: list[tuple[str, str]] = []
            panel = TomlEditorPanel(
                root,
                on_saved=lambda p: saved_paths.append(p),
                toast=lambda msg, tone: toasts.append((msg, tone)),
                file_groups={"app.toml": ("核心", "主配置", "主应用配置")},
                exclude_names={"ignored.toml"},
            )
            rel_names = [f.rel_name for f in panel.files]
            self.assertEqual(set(rel_names), {"app.toml", "extra/rules.toml"})
            self.assertNotIn("ignored.toml", rel_names)

            app_entry = next(f for f in panel.files if f.rel_name == "app.toml")
            self.assertEqual((app_entry.section, app_entry.short_tag), ("核心", "主配置"))

            # Syntax validation
            self.assertTrue(panel.check_syntax('a = 1\nb = "ok"\n'))
            self.assertEqual(panel.syntax_error, "")
            self.assertFalse(panel.check_syntax("a = [unclosed"))
            self.assertTrue(bool(panel.syntax_error))

            # Invalid save is blocked
            panel.select_file(root / "app.toml")
            self.assertFalse(panel.save_current("broken = [1, 2"))
            self.assertEqual(saved_paths, [])
            self.assertEqual(toasts[-1][1], "err")

            # Valid 1-arg save writes file and invokes callback
            self.assertTrue(panel.save_current('name = "updated"\ncount = 42\n'))
            self.assertEqual(len(saved_paths), 1)
            self.assertEqual(saved_paths[0].resolve(), (root / "app.toml").resolve())
            self.assertIn("count = 42", (root / "app.toml").read_text(encoding="utf-8"))
            self.assertEqual(toasts[-1][1], "ok")

            # 2-arg custom save callback
            custom_calls: list[tuple[Path, str]] = []
            panel2 = TomlEditorPanel(
                root,
                on_saved=lambda p, txt: (custom_calls.append((p, txt)) or True, "custom ok"),
                toast=lambda msg, tone: toasts.append((msg, tone)),
            )
            panel2.select_file(root / "app.toml")
            self.assertTrue(panel2.save_current('name = "two_arg"\n'))
            self.assertEqual(len(custom_calls), 1)
            self.assertEqual(toasts[-1], ("custom ok", "ok"))

    def test_wrap_lines_to_width_and_wrapped_tooltip_headless(self) -> None:
        ctx = imgui.create_context()
        try:
            io = imgui.get_io()
            io.set_ini_filename("")
            io.display_size = imgui.ImVec2(800, 600)
            io.delta_time = 1.0 / 60.0
            io.backend_flags |= imgui.BackendFlags_.renderer_has_textures

            imgui.new_frame()
            imgui.begin("WrapHost")
            # Long line with literal "##" must NOT be truncated at "##"
            src = ["prefix##secret_suffix_" + "abcdefghij" * 4]
            wrapped = wrap_lines_to_width(src, max_w=120.0, max_lines=3, wrap=True)
            self.assertEqual(len(wrapped), 3)
            self.assertTrue(wrapped[-1].endswith("…"))
            self.assertIn("##", "".join(wrapped))

            # Non-wrap mode truncates to max_lines with ellipsis
            trunc = wrap_lines_to_width(["line1", "line2", "line3"], max_w=200.0, max_lines=2, wrap=False)
            self.assertEqual(len(trunc), 2)
            self.assertTrue(trunc[-1].endswith("…"))

            # wrapped_tooltip renders without error
            wrapped_tooltip("A" * 120, max_width=240.0, max_chars=50, theme=DARK_THEME)
            imgui.end()
            imgui.render()
        finally:
            imgui.destroy_context(ctx)


if __name__ == "__main__":
    unittest.main()
