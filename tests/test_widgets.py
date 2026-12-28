"""Unit tests for imgui_kit.signals and imgui_kit.widgets."""

from __future__ import annotations

import tempfile
import threading
import unittest
from pathlib import Path

from imgui_kit import (
    BUILTIN_ICONS,
    Card,
    CodeEditor,
    CollapsibleCard,
    ColorPickerButton,
    Column,
    CommandItem,
    CommandPalette,
    DataTable,
    FormGrid,
    IconButton,
    ImagePreview,
    LogConsole,
    MessageDialog,
    MetricCard,
    ModalDialog,
    PathPicker,
    ProgressModal,
    SearchInput,
    ShortcutDialog,
    Signal,
    Sparkline,
    SplitPane,
    StatusBadge,
    StatusBar,
    TabControl,
    TabItem,
    ToastManager,
    Toolbar,
    ToolbarButton,
    ToolbarCombo,
    TreeNode,
    TreeView,
    __version__,
    clear_ui_signal_queue,
    drain_ui_signals,
    render_content,
    resolve_bool,
    resolve_text,
)


class SignalTests(unittest.TestCase):
    def setUp(self) -> None:
        clear_ui_signal_queue()

    def test_connect_emit_disconnect(self) -> None:
        sig: Signal[[int, str]] = Signal()
        seen: list[tuple[int, str]] = []

        @sig.connect
        def slot_a(n: int, s: str) -> None:
            seen.append((n, s))

        sig.emit(1, "ok")
        self.assertEqual(seen, [(1, "ok")])

        sig.disconnect(slot_a)
        sig.emit(2, "ignored")
        self.assertEqual(seen, [(1, "ok")])

    def test_disconnect_during_emit_is_safe(self) -> None:
        sig: Signal[[str]] = Signal()
        seen: list[str] = []

        def once(msg: str) -> None:
            seen.append(msg)
            sig.disconnect(once)

        sig.connect(once)
        sig.emit("first")
        sig.emit("second")
        self.assertEqual(seen, ["first"])

    def test_thread_safe_emit_queued(self) -> None:
        sig: Signal[[int]] = Signal()
        received: list[int] = []
        sig.connect(received.append)

        def worker() -> None:
            for i in range(5):
                sig.emit_queued(i)

        t = threading.Thread(target=worker)
        t.start()
        t.join()

        self.assertEqual(received, [])
        count = drain_ui_signals()
        self.assertEqual(count, 5)
        self.assertEqual(received, [0, 1, 2, 3, 4])


class WidgetLogicTests(unittest.TestCase):
    def test_render_content_supports_widget_and_callable(self) -> None:
        calls: list[str] = []

        class MyWidget:
            def render(self) -> None:
                calls.append("widget")

        render_content(MyWidget())
        render_content(lambda: calls.append("fn"))
        render_content(None)
        self.assertEqual(calls, ["widget", "fn"])
        self.assertEqual(resolve_text(lambda: "hi"), "hi")
        self.assertTrue(resolve_bool(lambda: True))

    def test_tab_control_state_and_signals(self) -> None:
        events: list[str] = []
        tabs = TabControl(
            "##t",
            [
                TabItem("a", "Tab A", lambda: None),
                TabItem("b", lambda: "Tab B", lambda: None, badge=" *"),
            ],
            on_change=events.append,
        )
        self.assertEqual(tabs.active_key, "a")
        self.assertEqual(tabs.tabs[1].display_label(), "Tab B *")

        tabs.select("b")
        self.assertEqual(tabs.active_key, "b")
        self.assertEqual(events, ["b"])

        tabs.add_tab(TabItem("c", "Tab C", lambda: None), select=True)
        self.assertEqual(tabs.active_key, "c")
        self.assertEqual(events, ["b", "c"])

        tabs.remove_tab("c")
        self.assertEqual(tabs.active_key, "b")

    def test_data_table_filter_and_sort(self) -> None:
        rows = [
            {"name": "numpy", "ver": "2.1", "size": 1800},
            {"name": "flask", "ver": "3.1", "size": 240},
            {"name": "imgui-bundle", "ver": "1.93", "size": 4500},
        ]
        tbl = DataTable[dict](
            "##pkgs",
            [
                Column("name", "Name", lambda r: r["name"]),
                Column("size", "Size", lambda r: r["size"]),
            ],
            row_key=lambda r: r["name"],
        )
        tbl.set_search("im")
        filtered = tbl._filter_rows(rows)
        self.assertEqual([r["name"] for _, r in filtered], ["imgui-bundle"])

        tbl.set_search("")
        tbl._sort_col_idx = 1
        tbl._sort_desc = True
        sorted_rows = tbl._sort_rows(tbl._filter_rows(rows))
        self.assertEqual([r["name"] for _, r in sorted_rows], ["imgui-bundle", "numpy", "flask"])

        # Inline editing API
        self.assertFalse(tbl.editable)
        tbl.set_editable(True)
        self.assertTrue(tbl.editable)
        new_sz = tbl._apply_cell_edit(rows[0], tbl.columns[1], "2048")
        self.assertEqual(new_sz, 2048)
        self.assertEqual(rows[0]["size"], 2048)
        tbl.set_editable(False)
        self.assertFalse(tbl.editable)

    def test_split_pane_clamp_and_collapse(self) -> None:
        events: list[tuple[str, object]] = []
        sp = SplitPane(
            "##sp",
            lambda: None,
            lambda: None,
            size=250.0,
            min_size=150.0,
            max_size=400.0,
            on_resize=lambda v: events.append(("resize", v)),
            on_collapsed_changed=lambda c: events.append(("collapse", c)),
        )
        sp.pane_size = 999.0
        self.assertEqual(sp.pane_size, 400.0)
        sp.toggle_collapsed()
        self.assertTrue(sp.collapsed)
        self.assertEqual(events, [("resize", 400.0), ("collapse", True)])

    def test_log_console_thread_safe_and_ring_buffer(self) -> None:
        cleared = []
        con = LogConsole("##c", max_lines=100, on_clear=lambda: cleared.append(True))
        self.assertTrue(con.selectable)
        con.append("line 1\nline 2", "ok")
        self.assertEqual(len(con), 2)
        self.assertEqual(con.get_text(), "line 1\nline 2")
        con.clear()
        self.assertEqual(len(con), 0)
        self.assertEqual(cleared, [True])

    def test_toolbar_and_builtin_icons(self) -> None:
        for name in ("folder", "clock", "layers", "refresh", "sidebar", "console", "settings", "play", "stop"):
            self.assertIn(name, BUILTIN_ICONS)
        tb = Toolbar([
            ToolbarCombo("##cb", lambda: ["a", "b"], lambda: 0),
            IconButton("##ib", "refresh"),
            "|",
            ToolbarButton("##tb", "Run"),
        ])
        self.assertEqual(len(tb.items), 4)

    def test_p1_widgets_and_version(self) -> None:
        import re

        pyproject_text = (Path(__file__).resolve().parents[1] / "pyproject.toml").read_text(encoding="utf-8")
        m = re.search(r'^version\s*=\s*"([^"]+)"', pyproject_text, re.M)
        self.assertIsNotNone(m)
        self.assertEqual(__version__, m.group(1))

        paths: list[str] = []
        picker = PathPicker("##p", value="", mode="folder", on_change=paths.append)
        picker.value = r"C:\pixi_env"
        self.assertEqual(paths, [r"C:\pixi_env"])

        card = Card("##c", "Section")
        self.assertTrue(card.auto_height)

        confirmed: list[bool] = []
        msg = MessageDialog("##msg")
        msg.confirm("Delete?", "Proceed?", danger=True, on_confirm=lambda: confirmed.append(True))
        self.assertTrue(msg._modal._open_requested)
        msg._modal.confirmed.emit()
        self.assertEqual(confirmed, [True])

        badge = StatusBadge("Connected", tone="ok")
        bar = StatusBar("##sb", text="Ready", right_items=[badge, "v0.2.0"])
        bar.set_status("Done", tone="ok")
        self.assertEqual(bar.text, "Done")

        prev = ImagePreview("##prev")
        self.assertFalse(prev.has_image)
        self.assertEqual(prev.image_size, (0, 0))

        pm = ProgressModal("##pm")
        self.assertFalse(pm.active)
        pm.start("Exporting", "Step 1", 0.2)
        self.assertTrue(pm.active)
        pm.update(55, "Step 2")
        pm.finish()
        self.assertFalse(pm.active)

        sd = ShortcutDialog("##sd", "Shortcuts", [("General", [("Space", "Play")])])
        sd.open()
        self.assertTrue(sd._open_requested)

    def test_v05_widgets(self) -> None:
        tm = ToastManager()
        tid = tm.show("Saved", "ok", title="Done")
        self.assertTrue(tm.has_active)
        tm.dismiss(tid)
        self.assertFalse(tm.has_active)

        si = SearchInput("##si")
        seen_q: list[str] = []
        si.changed.connect(seen_q.append)
        si.value = "abc"
        self.assertEqual(seen_q, ["abc"])

        cp = ColorPickerButton("##cp", "#3B82F6")
        self.assertEqual(cp.hex, "#3B82F6")

        cc = CollapsibleCard("##cc", "Adv", expanded=True)
        toggles: list[bool] = []
        cc.toggled.connect(toggles.append)
        cc.expanded = False
        self.assertEqual(toggles, [False])

        pal = CommandPalette(
            "##pal",
            [
                CommandItem("a", "Open Settings", lambda: None, category="App"),
                CommandItem("b", "Switch Theme Nord", lambda: None, category="Theme"),
            ],
        )
        self.assertEqual([c.id for c in pal.filter_commands("theme nord")], ["b"])

        tv = TreeView("##tv")
        node = TreeNode("r", "Root", children=[TreeNode("c", "Child")])
        self.assertTrue(tv._matches(node, "child"))
        self.assertFalse(tv._matches(node, "missing"))

        fg = FormGrid("##fg")
        self.assertEqual(fg.label_width, 120.0)
        mc = MetricCard("##mc", "FPS", unit="FPS")
        self.assertIsInstance(mc._spark, Sparkline)

    def test_code_editor_file_io_and_signals(self) -> None:
        saved_texts: list[str] = []
        ed = CodeEditor("##ed", language="Python", on_save=saved_texts.append)
        ed.set_text("x = 1\n", mark_clean=True)
        self.assertFalse(ed.is_dirty)
        ed.text = "x = 2\n"
        self.assertTrue(ed.is_dirty)
        ed.mark_clean()
        self.assertFalse(ed.is_dirty)

        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "demo.toml"
            p.write_bytes(b"[workspace]\r\nname = 'demo'\r\n")
            ed.load_file(p)
            self.assertEqual(ed.language, "TOML")
            self.assertFalse(ed.is_dirty)
            ed.set_text("[workspace]\nname = 'updated'\n", mark_clean=False)
            self.assertTrue(ed.is_dirty)
            ed.save_file()
            self.assertFalse(ed.is_dirty)
            self.assertEqual(p.read_bytes(), b"[workspace]\r\nname = 'updated'\r\n")
            self.assertEqual(len(saved_texts), 1)

    def test_int_stepper_active_arrow_keys_reload_buffer(self) -> None:
        from imgui_bundle import imgui
        from imgui_kit import int_stepper

        ctx = imgui.create_context()
        try:
            io = imgui.get_io()
            io.display_size = (800, 600)
            io.delta_time = 1.0 / 60.0
            io.backend_flags |= imgui.BackendFlags_.renderer_has_textures

            val = 50

            def step(focus: bool = False, key: object | None = None, shift: bool = False) -> tuple[bool, int, bool, str | None]:
                nonlocal val
                io.add_key_event(imgui.Key.mod_shift, shift)
                if key is not None:
                    io.add_key_event(key, True)
                imgui.new_frame()
                imgui.begin("stepper_test")
                if focus:
                    imgui.set_keyboard_focus_here()
                changed, val = int_stepper("##s", val, 0, 1000, step=1, fast_step=10)
                active = imgui.is_item_active()
                aid = imgui.internal.get_active_id()
                st = imgui.internal.get_input_text_state(aid) if aid else None
                txt = st.get_text() if st is not None else None
                imgui.end()
                imgui.end_frame()
                if key is not None:
                    io.add_key_event(key, False)
                io.add_key_event(imgui.Key.mod_shift, False)
                return changed, val, active, txt

            step()
            step(focus=True)
            _, v, active, txt = step()
            self.assertTrue(active)
            self.assertEqual((v, txt), (50, "50"))

            ch, v, active, _ = step(key=imgui.Key.up_arrow)
            self.assertTrue(ch)
            self.assertEqual(v, 51)
            self.assertTrue(active)
            _, v, active, txt = step()
            self.assertTrue(active)
            self.assertEqual((v, txt), (51, "51"))

            ch, v, _, _ = step(key=imgui.Key.up_arrow, shift=True)
            self.assertTrue(ch)
            self.assertEqual(v, 61)
            _, v, active, txt = step()
            self.assertTrue(active)
            self.assertEqual((v, txt), (61, "61"))

            ch, v, _, _ = step(key=imgui.Key.down_arrow)
            self.assertTrue(ch)
            self.assertEqual(v, 60)
            _, v, active, txt = step()
            self.assertTrue(active)
            self.assertEqual((v, txt), (60, "60"))
        finally:
            imgui.destroy_context(ctx)

    def test_unified_tooltip_params_and_destroy_alias(self) -> None:
        from imgui_kit import (
            AudioWaveformWidget,
            SteppedSlider,
            SystemTrayIcon,
            ToolbarButton,
            ToolbarCombo,
        )

        # Dual tooltip / tooltip_text compatibility
        self.assertEqual(IconButton("##ib1", "folder", tooltip="A").tooltip_text, "A")
        self.assertEqual(IconButton("##ib2", "folder", tooltip_text="B").tooltip_text, "B")
        self.assertEqual(ToolbarButton("##tb1", "Go", tooltip="A").tooltip_text, "A")
        self.assertEqual(ToolbarButton("##tb2", "Go", tooltip_text="B").tooltip_text, "B")
        self.assertEqual(ToolbarCombo("##tc1", lambda: ["x"], lambda: 0, tooltip="A").tooltip_text, "A")
        self.assertEqual(ToolbarCombo("##tc2", lambda: ["x"], lambda: 0, tooltip_text="B").tooltip_text, "B")
        self.assertEqual(StatusBadge("OK", tooltip="A").tooltip_text, "A")
        self.assertEqual(StatusBadge("OK", tooltip_text="B").tooltip_text, "B")
        self.assertEqual(SteppedSlider("##sl1", tooltip="A").tooltip_text, "A")
        self.assertEqual(SteppedSlider("##sl2", tooltip_text="B").tooltip_text, "B")
        self.assertEqual(SystemTrayIcon(tooltip="TrayA").tooltip_text, "TrayA")
        self.assertEqual(SystemTrayIcon(tooltip_text="TrayB").tooltip_text, "TrayB")

        # Unified destroy() alias on AudioWaveformWidget
        aw = AudioWaveformWidget("##aw_destroy")
        aw.destroy()

    def test_trilingual_i18n_icons_fonts_and_config_store(self) -> None:
        import ast
        import re
        import tempfile
        from imgui_kit import (
            COLOR_KEYS,
            FontManager,
            ICON_KEYS,
            LayeredConfigStore,
            color_display_name,
            get_locale_dict,
            icon_display_name,
            list_locales,
            register_translations,
            t,
        )
        from imgui_kit.locales import en as en_loc, ja as ja_loc, zh as zh_loc

        # Centralized locale parity: zh == en == ja across all keys
        self.assertEqual(set(zh_loc.TRANSLATIONS), set(en_loc.TRANSLATIONS))
        self.assertEqual(set(zh_loc.TRANSLATIONS), set(ja_loc.TRANSLATIONS))
        self.assertIn("zh", list_locales())
        self.assertIn("en", list_locales())
        self.assertIn("ja", list_locales())
        self.assertEqual(len(get_locale_dict("en")), len(en_loc.TRANSLATIONS))

        # Every ICON_KEYS / COLOR_KEYS entry has zh, en, ja translations
        for lang in ("zh", "en", "ja"):
            for k, _ in ICON_KEYS:
                self.assertIn(f"icon.{k}", get_locale_dict(lang))
                self.assertTrue(icon_display_name(k, lang))
            for k, _ in COLOR_KEYS:
                self.assertIn(f"color.{k}", get_locale_dict(lang))
                self.assertTrue(color_display_name(k, lang))
        self.assertEqual(icon_display_name("folder", "en"), "Folder")
        self.assertEqual(icon_display_name("folder", "ja"), "フォルダ")
        self.assertEqual(color_display_name("accent", "en"), "Accent Blue")
        self.assertEqual(color_display_name("accent", "ja"), "アクセント青")

        # FontManager default display name localized
        fm = FontManager()
        self.assertEqual(fm._font_display_name("", lang="zh"), "系统默认")
        self.assertEqual(fm._font_display_name("", lang="en"), "System Default")
        self.assertEqual(fm._font_display_name("", lang="ja"), "システム既定")

        # LayeredConfigStore messages localized
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            user = Path(tmp) / "user"
            repo.mkdir()
            (repo / "a.toml").write_text("x = 1\n", encoding="utf-8")
            store = LayeredConfigStore(repo, user)
            self.assertEqual(store.source_label("a.toml", lang="zh"), "仓库默认")
            self.assertEqual(store.source_label("a.toml", lang="en"), "Repo Default")
            self.assertEqual(store.source_label("a.toml", lang="ja"), "リポジトリ既定")
            ok_en, msg_en = store.reset_to_default("a.toml", lang="en")
            self.assertFalse(ok_en)
            self.assertIn("already using", msg_en)
            ok_ja, msg_ja = store.sync_to_repo("a.toml", lang="ja")
            self.assertFalse(ok_ja)
            self.assertIn("存在しません", msg_ja)

        # Custom runtime translation registration (and fallback to en for missing keys)
        register_translations("ko", {"common.ok": "확인"})
        self.assertEqual(t("common.ok", "ko"), "확인")
        self.assertEqual(t("common.cancel", "ko"), "Cancel")

        # Architectural guard: zero non-docstring CJK string literals outside imgui_kit/locales/ and demo.py
        pkg_root = Path(__file__).resolve().parents[1] / "imgui_kit"
        offenders: list[tuple[str, int, str]] = []
        for f in sorted(pkg_root.rglob("*.py")):
            if f.name == "demo.py" or "locales" in f.parts:
                continue
            tree = ast.parse(f.read_text(encoding="utf-8"), filename=str(f))
            doc_nodes = set()
            for n in ast.walk(tree):
                if isinstance(n, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                    if (
                        n.body
                        and isinstance(n.body[0], ast.Expr)
                        and isinstance(n.body[0].value, ast.Constant)
                        and isinstance(n.body[0].value.value, str)
                    ):
                        doc_nodes.add(id(n.body[0].value))
            for n in ast.walk(tree):
                if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in doc_nodes:
                    if re.search(r"[\u3040-\u30ff\u4e00-\u9fff]", n.value):
                        offenders.append((str(f.relative_to(pkg_root)), n.lineno, n.value))
        self.assertEqual(offenders, [], f"Found hardcoded CJK strings outside locales/: {offenders}")


if __name__ == "__main__":
    unittest.main()
