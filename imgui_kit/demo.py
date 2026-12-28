"""Interactive showcase demonstrating all features of imgui-kit.

Run directly with:
    python -m imgui_kit.demo
    python -m imgui_kit.demo --theme nord --lang en
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
import datetime
import math
import threading
import time
from typing import Any

from imgui_bundle import ImVec2, imgui

from . import (
    AudioWaveformWidget,
    BUILTIN_ICONS,
    Card,
    CodeEditor,
    CollapsibleCard,
    ColorPickerButton,
    Column,
    CommandItem,
    CommandPalette,
    DataForm,
    DataGrid,
    DataTable,
    DesktopApp,
    FieldSpec,
    FormGrid,
    IconButton,
    ImageCompareView,
    ImagePreview,
    InteractiveImageCanvas,
    LogConsole,
    MessageDialog,
    MetricCard,
    ModalDialog,
    PathPicker,
    ProgressModal,
    SearchInput,
    ShortcutDialog,
    Signal,
    SplitPane,
    StatusBadge,
    StatusBar,
    SteppedSlider,
    SvgViewer,
    TabControl,
    TabItem,
    ThemeConfig,
    ThemePalette,
    Toolbar,
    ToolbarButton,
    ToolbarCombo,
    TreeNode,
    TreeView,
    __version__,
    accent_button,
    danger_button,
    int_stepper,
    list_themes,
    purple_button,
    success_button,
    teal_button,
    theme_display_name,
)

_LANG_CODES = ("zh", "en", "ja")
_LANG_LABELS = ["中文", "English", "日本語"]

_SAMPLE_SNIPPETS: dict[str, str] = {
    "Python": '''"""Example imgui-kit DesktopApp with Signal & TabControl."""
from imgui_bundle import imgui
from imgui_kit import DesktopApp, Signal, TabControl, TabItem, accent_button


class HelloApp(DesktopApp):
    def __init__(self) -> None:
        super().__init__(app_id="Demo.Hello", title="Hello imgui-kit")
        self.count = 0
        self.clicked: Signal[[int]] = Signal()
        self.clicked.connect(lambda n: print(f"Clicked {n} times"))

    def render_body(self) -> None:
        with accent_button(self.theme):
            if imgui.button(f"Click me ({self.count})"):
                self.count += 1
                self.clicked.emit(self.count)
''',
    "TOML": '''[build-system]
requires = ["setuptools>=61.0"]
build-backend = "setuptools.build_meta"

[project]
name = "imgui-kit"
version = "0.3.0"
requires-python = ">=3.10"
dependencies = ["imgui-bundle>=1.93"]
''',
    "JSON": '''{
  "name": "imgui-kit",
  "version": "0.3.0",
  "themes": 12,
  "languages": ["zh", "en", "ja"],
  "features": ["DesktopApp", "TabControl", "Toolbar", "DataTable", "SplitPane", "LogConsole", "CodeEditor"]
}
''',
    "C++": '''#include <iostream>
#include <vector>

int main() {
    std::vector<int> values = {1, 2, 3, 5, 8, 13};
    for (int v : values) {
        std::cout << "fib = " << v << "\\n";
    }
    return 0;
}
''',
    "Markdown": '''# imgui-kit Showcase

- **Borderless Win11 Shell** with native Aero Snap (`Win+Up/Down/Left/Right`)
- **12 Trilingual Themes** + app-pinned `ThemeConfig`
- **Reusable Widgets**: `TabControl`, `Toolbar`, `DataTable`, `SplitPane`, `LogConsole`, `CodeEditor`
''',
}


def _build_sample_rows(count: int = 120) -> list[dict[str, Any]]:
    kinds = ("conda", "pypi", "editable", "system")
    statuses = ("Latest", "Update", "Dev", "Pinned")
    names = (
        "imgui-bundle", "imgui-kit", "numpy", "scipy", "flask", "httpx",
        "pydantic", "rich", "pillow", "pyyaml", "pytest", "ruff",
        "mypy", "uvicorn", "fastapi", "sqlalchemy", "click", "tomlkit",
    )
    rows: list[dict[str, Any]] = []
    for i in range(count):
        base = names[i % len(names)]
        suffix = "" if i < len(names) else f"-{i // len(names) + 1}"
        rows.append(
            {
                "id": f"pkg_{i}",
                "name": f"{base}{suffix}",
                "version": f"{(i % 4) + 1}.{(i * 3) % 12}.{i % 9}",
                "kind": kinds[i % len(kinds)],
                "size_kb": 120 + ((i * 731) % 28000),
                "status": statuses[i % len(statuses)],
            }
        )
    return rows


def _make_procedural_rgba(pattern: str, w: int = 96, h: int = 96) -> bytes:
    buf = bytearray(w * h * 4)
    for y in range(h):
        for x in range(w):
            i = (y * w + x) * 4
            if pattern == "pixel":
                cx, cy = (x // 6) - 8, (y // 6) - 8
                d = math.hypot(cx, cy)
                if d < 5.2:
                    r, g, b = 250, 204, 21
                elif d < 6.8:
                    r, g, b = 59, 130, 246
                else:
                    chk = ((x // 6) + (y // 6)) % 2
                    r, g, b = (30, 41, 59) if chk else (15, 23, 42)
            elif pattern == "plasma":
                v = (
                    math.sin(x * 0.12)
                    + math.sin(y * 0.12)
                    + math.sin((x + y) * 0.08)
                ) / 3.0
                r = int(127 + 127 * math.sin(v * math.pi))
                g = int(127 + 127 * math.sin(v * math.pi + 2.1))
                b = int(127 + 127 * math.sin(v * math.pi + 4.2))
            else:  # gradient
                r = int(x * 255 / max(1, w - 1))
                g = int(y * 255 / max(1, h - 1))
                b = 215
            buf[i] = max(0, min(255, r))
            buf[i + 1] = max(0, min(255, g))
            buf[i + 2] = max(0, min(255, b))
            buf[i + 3] = 255
    return bytes(buf)


class ImGuiKitDemoApp(DesktopApp):
    """Full-featured interactive showcase of every imgui-kit component."""

    def __init__(
        self,
        *,
        initial_theme: str = "dark",
        initial_lang: str = "zh",
        single_instance: bool = True,
        minimize_to_tray: bool = True,
    ) -> None:
        self._lang_idx = _LANG_CODES.index(initial_lang) if initial_lang in _LANG_CODES else 0
        self._compact_style = False

        super().__init__(
            app_id="ImGuiKit.ShowcaseDemo",
            title=f"imgui-kit v{__version__} Showcase",
            window_title="imgui-kit Showcase",
            size=(1240, 800),
            min_size=(900, 600),
            default_theme=initial_theme,
            restore_geometry=False,
            single_instance=single_instance,
            minimize_to_tray=minimize_to_tray,
            tray_tooltip=f"imgui-kit v{__version__} Showcase",
        )

        # ---- State ----
        self._stepper_val = 42
        self._worker_running = False
        self._worker_progress: float | None = None
        self._preview_pattern = "gradient"
        self._rows = _build_sample_rows(120)
        self._editor_langs = list(_SAMPLE_SNIPPETS.keys())
        self._editor_lang_idx = 0

        # ---- Thread-safe Signals ----
        self.job_progress: Signal[[float, str]] = Signal()
        self.job_finished: Signal[[str]] = Signal()
        self.job_progress.connect(self._on_job_progress)
        self.job_finished.connect(self._on_job_finished)

        # ---- LogConsole ----
        self.console = LogConsole(
            "##demo_console",
            title=lambda: self._t("控制台日志", "Console Log", "コンソールログ"),
            show_filter=True,
            on_clear=lambda: self.statusbar.set_status(self._t("日志已清空", "Log cleared", "ログをクリアしました"), "muted"),
        )
        self.console.append(f"imgui-kit v{__version__} showcase started.", "ok")
        self.console.append("Try switching themes, languages, fonts, dragging edges, or Win+Left/Right/Up!", "info")

        # ---- Dialogs ----
        self.msg = MessageDialog("##demo_msg")
        self.busy_modal = ProgressModal("##demo_busy_modal", width=400.0)
        self.shortcuts_modal = ShortcutDialog(
            "##demo_shortcuts",
            title=lambda: self._t("键盘快捷键一览", "Keyboard Shortcuts", "キーボードショートカット"),
            groups=[
                (
                    "Window & Shell",
                    [
                        ("Win + Up / Down", "Maximize / Restore"),
                        ("Win + Left / Right", "Aero Snap left / right half"),
                        ("Win + Z", "Windows 11 Snap Layouts"),
                        ("Double-Click Titlebar", "Toggle Maximize / Restore"),
                    ],
                ),
                (
                    "Demo & Editor",
                    [
                        ("F1", "Open this ShortcutDialog"),
                        ("Ctrl + S", "Emit CodeEditor.saved signal"),
                        ("Ctrl + F", "Open CodeEditor Find & Replace"),
                    ],
                ),
            ],
            size=(520.0, 340.0),
            key_col_width=185.0,
        )
        self._custom_modal_text = "Hello from ModalDialog!"
        self.custom_modal = ModalDialog(
            "##demo_custom_modal",
            title=lambda: self._t("自定义模态弹窗", "Custom ModalDialog", "カスタムモーダル"),
            content=self._render_custom_modal_body,
            size=(440.0, 0.0),
            on_confirm=lambda: self.console.append(f"Modal confirmed: {self._custom_modal_text}", "ok"),
            on_cancel=lambda: self.console.append("Modal cancelled.", "muted"),
        )

        # ---- PathPickers ----
        self.file_picker = PathPicker(
            "##demo_file_picker",
            value="",
            mode="file",
            label=lambda: self._t("选择文件:", "File:", "ファイル:"),
            hint=lambda: self._t("选择一个文件或图片...", "Pick a file or image...", "ファイルまたは画像を選択..."),
            filters=["All Files", "*.*", "Images", "*.png *.jpg *.bmp"],
            show_open_btn=True,
            on_change=lambda p: self.console.append(f"File selected: {p}", "info"),
        )
        self.folder_picker = PathPicker(
            "##demo_folder_picker",
            value="",
            mode="folder",
            label=lambda: self._t("选择目录:", "Folder:", "フォルダー:"),
            hint=lambda: self._t("选择一个工作目录...", "Pick a workspace folder...", "フォルダーを選択..."),
            show_open_btn=True,
            on_change=lambda p: self.console.append(f"Folder selected: {p}", "info"),
        )
        self.image_picker = PathPicker(
            "##demo_img_picker",
            value="",
            mode="file",
            label=lambda: self._t("加载本地图片:", "Load Image:", "画像を読み込む:"),
            filters=["Images", "*.png *.jpg *.bmp"],
            on_change=self._on_load_image_file,
        )

        # ---- ImagePreview ----
        self.preview = ImagePreview("##demo_preview", nearest=False)

        # ---- DataTable ----
        self.table = DataTable[dict[str, Any]](
            "##demo_table",
            [
                Column("name", lambda: self._t("包名", "Package", "パッケージ"), lambda r: r["name"], width=190),
                Column("version", lambda: self._t("版本", "Version", "バージョン"), lambda r: r["version"], width=100),
                Column("kind", lambda: self._t("类型", "Kind", "種類"), lambda r: r["kind"], width=95, align="center"),
                Column(
                    "size_kb",
                    lambda: self._t("大小 (KB)", "Size (KB)", "サイズ (KB)"),
                    lambda r: r["size_kb"],
                    width=110,
                    align="right",
                    cell_renderer=lambda r, _i: imgui.text_unformatted(f"{r['size_kb']:,} KB"),
                ),
                Column(
                    "status",
                    lambda: self._t("状态", "Status", "状態"),
                    lambda r: r["status"],
                    stretch=True,
                    cell_renderer=self._render_status_cell,
                ),
            ],
            row_key=lambda r: r["id"],
            searchable=True,
            multi_select=True,
            editable=True,
            on_select=self._on_table_select,
            on_double_click=self._on_table_activate,
            on_cell_edited=self._on_table_cell_edited,
            context_menu=self._render_table_context_menu,
        )

        # ---- CodeEditor ----
        self.editor = CodeEditor(
            "##demo_code_editor",
            text=_SAMPLE_SNIPPETS["Python"],
            language="Python",
            show_toolbar=True,
            on_change=lambda _t: None,
            on_save=self._on_editor_save,
        )

        # ---- CommandPalette (Ctrl+K) ----
        self.cmd_palette = CommandPalette(
            "##demo_cmd_palette",
            commands=[
                CommandItem("tab_widgets", "Go to Widgets", lambda: self.main_tabs.select("widgets"), category="Navigate"),
                CommandItem("tab_table", "Go to DataTable", lambda: self.main_tabs.select("table"), category="Navigate"),
                CommandItem("tab_editor", "Go to CodeEditor", lambda: self.main_tabs.select("editor"), category="Navigate"),
                CommandItem("tab_dash", "Go to Dashboard & Tree", lambda: self.main_tabs.select("dashboard"), category="Navigate"),
                CommandItem("tab_media", "Go to Media & Signals", lambda: self.main_tabs.select("media"), category="Navigate"),
                CommandItem("toast_ok", "Show Success Toast", lambda: self.toast("Saved successfully!", "ok", title="Toast"), category="Demo"),
                CommandItem("toast_warn", "Show Warning Toast", lambda: self.toast("Disk space below 10%", "warn", title="Warning"), category="Demo"),
                CommandItem("progress", "Run ProgressModal Demo", self._start_progress_modal_demo, category="Demo"),
                CommandItem("compact", "Toggle Compact ThemeConfig", self._toggle_compact_style, category="Theme"),
                CommandItem("fonts", "Open Font Settings", self.fonts.open_modal, category="Theme"),
                CommandItem("shortcuts", "Show Keyboard Shortcuts", self.shortcuts_modal.open, category="Help", shortcut="F1"),
            ],
            on_execute=lambda c: self.console.append(f"CommandPalette executed: {c.id}", "ok"),
        )
        for pal in list_themes():
            self.cmd_palette.add_command(
                CommandItem(f"theme_{pal.name}", f"Switch Theme: {pal.name}", lambda n=pal.name: self.request_theme(n), category="Theme")
            )

        # ---- FormGrid / SearchInput / ColorPickerButton / CollapsibleCard ----
        self.demo_search = SearchInput("##demo_search_box", hint=lambda: self._t("过滤演示项...", "Filter demo items...", "項目を検索..."), on_submit=lambda q: self.toast(f"Search: {q}", "info"))
        self.demo_color = ColorPickerButton("##demo_color", "#3B82F6", on_change=lambda _c: self.console.append(f"ColorPicker -> {self.demo_color.hex}", "info"))
        self.demo_accordion = CollapsibleCard("##demo_acc", lambda: self._t("可折叠高级选项 (CollapsibleCard)", "Collapsible Advanced Options", "折りたたみカード"), expanded=True)
        self._form_host = "192.168.31.142"
        self._form_port = 8080

        @dataclass
        class _DemoFormData:
            name: str = "Renderer-01"
            quality: str = "High"
            mode: str = "GPU"
            enabled: bool = True
            threads: int = 8
            exposure: float = 1.25
            offset_2d: tuple[float, float] = (128.0, 64.0)
            camera_pos: tuple[float, float, float] = (0.0, 2.5, -6.0)
            tint: str = "#3B82F6"
            release_date: datetime.date = datetime.date(2026, 12, 18)
            due_date: str = "2027-01-15"
            start_time: datetime.time = datetime.time(9, 30, 0)

        self._demo_form_data = _DemoFormData()
        self.data_form = DataForm(
            "##demo_data_form",
            self._demo_form_data,
            fields={
                "name": FieldSpec(section="DataForm", hint="Instance name..."),
                "quality": FieldSpec(editor="combo", options=["Low", "Medium", "High", "Ultra"]),
                "mode": FieldSpec(editor="radio", options=["CPU", "GPU", "Auto"]),
                "threads": FieldSpec(editor="slider_int", min_val=1, max_val=32),
                "exposure": FieldSpec(editor="slider_float", min_val=0.1, max_val=4.0, fmt="%.2f"),
                "due_date": FieldSpec(editor="date_input"),
            },
            label_width=130.0,
            on_field_changed=lambda k, v: self.console.append(f"DataForm[{k}] -> {v!r}", "info"),
        )

        # ---- TreeView + MetricCards / Sparklines ----
        self._table_modes = ["DataTable", "DataGrid (dict)", "DataGrid (dataclass)", "DataGrid (pandas)", "DataGrid (polars)", "DataGrid (numpy)"]
        self._table_mode_idx = 0
        self.data_grid = DataGrid(
            "##demo_data_grid",
            data=[dict(r) for r in self._rows[:20]],
            searchable=True,
            editable=True,
            show_csv_actions=True,
            on_cell_edited=lambda row, col, val: self.console.append(f"DataGrid edited [{col}] -> {val!r}", "ok"),
        )

        # ---- Tier 1 Media & Ergonomic Widgets Demo ----
        self.stepped_gain = SteppedSlider(
            "##demo_sl_gain",
            lambda: self._t("对比度增益", "Contrast Gain", "コントラスト"),
            value=1.40,
            min_val=0.40,
            max_val=3.00,
            step=0.10,
            tooltip_text=lambda: self._t("支持鼠标拖动、直接输入、[-]/[+] 及键盘方向键微调", "Slider + input + [-]/[+] + arrow keys", "スライダー・直接入力・矢印キー対応"),
            on_change=lambda _v: self._refresh_compare_demo(),
        )
        self.stepped_steps = SteppedSlider(
            "##demo_sl_steps",
            lambda: self._t("整数步进", "Integer Steps", "整数ステップ"),
            value=16,
            min_val=2,
            max_val=64,
            step=2,
            is_int=True,
            tooltip_text=lambda: self._t("按住 Shift + 方向键可 10 倍步进", "Hold Shift + arrow keys for 10x step", "Shift + 矢印キーで 10 倍ステップ"),
        )
        self.compare_view = ImageCompareView(
            "##demo_compare",
            title=lambda: self._t("大图对比查看", "Compare Viewer", "比較ビューア"),
            height=290.0,
        )
        self.audio_wave = AudioWaveformWidget(
            "##demo_audio_wave",
            label=lambda: self._t(
                "交互式音频波形 (流式播放/暂停 / 变速不变调 0.5x~2.0x / 快进快退 / 快捷键 / 录音 / WAV & MP3)",
                "AudioWaveformWidget (Stream Play/Pause / Pitch-Preserving Speed / Seek / Shortcuts / Record / Export)",
                "インタラクティブ音声波形 (再生・一時停止 / 音程維持速度 / シーク / ショートカット)",
            ),
            sample_rate=24000,
            height=110.0,
            allow_record=True,
            allow_export=True,
            enable_shortcuts=True,
        )
        self.svg_viewer = SvgViewer(
            "##demo_svg_viewer",
            label=lambda: self._t("2K SVG 矢量图预览 (支持白底/透明格 / 导出 SVG & PNG)", "SvgViewer (2K Preview / BG Toggle / Export SVG & PNG)", "2K SVG ビューア"),
            height=290.0,
        )
        self.media_tabs = TabControl(
            "##demo_media_tabs",
            [
                TabItem("compare", lambda: self._t("步进滑块与图像对比", "Slider & Compare", "スライダー・画像比較"), self._render_media_compare_subtab),
                TabItem("audio", lambda: self._t("音频波形与播放", "Audio Waveform", "音声波形"), self._render_media_audio_subtab),
                TabItem("svg", lambda: self._t("SVG 矢量预览", "SVG Viewer", "SVG ビューア"), self._render_media_svg_subtab),
                TabItem("basic", lambda: self._t("基础预览与信号", "ImagePreview & Signal", "基本プレビュー"), self._render_media_basic_subtab),
            ],
            active_key="compare",
        )

        # ---- TreeView + MetricCards / Sparklines ----
        self.tree = TreeView(
            "##demo_tree",
            searchable=True,
            on_select=lambda n: self.console.append(f"TreeView selected: {n.key}", "info"),
            on_activate=lambda n: self.toast(f"Opened node: {n.label}", "ok"),
        )
        self._tree_roots = [
            TreeNode(
                "root_pkg",
                "imgui_kit/",
                expanded=True,
                badge="(12 files)",
                children=[
                    TreeNode("app_py", "app.py", badge="DesktopApp"),
                    TreeNode("signals_py", "signals.py", badge="Signal"),
                    TreeNode("theme_py", "theme.py", badge="12 themes"),
                    TreeNode(
                        "widgets_dir",
                        "widgets/",
                        expanded=True,
                        children=[
                            TreeNode("tabs_py", "tabs.py", badge="TabControl"),
                            TreeNode("toolbar_py", "toolbar.py", badge="Toolbar"),
                            TreeNode("table_py", "table.py", badge="DataTable"),
                            TreeNode("editor_py", "code_editor.py", badge="CodeEditor"),
                            TreeNode("metrics_py", "metrics.py", badge="Sparkline"),
                        ],
                    ),
                ],
            ),
            TreeNode(
                "root_docs",
                "docs/",
                expanded=True,
                children=[
                    TreeNode("idx_md", "index.md"),
                    TreeNode("wid_md", "widgets.md"),
                    TreeNode("sig_md", "signals.md"),
                ],
            ),
        ]
        self.metric_fps = MetricCard("##m_fps", lambda: self._t("帧率 (FPS)", "Frame Rate", "フレームレート"), tone="ok", unit="FPS")
        self.metric_lat = MetricCard("##m_lat", lambda: self._t("网络延迟", "Latency", "レイテンシ"), tone="accent", unit="ms")
        self.metric_mem = MetricCard("##m_mem", lambda: self._t("内存占用", "Memory", "メモリ"), tone="warn", unit="MB")
        self._fps_hist = [58.0, 59.5, 60.0, 59.8, 57.2, 60.0, 60.0, 59.4, 60.0, 59.9, 60.0, 60.0]
        self._lat_hist = [18.0, 21.0, 16.5, 19.2, 24.0, 15.8, 14.2, 17.0, 15.1, 13.8, 14.5, 13.2]
        self._mem_hist = [42.0, 43.2, 44.5, 44.0, 45.8, 46.1, 45.9, 47.2, 46.8, 47.5, 48.1, 48.4]

        # ---- Nested TabControl (inside Overview tab) ----
        self.sub_tabs = TabControl(
            "##demo_sub_tabs",
            [
                TabItem("buttons", lambda: self._t("按钮与徽章", "Buttons & Badges", "ボタンとバッジ"), self._render_buttons_subtab),
                TabItem("form", lambda: self._t("表单与轻提示", "FormGrid & Toasts", "フォーム・通知"), self._render_form_subtab),
                TabItem("icons", lambda: self._t("内置矢量图标", "Built-in Icons", "内蔵アイコン"), self._render_icons_subtab),
                TabItem("themes", lambda: self._t("12 套全局主题", "12 Global Themes", "12 テーマ"), self._render_themes_subtab),
            ],
            active_key="buttons",
        )

        # ---- Main decoupled Titlebar TabControl ----
        self.main_tabs = TabControl(
            "##demo_main_tabs",
            [
                TabItem("widgets", lambda: self._t("控件总览", "Widgets", "ウィジェット"), self._render_widgets_tab),
                TabItem("table", lambda: self._t("数据表格", "DataTable", "テーブル"), self._render_table_tab),
                TabItem("editor", lambda: self._t("代码编辑", "CodeEditor", "エディター"), self._render_editor_tab, badge=lambda: " *" if self.editor.is_dirty else ""),
                TabItem("dashboard", lambda: self._t("监控与树", "Metrics & Tree", "指標・ツリー"), self._render_dashboard_tab),
                TabItem("media", lambda: self._t("图像与信号", "Media & Signals", "画像・シグナル"), self._render_media_tab),
            ],
            active_key="widgets",
            on_change=lambda k: self.console.append(f"TabControl -> switched to '{k}'", "info"),
        )

        # ---- Horizontal & Vertical SplitPanes ----
        self.h_split = SplitPane(
            "##demo_hsplit",
            self._render_sidebar,
            lambda: self.main_tabs.render_content(bordered=False),
            orientation="horizontal",
            size=220.0,
            min_size=160.0,
            max_size=380.0,
            min_other=420.0,
            on_collapsed_changed=lambda c: self.console.append(f"Sidebar {'collapsed' if c else 'expanded'}", "muted"),
        )
        self.v_split = SplitPane(
            "##demo_vsplit",
            self.h_split,
            self.console,
            orientation="vertical",
            size=175.0,
            fixed_pane="second",
            min_size=100.0,
            max_size=360.0,
            min_other=220.0,
            on_collapsed_changed=lambda c: self.console.append(f"Console {'collapsed' if c else 'expanded'}", "muted"),
        )

        # ---- Topbar Right Toolbar ----
        self.conn_badge = StatusBadge(
            lambda: self._t("运行中…", "Running...", "実行中…") if self._worker_running else self._t("就绪", "Ready", "準備完了"),
            tone=lambda: "info" if self._worker_running else "ok",
        )
        self.topbar_toolbar = Toolbar(
            [
                self.conn_badge,
                "|",
                ToolbarCombo(
                    "##demo_lang_cb",
                    items=lambda: _LANG_LABELS,
                    selected_index=lambda: self._lang_idx,
                    on_change=self._on_lang_changed,
                    width=96.0,
                    tooltip=lambda: self._t("切换界面语言 (中/英/日)", "Switch UI Language (zh/en/ja)", "UI 言語を切り替え"),
                ),
                IconButton(
                    "##tb_run",
                    "play",
                    self._start_demo_worker,
                    variant="accent",
                    disabled=lambda: self._worker_running,
                    tooltip=lambda: self._t("运行后台线程任务 (演示 emit_queued)", "Run background worker (Signal.emit_queued)", "バックグラウンド処理を実行"),
                ),
                IconButton(
                    "##tb_menu",
                    "layers",
                    popup_renderer=self._render_quick_menu,
                    tooltip=lambda: self._t("快捷菜单", "Quick Actions", "クイックメニュー"),
                ),
                IconButton(
                    "##tb_sb",
                    "sidebar",
                    self.h_split.toggle_collapsed,
                    active=lambda: not self.h_split.collapsed,
                    tooltip=lambda: self._t("切换左侧导航栏", "Toggle Sidebar", "サイドバー切替"),
                ),
                IconButton(
                    "##tb_con",
                    "console",
                    self.v_split.toggle_collapsed,
                    active=lambda: not self.v_split.collapsed,
                    tooltip=lambda: self._t("切换底部控制台", "Toggle Console", "コンソール切替"),
                ),
            ],
            gap=6.0,
        )

        # ---- StatusBar ----
        self.statusbar = StatusBar(
            "##demo_statusbar",
            text=lambda: self._t(
                "提示：支持 Win+↑/↓/←/→、拖边贴靠、双击标题栏最大化、8方向边缘缩放",
                "Tip: Supports Win+Up/Down/Left/Right, Aero Snap, double-click maximize & 8-way resize",
                "ヒント：Win+↑/↓/←/→・画面端スナップ・ダブルクリック最大化・8方向リサイズ対応",
            ),
            tone="muted",
            progress=lambda: self._worker_progress,
            right_items=[
                lambda: theme_display_name(self.theme, self.get_ui_language()),
                f"imgui-kit v{__version__}",
            ],
        )

    # ---- Helper for trilingual demo labels ----
    def _t(self, zh: str, en: str, ja: str) -> str:
        code = self.get_ui_language()
        return en if code == "en" else (ja if code == "ja" else zh)

    # ---- DesktopApp hooks ----
    def get_ui_language(self) -> str:
        """Return the currently selected demo UI language code."""
        return _LANG_CODES[self._lang_idx]

    def is_busy(self) -> bool:
        """Return ``True`` while a simulated worker or progress modal is active."""
        return self._worker_running or self.busy_modal.active

    def on_post_init(self) -> None:
        """Initialize procedural demo media after GL context creation."""
        self._apply_preview_pattern("gradient")
        self._refresh_compare_demo()
        self._init_audio_and_svg_demo()

    def _refresh_compare_demo(self) -> None:
        try:
            import numpy as np

            def _make_pattern(h: int, w: int) -> Any:
                yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
                u = xx / max(1.0, float(w))
                v = yy / max(1.0, float(h))
                r = u * 220.0 + 25.0
                g = v * 200.0 + 30.0
                b = (0.5 + 0.5 * np.sin((u + v) * 18.0)) * 210.0 + 25.0
                # Add crisp concentric target rings so 2x resolution difference is easy to inspect
                dist = np.hypot(u - 0.5, v - 0.5)
                ring = ((dist > 0.18) & (dist < 0.21)) | ((dist > 0.34) & (dist < 0.36))
                img = np.stack([r, g, b], axis=-1).clip(0, 255).astype(np.uint8)
                img[ring] = (250, 235, 110)
                return img

            # 256x384 original vs 512x768 (2x) enhanced result to showcase normalized viewport sync
            before = _make_pattern(256, 384)
            after_hi = _make_pattern(512, 768)
            gain = float(self.stepped_gain.value)
            after = np.clip((after_hi.astype(np.float32) - 128.0) * gain + 128.0, 0, 255).astype(np.uint8)
            self.compare_view.set_images(after, before)
        except Exception:
            pass

    def _init_audio_and_svg_demo(self) -> None:
        try:
            import numpy as np
            sr = 24000
            t = np.linspace(0.0, 3.0, sr * 3, endpoint=False, dtype=np.float32)
            env = np.exp(-1.2 * (t % 0.75)) * (0.65 + 0.35 * np.sin(2.0 * np.pi * 2.0 * t))
            freqs = np.where(t < 0.75, 440.0, np.where(t < 1.5, 554.37, np.where(t < 2.25, 659.25, 880.0)))
            wav = (0.45 * env * np.sin(2.0 * np.pi * freqs * t)).astype(np.float32)
            self.audio_wave.set_audio(wav, sr, status="Demo Chime (3.00s @ 24000Hz)")
        except Exception:
            pass
        demo_svg = (
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 240 240">'
            '<defs><linearGradient id="g1" x1="0" y1="0" x2="1" y2="1">'
            '<stop offset="0%" stop-color="#3B82F6"/><stop offset="100%" stop-color="#8B5CF6"/>'
            '</linearGradient></defs>'
            '<rect x="16" y="16" width="208" height="208" rx="44" fill="url(#g1)"/>'
            '<polygon points="120,46 142,96 196,102 155,138 167,192 120,164 73,192 85,138 44,102 98,96" '
            'fill="#FDE047" stroke="#FFFFFF" stroke-width="6" stroke-linejoin="round"/>'
            '</svg>'
        )
        self.svg_viewer.set_svg(demo_svg)

    def on_theme_changed(self, theme: ThemePalette) -> None:
        """Log theme switches to the demo console."""
        self.console.append(f"Theme switched -> {theme.name} ({theme_display_name(theme, self.get_ui_language())})", "ok")

    def on_fonts_reloaded(self) -> None:
        """Log font reload events to the demo console."""
        self.console.append(
            f"Fonts reloaded -> UI {self.fonts.ui_size:.0f}px / Mono {self.fonts.mono_size:.0f}px",
            "ok",
        )

    def on_before_exit(self) -> None:
        """Release GPU textures and stop audio playback before shutdown."""
        self.preview.destroy()
        self.compare_view.destroy()
        self.audio_wave.dispose()
        self.svg_viewer.destroy()

    def measure_topbar_left(self) -> float:
        """Return the width reserved for the demo pill tabs in the title bar."""
        return 14.0 + self.main_tabs.measure_tabs("pills", gap=6.0)

    def render_topbar_left(self) -> None:
        """Render the separator and pill tab strip in the left title bar slot."""
        frame_h = imgui.get_frame_height()
        p_sep = imgui.get_cursor_screen_pos()
        dl = imgui.get_window_draw_list()
        dl.add_line(
            ImVec2(p_sep.x + 2.0, p_sep.y + 4.0),
            ImVec2(p_sep.x + 2.0, p_sep.y + frame_h - 4.0),
            self.theme.u32(self.theme.border),
            1.2,
        )
        imgui.dummy(ImVec2(10.0, frame_h))
        imgui.same_line(0, 4.0)
        self.main_tabs.render_tabs("pills", gap=6.0)

    def measure_topbar_extra(self) -> float:
        """Return the width of the right-side demo toolbar."""
        return self.topbar_toolbar.measure_width()

    def render_topbar_extra(self) -> None:
        """Render the right-side demo toolbar in the title bar."""
        self.topbar_toolbar.render()

    def render_body(self) -> None:
        """Render the vertical split body, F1 shortcut trigger, and bottom status bar."""
        if not imgui.get_io().want_text_input and imgui.is_key_pressed(imgui.Key.f1, False):
            self.shortcuts_modal.open()
        sb_h = self.statusbar.measure_height()
        body_h = max(160.0, imgui.get_content_region_avail().y - sb_h - imgui.get_style().item_spacing.y)
        self.v_split.render(0.0, body_h)
        self.statusbar.render(height=sb_h)

    def render_modals(self) -> None:
        """Render all active demo modals and the command palette."""
        self.msg.render()
        self.custom_modal.render()
        self.busy_modal.render()
        self.shortcuts_modal.render()
        self.cmd_palette.render()

    # ---- Actions & Callbacks ----
    def _on_lang_changed(self, idx: int, label: str) -> None:
        self._lang_idx = idx
        self.console.append(f"Language switched -> {label} ({self.get_ui_language()})", "info")

    def _toggle_compact_style(self) -> None:
        self._compact_style = not self._compact_style
        if self._compact_style:
            self.set_theme_config(ThemeConfig(window_padding=(6.0, 4.0), frame_padding=(6.0, 2.5), item_spacing=(4.0, 3.0), frame_rounding=2.0))
            self.console.append("ThemeConfig -> Compact density applied (persists across theme switches)", "ok")
        else:
            self.set_theme_config(None)
            self.console.append("ThemeConfig -> Reset to theme defaults", "info")

    def _start_demo_worker(self) -> None:
        if self._worker_running:
            return
        self._worker_running = True
        self._worker_progress = 0.0
        self.console.append("$ worker --simulate-async-signals", "cmd")

        def _run() -> None:
            steps = 20
            for i in range(1, steps + 1):
                time.sleep(0.08)
                self.job_progress.emit_queued(i / steps, f"Background step {i}/{steps}")
            self.job_finished.emit_queued("Background task finished via Signal.emit_queued()!")

        threading.Thread(target=_run, daemon=True).start()

    def _start_progress_modal_demo(self) -> None:
        if self.busy_modal.active:
            return
        self.busy_modal.start(
            self._t("模拟导出任务 (ProgressModal)", "Simulated Export (ProgressModal)", "エクスポート処理 (ProgressModal)"),
            "Starting...",
            0.05,
        )

        def _run() -> None:
            for pct in range(10, 101, 10):
                time.sleep(0.12)
                self.busy_modal.update(pct, f"Processing chunk {pct // 10}/10...")
            self.busy_modal.finish()
            self.job_finished.emit_queued("ProgressModal task completed!")

        threading.Thread(target=_run, daemon=True).start()

    def _on_job_progress(self, ratio: float, msg: str) -> None:
        self._worker_progress = ratio
        if int(ratio * 100) % 25 == 0:
            self.console.append(f"  {msg} ({int(ratio * 100)}%)", "info")

    def _on_job_finished(self, summary: str) -> None:
        self._worker_running = False
        self._worker_progress = None
        self.console.append(summary, "ok")

    def _apply_preview_pattern(self, pattern: str) -> None:
        self._preview_pattern = pattern
        self.preview.nearest = pattern == "pixel"
        if self.preview._tex is not None:
            self.preview.destroy()
        self.preview.set_rgba(_make_procedural_rgba(pattern, 96, 96), 96, 96)

    def _on_load_image_file(self, path: str) -> None:
        if path and self.preview.set_file(path):
            self.console.append(f"Loaded image into ImagePreview: {path}", "ok")
        elif path:
            self.console.append(f"Failed to decode image: {path}", "err")

    def _on_table_select(self, rows: list[dict[str, Any]]) -> None:
        if rows:
            self.console.append(f"DataTable selected {len(rows)} row(s): {rows[0]['name']}", "muted")

    def _on_table_activate(self, row: dict[str, Any]) -> None:
        self.console.append(f"DataTable double-clicked: {row['name']} ({row['version']})", "ok")
        self.msg.info(
            row["name"],
            f"Version: {row['version']}\nKind: {row['kind']}\nSize: {row['size_kb']:,} KB\nStatus: {row['status']}",
        )

    def _on_table_cell_edited(self, row: dict[str, Any], col_key: str, new_val: Any) -> None:
        self.console.append(f"DataTable edited {row['name']}.{col_key} = {new_val!r}", "ok")
        self.toast(f"{row['name']}.{col_key} -> {new_val}", "ok", title="Cell Edited")

    def _on_editor_save(self, text: str) -> None:
        self.editor.mark_clean()
        lines = len(text.splitlines())
        self.console.append(f"CodeEditor saved ({self.editor.language}, {lines} lines).", "ok")

    # ---- Sub-renderers ----
    def on_second_instance(self) -> None:
        msg = self._t(
            "检测到再次启动，已恢复当前窗口（单例模式）",
            "Second launch detected — restored existing instance.",
            "二重起動を検出しました。既存ウィンドウを復元しました。",
        )
        self.console.append(msg, "ok")
        self.toast(msg, "info", title="Single Instance")

    def on_tray_menu_items(self) -> list[tuple[str, Any]]:
        next_theme = "light" if self.theme.is_dark else "dark"
        lbl = self._t(
            f"切换主题 ({next_theme})",
            f"Switch Theme ({next_theme})",
            f"テーマ切替 ({next_theme})",
        )
        return [(lbl, lambda: self.request_theme(next_theme))]

    def _render_quick_menu(self) -> None:
        if imgui.menu_item_simple(self._t("打开信息弹窗", "Show Info Dialog", "情報ダイアログを表示")):
            self.msg.info("imgui-kit", f"Running imgui-kit v{__version__} with 12 global themes!")
        if imgui.menu_item_simple(self._t("打开危险确认弹窗", "Show Confirm Dialog", "確認ダイアログを表示")):
            self.msg.confirm(
                self._t("确认操作", "Confirm Action", "操作の確認"),
                self._t("这是一个危险操作确认弹窗示例，点击确认仅记录日志。", "Demo danger confirm dialog. Clicking confirm only logs a message.", "デモ用の確認ダイアログです。"),
                danger=True,
                on_confirm=lambda: self.console.append("Danger confirm accepted!", "warn"),
            )
        if imgui.menu_item_simple(self._t("打开自定义弹窗", "Show Custom Modal", "カスタムモーダルを表示")):
            self.custom_modal.open()
        if imgui.menu_item_simple(self._t("演示进度遮罩 (ProgressModal)", "Demo ProgressModal", "ProgressModal デモ")):
            self._start_progress_modal_demo()
        if imgui.menu_item_simple(self._t("快捷键一览 (F1)", "Keyboard Shortcuts (F1)", "ショートカット一覧 (F1)")):
            self.shortcuts_modal.open()
        imgui.separator()
        if imgui.menu_item_simple(self._t("切换紧凑布局 (ThemeConfig)", "Toggle Compact ThemeConfig", "コンパクト表示切替"), "", self._compact_style):
            self._toggle_compact_style()

    def _render_custom_modal_body(self) -> None:
        imgui.text_wrapped(self._t("ModalDialog 支持任意自定义内容，自动居中并支持 Esc 关闭。", "ModalDialog accepts any custom Renderable, auto-centers, and closes on Esc.", "ModalDialog は任意のコンテンツを中央表示し、Esc で閉じられます。"))
        imgui.spacing()
        imgui.set_next_item_width(-1)
        _, self._custom_modal_text = imgui.input_text("##modal_inp", self._custom_modal_text)

    def _render_sidebar(self) -> None:
        with Card("##sb_card", self._t("功能导航", "Navigation", "ナビゲーション"), auto_height=False, scrollable=True):
            items = [
                ("widgets", self._t("控件总览", "Widgets & Cards", "ウィジェット")),
                ("table", self._t("虚拟化表格 (120行)", "DataTable (120 rows)", "データテーブル")),
                ("editor", self._t("代码编辑器", "CodeEditor", "コードエディター")),
                ("dashboard", self._t("监控卡片与树形视图", "Metrics & TreeView", "指標・ツリー")),
                ("media", self._t("图像预览与信号", "Media & Signals", "画像・シグナル")),
            ]
            for key, lbl in items:
                if imgui.selectable(f"{lbl}##nav_{key}", self.main_tabs.active_key == key)[0]:
                    self.main_tabs.select(key)

            imgui.spacing()
            imgui.separator()
            imgui.spacing()
            imgui.text_colored(self.theme.text_muted, self._t("快捷体验", "Quick Demos", "クイック体験"))
            if imgui.button(self._t("切换紧凑 ThemeConfig", "Toggle ThemeConfig", "ThemeConfig 切替"), ImVec2(-1, 0)):
                self._toggle_compact_style()
            if imgui.button(self._t("触发跨线程 Signal", "Run Async Signal", "非同期シグナル実行"), ImVec2(-1, 0)):
                self._start_demo_worker()
            if imgui.button(self._t("打开字体设置", "Open Font Settings", "フォント設定を開く"), ImVec2(-1, 0)):
                self.fonts.open_modal()
            if imgui.button(self._t("切换主题菜单", "Open Theme Menu", "テーマメニュー"), ImVec2(-1, 0)):
                self.open_theme_popup()
            if imgui.button(self._t("演示 ProgressModal", "Demo ProgressModal", "ProgressModal デモ"), ImVec2(-1, 0)):
                self._start_progress_modal_demo()
            if imgui.button(self._t("快捷键一览 (F1)", "Shortcuts (F1)", "ショートカット (F1)"), ImVec2(-1, 0)):
                self.shortcuts_modal.open()
            if imgui.button(self._t("命令面板 (Ctrl+K)", "Command Palette (Ctrl+K)", "コマンドパレット (Ctrl+K)"), ImVec2(-1, 0)):
                self.cmd_palette.open()
            if imgui.button(self._t("弹出 Toast 通知", "Show Toast", "トースト通知"), ImVec2(-1, 0)):
                self.toast(self._t("操作已完成 (ToastManager)", "Action completed!", "操作が完了しました"), "ok", title="imgui-kit")
            imgui.spacing()
            imgui.separator()
            imgui.spacing()
            imgui.text_colored(self.theme.text_muted, self._t("系统托盘与单例", "Tray & Single Instance", "トレイと単一インスタンス"))
            ch_tray, new_tray = imgui.checkbox(
                self._t("最小化到托盘", "Minimize to Tray", "トレイに最小化"),
                self.minimize_to_tray,
            )
            if ch_tray:
                self.set_minimize_to_tray(new_tray)
                self.console.append(f"minimize_to_tray -> {self.minimize_to_tray} (single_instance={self.single_instance})", "info")
            if imgui.button(self._t("立即隐藏到托盘", "Hide to Tray Now", "今すぐトレイに隠す"), ImVec2(-1, 0)):
                if not self.minimize_to_tray:
                    self.set_minimize_to_tray(True)
                self.hide_to_tray()
            if self.single_instance:
                StatusBadge(self._t("单例模式已启用", "Single Instance ON", "単一インスタンス ON"), tone="ok").render()

    def _render_widgets_tab(self) -> None:
        with Card("##card_inputs", self._t("路径选择 (PathPicker) 与步进器 (int_stepper)", "PathPicker & int_stepper", "PathPicker と int_stepper")):
            self.file_picker.render()
            self.folder_picker.render()
            if imgui.button(self._t("选择文件或文件夹 (open_path)...", "Select File or Folder (open_path)...", "ファイルまたはフォルダーを選択...")):
                self.dialogs.open_path(
                    self._t("选择文件或文件夹", "Select File or Folder", "ファイルまたはフォルダーを選択"),
                    callback=lambda p: (
                        self.console.append(f"open_path -> {p}", "ok"),
                        self.toast(f"open_path: {p}", "info"),
                    ),
                )
            imgui.same_line()
            if imgui.button(self._t("保存文件 (save_file)...", "Save File (save_file)...", "ファイルを保存...")):
                self.dialogs.save_file(
                    self._t("保存配置", "Save Config", "設定を保存"),
                    initial_path="config.toml",
                    filters=["TOML (*.toml)", "*.toml", "All Files", "*.*"],
                    callback=lambda p: (
                        self.console.append(f"save_file -> {p}", "ok"),
                        self.toast(f"save_file: {p}", "ok"),
                    ),
                )
            imgui.align_text_to_frame_padding()
            imgui.text_unformatted(self._t("数值步进 (支持键盘↑↓ / Shift / 滚轮):", "Numeric Stepper (Up/Down / Shift / Wheel):", "数値ステッパー (↑↓ / Shift / ホイール):"))
            imgui.same_line()
            changed, self._stepper_val = int_stepper("##demo_step", self._stepper_val, 0, 1000, step=1, fast_step=10, width=130.0)
            if changed:
                self.console.append(f"int_stepper -> {self._stepper_val}", "muted")

        imgui.spacing()
        self.sub_tabs.render(tab_style="tabs", bordered=True)

    def _render_buttons_subtab(self) -> None:
        imgui.spacing()
        with accent_button(self.theme):
            if imgui.button("Accent"):
                self.console.append("Clicked Accent button", "info")
        imgui.same_line()
        with success_button(self.theme):
            if imgui.button("Success"):
                self.console.append("Clicked Success button", "ok")
        imgui.same_line()
        with danger_button(self.theme):
            if imgui.button("Danger"):
                self.msg.confirm("Danger Action", "Triggering MessageDialog.confirm(danger=True).", danger=True)
        imgui.same_line()
        with purple_button(self.theme):
            if imgui.button("Purple"):
                self.custom_modal.open()
        imgui.same_line()
        with teal_button(self.theme):
            if imgui.button("Teal"):
                self.msg.info("MessageDialog.info", "Clean centered modal dialog with Esc-to-close.")

        imgui.spacing()
        for txt, tone in (("Online", "ok"), ("Syncing", "info"), ("Warning", "warn"), ("Error", "err"), ("Idle", "muted")):
            StatusBadge(txt, tone=tone).render()
            imgui.same_line()
        imgui.new_line()

    def _render_form_subtab(self) -> None:
        imgui.spacing()
        self.demo_search.render()
        imgui.spacing()
        with FormGrid("##demo_form_grid", label_width=130.0) as form:
            form.section(self._t("连接参数 (FormGrid)", "Connection (FormGrid)", "接続設定"))
            form.kv(self._t("当前版本", "Version", "バージョン"), f"imgui-kit v{__version__}", copyable=True)
            def _host_inp():
                _, self._form_host = imgui.input_text("##fg_host", self._form_host)
            form.row(self._t("主机地址", "Host", "ホスト"), _host_inp)
            form.row(self._t("主题强调色", "Accent Color", "アクセント色"), self.demo_color.render)
        imgui.spacing()
        self.data_form.render()
        imgui.spacing()
        with self.demo_accordion as opened:
            if opened:
                if imgui.button("Info Toast"):
                    self.toast("Syncing workspace metadata...", "info", title="Info")
                imgui.same_line()
                if imgui.button("Success Toast"):
                    self.toast("Configuration saved!", "ok", title="Success")
                imgui.same_line()
                if imgui.button("Warn Toast"):
                    self.toast("Retrying connection (2/3)...", "warn", title="Warning")
                imgui.same_line()
                if imgui.button("Error Toast"):
                    self.toast("Device unreachable.", "err", title="Error")

    def _render_dashboard_tab(self) -> None:
        avail_w = imgui.get_content_region_avail().x
        sp = imgui.get_style().item_spacing.x
        card_w = max(160.0, (avail_w - sp * 2.0) / 3.0)
        self.metric_fps.render("60.0", delta="+1.8%", history=self._fps_hist, width=card_w)
        imgui.same_line()
        self.metric_lat.render("13.2", delta="-4.1%", delta_tone="ok", history=self._lat_hist, width=card_w)
        imgui.same_line()
        self.metric_mem.render("48.4", delta="+2.3%", delta_tone="warn", history=self._mem_hist, width=card_w)
        imgui.spacing()
        with Card("##tree_card", self._t("可搜索树形视图 (TreeView)", "Searchable TreeView", "検索可能ツリービュー"), auto_height=False):
            self.tree.render(self._tree_roots)

    def _render_icons_subtab(self) -> None:
        imgui.spacing()
        imgui.text_colored(self.theme.text_muted, f"BUILTIN_ICONS ({len(BUILTIN_ICONS)}):")
        imgui.spacing()
        for idx, name in enumerate(BUILTIN_ICONS):
            if idx > 0 and idx % 7 != 0:
                imgui.same_line(0, 8.0)
            IconButton(
                f"##ico_demo_{name}",
                name,
                on_click=lambda n=name: self.console.append(f"IconButton clicked: '{n}'", "info"),
                tooltip=name,
            ).render()

    def _render_themes_subtab(self) -> None:
        imgui.spacing()
        lang = self.get_ui_language()
        for idx, pal in enumerate(list_themes()):
            if idx > 0 and idx % 4 != 0:
                imgui.same_line()
            lbl = theme_display_name(pal, lang)
            is_cur = pal.name == self.theme.name
            if is_cur:
                with accent_button(self.theme):
                    imgui.button(f"{lbl}##th_{pal.name}", ImVec2(190, 0))
            else:
                if imgui.button(f"{lbl}##th_{pal.name}", ImVec2(190, 0)):
                    self.request_theme(pal.name)

    def _switch_table_mode(self, idx: int) -> None:
        self._table_mode_idx = idx
        mode = self._table_modes[idx]
        if idx == 0:
            return
        sample = self._rows[:24]
        try:
            if idx == 1:
                self.data_grid.set_data([dict(r) for r in sample])
            elif idx == 2:
                @dataclass
                class _PkgRow:
                    name: str
                    version: str
                    kind: str
                    size_kb: int
                    status: str

                self.data_grid.set_data([_PkgRow(r["name"], r["version"], r["kind"], int(r["size_kb"]), r["status"]) for r in sample])
            elif idx == 3:
                import pandas as pd  # Lazy import on demand

                self.data_grid.set_data(pd.DataFrame(sample))
            elif idx == 4:
                import polars as pl  # Lazy import on demand

                self.data_grid.set_data(pl.DataFrame(sample))
            elif idx == 5:
                import numpy as np  # Lazy import on demand

                dt = np.dtype([("name", "U24"), ("version", "U16"), ("kind", "U12"), ("size_kb", "i4"), ("status", "U12")])
                arr = np.array([(r["name"], r["version"], r["kind"], int(r["size_kb"]), r["status"]) for r in sample], dtype=dt)
                self.data_grid.set_data(arr)
            self.console.append(f"Switched to {mode} (backend={self.data_grid.data_kind}, rows={self.data_grid.row_count})", "info")
        except Exception as exc:
            self.toast(f"Failed to load {mode}: {exc}", "err")

    def _render_table_tab(self) -> None:
        def _header_controls() -> None:
            imgui.same_line(0, 14.0)
            imgui.set_next_item_width(175.0)
            ch_m, new_m = imgui.combo("##tbl_mode", self._table_mode_idx, self._table_modes)
            if ch_m and 0 <= new_m < len(self._table_modes):
                self._switch_table_mode(new_m)
            imgui.same_line(0, 12.0)
            is_ed = self.table.editable if self._table_mode_idx == 0 else self.data_grid.editable
            ch, val = imgui.checkbox(
                self._t("开启单元格编辑 (双击修改)", "Enable Cell Editing (double-click)", "セル編集を有効化 (ダブルクリック)"),
                is_ed,
            )
            if ch:
                self.table.set_editable(val)
                self.data_grid.set_editable(val)

        with Card("##tbl_card", self._t("虚拟化数据表格 (DataTable / DataGrid)", "DataTable & DataGrid", "データテーブル / DataGrid"), header_extra=_header_controls, auto_height=False):
            if self._table_mode_idx == 0:
                self.table.render(self._rows)
            else:
                self.data_grid.render()

    def _render_status_cell(self, row: dict[str, Any], _idx: int) -> None:
        st = row["status"]
        col = self.theme.green if st == "Latest" else (self.theme.amber if st == "Update" else (self.theme.accent if st == "Dev" else self.theme.text_muted))
        imgui.text_colored(col, st)

    def _render_table_context_menu(self, row: dict[str, Any], selected: list[dict[str, Any]]) -> None:
        if imgui.menu_item_simple(f"Inspect {row['name']}"):
            self._on_table_activate(row)
        if imgui.menu_item_simple(f"Log {len(selected)} selected row(s)"):
            self.console.append("Selected: " + ", ".join(r["name"] for r in selected[:5]), "info")

    def _render_editor_tab(self) -> None:
        def _lang_header() -> None:
            imgui.same_line(0, 14.0)
            imgui.set_next_item_width(130.0)
            ch, new_i = imgui.combo("##ed_lang", self._editor_lang_idx, self._editor_langs)
            if ch and 0 <= new_i < len(self._editor_langs):
                self._editor_lang_idx = new_i
                lang_name = self._editor_langs[new_i]
                self.editor.set_language(lang_name)
                self.editor.set_text(_SAMPLE_SNIPPETS[lang_name], mark_clean=True)
                self.console.append(f"CodeEditor language -> {lang_name}", "info")

        with Card("##ed_card", self._t("代码编辑器 (CodeEditor)", "CodeEditor", "コードエディター"), header_extra=_lang_header, auto_height=False):
            self.editor.render()

    def _render_media_tab(self) -> None:
        self.media_tabs.render(tab_style="underline", height=imgui.get_content_region_avail().y, bordered=False)

    def _render_media_compare_subtab(self) -> None:
        with Card("##sl_card", self._t("键鼠友好步进滑块 (SteppedSlider)", "Ergonomic SteppedSlider", "ステップスライダー")):
            self.stepped_gain.render()
            self.stepped_steps.render()
        imgui.spacing()
        with Card("##cmp_card", self._t("交互式图像缩放/卷帘对比 (InteractiveImageCanvas & ImageCompareView)", "InteractiveImageCanvas & ImageCompareView", "ズーム・比較ビューア"), auto_height=False):
            self.compare_view.render(height=max(200.0, imgui.get_content_region_avail().y - 36.0))

    def _render_media_audio_subtab(self) -> None:
        with Card("##aud_card", self._t("交互式音频波形 (AudioWaveformWidget)", "AudioWaveformWidget", "音声波形ウィジェット")):
            self.audio_wave.render()
            imgui.spacing()
            imgui.text_colored(
                self.theme.text_muted,
                self._t(
                    "快捷键 (enable_shortcuts=True)：Space / Alt+P 播放暂停 | ←/→ / Alt+←/→ 快退快进 (Shift 5s) | [/] / Alt+↓/↑ 调速 | \\ / Alt+0 重置 1.0x",
                    "Shortcuts (enable_shortcuts=True): Space / Alt+P Play-Pause | Left/Right or Alt+Left/Right Seek (Shift 5s) | [/] or Alt+Down/Up Speed | \\ or Alt+0 Reset 1.0x",
                    "ショートカット: Space / Alt+P 再生・一時停止 | ←/→ シーク | [/] 速度調整 | \\ / Alt+0 1.0x リセット",
                ),
            )

    def _render_media_svg_subtab(self) -> None:
        with Card("##svg_card", self._t("SVG 矢量图预览 (SvgViewer)", "SvgViewer", "SVG ビューア"), auto_height=False):
            self.svg_viewer.render(height=max(200.0, imgui.get_content_region_avail().y - 90.0))

    def _render_media_basic_subtab(self) -> None:
        with Card("##media_ctrl", self._t("ImagePreview 与跨线程 Signal.emit_queued()", "ImagePreview & Thread-Safe Signal.emit_queued()", "ImagePreview と非同期シグナル")):
            self.image_picker.render()
            imgui.spacing()
            for pat, lbl in (("gradient", "RGBA Gradient"), ("plasma", "Plasma"), ("pixel", "Pixel Art (Nearest)")):
                if imgui.button(f"{lbl}##pat_{pat}"):
                    self._apply_preview_pattern(pat)
                imgui.same_line()
            with accent_button(self.theme):
                if imgui.button(self._t("启动后台任务 (emit_queued)", "Run Background Worker", "バックグラウンド実行")):
                    self._start_demo_worker()

        imgui.spacing()
        with Card("##media_prev", self._t("自适应图像画布 (GLTexture)", "Aspect-Preserving Canvas (GLTexture)", "画像プレビュー"), auto_height=False):
            self.preview.render()


def run_demo(
    *,
    theme: str = "dark",
    lang: str = "zh",
    single_instance: bool = True,
    minimize_to_tray: bool = True,
    web_port: int | None = None,
    web_host: str | None = None,
    web_only: bool = False,
    web_token: str | None = None,
) -> None:
    """Launch the interactive imgui-kit showcase application."""
    ImGuiKitDemoApp(
        initial_theme=theme,
        initial_lang=lang,
        single_instance=single_instance,
        minimize_to_tray=minimize_to_tray,
    ).run(
        web_port=web_port,
        web_host=web_host,
        web_only=web_only,
        web_token=web_token,
    )


def main() -> None:
    """CLI entry point for ``python -m imgui_kit.demo`` and ``imgui-kit-demo``."""
    parser = argparse.ArgumentParser(description="Interactive showcase for imgui-kit.")
    parser.add_argument("--theme", default="dark", help="Initial theme name (e.g. dark, light, nord, dracula)")
    parser.add_argument("--lang", default="zh", choices=_LANG_CODES, help="Initial UI language (zh, en, ja)")
    parser.add_argument("--no-tray", action="store_true", help="Disable minimize-to-tray in the demo")
    parser.add_argument("--no-single-instance", action="store_true", help="Disable single-instance guard (ignored unless --no-tray is also set)")
    parser.add_argument("--web-port", type=int, default=None, help="Enable WebGL2 remote UI on this port (local+web mirror by default)")
    parser.add_argument("--web-host", default=None, help="Override bind host (defaults to 0.0.0.0 when --web-token is set, else 127.0.0.1)")
    parser.add_argument("--web-only", action="store_true", help="Run in headless Web-only mode without an OS window (requires --web-port)")
    parser.add_argument("--web-token", default=None, help="Optional access token enabling LAN/remote access from other PCs")
    args = parser.parse_args()
    run_demo(
        theme=args.theme,
        lang=args.lang,
        single_instance=not args.no_single_instance,
        minimize_to_tray=not args.no_tray,
        web_port=args.web_port,
        web_host=args.web_host,
        web_only=args.web_only,
        web_token=args.web_token,
    )


if __name__ == "__main__":
    main()
