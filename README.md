# imgui-kit

A lightweight desktop application shell and UI toolkit built on top of **Dear ImGui (`imgui-bundle` 1.93+)** for modern Python desktop apps on Windows — with **zero Pillow or PyOpenGL dependencies**.

`imgui-kit` eliminates the repetitive boilerplate needed to ship polished Dear ImGui desktop applications: a borderless Windows 11 window frame with native snapping and window controls, a 12-theme palette system with app-pinned style overrides, CJK/monospace font discovery with live reloading, persistent settings, non-blocking native file dialogs, OpenGL textures, and headless visual screenshot testing.

---

## Key Features

- **Borderless Windows 11 Desktop Shell (`DesktopApp`)**
  - Native Win11 rounded corners, drop shadows, Aero Snap, and keyboard window snapping (`NativeFramelessWindow`), with automatic non-modal drag and 8-way edge-resize fallback.
  - Integrated topbar with app icon, title, customizable left and right slots (`render_topbar_left` / `render_topbar_extra`), built-in theme picker popup, font settings modal, and Win11-style `− / □ / ×` window controls.
  - GIL-free async main loop (`immapp.run_async`) with automatic FPS idling and active-frame boosting while dragging, resizing, showing dialogs, or running background work (`is_busy()`).
- **12-Theme Registry & App-Pinned `ThemeConfig`**
  - 12 built-in themes (8 dark, 4 light): `dark`, `light`, `nord`, `dracula`, `catppuccin_latte`, `purple_night`, `lavender_light`, `graphite`, `ocean`, `warm_sand`, `amber_dark`, `amber_light`, with localized display names (`en`, `zh`, `ja`).
  - Safe deferred theme switching in `pre_new_frame` (never corrupts mid-frame ImGui style stacks).
  - **`ThemeConfig`**: pin any subset of ImGui style metrics (spacing, padding, rounding, borders, scrollbar sizes), colors, or a `post_apply` hook so your app keeps consistent layout rules regardless of which theme the user selects.
  - Custom theme registration via `register_theme()` and `palette_from_dict()`.
  - Semantic styling context managers: `accent_button`, `success_button`, `danger_button`, `purple_button`, `teal_button`, `colored_button`, and `active_tab_text`.
- **Windows Font Discovery & Zero-Restart Live Reload (`FontManager`)**
  - Enumerates installed `.ttf` / `.ttc` / `.otf` fonts from the Windows Registry and system/user font directories.
  - Automatic multi-font fallback merge chain: **Primary → CJK fallback → Symbol fallback (`seguisym.ttf`)**.
  - Independent UI and monospace fonts (with a `fonts.use_mono()` context manager for ImGui 1.93 two-argument `push_font`) and a built-in Font Settings modal with live reload.
- **Persistent JSON Settings (`AppSettings`)**
  - Atomic JSON persistence for theme, font choices, window geometry (position & size), and arbitrary application-specific keys.
- **Non-Blocking Native File Dialogs (`NativeFileDialogManager`)**
  - Frame-polled wrappers over `portable_file_dialogs` (`open_file`, `save_file`, `select_folder`) that never freeze the UI thread.
- **Zero-Dependency OpenGL Textures & Window Icons (`GLTexture`, `win32`)**
  - Lightweight 2D RGBA OpenGL textures backed directly by `ctypes.windll.opengl32` (`update_from_rgba`, `update_from_array`, `update_from_file`, `update_from_pil`).
  - Taskbar and window icon support from `.png` (in-memory Win32 `HICON` via `stb_image`) or `.ico`.
- **Reusable Widgets & Headless Screenshot Testing (`widgets`, `testing`)**
  - Common helpers: `tooltip`, `trim_label`, `center_next_modal`, `int_stepper`, `render_theme_picker_popup`, `draw_editor_line_highlight`, `copy_text`, and `open_in_explorer`.
  - Hidden-window PNG screenshot capture (`run_screenshot_test`, `save_rgba_png`) implemented with stdlib `zlib` for automated UI smoke testing.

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

### 1. App-Pinned Theme Configuration (`ThemeConfig`)

When users switch themes at runtime, `imgui-kit` resets the ImGui style to the selected `ThemePalette` and then re-applies your `ThemeConfig` on top. Any field left as `None` follows the active theme; any specified field stays pinned across every theme.

```python
from imgui_kit import DesktopApp, ThemeConfig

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

Pass `COMPACT_STYLE` (or a plain `dict`) via `DesktopApp(..., theme_config=COMPACT_STYLE)`, or update it safely at runtime from any UI callback:

```python
self.set_theme_config(ThemeConfig(item_spacing=(4.0, 3.0)))
```

If you apply palettes outside `DesktopApp`, you can also pass a config directly:

```python
palette.apply(COMPACT_STYLE)
```

### 2. Customizing the Integrated Topbar

`DesktopApp` exposes two customizable slots in the integrated titlebar:

- **Left slot** (immediately after the app title — ideal for titlebar tabs): override `measure_topbar_left()` and `render_topbar_left()`.
- **Right slot** (to the left of the Theme / Font / Window buttons): override `measure_topbar_extra()` and `render_topbar_extra()`.

```python
def measure_topbar_extra(self) -> float:
    return 90.0

def render_topbar_extra(self) -> None:
    if imgui.button("Refresh", imgui.ImVec2(90.0, imgui.get_frame_height())):
        self.reload_data()
```

### 3. Themes & Custom Palettes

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

### 4. Monospace Fonts, Settings & Native Dialogs

`DesktopApp` automatically wires `self.fonts`, `self.settings`, and `self.dialogs`:

```python
# Render code/logs with the user-configured monospace font
with self.fonts.use_mono():
    imgui.text_unformatted("print('hello world')")

# Open a non-blocking native file dialog
self.dialogs.open_file(
    "Select Config",
    filters=["TOML / JSON", "*.toml *.json", "All Files", "*.*"],
    callback=self.on_file_selected,
)

# Persist custom settings alongside theme/font/window geometry
self.settings.set("last_project", "/path/to/project")
self.save_settings()
```

### 5. Lifecycle Hooks

Override any of these hooks on your `DesktopApp` subclass:

| Hook | When it runs |
| --- | --- |
| `on_post_init()` | Once after the OpenGL/ImGui context is ready (good place to create `GLTexture`s). |
| `on_pre_new_frame()` | Every frame before `NewFrame()` (drain background queues, poll state). |
| `on_theme_changed(theme)` | Right after a theme switch is applied. |
| `on_fonts_reloaded()` | Right after a live font reload completes. |
| `on_settings_save()` | Right before `self.settings.save()` writes to disk. |
| `on_before_exit()` | On shutdown before textures/icons are cleaned up. |
| `is_busy()` | Return `True` while background work/animations need full `fps_max` instead of idle FPS. |
| `render_modals()` | Render app-specific popups and modal dialogs. |

### 6. Headless Visual Screenshot Testing

Verify UI layout, theme contrast, and custom `ThemeConfig` behavior in CI or local tests without showing a window:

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
| `imgui_kit.theme` | `ThemePalette`, `ThemeConfig`, 12 built-in themes, registry, color utilities, button/tab helpers. |
| `imgui_kit.fonts` | `FontManager`, `FontEntry`, `discover_windows_fonts`, live reload & Font Settings modal. |
| `imgui_kit.widgets` | `tooltip`, `trim_label`, `center_next_modal`, `int_stepper`, `render_theme_picker_popup`, `draw_editor_line_highlight`, `copy_text`, `open_in_explorer`. |
| `imgui_kit.dialogs` | `NativeFileDialogManager` non-blocking file/folder pickers. |
| `imgui_kit.settings` | `AppSettings` and `default_settings_path` atomic JSON settings store. |
| `imgui_kit.gl_texture` | `GLTexture` zero-dependency OpenGL 2D RGBA texture wrapper. |
| `imgui_kit.win32` | `NativeFramelessWindow`, Win11 rounded corners/borders, icon creation, window geometry helpers. |
| `imgui_kit.testing` | `run_screenshot_test` and `save_rgba_png` hidden-window PNG capture. |

---

## Requirements

- Python `>= 3.10`
- `imgui-bundle >= 1.93`
- Windows 10 / 11 (for Win32 frameless windowing, font registry discovery, and `opengl32` helpers)
