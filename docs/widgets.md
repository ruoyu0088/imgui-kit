# Reusable Widgets (`imgui_kit.widgets`)

All high-level container widgets accept a `Renderable`: either a **widget object** implementing `.render()` or a plain **callable `() -> None`**.

`DesktopApp` automatically updates the implicit per-frame UI context (`current_theme()`, `current_lang()`, `current_fonts()`), so widgets adapt to all 12 themes and 3 languages (`en`, `zh`, `ja`) without manually passing `self.theme` everywhere.

---

## `TabControl` & `TabItem`

Supports **decoupled rendering** (place the tab strip in the titlebar, sidebar, or header and render content elsewhere) as well as **combined rendering** (tabs directly above content).

- `tab_style`: `"tabs"` (native ImGui tab bar), `"pills"` (rounded buttons ideal for titlebars), or `"underline"`.
- `TabItem.label` and `TabItem.badge` accept either `str` or `Callable[[], str]` for live i18n or dirty indicators (e.g. `"config.toml *"`).
- Signals: `changed(tab_key: str)`, `closed(tab_key: str)`.

```python
from imgui_kit import DesktopApp, TabControl, TabItem


class TabbedApp(DesktopApp):
    def __init__(self) -> None:
        super().__init__(app_id="Example.Tabs", title="Tabbed App")
        self.tabs = TabControl(
            "##main_tabs",
            [
                TabItem("home", "Home", self._render_home),
                TabItem("logs", "Logs", self.console),  # Widget or callable
            ],
            active_key="home",
            on_change=lambda key: print("Switched to:", key),
        )

    # Decoupled titlebar pills
    def measure_topbar_left(self) -> float:
        return self.tabs.measure_tabs("pills")

    def render_topbar_left(self) -> None:
        self.tabs.render_tabs("pills")

    def render_body(self) -> None:
        self.tabs.render_content()

    # Or combined mode (tabs directly above content):
    # self.tabs.render(tab_style="tabs", bordered=True)
    # Or inline inside an existing child container:
    # self.tabs.render(tab_style="tabs", use_child=False)
```

---

## `Toolbar`, `IconButton`, `ToolbarCombo`, `ToolbarButton`

Build fixed-width right-aligned titlebar or panel toolbars with exact `measure_width()` so icon positions never shift regardless of title length.

Built-in vector icon names in `BUILTIN_ICONS`:
`folder`, `clock`, `layers`, `refresh`, `sidebar`, `console`, `settings`, `play`, `stop`, `plus`, `trash`, `copy`, `search`, `download`. You can also pass a custom `Callable[[ImDrawList, float, float, int], None]` as `icon`.

```python
from imgui_kit import IconButton, Toolbar, ToolbarCombo

self.toolbar = Toolbar(
    [
        ToolbarCombo(
            "##env",
            items=lambda: ["default", "dev", "prod"],
            selected_index=lambda: self.env_idx,
            on_change=lambda idx, name: self.select_env(idx, name),
            width=150.0,
        ),
        IconButton("##open", "folder", self.open_project, variant="accent", tooltip="Open (Ctrl+O)"),
        IconButton("##recent", "clock", popup_renderer=self._render_recent_menu, tooltip="Recent"),
        "|",  # subtle vertical divider
        IconButton("##sb", "sidebar", self.h_split.toggle_collapsed, active=lambda: not self.h_split.collapsed),
        IconButton("##cfg", "settings", self.open_settings, tooltip="Settings"),
    ],
    gap=6.0,
)
```

---

## `DataTable` & `Column`

`ImGuiListClipper`-virtualized table with clickable header sorting, built-in search bar, single/multi-select, alignment (`"left"`, `"center"`, `"right"`), custom cell renderers, context menus, and **optional inline cell editing** (enable via `editable=True` or `table.set_editable(True)`, double-click any editable cell to edit, `Enter` to commit, `Esc` to cancel).

- Signals: `selection_changed(selected: list[T])`, `row_activated(row: T)`, `cell_edited(row: T, col_key: str, new_value: Any)`.

```python
from imgui_bundle import imgui
from imgui_kit import Column, DataTable

self.table = DataTable[dict](
    "##packages",
    [
        Column("name", "Package", lambda r: r["name"], width=180, editable=False),
        Column("ver", "Version", lambda r: r["version"], width=110),
        Column("size", "Size", lambda r: r["size"], width=100, align="right"),
        Column(
            "status",
            "Status",
            lambda r: r["status"],
            stretch=True,
            cell_renderer=lambda r, _i: imgui.text_colored(self.theme.green, r["status"]),
        ),
    ],
    row_key=lambda r: r["name"],
    searchable=True,
    multi_select=True,
    editable=True,  # or toggle at runtime: self.table.set_editable(True)
    on_select=lambda rows: print("Selected:", len(rows)),
    on_cell_edited=lambda row, col, val: print(f"{row['name']}.{col} = {val}"),
)

# Inside render_body():
self.table.render(self.rows)
```

---

## `DataGrid`

Stateful multi-backend table widget that owns its data source and implements `Widget` (`grid.render()` requires no `rows` argument, so it can be placed directly inside `TabItem`, `SplitPane`, or `Card`).

Supported data sources (optional libraries are detected by type metadata and imported **lazily** only when actually passed):

- `list[dict]` / `Sequence[Mapping]`
- `list[dataclass]` / `Sequence[object]`
- `pandas.DataFrame` (optional `show_index=True`)
- `polars.DataFrame` (inline edits rebuild the immutable DataFrame and update `grid.data` + emit `data_changed`)
- `numpy.ndarray` structured arrays (and 2D arrays)

- Signals: `selection_changed(rows)`, `row_activated(row)`, `cell_edited(row, col_key, value)`, `data_changed(data)`.

```python
from imgui_kit import DataGrid

# Works with list[dict], list[Dataclass], pd.DataFrame, pl.DataFrame, or np.ndarray
self.grid = DataGrid(
    "##grid",
    data=df,
    searchable=True,
    editable=True,
    on_cell_edited=lambda row, col, val: self.toast(f"{col} = {val}", "ok"),
)

# Inside render_body():
self.grid.render()
```

---

## `SplitPane`

Draggable horizontal or vertical two-pane layout with min/max constraints and one-click collapse.

- Signals: `resized(size: float)`, `collapsed_changed(collapsed: bool)`.

```python
from imgui_kit import SplitPane

self.h_split = SplitPane(
    "##main_split",
    first=self._render_sidebar,
    second=self.center_tabs,
    orientation="horizontal",   # or "vertical"
    size=260.0,
    fixed_pane="first",         # or "second" (e.g. bottom console)
    min_size=180.0,
    max_size=520.0,
    on_resize=lambda w: self.settings.set("sidebar_w", int(w)),
)
```

---

## `LogConsole`

Thread-safe ring-buffered console with direct mouse text selection (`selectable=True` by default, with toolbar toggle to switch between drag-selectable text and color-coded `ImGuiListClipper` rows), automatic monospace font, theme-colored log levels (`"info"`, `"cmd"`, `"ok"`, `"warn"`, `"err"`, `"muted"`), and a localized toolbar (`Auto-scroll`, `Select Text`, `Copy`, `Clear`, optional filter).

- Signals: `cleared()`.

```python
from imgui_kit import LogConsole

self.console = LogConsole("##log", title="Output", max_lines=20000, show_filter=True)

# Safe to call from any background worker thread:
self.console.append("$ pixi install", level="cmd")
self.console.append("Environment ready.", level="ok")
self.console.append("Deprecated flag ignored.", level="warn")
self.console.append("Network timeout.", level="err")

# Inside render_body():
self.console.render(height=220.0)
```

---

## `PathPicker`

Path input field paired with a non-blocking native file/folder/save dialog (automatically wired to `DesktopApp.dialogs`) and an optional Explorer `Open` button.

- `mode`: `"file"`, `"folder"`, or `"save"`.
- Signals: `changed(path: str)`.

```python
from imgui_kit import PathPicker

self.manifest_picker = PathPicker(
    "##manifest",
    value=r"C:\project\pixi.toml",
    mode="file",
    label="Manifest:",
    filters=["TOML", "*.toml", "All Files", "*.*"],
    show_open_btn=True,
    on_change=lambda p: self.load_manifest(p),
)

self.manifest_picker.render()
```

---

## `Card`

Bordered section container with optional title and right-side header slot, zero stray scrollbars, and support for both **context-manager (`with Card(...)`)** and **declarative (`Card(..., content=...).render()`)** styles.

```python
from imgui_bundle import imgui
from imgui_kit import Card

with Card("##settings_card", "Connection Settings"):
    self.manifest_picker.render()
    imgui.text_disabled("Changes are saved automatically.")
```

---

## `ModalDialog`, `MessageDialog`, `ProgressModal` & `ShortcutDialog`

- **`ModalDialog` & `MessageDialog`**: centered modal dialogs with `Esc` close, OK/Cancel footer buttons, danger button styling, and `confirmed` / `cancelled` signals.
- **`ProgressModal`**: thread-safe non-dismissible busy progress overlay (`start()`, `update(pct, status)`, `finish()`) for long background tasks (FFmpeg, AI inference, downloads).
- **`ShortcutDialog`**: grouped keyboard-shortcuts cheatsheet modal styled with your active theme.

```python
from imgui_kit import MessageDialog, ProgressModal, ShortcutDialog

self.msg = MessageDialog("##app_msg")
self.busy = ProgressModal("##busy")
self.shortcuts = ShortcutDialog(
    "##shortcuts",
    "Keyboard Shortcuts",
    [("Playback", [("Space", "Play / Pause"), ("Left / Right", "Step frame")])],
)

# Trigger from any button or background thread:
self.busy.start("Exporting MP4", "Preparing...")
self.busy.update(65, "Encoding frame 420/650...")
self.busy.finish()

# Call inside DesktopApp.render_modals():
self.msg.render()
self.busy.render()
self.shortcuts.render()
```

---

## `StatusBadge` & `StatusBar`

- **`StatusBadge`**: semantic dot + label pill (`"muted"`, `"info"`, `"ok"`, `"warn"`, `"err"`). Implements `measure_width()` so it can also be placed directly inside a `Toolbar` or titlebar.
- **`StatusBar`**: fixed-height footer bar with left status text, optional inline progress bar, and right-aligned badges/text slots.

```python
from imgui_kit import StatusBadge, StatusBar, Toolbar

self.conn_badge = StatusBadge(lambda: "Connected" if self.online else "Offline", tone=lambda: "ok" if self.online else "muted")
self.topbar = Toolbar([self.conn_badge])

self.statusbar = StatusBar(
    "##status",
    text="Ready",
    tone="ok",
    progress=lambda: self.download_ratio,  # return None when idle
    right_items=["v0.2.0"],
)
```

---

## `ImagePreview`

Self-contained aspect-preserving image preview canvas backed by zero-dependency `GLTexture` (`set_file`, `set_rgba`, `set_array`, `set_pil`, `clear`, `destroy`). Set `nearest=True` for crisp pixel-art previews.

```python
from imgui_kit import ImagePreview

self.preview = ImagePreview("##preview", nearest=False, placeholder="Drop or select an image")

# In on_post_init() or after loading an image:
self.preview.set_file("cover.png")

# In render_body():
self.preview.render(height=280.0)
```

---

## `CodeEditor`

Syntax-highlighted code/config editor backed by `imgui_color_text_edit.TextEditor` with automatic dark/light palette sync, automatic monospace font, crisp full-width current-line highlight, file I/O (preserving CRLF/LF and UTF-8 BOM), `Ctrl+S` / `Ctrl+F` shortcuts, and an optional trilingual toolbar.

- Supported languages: `"Python"`, `"JSON"`, `"C++"`, `"C"`, `"C#"`, `"SQL"`, `"GLSL"`, `"HLSL"`, `"Lua"`, `"Markdown"`, `"TOML"` (auto-detected on `load_file()`).
- Signals: `changed(text: str)`, `saved(text: str)`.

```python
from imgui_kit import CodeEditor

self.editor = CodeEditor(
    "##editor",
    language="Python",
    show_toolbar=True,
    on_save=lambda text: self.editor.save_file(),
)
self.editor.load_file("main.py")

# In render_body():
self.editor.render()
```

---

## `ToastManager` (`DesktopApp.toast()`)

Thread-safe, non-blocking bottom-right stacked toast notifications with smooth alpha fade-out and click-to-dismiss. `DesktopApp` wires `self.toasts` automatically:

```python
# Call from UI or any background thread:
self.toast("Configuration saved!", "ok", title="Saved")
self.toast("Retrying connection...", "warn", duration=4.0)
```

---

## `FormGrid`, `SearchInput`, `ColorPickerButton` & `CollapsibleCard`

```python
from imgui_bundle import imgui
from imgui_kit import CollapsibleCard, ColorPickerButton, FormGrid, SearchInput

self.search = SearchInput("##q", hint="Search settings...", ctrl_f_focus=True)
self.color = ColorPickerButton("##accent", "#3B82F6")
self.acc = CollapsibleCard("##adv", "Advanced Options", expanded=True)

self.search.render()
with FormGrid("##cfg", label_width=130.0) as form:
    form.section("General")
    form.kv("Version", "0.5.0", copyable=True)
    form.row("Accent Color", self.color.render)

with self.acc as opened:
    if opened:
        imgui.text_unformatted("Collapsible content here")
```

---

## `DataForm` & `FieldSpec`

Stateful data-bound form editor for `dict` and `dataclass` objects (implements `Widget`). Automatically selects the best editor from field values / dataclass type hints, and lets you override any field via `FieldSpec` or a shorthand editor string.

Supported editors:

- **Numbers**: `"int"`, `"stepper"`, `"slider_int"`, `"drag_int"`, `"float"`, `"slider_float"`, `"drag_float"`
- **Text & Paths**: `"text"`, `"password"`, `"multiline"`, `"path"`, `"file"`, `"folder"`
- **Booleans & Choices**: `"checkbox"`, `"combo"`, `"radio"` (auto-populated for `Enum` / `Literal`)
- **2D / 3D Coordinates**: `"vec2"`, `"vec3"`, `"drag_vec2"`, `"drag_vec3"` (preserves `tuple`, `list`, or `ImVec2`)
- **Colors**: `"color"`, `"color3"`, `"color4"` (preserves `#RRGGBB`/`#RRGGBBAA`, `ImVec4`, or RGB/RGBA tuples/lists)
- **Date & Time**: `"date_picker"` (interactive calendar popup), `"date_input"`, `"time_input"` / `"time"`, `"datetime"`
- **Read-only / Custom**: `"readonly"` or `FieldSpec(renderer=...)`

- Signals: `field_changed(key: str, value: Any)`, `changed(data: Any)`.

```python
import datetime
from dataclasses import dataclass
from imgui_kit import DataForm, FieldSpec

@dataclass
class RenderConfig:
    name: str = "MainCam"
    threads: int = 8
    exposure: float = 1.25
    enabled: bool = True
    offset_2d: tuple[float, float] = (10.0, 20.0)
    position_3d: tuple[float, float, float] = (0.0, 2.0, -5.0)
    tint: str = "#3B82F6"
    release_date: datetime.date = datetime.date(2026, 12, 18)
    start_time: datetime.time = datetime.time(9, 30, 0)

self.cfg = RenderConfig()
self.form = DataForm(
    "##cfg_form",
    self.cfg,
    fields={
        "threads": FieldSpec(editor="slider_int", min_val=1, max_val=32),
        "exposure": FieldSpec(editor="slider_float", min_val=0.1, max_val=4.0),
    },
    on_field_changed=lambda k, v: self.toast(f"{k} = {v}", "info"),
)

# Inside render_body():
self.form.render()
```

---

## `CommandPalette` (`Ctrl+K`)

VS Code-style global fuzzy-searchable command overlay with `Up` / `Down` / `Enter` / `Esc` navigation and `executed(CommandItem)` signal:

```python
from imgui_kit import CommandItem, CommandPalette

self.palette = CommandPalette(
    "##palette",
    [
        CommandItem("save", "Save Workspace", self.save, category="File", shortcut="Ctrl+S"),
        CommandItem("nord", "Switch Theme: Nord", lambda: self.request_theme("nord"), category="Theme"),
    ],
)

# Call inside DesktopApp.render_modals():
self.palette.render()
```

---

## `TreeView` & `TreeNode`

Searchable hierarchical tree with selection highlight, double-click activation, right-click context menu, and `selected` / `activated` signals:

```python
from imgui_kit import TreeNode, TreeView

self.tree = TreeView("##files", searchable=True, on_activate=lambda n: print("Open", n.key))
roots = [
    TreeNode("src", "src/", expanded=True, children=[TreeNode("main", "main.py", badge="entry")])
]
self.tree.render(roots, height=260.0)
```

---

## `MetricCard` & `Sparkline`

Zero-dependency `ImDrawList` vector area/line sparklines and KPI dashboard cards with hover value inspection:

```python
from imgui_kit import MetricCard

self.fps_card = MetricCard("##fps", "Frame Rate", tone="ok", unit="FPS")
self.fps_card.render("60.0", delta="+1.8%", history=[58.0, 59.5, 60.0, 59.8, 60.0], width=240.0)
```

---

## `SteppedSlider`

Ergonomic keyboard-friendly numeric slider combining mouse drag, direct keyboard entry, `[-]` / `[+]` step buttons, arrow-key nudging (`Shift` for 10x, `Ctrl` for 0.1x float step), inline label layout, and hover tooltip.

- Signals: `changed(value: int | float)`.

```python
from imgui_kit import SteppedSlider

self.gain = SteppedSlider(
    "##gain",
    "Contrast Gain",
    value=1.25,
    min_val=0.40,
    max_val=3.00,
    step=0.05,
    tooltip_text="Drag slider, type directly, click [-]/[+], or press arrow keys",
    on_change=lambda v: self.apply_gain(v),
)

# In render_body():
self.gain.render()
```

---

## `InteractiveImageCanvas` & `ImageCompareView`

- **`InteractiveImageCanvas`**: zoomable, pannable GPU image canvas backed by `GLTexture` with cursor-anchored wheel zoom, drag pan, top-layer `on_overlay(dl, ix, iy, dw, dh, hovered)` callback (guaranteed above the image), and a built-in 88% viewport popout modal.
- **`ImageCompareView`**: before/after image viewer supporting **Result**, **Side-by-Side**, and **Split-Swipe** comparison modes plus one-click PNG export.

```python
from imgui_kit import ImageCompareView, InteractiveImageCanvas

self.canvas = InteractiveImageCanvas("##img", title="Inspector")
self.canvas.set_array(rgba_arr)
self.canvas.render(height=320.0)

self.compare = ImageCompareView("##cmp", height=340.0)
self.compare.set_images(after_rgb, before_rgb)
self.compare.render()
```

---

## `AudioWaveformWidget`

Interactive zoomable audio waveform widget with time ruler, symmetrical peak bars, up to 32x cursor-anchored wheel zoom, right/middle-drag pan, left-drag time-range selection (plus keyboard-stepped fine-tuning), live playhead cursor, Play/Stop toggle, optional microphone recording (`allow_record=True`), and WAV/MP3 export (`sounddevice` and `ffmpeg` are imported lazily).

- Signals: `selection_changed(start_s: float | None, end_s: float | None)`.

```python
from imgui_kit import AudioWaveformWidget

self.wave = AudioWaveformWidget(
    "##wave",
    label="Audio Track",
    sample_rate=24000,
    allow_record=True,
    allow_export=True,
)
self.wave.set_audio(samples_float32, 24000)

# In render_body():
self.wave.render()
```

---

## `SvgViewer`

Interactive 2K SVG vector viewer backed by `InteractiveImageCanvas` and lazy `resvg_py`, featuring white/checkerboard transparency background toggle, best-effort truncated XML auto-repair (`repair_svg_xml`), one-click **Save SVG**, **Export 2048px HD PNG**, **Copy Source**, and a collapsible SVG source viewer.

```python
from imgui_kit import SvgViewer

self.svg = SvgViewer("##svg", label="Vector Preview", height=320.0)
self.svg.set_svg('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100"><circle cx="50" cy="50" r="40" fill="#3B82F6"/></svg>')

# In render_body():
self.svg.render()
```

---

## `DataGrid` CSV Export & Ergonomic Helpers

- **`DataGrid(..., show_csv_actions=True)`**: adds inline **Copy CSV** / **Save CSV** (UTF-8-SIG Excel-compatible) buttons above the table, plus programmatic `grid.export_csv()` and `grid.save_csv(path)` methods.
- **Helpers**: `inline_label_row(label, tooltip_text=...)`, `rows_to_csv(rows)`, `save_rows_csv(path, rows)`, `load_image_rgb(path)` (alpha-composites transparent PNGs onto white), and `grab_clipboard_rgb()`.
