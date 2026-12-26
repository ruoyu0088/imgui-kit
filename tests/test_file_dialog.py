"""Unit tests for ImGuiFileDialog and NativeFileDialogManager."""

from __future__ import annotations

import os
import tempfile
import unittest

from imgui_kit.dialogs import (
    ImGuiFileDialog,
    NativeFileDialogManager,
    format_file_size,
    matches_filter,
    parent_directory,
    parse_pfd_filters,
    resolve_initial_dir_and_name,
    split_breadcrumbs,
)


class FileDialogLogicTests(unittest.TestCase):
    def test_parse_pfd_filters_and_matching(self) -> None:
        specs = parse_pfd_filters([
            "TOML (*.toml)", "*.toml",
            "Images (*.png, *.jpg)", "*.png *.jpg;*.jpeg",
            "All Files", "*.*",
        ])
        self.assertEqual(len(specs), 3)
        self.assertEqual(specs[0].label, "TOML (*.toml)")
        self.assertEqual(specs[0].patterns, ("*.toml",))
        self.assertEqual(specs[0].default_extension, ".toml")
        self.assertEqual(specs[1].patterns, ("*.png", "*.jpg", "*.jpeg"))
        self.assertEqual(specs[1].default_extension, "")
        self.assertTrue(specs[2].is_wildcard_all)

        self.assertTrue(matches_filter("config.toml", specs[0]))
        self.assertTrue(matches_filter("CONFIG.TOML", specs[0]))
        self.assertFalse(matches_filter("config.json", specs[0]))
        self.assertTrue(matches_filter("photo.JPG", specs[1]))
        self.assertTrue(matches_filter("avatar.jpeg", specs[1]))
        self.assertFalse(matches_filter("doc.pdf", specs[1]))
        self.assertTrue(matches_filter("README", specs[2]))  # *.* matches extensionless files

        default_specs = parse_pfd_filters(None)
        self.assertEqual(len(default_specs), 1)
        self.assertTrue(default_specs[0].is_wildcard_all)

    def test_resolve_initial_dir_and_breadcrumbs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            sub = os.path.join(tmp, "alpha", "beta")
            os.makedirs(sub)
            f = os.path.join(sub, "notes.txt")
            with open(f, "w", encoding="utf-8") as fh:
                fh.write("hello")

            # Existing directory
            d, name = resolve_initial_dir_and_name(sub)
            self.assertEqual(os.path.normcase(d), os.path.normcase(os.path.abspath(sub)))
            self.assertEqual(name, "")

            # Existing file
            d, name = resolve_initial_dir_and_name(f)
            self.assertEqual(os.path.normcase(d), os.path.normcase(os.path.abspath(sub)))
            self.assertEqual(name, "notes.txt")

            # Non-existent target file in existing parent (save_file pattern)
            d, name = resolve_initial_dir_and_name(os.path.join(sub, "new_output.toml"))
            self.assertEqual(os.path.normcase(d), os.path.normcase(os.path.abspath(sub)))
            self.assertEqual(name, "new_output.toml")

            # Breadcrumbs
            segs = split_breadcrumbs(sub)
            self.assertGreaterEqual(len(segs), 3)
            self.assertEqual(segs[-1][0], "beta")
            self.assertEqual(os.path.normcase(segs[-1][1]), os.path.normcase(os.path.abspath(sub)))
            self.assertEqual(segs[-2][0], "alpha")
            self.assertEqual(os.path.normcase(parent_directory(sub)), os.path.normcase(os.path.dirname(os.path.abspath(sub))))

    def test_format_file_size(self) -> None:
        self.assertEqual(format_file_size(0), "0 B")
        self.assertEqual(format_file_size(512), "512 B")
        self.assertEqual(format_file_size(2048), "2.0 KB")
        self.assertEqual(format_file_size(5 * 1024 * 1024), "5.0 MB")

    def test_directory_browsing_sorting_filtering_and_history(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            sub_b = os.path.join(tmp, "z_folder")
            sub_a = os.path.join(tmp, "a_folder")
            os.makedirs(sub_b)
            os.makedirs(sub_a)
            for fname, data in (
                ("b.toml", "x" * 100),
                ("a.txt", "y" * 20),
                ("c.toml", "z" * 50),
                (".hidden.toml", "h"),
            ):
                with open(os.path.join(tmp, fname), "w", encoding="utf-8") as fh:
                    fh.write(data)

            dlg = ImGuiFileDialog()
            dlg.open_file("Open", tmp, ["TOML (*.toml)", "*.toml", "All Files", "*.*"])

            # Folders always pinned first, then filtered .toml files, hidden excluded by default
            names = [e.name for e in dlg.entries]
            self.assertEqual(names, ["a_folder", "z_folder", "b.toml", "c.toml"])

            # Toggle show hidden -> .hidden.toml appears
            dlg.set_show_hidden(True)
            self.assertIn(".hidden.toml", [e.name for e in dlg.entries])
            dlg.set_show_hidden(False)

            # Switch filter to All Files -> a.txt appears
            dlg.set_active_filter(1)
            self.assertEqual([e.name for e in dlg.entries], ["a_folder", "z_folder", "a.txt", "b.toml", "c.toml"])

            # Real-time search filter
            dlg.set_search_query("toml")
            self.assertEqual([e.name for e in dlg.entries], ["b.toml", "c.toml"])
            dlg.set_search_query("")

            # Navigation history: enter a_folder -> back -> forward -> up
            self.assertTrue(dlg._navigate_to(sub_a))
            self.assertEqual(os.path.normcase(dlg.current_dir), os.path.normcase(os.path.abspath(sub_a)))
            dlg.go_back()
            self.assertEqual(os.path.normcase(dlg.current_dir), os.path.normcase(os.path.abspath(tmp)))
            dlg.go_forward()
            self.assertEqual(os.path.normcase(dlg.current_dir), os.path.normcase(os.path.abspath(sub_a)))
            dlg.go_up()
            self.assertEqual(os.path.normcase(dlg.current_dir), os.path.normcase(os.path.abspath(tmp)))

            # Invalid path shows error without crashing or losing current_dir
            self.assertFalse(dlg._navigate_to(os.path.join(tmp, "does_not_exist_xyz")))
            self.assertTrue(bool(dlg._status_error))
            self.assertEqual(os.path.normcase(dlg.current_dir), os.path.normcase(os.path.abspath(tmp)))

            # Create new folder
            self.assertTrue(dlg.create_folder("created_dir"))
            self.assertTrue(os.path.isdir(os.path.join(tmp, "created_dir")))
            self.assertIn("created_dir", [e.name for e in dlg.entries])

    def test_open_file_save_file_select_folder_and_open_path_callbacks(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            sub = os.path.join(tmp, "sub_dir")
            os.makedirs(sub)
            f1 = os.path.join(tmp, "one.toml")
            f2 = os.path.join(tmp, "two.toml")
            for p in (f1, f2):
                with open(p, "w", encoding="utf-8") as fh:
                    fh.write("k = 1\n")

            mgr = NativeFileDialogManager(mode="imgui")

            # 1. open_file (single)
            got_single: list[str] = []
            mgr.open_file("Open", tmp, ["TOML", "*.toml"], callback=got_single.append)
            self.assertTrue(mgr.is_active())
            dlg = mgr.imgui_dialog
            idx_f1 = next(i for i, e in enumerate(dlg.entries) if e.name == "one.toml")
            dlg._select_index(idx_f1)
            self.assertTrue(dlg.confirm())
            self.assertEqual(len(got_single), 1)
            self.assertEqual(os.path.normcase(got_single[0]), os.path.normcase(f1))
            self.assertFalse(mgr.is_active())

            # 2. open_file (multiselect with Ctrl+Click)
            got_multi: list[list[str]] = []
            mgr.open_file("Open Multi", tmp, ["TOML", "*.toml"], callback=got_multi.append, multiselect=True)
            idx_f1 = next(i for i, e in enumerate(dlg.entries) if e.name == "one.toml")
            idx_f2 = next(i for i, e in enumerate(dlg.entries) if e.name == "two.toml")
            dlg._select_index(idx_f1)
            dlg._select_index(idx_f2, ctrl=True)
            self.assertTrue(dlg.confirm())
            self.assertEqual(len(got_multi), 1)
            self.assertEqual({os.path.normcase(p) for p in got_multi[0]}, {os.path.normcase(f1), os.path.normcase(f2)})

            # 3. save_file (auto-append extension + overwrite guard)
            got_save: list[str] = []
            mgr.save_file("Save", os.path.join(tmp, "fresh_cfg"), ["TOML", "*.toml"], callback=got_save.append)
            self.assertTrue(dlg.confirm())
            self.assertEqual(os.path.normcase(got_save[0]), os.path.normcase(os.path.join(tmp, "fresh_cfg.toml")))

            got_save_ow: list[str] = []
            mgr.save_file("Save Overwrite", f1, ["TOML", "*.toml"], callback=got_save_ow.append)
            self.assertFalse(dlg.confirm())  # Must pause for overwrite confirmation
            self.assertTrue(bool(dlg._confirm_overwrite_path))
            self.assertEqual(got_save_ow, [])
            self.assertTrue(dlg.confirm(force_overwrite=True))
            self.assertEqual(os.path.normcase(got_save_ow[0]), os.path.normcase(f1))

            # 4. select_folder (selected subfolder & current directory)
            got_dir: list[str] = []
            mgr.select_folder("Pick Dir", tmp, callback=got_dir.append)
            idx_sub = next(i for i, e in enumerate(dlg.entries) if e.name == "sub_dir")
            dlg._select_index(idx_sub)
            self.assertTrue(dlg.confirm())
            self.assertEqual(os.path.normcase(got_dir[0]), os.path.normcase(sub))

            got_cur_dir: list[str] = []
            mgr.select_folder("Pick Current", tmp, callback=got_cur_dir.append)
            self.assertTrue(dlg.confirm())
            self.assertEqual(os.path.normcase(got_cur_dir[0]), os.path.normcase(os.path.abspath(tmp)))

            # 5. open_path (file OR folder in the same dialog)
            got_any_file: list[str] = []
            mgr.open_path("Pick Any", tmp, callback=got_any_file.append)
            idx_f1 = next(i for i, e in enumerate(dlg.entries) if e.name == "one.toml")
            dlg._select_index(idx_f1)
            self.assertTrue(dlg.confirm())
            self.assertEqual(os.path.normcase(got_any_file[0]), os.path.normcase(f1))

            got_any_dir: list[str] = []
            mgr.open_path("Pick Any Dir", tmp, callback=got_any_dir.append)
            idx_sub = next(i for i, e in enumerate(dlg.entries) if e.name == "sub_dir")
            dlg._select_index(idx_sub)
            self.assertTrue(dlg.confirm())
            self.assertEqual(os.path.normcase(got_any_dir[0]), os.path.normcase(sub))

            # open_path multiselect mixing folder + file
            got_any_mix: list[list[str]] = []
            mgr.open_path("Pick Mix", tmp, callback=got_any_mix.append, multiselect=True)
            idx_sub = next(i for i, e in enumerate(dlg.entries) if e.name == "sub_dir")
            idx_f1 = next(i for i, e in enumerate(dlg.entries) if e.name == "one.toml")
            dlg._select_index(idx_sub)
            dlg._select_index(idx_f1, ctrl=True)
            self.assertTrue(dlg.confirm())
            self.assertEqual({os.path.normcase(p) for p in got_any_mix[0]}, {os.path.normcase(sub), os.path.normcase(f1)})

    def test_desktop_app_file_dialog_mode_defaults_and_web_override(self) -> None:
        from imgui_kit.app import DesktopApp

        class _DummyApp(DesktopApp):
            def render_body(self) -> None:
                pass

        a_default = _DummyApp(app_id="test_fd_default", title="T")
        self.assertEqual(a_default.file_dialog_mode, "imgui")
        self.assertEqual(a_default.dialogs.mode, "imgui")

        a_native = _DummyApp(app_id="test_fd_native", title="T", file_dialog_mode="native")
        self.assertEqual(a_native.file_dialog_mode, "native")
        self.assertEqual(a_native.dialogs.mode, "native")

        # Web mode forces imgui dialog even if file_dialog_mode="native"
        a_web = _DummyApp(app_id="test_fd_web", title="T", file_dialog_mode="native", web_port=18765)
        self.assertEqual(a_web.dialogs.mode, "imgui")

    def test_imgui_file_dialog_headless_render_smoke(self) -> None:
        """Render ImGuiFileDialog in a headless ImGui context (exercises all draw calls)."""
        from imgui_bundle import imgui

        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, "folder_a"))
            with open(os.path.join(tmp, "sample.toml"), "w", encoding="utf-8") as fh:
                fh.write("x = 1\n")

            ctx = imgui.create_context()
            try:
                io = imgui.get_io()
                io.set_ini_filename("")
                io.display_size = imgui.ImVec2(1024, 680)
                io.delta_time = 1.0 / 60.0
                io.backend_flags |= imgui.BackendFlags_.renderer_has_textures

                mgr = NativeFileDialogManager(mode="imgui")
                mgr.add_bookmark("Temp", tmp)
                mgr.open_path("Render Smoke", tmp, ["TOML (*.toml)", "*.toml", "All", "*.*"])
                for _ in range(3):
                    imgui.new_frame()
                    imgui.begin("Host")
                    mgr.render()
                    imgui.end()
                    imgui.render()
                self.assertTrue(mgr.is_active())
                mgr.imgui_dialog.cancel()
                self.assertFalse(mgr.is_active())
            finally:
                imgui.destroy_context(ctx)

    def test_quick_places_merges_windows_quick_access_and_i18n(self) -> None:
        import imgui_kit.dialogs as dlg_mod

        with tempfile.TemporaryDirectory() as tmp:
            p1 = os.path.join(tmp, "pinned_proj")
            os.makedirs(p1)
            old_cache = dlg_mod._WIN_QA_CACHE
            old_is_win = dlg_mod._IS_WIN
            try:
                dlg_mod._IS_WIN = True
                dlg_mod._WIN_QA_CACHE = [("Workspace", p1)]
                places_zh = dlg_mod.list_quick_places("zh")
                places_en = dlg_mod.list_quick_places("en")
                places_ja = dlg_mod.list_quick_places("ja")

                self.assertEqual(places_zh[0][1], "用户目录")
                self.assertEqual(places_en[0][1], "Home")
                self.assertEqual(places_ja[0][1], "ホーム")
                self.assertTrue(any(lbl == "Workspace" and os.path.normcase(p) == os.path.normcase(p1) for _, lbl, p in places_zh))
            finally:
                dlg_mod._WIN_QA_CACHE = old_cache
                dlg_mod._IS_WIN = old_is_win


if __name__ == "__main__":
    unittest.main()
