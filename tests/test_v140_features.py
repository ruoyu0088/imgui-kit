"""Unit and headless ImGui render tests for imgui-kit v1.4.0 features."""

from __future__ import annotations

from pathlib import Path
import tempfile
import unittest

from imgui_bundle import ImVec2, imgui
from PIL import Image

import imgui_kit
from imgui_kit import (
    ANNOTATION_COLORS,
    BUILTIN_ICONS,
    DARK_THEME,
    Annotation,
    AnnotationHistory,
    CodeEditor,
    FontManager,
    ImageAnnotationCanvas,
    LayeredConfigStore,
    TabControl,
    TabItem,
    TomlEditorPanel,
    annotation_bbox,
    deep_merge_dicts,
    draw_pixel_magnifier,
    draw_vector_icon,
    get_annotation_handles,
    hit_test_annotation,
    hit_test_handle,
    icon_tool_button,
    merge_table_list,
    move_annotation,
    render_annotations_pil,
    resize_annotation,
    sample_mosaic_grid,
    toolbar_separator,
)


class V140FeatureTests(unittest.TestCase):
    def test_v140_top_level_exports(self) -> None:
        names = [
            "Annotation",
            "AnnotationHistory",
            "ANNOTATION_COLORS",
            "ImageAnnotationCanvas",
            "annotation_bbox",
            "get_annotation_handles",
            "hit_test_handle",
            "hit_test_annotation",
            "move_annotation",
            "resize_annotation",
            "sample_mosaic_grid",
            "render_annotations_pil",
            "draw_builtin_icon",
            "icon_tool_button",
            "toolbar_separator",
            "draw_pixel_magnifier",
            "LayeredConfigStore",
            "deep_merge_dicts",
            "merge_table_list",
            "read_toml_dict",
        ]
        for n in names:
            self.assertIn(n, imgui_kit.__all__, f"{n} missing from __all__")
            self.assertTrue(hasattr(imgui_kit, n), f"{n} missing from imgui_kit")

    def test_annotation_history_and_geometry(self) -> None:
        hist = AnnotationHistory()
        r = Annotation(kind="rect", rect=(20, 30, 120, 90))
        e = Annotation(kind="ellipse", rect=(150, 40, 250, 120))
        ar = Annotation(kind="arrow", rect=(10, 150, 110, 150))
        pen = Annotation(kind="pen", points=[(5, 5), (15, 15), (25, 15)])
        txt = Annotation(kind="text", rect=(40, 200, 40, 200), text="Hello 你好", font_size=24)

        idx_r = hist.push(r)
        idx_e = hist.push(e)
        hist.push(ar)
        hist.push(pen)
        hist.push(txt)
        self.assertEqual(len(hist.items), 5)
        self.assertTrue(hist.can_undo())

        # Solid interior hit test on rect & ellipse
        self.assertEqual(hit_test_annotation(hist.items, 70, 60), idx_r)
        self.assertEqual(hit_test_annotation(hist.items, 200, 80), idx_e)
        # Arrow segment hit
        self.assertEqual(hit_test_annotation(hist.items, 60, 152), 2)
        # Pen hit
        self.assertEqual(hit_test_annotation(hist.items, 10, 10), 3)
        # Miss
        self.assertIsNone(hit_test_annotation(hist.items, 380, 380))

        # 8 handles on rect, 2 handles on arrow, 0 on text
        self.assertEqual(len(get_annotation_handles(r)), 8)
        self.assertEqual(len(get_annotation_handles(ar)), 2)
        self.assertEqual(len(get_annotation_handles(txt)), 0)
        self.assertEqual(hit_test_handle(r, 120, 90), "se")
        self.assertEqual(hit_test_handle(ar, 110, 150), "end")

        # Move & resize with snapshot undo/redo
        hist.snapshot()
        move_annotation(hist.items[0], 10, -5, 400, 300)
        self.assertEqual(hist.items[0].rect, (30, 25, 130, 85))
        resize_annotation(hist.items[0], "se", 160, 110, 400, 300)
        self.assertEqual(annotation_bbox(hist.items[0]), (30, 25, 160, 110))

        self.assertTrue(hist.undo())
        self.assertEqual(hist.items[0].rect, (20, 30, 120, 90))
        self.assertTrue(hist.redo())
        self.assertEqual(annotation_bbox(hist.items[0]), (30, 25, 160, 110))

        # Delete & clear undoable
        self.assertTrue(hist.delete(0))
        self.assertEqual(len(hist.items), 4)
        hist.clear(record_undo=True)
        self.assertEqual(len(hist.items), 0)
        self.assertTrue(hist.undo())
        self.assertEqual(len(hist.items), 4)

    def test_mosaic_sampling_and_pil_export(self) -> None:
        base = Image.new("RGB", (160, 120), (30, 60, 90))
        cells = sample_mosaic_grid(base, (10, 10, 90, 70), block_size=10)
        self.assertGreater(len(cells), 0)
        self.assertEqual(cells[0][4], (30, 60, 90))

        annos = [
            Annotation(kind="rect", color=ANNOTATION_COLORS[0][1], thickness=3, rect=(10, 10, 60, 50)),
            Annotation(kind="ellipse", color=ANNOTATION_COLORS[2][1], thickness=2, rect=(70, 10, 140, 60)),
            Annotation(kind="arrow", color=ANNOTATION_COLORS[3][1], thickness=3, rect=(10, 80, 100, 100)),
            Annotation(kind="pen", color=ANNOTATION_COLORS[1][1], thickness=3, points=[(5, 5), (20, 25), (40, 20)]),
            Annotation(kind="mosaic", rect=(80, 70, 140, 110), mosaic_size=8),
            Annotation(kind="text", color=(255, 255, 255, 255), rect=(12, 52, 12, 52), text="测试 Hi", font_size=18),
        ]
        out = render_annotations_pil(base, annos)
        self.assertEqual(out.size, (160, 120))
        self.assertEqual(out.mode, "RGB")

    def test_builtin_icons_expanded(self) -> None:
        required = (
            "back", "undo", "redo", "trash", "clear", "copy", "refresh",
            "cursor", "rect", "ellipse", "arrow", "pen", "mosaic", "text",
            "fullscreen", "multi", "magic", "crosshair", "edit_text",
            "merge_bbox", "merge_v", "merge_h", "merge_pack",
        )
        for key in required:
            self.assertIn(key, BUILTIN_ICONS, f"{key} missing from BUILTIN_ICONS")

    def test_layered_config_store_and_dual_layer_toml_editor(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo_dir = root / "configs"
            user_dir = root / "configs.local"
            repo_dir.mkdir()
            (repo_dir / "app.toml").write_text('[app]\nname = "default"\ncount = 1\n', encoding="utf-8")
            (repo_dir / "only_repo.toml").write_text("flag = true\n", encoding="utf-8")
            user_dir.mkdir()
            (user_dir / "app.toml").write_text("[app]\ncount = 99\n", encoding="utf-8")
            (user_dir / "local_custom.toml").write_text("custom = 1\n", encoding="utf-8")

            store = LayeredConfigStore(repo_dir, user_dir)
            self.assertFalse(store.is_direct_repo_mode)
            self.assertEqual(store.source_kind("app.toml"), "override")
            self.assertEqual(store.source_kind("only_repo.toml"), "default")
            self.assertEqual(store.source_kind("local_custom.toml"), "local_only")
            self.assertEqual(store.source_kind("missing.toml"), "missing")

            merged = store.read_merged_toml("app.toml")
            self.assertEqual(merged["app"]["name"], "default")
            self.assertEqual(merged["app"]["count"], 99)

            self.assertEqual(deep_merge_dicts({"a": {"x": 1, "y": 2}}, {"a": {"y": 9}}), {"a": {"x": 1, "y": 9}})
            ml = merge_table_list([{"id": "1", "v": 1}], [{"id": "1", "v": 2}, {"id": "2", "v": 3}], lambda d: d.get("id"))
            self.assertEqual(ml, [{"id": "1", "v": 2}, {"id": "2", "v": 3}])

            listed = dict(store.list_toml_files(recursive=True))
            self.assertEqual(set(listed.keys()), {"app.toml", "only_repo.toml", "local_custom.toml"})

            # Dual-layer TomlEditorPanel
            panel = TomlEditorPanel(config_store=store)
            panel.select_file(store.user_path("app.toml"))
            self.assertEqual(panel.view_layer, "local")
            self.assertTrue(panel.switch_layer("repo"))
            self.assertEqual(panel.view_layer, "repo")
            # Saving repo file with confirm_repo=True opens confirmation instead of writing immediately
            self.assertTrue(panel.save_current('[app]\nname = "edited_repo"\n', confirm_repo=True))
            self.assertIn('name = "default"', (repo_dir / "app.toml").read_text(encoding="utf-8"))

            # Reset to default deletes local override
            ok, _msg = store.reset_to_default("app.toml")
            self.assertTrue(ok)
            self.assertEqual(store.source_kind("app.toml"), "default")

    def test_headless_render_all_v140_widgets_and_font_variants(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo_dir = root / "configs"
            user_dir = root / "configs.local"
            repo_dir.mkdir()
            (repo_dir / "demo.toml").write_text("[demo]\nval = 1\n", encoding="utf-8")
            store = LayeredConfigStore(repo_dir, user_dir)

            ctx = imgui.create_context()
            try:
                io = imgui.get_io()
                io.set_ini_filename("")
                io.display_size = ImVec2(1100, 720)
                io.delta_time = 1.0 / 60.0
                io.backend_flags |= imgui.BackendFlags_.renderer_has_textures

                fm = FontManager(ui_size=16.0, mono_size=15.0)
                fm.register_ui_variant("large_input", delta_px=4.0)
                fm.register_ui_variant("title_xl", size_px=22.0)
                fm.load_fonts()
                imgui_kit.set_ui_context(theme=DARK_THEME, fonts=fm)
                f_lg, sz_lg = fm.get_ui_variant("large_input")
                f_xl, sz_xl = fm.get_ui_variant("title_xl")
                self.assertIsNotNone(f_lg)
                self.assertEqual(sz_lg, 20.0)
                self.assertIsNotNone(f_xl)
                self.assertEqual(sz_xl, 22.0)

                tabs = TabControl(
                    "##t_compact",
                    [
                        TabItem("t1", "Home", icon="folder", tooltip="Home tab"),
                        TabItem("t2", "Tools", icon="magic", tooltip="Tools tab"),
                        TabItem("t3", "Edit", icon="pen"),
                        TabItem("t4", "Grid", icon="merge_pack"),
                        TabItem("t5", "Settings", icon="settings", tooltip="F5 tab"),
                    ],
                    group_every=4,
                    fkey_shortcuts=True,
                )
                anno_canvas = ImageAnnotationCanvas("##ac_smoke")
                img = Image.new("RGB", (200, 120), (40, 80, 120))
                anno_canvas.set_image(img)
                anno_canvas.history.push(Annotation(kind="rect", rect=(20, 20, 100, 80)))
                anno_canvas.history.push(Annotation(kind="mosaic", rect=(110, 20, 180, 80), mosaic_size=8))

                ed = CodeEditor("##ce_h", text="a = 1\nb = 2\n", language="Python", show_toolbar=True)
                toml_panel = TomlEditorPanel(config_store=store)

                imgui.new_frame()
                imgui.begin("V140Smoke")
                with fm.use_ui_variant("large_input"):
                    imgui.text("Large native variant text")
                w_compact = tabs.measure_width("icon_compact")
                self.assertGreater(w_compact, 100.0)
                tabs.render_tabs("icon_compact", theme=DARK_THEME)

                icon_tool_button("##tb1", "magic", DARK_THEME, active=True, label="2 Smart", tooltip="Smart")
                toolbar_separator(DARK_THEME)
                icon_tool_button("##tb2", "trash", DARK_THEME, disabled=True, badge="X", tooltip="Disabled tip")
                dl = imgui.get_window_draw_list()
                draw_vector_icon(dl, 10.0, 10.0, 24.0, "mosaic", "teal", DARK_THEME)
                hex_c = draw_pixel_magnifier(
                    dl,
                    1,
                    img,
                    50,
                    50,
                    ImVec2(200.0, 200.0),
                    zoom=4,
                    selection_rect=(10, 10, 90, 70),
                    theme=DARK_THEME,
                )
                self.assertEqual(hex_c, "#285078")

                ed.render(width=-1.0, height=180.0, theme=DARK_THEME)
                anno_canvas.render(width=400.0, height=220.0, theme=DARK_THEME)
                toml_panel.render(DARK_THEME)
                imgui.end()
                imgui.render()

                exported = anno_canvas.export_image()
                self.assertEqual(exported.size, (200, 120))
                anno_canvas.destroy()
            finally:
                imgui.destroy_context(ctx)


if __name__ == "__main__":
    unittest.main()
