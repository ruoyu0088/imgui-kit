# Desktop Shell (`DesktopApp`)

`DesktopApp` provides a production-ready Windows 11 borderless application frame out of the box.

## Native Win11 Frameless Windowing

Instead of leaving GLFW's borderless window as a plain `WS_POPUP` (which disables Windows snapping), `DesktopApp` installs `NativeFramelessWindow` automatically:

- Restores standard overlapped frame flags (`WS_CAPTION | WS_THICKFRAME | WS_MAXIMIZEBOX | WS_MINIMIZEBOX | WS_SYSMENU`) while stripping the default titlebar via `WM_NCCALCSIZE`.
- Insets maximized windows cleanly by `SM_CXSIZEFRAME + SM_CXPADDEDBORDER` (DPI-aware) so content never overflows off-screen.
- Routes draggable titlebar regions (`HTCAPTION`) and 8-way resize edges (`HTLEFT..HTBOTTOMRIGHT`) via `WM_NCHITTEST` — enabling native **Aero Snap**, `Win+Up/Down/Left/Right`, `Win+Z` Snap Layouts, double-click maximize, and tear-off unmaximize without stuck mouse states.
- Syncs `DWMWA_WINDOW_CORNER_PREFERENCE` (Win11 rounded corners) and `DWMWA_USE_IMMERSIVE_DARK_MODE` (theme-matched 1px border).

## Separating Visible Title from OS Window Title

Keep the Win32 OS window title stable (useful for external automation or window matching) while showing dynamic context in the custom titlebar:

```python
class WorkspaceApp(DesktopApp):
    def __init__(self) -> None:
        super().__init__(
            app_id="Example.Workspace",
            title="Workspace Manager",
            window_title="Workspace Manager",  # OS HWND title never changes
        )
        self.current_project = "demo [default]"

    def get_topbar_title(self) -> str:
        return f"{self.current_project} — C:/projects/demo"
```

## Customizing Integrated Topbar Slots

`DesktopApp` provides two customizable slots inside the titlebar:

- **Left slot** (immediately after the app title — ideal for `TabControl` pills): override `measure_topbar_left()` and `render_topbar_left()`.
- **Right slot** (pinned right before the Theme / Font / Window buttons — ideal for `Toolbar`): override `measure_topbar_extra()` and `render_topbar_extra()`.

```python
def measure_topbar_left(self) -> float:
    return self.tabs.measure_tabs("pills")

def render_topbar_left(self) -> None:
    self.tabs.render_tabs("pills")

def measure_topbar_extra(self) -> float:
    return self.toolbar.measure_width()

def render_topbar_extra(self) -> None:
    self.toolbar.render()
```

## Lifecycle Hooks

| Hook | When it runs |
| --- | --- |
| `get_topbar_title()` | Visible titlebar text (auto-truncated with ellipsis before right controls). |
| `get_ui_language()` | Active UI language code (`"en"`, `"zh"`, or `"ja"`). |
| `on_post_init()` | Once after OpenGL/ImGui context creation (create `GLTexture`s here). |
| `on_pre_new_frame()` | Every frame before `NewFrame()` (after `drain_ui_signals()`). |
| `on_theme_changed(theme)` | Right after a deferred theme switch is applied. |
| `on_fonts_reloaded()` | Right after a zero-restart live font reload completes. |
| `on_settings_save()` | Right before `self.settings.save()` writes to disk. |
| `on_before_exit()` | On shutdown before textures, icons, and Win32 subclass are cleaned up. |
| `on_second_instance()` | On the UI thread when a second launch wakes and restores this window. |
| `on_tray_menu_items()` | Return extra `(label, callback)` entries for the native Win32 system tray context menu. |
| `is_busy()` | Return `True` while background work/animations need full `fps_max`. |
| `render_body()` | Main UI content below the integrated topbar. |
| `render_modals()` | App-specific popups and modal dialogs. |

## System Tray & Single Instance

Enable optional single-instance protection (`single_instance=True`) and minimize-to-tray (`minimize_to_tray=True` / `close_to_tray=True`) with zero external dependencies:

```python
class MyTrayApp(DesktopApp):
    def __init__(self) -> None:
        super().__init__(
            app_id="Example.MyTrayApp",
            title="My Tray App",
            minimize_to_tray=True,  # automatically enables single_instance=True
        )

    def on_second_instance(self) -> None:
        self.toast("Restored existing window!", "info")

    def on_tray_menu_items(self):
        return [("Switch to Nord", lambda: self.request_theme("nord"))]
```

- When `minimize_to_tray=True` (or `close_to_tray=True`), `single_instance` is automatically enabled so relaunching the executable restores the hidden window.
- When only `single_instance=True` is set, the system tray is not enabled.

## Remote WebGL2 UI Modes (`imgui-kit[web]`)

Any existing `DesktopApp` subclass can be served to browsers via pure-Python WebGL2 streaming (zero C/C++ compilation) after installing the optional `web` extra (`pip install "imgui-kit[web]"`):

```python
app = MyApp()

# 1. Local desktop only (default)
app.run()

# 2. Local + Web mirror (same UI shared; loopback-only without token, LAN-accessible with web_token)
app.run(web_port=8765, web_token="mysecret")

# 3. Headless Web-only (no OS window or OpenGL context; GLTexture & fonts stream automatically)
app.run(web_port=8765, web_only=True, web_token="mysecret")
```

- **Security**: Without `web_token`, the server binds `127.0.0.1` by default and rejects non-loopback peers with HTTP `403`. Setting `web_token` binds `0.0.0.0` by default and requires `?token=...` or the built-in login prompt.
- **Compression**: Frames default to 20B/4B byte-shuffle + Zstd (`fzstd` bundled offline) and can be switched per browser tab via URL query: `?compress=zstd` (default), `?compress=lz4` (optional `lz4` package), or `?compress=none`.
