# imgui-kit v1.5.0 — Complete AI / LLM Coding Reference

> Single-file, self-contained API reference for coding agents. Read this file to build complete Windows & Linux desktop or headless WebGL2 apps with `imgui-kit` (`imgui-bundle >= 1.93`, Python `>= 3.10`, zero Pillow/PyOpenGL deps) without reading library source code.

---

## 1. Critical Invariants & Rules (Read First)

1. **Subclass `DesktopApp`** — it creates the borderless Win11 window (`NativeFramelessWindow` with native Aero Snap, `Win+Up/Down/Left/Right`, `Win+Z`, rounded corners, 8-way resize), integrated topbar, theme picker, font modal, `ToastManager`, and fullscreen root ImGui window.
   - **DO NOT** call `imgui.begin(...)` for a root window inside `render_body()`.
   - **DO NOT** hardcode colors (`ImVec4(...)`) — always use `self.theme.<color>` or semantic button helpers.
2. **Implicit Frame Context** — every frame before `render_body()`, `DesktopApp` automatically calls `set_ui_context(theme=self.theme, lang=self.get_ui_language(), fonts=self.fonts, dialogs=self.dialogs)` and `drain_ui_signals()`. All widgets automatically read theme, language (`"zh"|"en"|"ja"`), monospace font, and native dialogs without manual plumbing.
3. **Polymorphic Types**:
   - `Renderable = Widget | Callable[[], None]` (any object with `.render()` OR a plain function).
   - `TextOrFn = str | Callable[[], str]` (supports dynamic i18n or dirty markers like `lambda: "a.toml *"`).
   - `BoolOrFn = bool | Callable[[], bool]` (supports live disabled/active predicates).
4. **Thread Safety**:
   - Never call `imgui.*` from background threads.
   - Safe from any thread: `Signal.emit_queued(*args, **kwargs)`, `LogConsole.append(text, level)`, `ProgressModal.start/update/finish()`, `app.toast(msg, tone)`.
5. **Dear ImGui 1.93 Gotchas**:
   - Always use `with self.fonts.use_mono():` / `with self.fonts.use_ui(size):` (never 1-arg `imgui.push_font`).
   - On `ImDrawList`, `thickness` comes **before** `flags`: `dl.add_rect(p0, p1, col, rounding, thickness)`, `dl.add_polyline(pts, col, thickness, flags)`, `dl.path_stroke(col, thickness, flags)`.
6. **Window Title Separation**:
   - `window_title` in `super().__init__(...)` sets the OS Win32 HWND title (stable for external window matching).
   - Override `get_topbar_title() -> str` to display dynamic text in the visible titlebar.
7. **Zero Pillow / Zero PyOpenGL**:
   - Pass `.png` to `icon_path` (decoded in-memory via `stb_image` to Win32 `HICON` + OpenGL texture).
   - Use `GLTexture` or `ImagePreview` for textures.

---

## 2. Top-Level Imports

```python
from imgui_kit import (
    __version__,
    # Shell & infra
    DesktopApp, AppSettings, default_settings_path,
    CommandBusServer, MAX_MANIFEST_ARG_CHOICES, PendingExternalCommand, RegisteredApp, RegisteredCommand,
    command_registry_dir, discover_registered_apps, invoke_registered_command,
    query_registered_command_choices, serialize_arg_choice, serialize_command_item,
    parse_cold_start_command, default_launch_argv,
    LayeredConfigStore, deep_merge_dicts, merge_table_list, read_toml_dict,
    SingleInstanceGuard, SystemTrayIcon, activate_existing_instance,
    set_toolwindow_style, get_active_monitor_work_rect, force_focus_window, set_window_ime_enabled,
    FontManager, FontEntry, discover_system_fonts,
    ImGuiFileDialog, NativeFileDialogManager, FileDialogMode, FileDialogKind, GLTexture,
    t, register_translations, get_locale_dict, list_locales,
    MIN_SCORE, match_score, fuzzy_pinyin_score,
    run_screenshot_test, save_rgba_png,
    # Signals
    Signal, drain_ui_signals, clear_ui_signal_queue,
    # Themes & style helpers
    ThemePalette, ThemeConfig, get_theme, list_themes, register_theme,
    palette_from_dict, theme_display_name, normalize_lang,
    u32, with_alpha, hex_to_vec4, blend_vec4,
    accent_button, success_button, danger_button, purple_button, teal_button,
    colored_button, active_tab_text,
    # P0 Widgets
    TabItem, TabControl,
    BUILTIN_ICONS, IconButton, ToolbarButton, ToolbarCombo, Toolbar,
    draw_builtin_icon, icon_tool_button, toolbar_separator,
    Column, DataTable, DataGrid, SplitPane, LogConsole,
    # P1 & P2 Widgets
    PathPicker, Card, CollapsibleCard,
    ModalDialog, MessageDialog, ProgressModal, ShortcutDialog,
    StatusBadge, StatusBar, ImagePreview, InteractiveImageCanvas, ImageCompareView,
    draw_pixel_magnifier,
    ANNOTATION_COLORS, Annotation, AnnotationHistory, ImageAnnotationCanvas,
    annotation_bbox, get_annotation_handles, hit_test_handle, hit_test_annotation,
    move_annotation, resize_annotation, sample_mosaic_grid, render_annotations_pil,
    AudioWaveformWidget, wsola_time_stretch, SteppedSlider, SvgViewer, repair_svg_xml, CodeEditor,
    TomlEditorPanel, TomlFileEntry,
    ICON_KEYS, COLOR_KEYS, icon_display_name, color_display_name, resolve_semantic_color,
    draw_vector_icon, draw_gear_icon, draw_pin_icon, icon_picker_combo, color_picker_combo,
    ToastManager, FormGrid, DataForm, FieldSpec, SearchInput, ColorPickerButton,
    CommandArgChoice, CommandContext, CommandItem, CommandPalette, invoke_command, TreeNode, TreeView, Sparkline, MetricCard,
    # Low-level helpers
    render_content, resolve_text, resolve_bool,
    current_theme, current_lang, current_fonts, current_dialogs,
    int_stepper, inline_label_row, rows_to_csv, save_rows_csv, load_image_rgb, grab_clipboard_rgb, copy_image_to_clipboard,
    tooltip, wrapped_tooltip, trim_label, wrap_lines_to_width, center_next_modal, copy_text, open_in_explorer,
)
```

---

## 3. `DesktopApp` Shell API

```python
class DesktopApp:
    def __init__(
        self,
        *,
        app_id: str,                                  # Win32 AppUserModelID (taskbar grouping)
        title: str,                                   # Default visible topbar title
        window_title: str | None = None,              # OS HWND title (defaults to title)
        size: tuple[int, int] = (1060, 720),
        min_size: tuple[int, int] = (680, 480),
        icon_path: str = "",                          # Preferred: .png path
        ico_path: str = "",                           # Optional .ico path
        default_theme: str = "dark",                  # One of 12 theme names
        theme_config: ThemeConfig | dict | None = None,  # App-pinned style overrides
        settings_path: str | None = None,
        settings_defaults: dict[str, Any] | None = None,
        restore_geometry: bool = True,
        fps_idle: float = 8.0,
        fps_max: float = 60.0,
        ini_filename: str = "",
        show_theme_button: bool = True,
        show_font_button: bool = True,
        borderless: bool = True,                      # Frameless shell (Win32 Aero Snap on Windows; GLFW borderless on Linux; False = OS titlebar)
        single_instance: bool = False,                # Win32 mutex; relaunch restores existing window
        minimize_to_tray: bool = False,               # Hide to system tray on minimize (implies single_instance=True)
        close_to_tray: bool = False,                  # Hide to system tray on Close button (implies single_instance=True)
        tray_tooltip: str | None = None,              # Hover tooltip for the system tray icon
        web_port: int | None = None,                  # Enable WebGL2 remote UI on this port (requires aiohttp)
        web_host: str | None = None,                  # Bind host (default: 0.0.0.0 with web_token, else 127.0.0.1)
        web_only: bool = False,                       # True = headless Web-only (no OS window); False = Local+Web mirror
        web_token: str | None = None,                 # Optional access token; without it, non-loopback PCs get 403
        file_dialog_mode: FileDialogMode = "imgui",   # "imgui" (default, works on desktop+Web) or "native" (pfd; forced "imgui" when web_port/web_only is set)
        # Browser URL supports ?compress=zstd (default, 20B/4B shuffle+zstd via bundled fzstd.js), ?compress=lz4, or ?compress=none
    )
```

**Built-in attributes on `self`**:
- `self.theme: ThemePalette` — active theme palette
- `self.fonts: FontManager` — `.use_mono(size=None)`, `.use_ui(size=None)`, `.register_ui_variant(name, delta_px=0.0, size_px=None)`, `.use_ui_variant(name)`, `.get_ui_variant(name)`, `.push_mono()`, `.pop_mono()`, `.open_modal()`, `.request_update(ui_path, ui_size, mono_path, mono_size)`
- `self.dialogs: NativeFileDialogManager` — built-in pure Dear ImGui file/folder dialog (`ImGuiFileDialog`, default `mode="imgui"`, auto-rendered by `DesktopApp`, trilingual `zh/en/ja`, breadcrumbs, search, drives, Windows Explorer Quick Access, custom bookmarks): `.open_file(title, initial_path="", filters=None, callback=None, multiselect=False)`, `.save_file(...)`, `.select_folder(title, initial_path="", callback=None)`, `.open_path(title, initial_path="", filters=None, callback=None, multiselect=False)` (combined file-or-folder picker), `.add_bookmark(label, path)`, `.set_bookmarks([(label, path), ...])`, `.is_active() -> bool`
- `self.settings: AppSettings` — `.get(key, default)`, `.set(key, val)`, `.save()`
- `self.toasts: ToastManager` — use `self.toast(msg, tone="info", duration=3.0, title="")`

**Public methods**:
- `self.request_theme(theme_name: str)` — safe deferred theme switch
- `self.set_theme_config(config: ThemeConfig | dict | None)` — safe deferred `ThemeConfig` update
- `self.open_theme_popup()` — open topbar theme picker
- `self.toast(message: str, tone: "info"|"ok"|"warn"|"err" = "info", *, duration: float = 3.0, title: str = "") -> int`
- `self.save_settings()` / `self.request_exit()` / `self.request_restart()` / `self.restart_requested`
- `self.set_min_size(width: int, height: int)` — dynamically resize minimum window bounds (synced to `NativeFramelessWindow` for morphing between full app, centered launcher, and docked sidebar)
- `self.clear_input_state()` — clears `io.clear_input_keys()` + `io.clear_events_queue()` (auto-called in `hide_to_tray()` and `restore_from_tray()` to prevent stuck keys)
- `self.bind_command_palette(palette, *, expose_external=True, launch_argv=None, cwd=None, app_name=None, registry_dir=None)` — binds a `CommandPalette` and publishes it over the local Command Bus (`127.0.0.1:0` JSON-line IPC + atomic `<app_id>.json` manifest in `%LOCALAPPDATA%\imgui-kit\command_registry\`)
- `self.sync_external_commands()` — rewrites the registry JSON after dynamically modifying palette commands
- `self.dispatch_pending_external_command() -> bool` — executes any cold-start `--ik-cmd` / `IMGUI_KIT_PENDING_CMD` command (auto-attempted on frame 1; preserved until ready if the command is registered asynchronously)
- `self.hide_to_tray() -> bool` / `self.restore_from_tray()` / `self.is_in_tray` / `self.set_minimize_to_tray(enabled)` / `self.set_close_to_tray(enabled)`
- `self.is_web_only` / `self.web_url`
- `self.run(*, hidden=False, smoke_frames=0, force_theme=None, on_frame=None, web_port=None, web_host=None, web_only=None, web_token=None)`

**Overridable subclass hooks**:
- `get_topbar_title() -> str` — dynamic visible titlebar text
- `get_ui_language() -> str` — return `"zh"`, `"en"`, or `"ja"` (default `"zh"`)
- `measure_topbar_left() -> float` / `render_topbar_left() -> None` — left slot after title (for `TabControl` pills)
- `measure_topbar_extra() -> float` / `render_topbar_extra() -> None` — right slot before Theme/Font/Window buttons (for `Toolbar`)
- `render_body() -> None` — main content below topbar
- `render_modals() -> None` — modals (`MessageDialog`, `ModalDialog`, `ProgressModal`, `ShortcutDialog`, `CommandPalette`)
- `is_busy() -> bool` — return `True` while animating/working to boost from `fps_idle` to `fps_max`
- `on_post_init()`, `on_pre_new_frame()`, `on_theme_changed(theme)`, `on_fonts_reloaded()`, `on_settings_save()`, `on_before_exit()`
- `on_second_instance()` — called on the UI thread when a second launch wakes and restores this window
- `on_tray_menu_items() -> list[tuple[str, Callable[[], None]]]` — optional custom entries in the system tray right-click menu (use `("-", None)` for separators)

### 3.1 Fast Single-Instance Wake (Bypassing `imgui_kit/__init__.py`)

Importing `imgui_kit` (or even `import imgui_kit.win32`) executes `imgui_kit/__init__.py` and eagerly loads `imgui_bundle` (~400ms). For near-instant relaunch wake-up (~130ms, stdlib + `ctypes` only), load `win32.py` directly **before** importing `imgui_kit` and call `activate_existing_instance(app_id, window_title)` — it uses a read-only `OpenMutexW` probe so it never conflicts with `DesktopApp`'s own mutex lock when no instance is running:

```python
import importlib.util
from pathlib import Path


def fast_wake_if_running(app_id: str, window_title: str = "") -> bool:
    """Wake an existing instance without importing imgui_kit/__init__.py or imgui_bundle."""
    spec = importlib.util.find_spec("imgui_kit")
    if not spec or not spec.submodule_search_locations:
        return False
    win32_path = Path(spec.submodule_search_locations[0]) / "win32.py"
    w_spec = importlib.util.spec_from_file_location("_imgui_kit_win32", win32_path)
    if w_spec is None or w_spec.loader is None:
        return False
    mod = importlib.util.module_from_spec(w_spec)
    w_spec.loader.exec_module(mod)
    return bool(mod.activate_existing_instance(app_id, window_title=window_title))


def main() -> None:
    if fast_wake_if_running("MyOrg.MyApp", window_title="My App"):
        return  # Existing instance restored & focused; exit immediately without loading imgui_bundle
    from my_app import MyApp
    MyApp().run()
```

You can also invoke `win32.py` directly as a standalone CLI script (e.g. from `.bat`/launcher scripts):
```bash
python path/to/imgui_kit/win32.py --activate MyOrg.MyApp --title "My App"
# Exit code 0 = existing instance found & woken; 1 = no running instance
```

---

## 4. Themes & Styling

**12 Built-in Theme Names**:
- Dark (8): `"dark"`, `"nord"`, `"dracula"`, `"purple_night"`, `"graphite"`, `"ocean"`, `"warm_sand"`, `"amber_dark"`
- Light (4): `"light"`, `"catppuccin_latte"`, `"lavender_light"`, `"amber_light"`

**`ThemePalette` key color fields (`ImVec4`)**:
`window_bg`, `card_bg`, `surface_alt`, `input_bg`, `border`, `text`, `text_muted`, `text_on_accent`, `accent`, `accent_hover`, `accent_active`, `cyan`, `green`, `red`, `amber`, `purple`, `teal`, `gold`, `stats_bg`, `log_text`, `log_ok`, `log_err`, `log_cmd`, `log_dim`, `editor_line_fill`, `editor_line_edge`, `is_dark: bool`, `name: str`.
- Convert to `ImU32`: `u32(theme.accent)` or `u32(with_alpha(theme.accent, 0.2))`.
- Semantic button context managers: `with accent_button(self.theme):`, `success_button`, `danger_button`, `purple_button`, `teal_button`, `colored_button(bg, hover, active, text)`.
- `ThemeConfig(window_padding=(x,y), frame_padding=(x,y), item_spacing=(x,y), item_inner_spacing=(x,y), cell_padding=(x,y), window_rounding=f, child_rounding=f, frame_rounding=f, grab_rounding=f, tab_rounding=f, popup_rounding=f, scrollbar_size=f, window_border_size=f, child_border_size=f, frame_border_size=f, style_overrides=dict, color_overrides=dict, post_apply=fn)`.

---

## 5. Signals (`Signal`)

```python
sig: Signal[[int, str]] = Signal()
sig.connect(slot)             # Also works as @sig.connect decorator
sig.disconnect(slot)
sig.clear()
sig.emit(1, "ok")             # Sync on UI thread
sig.emit_queued(1, "ok")      # Thread-safe from background threads -> drained in pre_new_frame()
```

Every widget's `on_<event>=` constructor argument is shortcut sugar that calls `self.<signal>.connect(fn)`.

---

## 6. Widget Classes Reference

### 6.1 `TabControl` & `TabItem`
```python
TabItem(key: str, label: TextOrFn, content: Renderable | None = None,
        badge: TextOrFn = "", tooltip: TextOrFn = "", closable: bool = False, disabled: BoolOrFn = False,
        icon: str | IconDrawFn = "", short_label: TextOrFn = "")

tabs = TabControl(id: str, tabs: list[TabItem] | None = None, *,
                  active_key: str = "", group_every: int = 0, fkey_shortcuts: bool = False,
                  on_change=None, on_close=None)
# Signals: tabs.changed(key: str), tabs.closed(key: str)
# Methods: tabs.select(key), tabs.add_tab(item, select=False), tabs.remove_tab(key), tabs.active_key
# Decoupled mode (e.g. titlebar pills or compact icon tabs with F1-F12 & 4-key cluster dividers):
tabs.measure_tabs(style="pills"|"icon_compact", gap=4.0, group_every=None) -> float
tabs.measure_width(style="icon_compact", gap=4.0, group_every=None) -> float
tabs.render_tabs(style="pills"|"tabs"|"underline"|"icon_compact", gap=4.0, group_every=None)
tabs.render_content(bordered=False, height=0.0)
# Combined mode (tabs above content):
tabs.render(tab_style="tabs"|"pills"|"underline"|"icon_compact", height=0.0, bordered=True, use_child=True)
# Note: pass use_child=False when already inside a Card or begin_child().
```

### 6.2 `Toolbar`, `IconButton`, `icon_tool_button`, `toolbar_separator`
```python
# Built-in vector icons (BUILTIN_ICONS):
# "folder", "clock", "layers", "refresh", "sidebar", "console", "settings", "play", "stop",
# "plus", "trash", "copy", "search", "download", "back", "undo", "redo", "clear", "cursor",
# "rect", "ellipse", "arrow", "pen", "mosaic", "text", "fullscreen", "multi", "magic",
# "crosshair", "uia", "edit_text", "merge_bbox", "merge_v", "merge_h", "merge_pack"
# Or pass custom draw_fn(dl: ImDrawList, cx: float, cy: float, col_u32: int) -> None

IconButton(id, icon: str | IconDrawFn, on_click=None, *,
           tooltip="", variant="default"|"accent"|"danger",
           active: BoolOrFn = False, disabled: BoolOrFn = False,
           popup_renderer: Callable[[], None] | None = None, width: float = 0.0, badge: TextOrFn = "")
# Signal: .clicked()

# Immediate-mode icon tool button with bottom-right shortcut badge, optional expanded label, and disabled tooltip:
clicked = icon_tool_button(btn_id, icon, theme=None, *, active=False, tone="accent"|"teal",
                           disabled=False, badge="", label="", tooltip="", height=26.0)
toolbar_separator(theme=None, height=20.0)

ToolbarButton(id, label: TextOrFn, on_click=None, *,
              variant="default"|"accent"|"danger", tooltip="", disabled=False, width=0.0)
# Signal: .clicked()

ToolbarCombo(id, items: Callable[[], list[str]], selected_index: Callable[[], int],
             on_change=None, *, width=165.0, tooltip="", disabled=False)
# Signal: .changed(index: int, text: str)

tb = Toolbar(items: list[IconButton | ToolbarButton | ToolbarCombo | StatusBadge | "|"], *, gap=6.0)
tb.measure_width() -> float   # Plug into DesktopApp.measure_topbar_extra()
tb.render()                   # Plug into DesktopApp.render_topbar_extra()
```

### 6.3 `DataTable` & `Column`
```python
Column(key: str, title: TextOrFn, getter: Callable[[T], Any],
       width: float = 0.0, stretch: bool = False, sortable: bool = True,
       align: "left"|"right"|"center" = "left",
       sort_key: Callable[[T], Any] | None = None,
       cell_renderer: Callable[[T, int], None] | None = None,
       editable: bool | None = None,  # None follows table.editable; False = read-only
       setter: Callable[[T, Any], None] | None = None,
       editor: Callable[[T, int], tuple[bool, Any]] | None = None)

tbl = DataTable[T](id: str, columns: list[Column[T]], *,
                   row_key: Callable[[T], str] | None = None,
                   multi_select: bool = False, searchable: bool = False,
                   editable: bool = False,
                   search_hint: TextOrFn = "", empty_text: TextOrFn = "",
                   on_select=None, on_double_click=None, on_cell_edited=None,
                   context_menu: Callable[[T, list[T]], None] | None = None)
# Signals: tbl.selection_changed(rows: list[T]), tbl.row_activated(row: T), tbl.cell_edited(row: T, col_key: str, value: Any)
# Methods/Props: tbl.editable, tbl.set_editable(bool), tbl.render(rows: Sequence[T], height=0.0),
#                tbl.selected_keys, tbl.clear_selection(), tbl.set_search(q)
```

### 6.3b `DataGrid` (Stateful Multi-Backend Table, implements `Widget`)
```python
# Holds data internally; lazy-imports pandas/polars/numpy ONLY when passed that type.
# Supports: list[dict], list[dataclass], list[object], pandas.DataFrame, polars.DataFrame, numpy structured/2D ndarray.
grid = DataGrid(id: str, data: Any = None, *,
                columns: Sequence[Column[Any] | str] | None = None,  # None = auto-infer columns
                show_index: bool = False,    # For pandas.DataFrame
                multi_select: bool = False, searchable: bool = False, editable: bool = False,
                search_hint: TextOrFn = "", empty_text: TextOrFn = "",
                on_select=None, on_double_click=None, on_cell_edited=None, on_data_changed=None,
                context_menu=None)
# Signals: grid.selection_changed(rows), grid.row_activated(row), grid.cell_edited(row, col, val), grid.data_changed(data)
# Props/Methods: grid.data (get/set), grid.set_data(data, columns=None), grid.refresh(),
#                grid.data_kind, grid.row_count, grid.column_names, grid.selected_indices, grid.selected_rows,
#                grid.editable, grid.set_editable(bool), grid.render(height=0.0)
```

### 6.4 `SplitPane`
```python
sp = SplitPane(id: str, first: Renderable, second: Renderable, *,
               orientation: "horizontal"|"vertical" = "horizontal",
               size: float = 280.0, fixed_pane: "first"|"second" = "first",
               min_size=140.0, max_size=640.0, min_other=200.0,
               collapsed: bool = False, splitter_thickness=6.0, bordered=False,
               on_resize=None, on_collapsed_changed=None)
# Signals: sp.resized(size: float), sp.collapsed_changed(collapsed: bool)
# Props/Methods: sp.pane_size, sp.collapsed, sp.toggle_collapsed(), sp.render(width=0.0, height=0.0)
```

### 6.5 `LogConsole`
```python
con = LogConsole(id="##log_console", *, max_lines=20000, auto_scroll=True,
                 selectable: bool = True, show_toolbar=True, show_filter=False,
                 title: TextOrFn = "", on_clear=None)
# selectable=True enables direct mouse drag selection & Ctrl+C (toggleable in toolbar to colored rows)
# Signal: con.cleared()
# Thread-safe: con.append(text: str, level: "info"|"cmd"|"ok"|"warn"|"err"|"muted" = "info")
# Methods: con.clear(), con.get_text() -> str, len(con), con.render(height=0.0, bordered=True)
```

### 6.6 `PathPicker`
```python
p = PathPicker(id: str, *, value="", mode: "file"|"folder"|"save" = "file",
               label: TextOrFn = "", hint: TextOrFn = "", dialog_title: TextOrFn = "",
               filters: list[str] | None = None, show_open_btn: bool = False,
               disabled: BoolOrFn = False, on_change=None)
# Signal: p.changed(path: str)
# Props/Methods: p.value, p.render(width=0.0) -> bool
```

### 6.7 `Card` & `CollapsibleCard`
```python
# Context manager OR declarative:
with Card(id, title="", *, header_extra: Renderable | None = None,
          auto_height=True, height=0.0, width=0.0, scrollable=False, padding=None, muted_title=False):
    ...
Card(id, title, content=fn).render()

acc = CollapsibleCard(id, title, content=None, *, expanded=True, on_toggle=None)
# Signal: acc.toggled(expanded: bool)
with acc as opened:
    if opened:
        ...
```

### 6.8 `ModalDialog`, `MessageDialog`, `ProgressModal`, `ShortcutDialog`
Render all modals inside `DesktopApp.render_modals()`.
```python
m = ModalDialog(id, title, content=None, *, size=(460.0, 0.0),
                confirm_label="", cancel_label="", show_cancel=True, danger=False,
                on_confirm=None, on_cancel=None)
# Signals: m.confirmed(), m.cancelled() | Methods: m.open(), m.close(), m.render()

msg = MessageDialog(id="##msg_dialog")
msg.info(title, message, on_ok=None)
msg.error(title, message, on_ok=None)
msg.confirm(title, message, *, danger=False, confirm_label="", on_confirm=None, on_cancel=None)
msg.render()

busy = ProgressModal(id="##progress_modal", *, width=420.0)
# Thread-safe: busy.start(title, status="", progress=0.0), busy.update(0..1 or 0..100, status=None), busy.finish()
# Prop: busy.active -> bool (include in DesktopApp.is_busy()) | busy.render()

sc = ShortcutDialog(id="##shortcuts_modal", title="Keyboard Shortcuts",
                    groups=[("Group", [("Space", "Play / Pause")])],
                    size=(540.0, 440.0), key_col_width=190.0)
sc.open(); sc.render()
```

### 6.9 `StatusBadge` & `StatusBar`
```python
# tone: "muted" | "info" | "ok" | "warn" | "err" (or Callable returning tone)
badge = StatusBadge(text: TextOrFn, tone="muted", *, show_dot=True, tooltip="")
# Implements measure_width() & render() — plugs directly into Toolbar!

sb = StatusBar(id="##status_bar", *, text: TextOrFn = "", tone="muted",
               right_items: list[TextOrFn | Renderable] | None = None,
               progress: Callable[[], float | None] | None = None)
# Methods: sb.measure_height() -> float, sb.set_status(text, tone="muted"), sb.render(height=0.0)
```

### 6.10 `ImagePreview`
```python
prev = ImagePreview(id="##img_preview", *, nearest=False, placeholder: TextOrFn = "",
                    padding=8.0, bordered=True)
# Methods: prev.set_file(path)->bool, prev.set_rgba(bytes, w, h), prev.set_array(np_rgba)->bool,
#          prev.set_pil(img), prev.clear(), prev.destroy() (call in on_before_exit),
#          prev.has_image, prev.image_size -> (w, h), prev.render(width=0.0, height=0.0)
```

### 6.11 `CodeEditor`
```python
ed = CodeEditor(id="##code_editor", *, text="", language="Python", tab_size=4,
                insert_spaces=True, read_only=False, show_line_numbers=True,
                show_whitespaces=False, show_toolbar=False, highlight_current_line=True,
                on_change=None, on_save=None)
# Languages: "Python","JSON","C++","C","C#","SQL","GLSL","HLSL","Lua","Markdown","TOML"
# Signals: ed.changed(text: str), ed.saved(text: str) (fires on Ctrl+S or Save button)
# Methods/Props: ed.text, ed.set_text(val, mark_clean=True), ed.is_dirty, ed.mark_clean(),
#                ed.read_only, ed.set_language(name), ed.load_file(path), ed.save_file(path=None),
#                ed.open_find_replace(), ed.undo(), ed.redo(), ed.cursor_position -> (line, col),
#                ed.raw_editor, ed.render(width=-1.0, height=0.0)
```

### 6.12 `FormGrid`, `SearchInput`, `ColorPickerButton`
```python
with FormGrid(id, *, label_width=120.0, borders=False) as form:
    form.section("General")
    form.kv("Path", "/a/b", copyable=True)           # returns True when clicked
    form.row("Host", lambda: imgui.input_text("##h", val))

si = SearchInput(id="##search_input", *, hint="", value="", ctrl_f_focus=False, on_change=None, on_submit=None)
# Signals: si.changed(q), si.submitted(q) | Props/Methods: si.value, si.clear(), si.render(width=-1.0)

cp = ColorPickerButton(id, color="#3B82F6", *, label="", show_hex=True, alpha=False, disabled=False, on_change=None)
# Signal: cp.changed(rgba) | Props/Methods: cp.rgba, cp.hex, cp.render()
```

### 6.12b `DataForm` & `FieldSpec` (Stateful Dict / Dataclass Form Editor, implements `Widget`)
```python
# Holds dict or dataclass in place; auto-infers editors from values/type hints or uses FieldSpec overrides.
# Editors: "auto", "text", "password", "multiline", "path", "file", "folder",
#          "int", "stepper", "slider_int", "drag_int", "float", "slider_float", "drag_float",
#          "checkbox", "combo", "radio", "vec2", "vec3", "drag_vec2", "drag_vec3",
#          "color", "color3", "color4", "date_picker", "date_input", "time_input", "time", "datetime", "readonly"
FieldSpec(key="", label="", editor="auto", section="", tooltip="", hint="",
          options=None, min_val=None, max_val=None, step=None, fast_step=None, speed=0.1,
          fmt="", multiline_height=76.0, show_seconds=True, alpha=True, filters=None,
          readonly=False, copyable=False, hidden=False, renderer=None)
df = DataForm(id, data: dict | dataclass, *,
              fields: Sequence[FieldSpec | str] | Mapping[str, FieldSpec | FieldEditor] | None = None,
              label_width=130.0, borders=False, readonly=False,
              on_field_changed=None, on_changed=None)
# Signals: df.field_changed(key: str, value: Any), df.changed(data: Any)
# Props/Methods: df.data (get/set), df.set_data(data, fields=None), df.get_value(k), df.set_value(k, v),
#                df.get_editor_kind(k), df.field_names, df.to_dict(), df.readonly, df.set_readonly(bool), df.render()
```

### 6.13 `CommandPalette` (`Ctrl+K`), Command Bus & Fuzzy Pinyin Matcher
```python
CommandContext(source: "internal"|"external" = "internal", caller: str = "", args: str = "", cold_start: bool = False)
CommandArgChoice(value: str, title: str, subtitle: str = "", keywords: str = "", badge: str = "")
CommandItem(id: str, title: TextOrFn, action: Callable[[], None] | Callable[[CommandContext], None],
            category: TextOrFn = "", shortcut: str = "", keywords: str = "",
            expose_external: bool = True, ask_args: bool = False, args_hint: str = "", accepts_args: bool = True,
            args_source: str = "", arg_choices: Sequence[CommandArgChoice] = (),
            arg_choices_provider: Callable[[str], Sequence[CommandArgChoice]] | None = None,
            allow_custom_args: bool = True)
# args_source: "" (free text), "clipboard" / "clipboard:text" (launcher clipboard history),
#              "static" (manifest arg_choices), "dynamic" (live IPC op="choices", offline fallback to arg_choices)
# Helper: invoke_command(item, ctx) — supports both 0-arg and (CommandContext) actions

pal = CommandPalette(id="##command_palette", commands=(), *,
                     ctrl_k_shortcut=True, pinyin_search=True,
                     width=540.0, max_height=340.0, on_execute=None)
# Single-Enter execution (even while InputText is focused) + Chinese full/initials/fuzzy pinyin search
# Signal: pal.executed(CommandItem) | Methods: pal.add_command(c), pal.set_commands(list), pal.find_command(id), pal.open(), pal.render()

# External launcher client API (e.g. KeyDeck Launcher):
apps = discover_registered_apps(registry_dir=None, *, check_online=True)  # -> list[RegisteredApp]
ok, msg = invoke_registered_command(app, command_id, *, args="", caller="external", focus=True, timeout=1.5)
is_live, choices = query_registered_command_choices(app, command_id, *, query="", limit=100, timeout=1.0)
# Hot IPC when online (op="execute" restores & focuses window; op="choices" queries live arg_choices_provider);
# offline fallback launches via launch_argv + --ik-cmd / IMGUI_KIT_PENDING_* or returns cached manifest arg_choices (<= 200 items)

# Standalone matcher (0..100, >= MIN_SCORE=30 is a match; pypinyin optional, degrades gracefully):
score = fuzzy_pinyin_score(query: str, text: str) -> int
score = match_score(query: str, text: str) -> int
```

### 6.13b `TomlEditorPanel` & `LayeredConfigStore` (Single or Two-Layer TOML Editor)
```python
store = LayeredConfigStore(repo_dir, user_dir=None)  # or LayeredConfigStore.resolve(repo_dir, cli_config_dir=..., env_var=...)
# Helpers: deep_merge_dicts(base, override), merge_table_list(base_list, override_list, key_fn), read_toml_dict(path)
# Methods: store.read_pair(rel), store.read_merged_toml(rel), store.source_kind(rel), store.reset_to_default(rel), store.list_toml_files(...)

panel = TomlEditorPanel(
    configs_dir: Path | str | None = None, *,
    config_store: LayeredConfigStore | None = None,  # Enables Alt+1 Local / Alt+2 Repo switcher, status dots, repo-save confirmation
    on_saved: Callable[[Path], None] | Callable[[Path, str], tuple[bool, str]] | None = None,
    on_reload_rel: Callable[[str], str] | None = None,
    toast: Callable[[str, str], None] | None = None,
    file_groups: Mapping[str, tuple[str, str, str]] | Callable[[Path, Path], TomlFileEntry] | None = None,
    section_order=None, file_order=None, exclude_names=None, recursive=True,
)
# Methods/Props: panel.refresh_file_list(), panel.select_file(path), panel.switch_layer("local"|"repo"),
#                panel.check_syntax(text) -> bool, panel.save_current(text=None, confirm_repo=True) -> bool,
#                panel.files, panel.current_path, panel.view_layer, panel.syntax_error, panel.render(theme=None, lang=None)
```

### 6.13c Vector Icon Library & Live-Preview Pickers
```python
# 53+ unified scalable zero-font-dep ImDrawList icons (ICON_KEYS / BUILTIN_ICONS in imgui_kit.widgets.icons;
# all keys work in both draw_vector_icon() badges, icon_picker_combo(), and IconButton / draw_builtin_icon(..., size=14.0))
# 12 dark/light adaptive semantic colors (COLOR_KEYS: accent, cyan, teal, green, lime, amber, orange, red, rose, purple, indigo, slate)
col = resolve_semantic_color(theme, color_key)
draw_vector_icon(dl, x, y, size, icon_key, color_key, theme)
draw_gear_icon(dl, cx, cy, size, col_u32)
draw_pin_icon(dl, cx, cy, size, col_u32, pinned=True)
changed, icon_key = icon_picker_combo("##icon", cur_icon, theme, color_key="accent", width=-1.0, lang=None)
changed, color_key = color_picker_combo("##color", cur_color, theme, width=-1.0, lang=None)
# Localized labels: icon_display_name(icon_key, lang=None), color_display_name(color_key, lang=None)
```

### 6.14 `TreeView` & `TreeNode`
```python
TreeNode(key: str, label: TextOrFn, children: list[TreeNode] = [], data=None, badge="", expanded=False)
tv = TreeView(id="##tree_view", *, searchable=False, on_select=None, on_activate=None, context_menu=None)
# Signals: tv.selected(TreeNode), tv.activated(TreeNode)
# Methods: tv.select(key), tv.selected_key, tv.render(roots: Sequence[TreeNode], height=0.0, bordered=True)
```

### 6.15 `MetricCard` & `Sparkline`
```python
sp = Sparkline(id="##sparkline", *, tone="accent"|"ok"|"warn"|"err"|"muted",
               fill_area=True, min_value=None, max_value=None, unit="")
sp.render(values: Sequence[float], width=-1.0, height=44.0)

mc = MetricCard(id, title: TextOrFn, *, tone="accent", unit="", sparkline_height=42.0)
mc.render(value: TextOrFn, *, delta="", delta_tone=None, history: Sequence[float] | None = None, width=0.0)
```

### 6.16 Low-Level Helpers, Win32 Overlay Utilities & Headless Testing
- `changed, val = int_stepper(id, value, min_val, max_val, step=1, fast_step=10, width=110.0)`
- `tooltip(text)`, `wrapped_tooltip(text, *, max_width=480.0, max_chars=2000, theme=None)` (auto-wrapped long tooltip with muted truncation footer)
- `trim_label(text, max_w)`, `wrap_lines_to_width(lines, max_w, max_lines, *, wrap=True) -> list[str]` (pixel-exact soft-wrap using `calc_text_size(text, False)` so `##` is never truncated)
- `center_next_modal(size)`, `copy_text(text)`, `open_in_explorer(path)`
- **Win32 overlay / sidebar / IME helpers** (safe no-ops off Windows):
  - `set_toolwindow_style(hwnd, *, toolwindow=True, topmost=False)` — toggle `WS_EX_TOOLWINDOW` (clears `WS_EX_APPWINDOW`) & `WS_EX_TOPMOST`
  - `get_active_monitor_work_rect() -> tuple[int, int, int, int]` — `(left, top, width, height)` of the cursor's monitor work area
  - `force_focus_window(hwnd)` — reliable foreground focus via `AttachThreadInput` + `SetForegroundWindow` + `SwitchToThisWindow`
  - `set_window_ime_enabled(hwnd, enabled)` — safe Win11 TSF IME toggle via `ImmAssociateContextEx`
- `run_screenshot_test(app_factory, output_path, *, theme=None, frames=4, on_frame=None) -> str`

---

## 7. Complete Minimal App Skeleton

```python
from imgui_bundle import imgui
from imgui_kit import (
    Card, CodeEditor, Column, CommandItem, CommandPalette, DataTable, DesktopApp,
    FormGrid, IconButton, LogConsole, MetricCard, PathPicker, ProgressModal,
    SplitPane, StatusBadge, StatusBar, TabControl, TabItem, Toolbar,
)


class App(DesktopApp):
    def __init__(self) -> None:
        super().__init__(app_id="Demo.App", title="My Tool", size=(1160, 740))
        self.console = LogConsole("##log", title="Log", show_filter=True)
        self.busy = ProgressModal("##busy")
        self.palette = CommandPalette("##pal", [CommandItem("hi", "Say Hi", lambda: self.toast("Hi!", "ok"))])
        self.editor = CodeEditor("##ed", text="print('hello')\n", language="Python", show_toolbar=True)
        self.picker = PathPicker("##p", mode="file", label="File:", show_open_btn=True)
        self.table = DataTable[dict]("##t", [Column("k", "Key", lambda r: r["k"], stretch=True)], searchable=True)
        self.tabs = TabControl("##tabs", [
            TabItem("main", "Main", self._draw_main),
            TabItem("code", "Editor", self.editor),
        ])
        self.split = SplitPane("##v", self.tabs.render_content, self.console, orientation="vertical", size=170, fixed_pane="second")
        self.tb = Toolbar([
            StatusBadge("Ready", tone="ok"),
            IconButton("##con", "console", self.split.toggle_collapsed, active=lambda: not self.split.collapsed),
        ])
        self.sb = StatusBar("##sb", text="Ready", right_items=["v1.0"])

    def is_busy(self) -> bool: return self.busy.active
    def measure_topbar_left(self) -> float: return self.tabs.measure_tabs("pills")
    def render_topbar_left(self) -> None: self.tabs.render_tabs("pills")
    def measure_topbar_extra(self) -> float: return self.tb.measure_width()
    def render_topbar_extra(self) -> None: self.tb.render()

    def _draw_main(self) -> None:
        with Card("##c", "Inputs"):
            self.picker.render()
        self.table.render([{"k": "alpha"}, {"k": "beta"}])

    def render_body(self) -> None:
        h = self.sb.measure_height()
        self.split.render(0.0, max(120.0, imgui.get_content_region_avail().y - h - imgui.get_style().item_spacing.y))
        self.sb.render(height=h)

    def render_modals(self) -> None:
        self.busy.render()
        self.palette.render()


if __name__ == "__main__":
    App().run()
```

---

## 9. Interactive Media & Ergonomic Widgets

- **`SteppedSlider(id, label="", *, value=0.5, min_val=0.0, max_val=1.0, step=0.05, is_int=False, fmt="", tooltip="", inline_label=True, on_change=None)`**
  - Ergonomic slider + direct numeric input + `[-]`/`[+]` + arrow-key nudging (`Shift` 10x, `Ctrl` 0.1x). Property `.value`, method `.set_value(val, emit=False)`, signal `.changed(val)`.
- **`ImageAnnotationCanvas(id="##imgui_kit_annotation_canvas", *, show_toolbar=True, on_change=None)`**
  - Real-time 60fps `ImDrawList` vector annotation editor (`rect`, `ellipse`, `arrow`, `pen`, `mosaic`, `text`) with single-upload base `GLTexture`, full snapshot `AnnotationHistory` (`Undo/Redo`), right-click move/resize, 8-way handles, arrow-key micro-nudge (`1px` / `Shift 10px`), `C`/`Shift+C` color cycle, `[`/`]` size adjust, double-click/`F2` in-place text edit, and high-DPI export via `export_image()` / `render_annotations_pil(base_img, annotations)`.
  - Geometry helpers: `annotation_bbox`, `get_annotation_handles`, `hit_test_handle`, `hit_test_annotation`, `move_annotation`, `resize_annotation`, `sample_mosaic_grid`.
- **`draw_pixel_magnifier(dl, tex_id, image_rgb, px, py, mouse_pos, *, zoom=4, box_size=128.0, selection_rect=None, hint="", theme=None) -> str`**
  - 2x–8x zoomed pixel loupe with crosshair, viewport edge avoidance, selection size readout, and live `#RRGGBB` color swatch/hex picker.
- **`InteractiveImageCanvas(id, *, title="", placeholder="", nearest=False, padding=8.0)`**
  - Zoom/pan GPU canvas (`set_file`, `set_rgba`, `set_array`, `set_pil`, `reset_view`, `open_popout`, `copy_to_clipboard`, `destroy`).
  - Resolution-independent normalized viewport sync: `get_view_state() -> (zoom, norm_pan_x, norm_pan_y)`, `set_view_state(zoom, norm_pan_x, norm_pan_y)`, `view_changed` / `consume_view_changed()`.
  - Methods: `render_toolbar(..., show_copy_btn=False, on_copy=None)`, `render_canvas(width=0, height=240, allow_left_pan=True, on_overlay=...)`, `render_popout_modal(...)`, or one-call `render(...)`.
- **`ImageCompareView(id, *, title="", placeholder="", height=340.0, show_save_btn=True, show_copy_btn=True)`**
  - Before/after comparison (`set_images(after_arr, before_arr=None)`) with Result / Side-by-Side (dual native-resolution canvases with bidirectional normalized viewport sync across mismatched resolutions) / Split-Swipe modes, cross-mode & popout-modal viewport preservation, clipboard copy (`copy_image_to_clipboard`), and PNG export.
- **`AudioWaveformWidget(id, *, label="", sample_rate=16000, height=104.0, allow_record=False, allow_export=True, show_fine_tune=True, enable_shortcuts=False, seek_step_s=2.0, seek_fast_step_s=5.0, speed_step=0.1)`**
  - Zoomable 32x waveform with time ruler, drag selection (`active_slice()`, `selection_changed`), streaming `sounddevice.OutputStream` playback with Play/Pause/Resume/Stop, click-to-seek & relative seek, pure-NumPy WSOLA pitch-preserving time-stretch (`0.5x ~ 2.0x`, zero-copy at `1.0x`; standalone `wsola_time_stretch(samples, sample_rate, speed)`), opt-in single-key (`Space`, `←/→`, `[/]`, `\`) & global `Alt` shortcuts (`Alt+P`, `Alt+←/→`, `Alt+↓/↑`, `Alt+0`), optional mic recording, and WAV/MP3 export.
  - Methods/Props: `play()`, `pause()`, `toggle_play_pause()`, `stop()`, `destroy()` (`dispose()`), `seek(sec)`, `seek_relative(delta_sec)`, `set_playback_speed(rate)`, `is_playing`, `is_paused`, `playback_position_s`, `playback_speed`.
- **`SvgViewer(id, *, label="", height=340.0, render_size=2048, show_source_toggle=True)`**
  - 2K SVG preview (`set_svg`, `set_file`, `save_svg`, `save_png`) with white/checkerboard BG toggle, `repair_svg_xml`, and collapsible source (`resvg_py` lazy).
- **`DataGrid(..., show_csv_actions=True)`** + `.export_csv()` / `.save_csv(path)`.
- **Helpers**: `inline_label_row`, `rows_to_csv`, `save_rows_csv`, `load_image_rgb`, `grab_clipboard_rgb`, `copy_image_to_clipboard(arr, *, bg_color=(255, 255, 255)) -> bool`, `repair_svg_xml`.
- **Centralized i18n**: `t(key, lang=None, **kwargs)` (backed by `imgui_kit/locales/{zh,en,ja}.py`), `register_translations(lang, mapping)`, `get_locale_dict(lang=None)`, `list_locales()`.
