# imgui-kit

A lightweight desktop application shell and reusable widget toolkit built on top of **Dear ImGui (`imgui-bundle` 1.93+)** for modern Python desktop apps on Windows — with **zero Pillow or PyOpenGL dependencies**.

## Key Features

- **Chrome / VS Code-style Borderless Win11 Shell (`DesktopApp`)**: native rounded corners, drop shadows, Aero Snap (`Win+Up/Down/Left/Right`, drag-to-edge dock, `Win+Z`), 8-way resizing, integrated topbar slots, and GIL-free `immapp.run_async` idling.
- **12 Trilingual Themes & `ThemeConfig`**: 8 dark + 4 light built-in themes with `en`/`zh`/`ja` names, safe deferred switching, custom theme registration, and app-pinned layout overrides.
- **Composable Widget Classes**: `TabControl`, `Toolbar`, `IconButton`, `ToolbarCombo`, `DataTable`, `DataGrid`, `SplitPane`, `LogConsole`, `PathPicker`, `Card`/`CollapsibleCard`, `ModalDialog`/`MessageDialog`/`ProgressModal`/`ShortcutDialog`, `StatusBadge`/`StatusBar`, `ImagePreview`, `CodeEditor`, `ToastManager`, `FormGrid`, `DataForm`/`FieldSpec`, `SearchInput`, `ColorPickerButton`, `CommandPalette`, `TreeView`, and `MetricCard`/`Sparkline`.
- **Typed `Signal` / Slot System**: constructor callback sugar + Qt-style multi-listener `connect()` + thread-safe `emit_queued()` drained automatically on the ImGui UI thread.
- **Windows Font Discovery & Live Reload**: CJK + symbol fallback merge chain, independent UI/monospace fonts, numeric `int_stepper` size controls, and zero-restart reloading.
- **Zero-Dependency Utilities**: `GLTexture` (`opengl32`), PNG/ICO taskbar icons, atomic JSON `AppSettings`, non-blocking `NativeFileDialogManager`, native Win32 system tray & single-instance guard, and headless PNG screenshot testing.
- **Pure-Python WebGL2 Remote UI (`imgui-kit[web]`)**: run any `DesktopApp` in Local, Local+Web mirror, or Headless Web-only mode via `web_port` / `web_only` / `web_token`, with offline `fzstd` byte-shuffle+Zstd compression (`?compress=zstd|lz4|none`), IME cursor tracking, and automatic `GLTexture` mirroring.

---

## Installation

Install from PyPI:

```bash
pip install imgui-kit
# With optional WebGL2 remote UI support:
pip install "imgui-kit[web]"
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

### Interactive Showcase Demo

Launch the built-in showcase app to explore every widget, theme, language, and signal interactively:

```bash
python -m imgui_kit.demo
# or:
imgui-kit-demo --theme nord --lang en

# Local + WebGL2 remote mirror / Headless Web-only:
imgui-kit-demo --web-port 8765 --web-token mysecret
imgui-kit-demo --web-port 8765 --web-only --web-token mysecret
```

### Requirements

- Python `>= 3.10`
- `imgui-bundle >= 1.93`
- Windows 10 / 11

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

## Module Overview

| Module | Purpose |
| --- | --- |
| `imgui_kit.app` | `DesktopApp` base shell, integrated topbar, lifecycle hooks, async runner. |
| `imgui_kit.signals` | Typed `Signal` / Slot system with thread-safe `emit_queued()` and `drain_ui_signals()`. |
| `imgui_kit.widgets` | `TabControl`, `Toolbar`, `IconButton`, `DataTable`, `SplitPane`, `LogConsole`, `PathPicker`, `Card`, `CollapsibleCard`, `ModalDialog`, `ProgressModal`, `ShortcutDialog`, `StatusBadge`, `StatusBar`, `ImagePreview`, `CodeEditor`, `ToastManager`, `FormGrid`, `SearchInput`, `ColorPickerButton`, `CommandPalette`, `TreeView`, `MetricCard`, `Sparkline`, and helpers. |
| `imgui_kit.theme` | `ThemePalette`, `ThemeConfig`, 12 trilingual themes, registry, color utilities, button/tab helpers. |
| `imgui_kit.fonts` | `FontManager`, Windows font discovery, live reload & Font Settings modal. |
| `imgui_kit.dialogs` | Built-in pure Dear ImGui `ImGuiFileDialog` (default, desktop + Web, `open_path`, Windows Quick Access, i18n) and `NativeFileDialogManager` with optional native pfd fallback. |
| `imgui_kit.settings` | `AppSettings` and `default_settings_path` atomic JSON settings store. |
| `imgui_kit.config_store` | Two-layer Copy-on-Write `LayeredConfigStore` (repo defaults + local override) with `deep_merge_dicts`, `merge_table_list`, and `TomlEditorPanel` dual-layer UI. |
| `imgui_kit.command_bus` | Cross-app Command Bus: atomic command registry, local asyncio JSON-line IPC server, cold-start `--ik-cmd` / env dispatch, and launcher discovery/invocation client. |
| `imgui_kit.gl_texture` | `GLTexture` zero-dependency OpenGL 2D RGBA texture wrapper. |
| `imgui_kit.win32` | `NativeFramelessWindow` (Aero Snap), Win11 rounded corners/borders, PNG/ICO window icons. |
| `imgui_kit.testing` | `run_screenshot_test` and `save_rgba_png` hidden-window PNG capture. |
| `imgui_kit.demo` | Interactive showcase app (`python -m imgui_kit.demo`) demonstrating every widget and feature. |
