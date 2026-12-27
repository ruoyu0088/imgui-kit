# imgui-kit

A lightweight desktop application shell and reusable widget toolkit built on top of **Dear ImGui (`imgui-bundle` 1.93+)** for modern Python desktop apps on Windows — with **zero Pillow or PyOpenGL dependencies**.

> **Documentation Homepage:** https://ruoyu0088.github.io/imgui-kit/
> **AI / LLM Single-File Reference:** [`llms.txt`](llms.txt) (or [online](https://ruoyu0088.github.io/imgui-kit/ai-reference/))

`imgui-kit` eliminates the repetitive boilerplate needed to ship polished Dear ImGui desktop applications: a Chrome / VS Code-style borderless Windows 11 window frame with native Aero Snap, a 12-theme trilingual palette system with app-pinned `ThemeConfig` overrides, CJK/monospace font discovery with zero-restart live reloading, a lightweight thread-safe `Signal` / Slot system, composable reusable widget classes (`TabControl`, `Toolbar`, `IconButton`, `DataTable`, `SplitPane`, `LogConsole`), persistent settings, non-blocking native file dialogs, OpenGL textures, and headless visual screenshot testing.

---

## Installation

Install from PyPI:

```bash
pip install imgui-kit
```

Or install the latest development version from GitHub:

```bash
pip install git+https://github.com/ruoyu0088/imgui-kit.git
```

For local development (editable install):

```bash
git clone https://github.com/ruoyu0088/imgui-kit.git
cd imgui-kit
pip install -e .
```

### Run the Interactive Showcase Demo

Try every widget, theme, language (`zh`/`en`/`ja`), font reload, and thread-safe signal in one app:

```bash
python -m imgui_kit.demo
# or:
imgui-kit-demo --theme nord --lang en

# Local + WebGL2 remote mirror (loopback only without token; LAN-accessible with --web-token):
pip install "imgui-kit[web]"
imgui-kit-demo --web-port 8765 --web-token mysecret

# Headless Web-only mode (no OS window):
imgui-kit-demo --web-port 8765 --web-only --web-token mysecret
```

### Requirements

- Python `>= 3.10`
- `imgui-bundle >= 1.93`
- Windows 10 / 11 (native Win11 frameless shell, system tray) or Linux (borderless GLFW shell with `borderless=True` or native OS titlebar with `borderless=False`, plus headless `--web-only` server mode)

---

## Key Features

- **Borderless Windows 11 Desktop Shell (`DesktopApp`)**
  - Native Win11 rounded corners, drop shadows, Aero Snap (`Win+Up/Down/Left/Right`, drag-to-edge dock, drag-to-top maximize, tear-off unmaximize, `Win+Z` Snap Layouts), and 8-way edge resizing via `NativeFramelessWindow` (`WM_NCCALCSIZE` + `WM_NCHITTEST`), with automatic non-modal fallback.
  - Integrated topbar with PNG/ICO app icon, dynamic visible title (`get_topbar_title()` separate from the OS `window_title`), customizable left and right slots (`render_topbar_left` / `render_topbar_extra`), trilingual theme picker popup, font settings modal, and Win11-style vector `− / □ / ×` window controls.
  - GIL-free async main loop (`immapp.run_async`) with automatic FPS idling and active-frame boosting while dragging, resizing, showing dialogs, or running background work (`is_busy()`).
- **12-Theme Trilingual Registry & App-Pinned `ThemeConfig`**
  - 12 built-in themes (8 dark, 4 light): `dark`, `light`, `nord`, `dracula`, `catppuccin_latte`, `purple_night`, `lavender_light`, `graphite`, `ocean`, `warm_sand`, `amber_dark`, `amber_light`, with localized names in English (`en`), Chinese (`zh`), and Japanese (`ja`).
  - Safe deferred theme switching in `pre_new_frame` (never corrupts mid-frame ImGui style stacks).
- **Interactive Media & Ergonomic Widgets (`v0.8.0+`)**
  - `SteppedSlider` (slider + direct numeric input + `[-]`/`[+]` + arrow-key nudging), `InteractiveImageCanvas` (cursor-anchored wheel zoom, drag pan, top-layer overlays, 88% viewport popout modal), `ImageCompareView` (side-by-side & split-swipe comparison), `AudioWaveformWidget` (32x zoomable waveform, region selection, playback, optional recording & WAV/MP3 export), `SvgViewer` (2K SVG preview with white/checkerboard BG toggle & SVG/PNG export), and `DataGrid` CSV export.
  - **`ThemeConfig`**: pin any subset of ImGui style metrics, colors, or a `post_apply` hook so your app keeps consistent layout rules regardless of which theme the user selects.
  - Custom theme registration via `register_theme()` and `palette_from_dict()`.
  - Semantic styling context managers: `accent_button`, `success_button`, `danger_button`, `purple_button`, `teal_button`, `colored_button`, and `active_tab_text`.
- **Reusable High-Level Widget Classes (`imgui_kit.widgets`)**
  - **`TabControl` & `TabItem`**: decoupled `measure_tabs()` / `render_tabs("pills" | "tabs" | "underline")` / `render_content()` plus combined `render()`. Tab content accepts either a `Widget` object or a plain render callable.
  - **`Toolbar`, `IconButton`, `ToolbarCombo`, `ToolbarButton`**: declarative horizontal toolbars with exact `measure_width()`, 14 built-in crisp vector icons (`BUILTIN_ICONS`), toggle active highlighting, and auto-positioned popup menus.
  - **`DataTable` & `Column`**: `ImGuiListClipper`-virtualized tables with column sorting, built-in search bar, single/multi-select, column alignment, custom cell renderers, and context menus.
  - **`SplitPane`**: horizontal or vertical draggable split containers with min/max bounds, collapse toggle, and resize signals.
  - **`LogConsole`**: thread-safe ring-buffered console with virtualized rendering, automatic monospace font, theme-colored log levels (`info`, `cmd`, `ok`, `warn`, `err`, `muted`), copy/clear/auto-scroll toolbar, and optional live filter.
  - **`PathPicker`, `Card` / `CollapsibleCard`, `ModalDialog` / `MessageDialog` / `ProgressModal` / `ShortcutDialog`, `StatusBadge` / `StatusBar`, `ImagePreview`, `CodeEditor`**: non-blocking file/folder picker, section & accordion cards, centered modals, semantic pills & footer bar, `GLTexture` image preview, and syntax-highlighted `CodeEditor`.
  - **`ToastManager`, `FormGrid`, `SearchInput`, `ColorPickerButton`, `CommandPalette`, `TreeView`, `MetricCard` & `Sparkline`**: thread-safe stacked toast notifications (`DesktopApp.toast()`), two-column aligned property forms, icon search boxes, hex color picker buttons, `Ctrl+K` fuzzy command palette, searchable hierarchical trees, and zero-dependency vector KPI sparkline cards.
- **Typed `Signal` / Slot System with Thread-Safe Dispatch (`imgui_kit.signals`)**
  - Hybrid pattern: pass `on_click=...` / `on_change=...` in widget constructors for concise 1-to-1 binding, or use `sig.connect(slot)` / `@sig.connect` for decoupled multi-listener subscriptions.
  - **`sig.emit_queued(*args, **kwargs)`** safely enqueues events from background worker threads and drains them automatically on the ImGui UI thread inside `DesktopApp._internal_pre_new_frame()`.
- **Windows Font Discovery & Zero-Restart Live Reload (`FontManager`)**
  - Enumerates installed `.ttf` / `.ttc` / `.otf` fonts from the Windows Registry and system/user font directories.
  - Automatic multi-font fallback merge chain: **Primary → CJK fallback → Symbol fallback (`seguisym.ttf`)**.
  - Independent UI and monospace fonts (`fonts.use_mono()`, `fonts.use_ui()`) and a built-in Font Settings modal with numeric `int_stepper` size controls (11–32 px) and live reload (`style.font_size_base` synced automatically for ImGui 1.93).
- **Zero-Dependency OpenGL Textures, Settings, Dialogs & Headless Testing**
  - `GLTexture` backed directly by `ctypes.windll.opengl32` (`update_from_rgba`, `update_from_array`, `update_from_file`, `update_from_pil`).
  - Taskbar and window icons from `.png` (in-memory Win32 `HICON` via `stb_image`) or `.ico`.
  - Atomic JSON `AppSettings`, non-blocking `NativeFileDialogManager`, and stdlib-only hidden-window PNG capture (`run_screenshot_test`).

---

## Quick Start

Subclass `DesktopApp` and implement `render_body()`:

```python
from imgui_bundle import imgui
from imgui_kit import DesktopApp, ThemeConfig, accent_button


class MyApp(DesktopApp):
    def __init__(self) -> None:
        super().__init__(
            app_id="Example.MyApp",
            title="My ImGui App",
            size=(1024, 680),
            min_size=(720, 480),
            default_theme="dark",
            theme_config=ThemeConfig(
                item_spacing=(6.0, 5.0),
                frame_padding=(8.0, 4.0),
            ),
        )
        self.counter = 0

    def get_ui_language(self) -> str:
        return "en"

    def render_body(self) -> None:
        imgui.text_unformatted(f"Clicks: {self.counter}")
        with accent_button(self.theme):
            if imgui.button("Increment"):
                self.counter += 1


if __name__ == "__main__":
    MyApp().run()
```

---

## Usage Guide

### 1. Reusable Widget Classes

Every container widget accepts a `Renderable`: either a **widget object** implementing `.render()` or a plain **callable `() -> None`**. `DesktopApp` updates the implicit per-frame UI context (`current_theme()`, `current_lang()`, `current_fonts()`) automatically, so widgets adapt to all 12 themes and 3 languages without manually passing `self.theme` everywhere.

#### `TabControl` (Decoupled Titlebar Tabs or Standard Tabs)

```python
from imgui_kit import DesktopApp, TabControl, TabItem


class TabbedApp(DesktopApp):
    def __init__(self) -> None:
        super().__init__(app_id="Example.Tabs", title="Tabbed App")
        self.tabs = TabControl(
            "##main_tabs",
            [
                TabItem("home", "Home", self._render_home),
                TabItem("logs", "Logs", self.console),  # Widget object or callable
            ],
            active_key="home",
            on_change=lambda key: print("Switched to:", key),
        )

    # Decoupled mode: place pill tabs inside the integrated titlebar
    def measure_topbar_left(self) -> float:
        return self.tabs.measure_tabs("pills")

    def render_topbar_left(self) -> None:
        self.tabs.render_tabs("pills")

    def render_body(self) -> None:
        self.tabs.render_content()

    # Or combined mode (tabs directly above content):
    #   self.tabs.render(tab_style="tabs", bordered=True)
```

Supported `tab_style` values: `"tabs"` (native ImGui tab bar), `"pills"` (compact rounded buttons ideal for titlebars), and `"underline"` (minimal underline indicator). `TabItem.label` and `TabItem.badge` accept either `str` or `Callable[[], str]` for live i18n or dirty indicators (e.g. `"config.toml *"`).

#### `Toolbar`, `IconButton`, and `ToolbarCombo`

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

# Plug directly into DesktopApp's right-aligned titlebar slot:
def measure_topbar_extra(self) -> float:
    return self.toolbar.measure_width()

def render_topbar_extra(self) -> None:
    self.toolbar.render()
```

Built-in vector icon names in `BUILTIN_ICONS`: `folder`, `clock`, `layers`, `refresh`, `sidebar`, `console`, `settings`, `play`, `stop`, `plus`, `trash`, `copy`, `search`, `download`. You can also pass a custom `Callable[[ImDrawList, float, float, int], None]` as `icon`.

#### `DataTable` & `Column`

```python
from imgui_bundle import imgui
from imgui_kit import Column, DataTable

self.table = DataTable[dict](
    "##packages",
    [
        Column("name", "Package", lambda r: r["name"], width=180),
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
    on_select=lambda rows: print("Selected:", len(rows)),
    on_double_click=lambda row: self.inspect_package(row),
)

# In render_body():
self.table.render(self.rows)
```

#### `SplitPane`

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

#### `LogConsole`

```python
from imgui_kit import LogConsole

self.console = LogConsole("##log", title="Output", max_lines=20000, show_filter=True)

# Safe to call from any background thread:
self.console.append("$ pixi install", level="cmd")
self.console.append("Environment ready.", level="ok")
self.console.append("Deprecated flag ignored.", level="warn")
self.console.append("Network timeout.", level="err")

# In render_body():
self.console.render(height=220.0)
```

---

### 2. Signals & Thread-Safe UI Dispatch

Every widget exposes typed `Signal` attributes (`changed`, `closed`, `clicked`, `selection_changed`, `row_activated`, `resized`, `collapsed_changed`, `cleared`). Constructor parameters such as `on_click=` or `on_change=` are simply shortcuts that connect to the corresponding signal.

```python
import threading
from imgui_kit import Signal

progress_updated: Signal[[float, str]] = Signal()

# Subscribe with .connect() or as a decorator:
@progress_updated.connect
def on_progress(ratio: float, status: str) -> None:
    print(f"{ratio * 100:.0f}% — {status}")

# Emit safely from a background worker thread;
# DesktopApp drains the queue on the main UI thread every frame:
def worker() -> None:
    progress_updated.emit_queued(0.75, "Downloading...")

threading.Thread(target=worker, daemon=True).start()
```

---

### 3. App-Pinned Theme Configuration (`ThemeConfig`)

When users switch themes at runtime, `imgui-kit` resets the ImGui style to the selected `ThemePalette` and then re-applies your `ThemeConfig` on top. Any field left as `None` follows the active theme; any specified field stays pinned across every theme.

```python
from imgui_kit import ThemeConfig

COMPACT_STYLE = ThemeConfig(
    window_padding=(8.0, 6.0),
    frame_padding=(7.0, 3.5),
    item_spacing=(5.0, 4.0),
    item_inner_spacing=(4.0, 3.0),
    cell_padding=(5.0, 3.0),
    frame_rounding=4.0,
    # Optional generic overrides:
    # style_overrides={"alpha": 0.98},
    # color_overrides={"border": "#3B82F6"},
    # post_apply=lambda style, palette: ...,
)
```

Pass `COMPACT_STYLE` (or a plain `dict`) via `DesktopApp(..., theme_config=COMPACT_STYLE)`, or update it safely at runtime via `self.set_theme_config(...)`.

---

### 4. Custom Palettes & Trilingual Localization

Switch themes safely from any button or menu callback:

```python
self.request_theme("nord")
```

Register a custom theme from a compact color dictionary:

```python
from imgui_kit import palette_from_dict, register_theme

my_palette = palette_from_dict(
    "midnight",
    {
        "bg": "#0F172A",
        "surface": "#1E293B",
        "surface_alt": "#334155",
        "fg": "#F8FAFC",
        "fg_dim": "#94A3B8",
        "accent": "#38BDF8",
    },
    display_name="Midnight",
)
register_theme(my_palette)
```

Override `get_ui_language(self) -> str` on `DesktopApp` to return `"en"`, `"zh"`, or `"ja"`. The theme picker popup, topbar tooltips, `DataTable` defaults, and `LogConsole` toolbar automatically match your app's active language.

---

### 5. Monospace Fonts, Settings & Built-in File Dialogs

`DesktopApp` automatically wires `self.fonts`, `self.settings`, and `self.dialogs` (defaulting to the built-in pure Dear ImGui `ImGuiFileDialog` so desktop, Web mirror, and headless Web-only modes share the exact same trilingual picker with breadcrumbs, search, Windows Explorer Quick Access, custom bookmarks, and optional `file_dialog_mode="native"` fallback):

```python
# Render code/logs with the user-configured monospace font
with self.fonts.use_mono():
    imgui.text_unformatted("print('hello world')")

# Open a non-blocking file picker (or use open_path() to pick either a file or a folder)
self.dialogs.open_file(
    "Select Config",
    filters=["TOML / JSON", "*.toml *.json", "All Files", "*.*"],
    callback=self.on_file_selected,
)
self.dialogs.open_path("Select File or Folder", callback=self.on_path_selected)

# Persist custom settings alongside theme/font/window geometry
self.settings.set("last_project", "/path/to/project")
self.save_settings()
```

---

### 6. Lifecycle Hooks

Override any of these hooks on your `DesktopApp` subclass:

| Hook | When it runs |
| --- | --- |
| `get_topbar_title()` | Visible titlebar text (can differ from OS `window_title` used for window matching). |
| `get_ui_language()` | Active UI language code (`"en"`, `"zh"`, or `"ja"`). |
| `measure_topbar_left()` / `render_topbar_left()` | Interactive slot right after the app title (ideal for `TabControl` pills). |
| `measure_topbar_extra()` / `render_topbar_extra()` | Right-aligned slot before Theme / Font / Window buttons (ideal for `Toolbar`). |
| `on_post_init()` | Once after the OpenGL/ImGui context is ready (good place to create `GLTexture`s). |
| `on_pre_new_frame()` | Every frame before `NewFrame()` (after `drain_ui_signals()`). |
| `on_theme_changed(theme)` | Right after a theme switch is applied. |
| `on_fonts_reloaded()` | Right after a live font reload completes. |
| `on_settings_save()` | Right before `self.settings.save()` writes to disk. |
| `on_before_exit()` | On shutdown before textures/icons/Win32 subclass are cleaned up. |
| `on_second_instance()` | On the UI thread when a second launch restores the existing window (`single_instance=True` or `minimize_to_tray=True`). |
| `on_tray_menu_items()` | Return extra `(label, callback)` entries for the native Win32 system tray context menu. |
| `is_busy()` | Return `True` while background work/animations need full `fps_max` instead of idle FPS. |
| `render_body()` | Main application body below the integrated topbar. |
| `render_modals()` | Render app-specific popups and modal dialogs. |

---

### 7. Headless Visual Screenshot Testing

Verify UI layout, theme contrast, and widgets in CI or local tests without showing a window:

```python
from imgui_kit import run_screenshot_test

run_screenshot_test(
    app_factory=MyApp,
    output_path="artifacts/my_app_dark.png",
    theme="dark",
    frames=4,
)
```

---

## Module Overview

| Module | Purpose |
| --- | --- |
| `imgui_kit.app` | `DesktopApp` base shell, integrated topbar, lifecycle hooks, async runner. |
| `imgui_kit.signals` | Typed `Signal` / Slot system with thread-safe `emit_queued()` and `drain_ui_signals()`. |
| `imgui_kit.widgets` | Full reusable widget suite (`TabControl`, `Toolbar`, `IconButton`, `DataTable`, `SplitPane`, `LogConsole`, `PathPicker`, `Card`, `CollapsibleCard`, `ModalDialog`, `MessageDialog`, `ProgressModal`, `ShortcutDialog`, `StatusBadge`, `StatusBar`, `ImagePreview`, `CodeEditor`, `ToastManager`, `FormGrid`, `SearchInput`, `ColorPickerButton`, `CommandPalette`, `TreeView`, `MetricCard`, `Sparkline`) and helpers. |
| `imgui_kit.theme` | `ThemePalette`, `ThemeConfig`, 12 trilingual built-in themes, registry, color utilities, button/tab helpers. |
| `imgui_kit.fonts` | `FontManager`, `FontEntry`, `discover_windows_fonts`, live reload & Font Settings modal. |
| `imgui_kit.dialogs` | Built-in pure Dear ImGui `ImGuiFileDialog` (default, desktop + Web, `open_path`, Windows Quick Access, i18n) and `NativeFileDialogManager` with optional native pfd fallback. |
| `imgui_kit.settings` | `AppSettings` and `default_settings_path` atomic JSON settings store. |
| `imgui_kit.config_store` | Two-layer Copy-on-Write `LayeredConfigStore` (repo defaults + local override) with `deep_merge_dicts`, `merge_table_list`, and `TomlEditorPanel` dual-layer UI. |
| `imgui_kit.command_bus` | Cross-app Command Bus: atomic command registry (`%LOCALAPPDATA%\imgui-kit\command_registry\`), local asyncio JSON-line IPC server, cold-start `--ik-cmd` / env dispatch, and launcher discovery/invocation client. |
| `imgui_kit.gl_texture` | `GLTexture` zero-dependency OpenGL 2D RGBA texture wrapper (with virtual/mirror WebGL2 bridge). |
| `imgui_kit.web` | Pure-Python `WebBridge` HTTP + WebSocket WebGL2 remote UI server (`local+web` mirror and headless `web-only` modes). |
| `imgui_kit.win32` | `NativeFramelessWindow` (Chrome/VS Code-style Aero Snap), `SingleInstanceGuard`, `SystemTrayIcon`, Win11 rounded corners/borders, PNG/ICO window icons. |
| `imgui_kit.testing` | `run_screenshot_test` and `save_rgba_png` hidden-window PNG capture. |
| `imgui_kit.demo` | Interactive showcase app (`python -m imgui_kit.demo`) demonstrating every widget and feature. |
