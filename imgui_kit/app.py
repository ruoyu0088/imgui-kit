"""DesktopApp: Unified borderless Windows 11 Dear ImGui desktop application shell.

Implements the verified borderless architecture from geekmagic:
- ``borderless=True`` with ``borderless_movable/resizable/closable=False``
- Native Win11 rounded corners + shadow (DWMWA_WINDOW_CORNER_PREFERENCE = 2)
- Non-modal titlebar drag (GetCursorPos + GetWindowRect + SetWindowPos) +
  double-click maximize/restore
- Click-only 8-way borderless edge resize (7px margin, cursor hint on hover,
  resize only while left button held, dynamic 60 FPS boost during drag/resize)
- Unified integrated topbar: PNG icon + title + custom right slot + global
  12-theme switcher + Font Settings modal + − / □ / × window controls
- Deferred theme switch & live font reload in ``pre_new_frame``
- Persistent settings (theme, fonts, window geometry + app custom config)
- GIL-free ``asyncio.run(immapp.run_async(rp))`` with dynamic ``fps_idling``
"""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys
import time
from typing import Any, Callable, Mapping

_IS_WIN = sys.platform == "win32"

from imgui_bundle import hello_imgui, imgui, immapp

from .command_bus import (
    CommandBusServer,
    PendingExternalCommand,
    parse_cold_start_command,
)
from .dialogs import FileDialogMode, NativeFileDialogManager
from .fonts import FontManager
from .gl_texture import GLTexture
from .settings import AppSettings
from .signals import drain_ui_signals
from .theme import (
    ThemeConfig,
    ThemePalette,
    coerce_theme_config,
    colored_button,
    get_theme,
    normalize_lang,
    sync_hello_imgui_theme,
    theme_display_name,
    u32,
)
from .widgets import ToastManager, ToastTone, render_theme_picker_popup, set_ui_context, tooltip, trim_label
from .win32 import (
    NativeFramelessWindow,
    SingleInstanceGuard,
    SystemTrayIcon,
    WM_TRAYICON,
    apply_win11_dark_mode_border,
    apply_win32_window_icon,
    begin_x11_move_resize,
    destroy_icons,
    force_focus_window,
    get_screen_cursor_pos,
    get_virtual_screen_bounds,
    get_window_rect,
    hide_window,
    is_left_mouse_down,
    is_window_maximized,
    minimize_window,
    restore_and_focus_window,
    set_window_pos,
    set_window_rect,
    set_windows_app_id,
    toggle_maximize_window,
)

_EDGE_CURSORS = {
    "tl": imgui.MouseCursor_.resize_nwse,
    "br": imgui.MouseCursor_.resize_nwse,
    "tr": imgui.MouseCursor_.resize_nesw,
    "bl": imgui.MouseCursor_.resize_nesw,
    "l": imgui.MouseCursor_.resize_ew,
    "r": imgui.MouseCursor_.resize_ew,
    "t": imgui.MouseCursor_.resize_ns,
    "b": imgui.MouseCursor_.resize_ns,
}


class DesktopApp:
    """Base shell for Dear ImGui desktop applications built with imgui-kit."""

    def __init__(
        self,
        *,
        app_id: str,
        title: str,
        window_title: str | None = None,
        size: tuple[int, int] = (1060, 720),
        min_size: tuple[int, int] = (680, 480),
        icon_path: str = "",
        ico_path: str = "",
        default_theme: str = "dark",
        theme_config: ThemeConfig | Mapping[str, Any] | None = None,
        settings_path: str | None = None,
        settings_defaults: dict[str, Any] | None = None,
        restore_geometry: bool = True,
        fps_idle: float = 8.0,
        fps_max: float = 60.0,
        ini_filename: str = "",
        show_theme_button: bool = True,
        show_font_button: bool = True,
        borderless: bool = True,
        single_instance: bool = False,
        minimize_to_tray: bool = False,
        close_to_tray: bool = False,
        tray_tooltip: str | None = None,
        web_port: int | None = None,
        web_host: str | None = None,
        web_only: bool = False,
        web_token: str | None = None,
        file_dialog_mode: FileDialogMode = "imgui",
    ):
        self.app_id = app_id
        self.title = title
        self.window_title = window_title or title
        self.default_size = (int(size[0]), int(size[1]))
        self.min_size = (int(min_size[0]), int(min_size[1]))
        self.icon_path = icon_path
        self.ico_path = ico_path
        self.restore_geometry = restore_geometry
        self.fps_idle = float(fps_idle)
        self.fps_max = float(fps_max)
        self.ini_filename = ini_filename
        self.show_theme_button = show_theme_button
        self.show_font_button = show_font_button
        self.borderless: bool = bool(borderless)
        self.minimize_to_tray: bool = bool(minimize_to_tray)
        self.close_to_tray: bool = bool(close_to_tray)
        # Tray mode always implies single-instance so relaunching restores the hidden app
        self.single_instance: bool = bool(single_instance or self.minimize_to_tray or self.close_to_tray)
        self.tray_tooltip: str = tray_tooltip if tray_tooltip is not None else title
        self.web_port: int | None = int(web_port) if web_port is not None else None
        self.web_host: str | None = web_host
        self.web_only: bool = bool(web_only)
        self.web_token: str | None = web_token or None
        self.file_dialog_mode: FileDialogMode = "native" if file_dialog_mode == "native" else "imgui"

        # Persistent settings
        merged_defaults = {"theme": default_theme}
        if settings_defaults:
            merged_defaults.update(settings_defaults)
        self.settings = AppSettings(app_id, path=settings_path, defaults=merged_defaults)

        # Theme & Fonts
        self.theme: ThemePalette = get_theme(str(self.settings.get("theme", default_theme)), default=default_theme)
        self.theme_config: ThemeConfig | None = coerce_theme_config(theme_config)
        self._pending_theme: ThemePalette | None = None
        self._pending_theme_reapply: bool = False
        self.fonts = FontManager(
            ui_path=str(self.settings.get("ui_font_path", "")),
            ui_size=float(self.settings.get("ui_font_size", 16.0)),
            mono_path=str(self.settings.get("mono_font_path", "")),
            mono_size=float(self.settings.get("mono_font_size", 15.0)),
        )
        self.dialogs = NativeFileDialogManager(
            mode="imgui" if (self.web_port is not None or self.web_only) else self.file_dialog_mode
        )
        self.toasts = ToastManager()

        # Runtime state
        self.runner_params: hello_imgui.RunnerParams | None = None
        self._hwnd: int = 0
        self._icon_handles: list[int] = []
        self._icon_tex: GLTexture | None = None
        self._hidden: bool = False
        self._in_tray: bool = False
        self._open_theme_popup: bool = False
        self._single_instance_guard: SingleInstanceGuard | None = None
        self._tray_icon: SystemTrayIcon | None = None
        self._second_instance_pending: bool = False
        self._web_bridge: Any = None
        self._web_only_active: bool = False
        self._web_exit_requested: bool = False
        self.restart_requested: bool = False
        self._bound_palette: Any = None
        self._command_bus: CommandBusServer | None = None
        self._pending_external_cmd: PendingExternalCommand | None = parse_cold_start_command()
        self._cold_start_auto_tried: bool = False

        # Native Win32 frameless subclass (Aero Snap, Win+Up/Down/Left/Right, edge dock)
        self._native_frameless = NativeFramelessWindow(min_size=self.min_size, resize_margin=7)

        # Fallback non-modal borderless drag & 8-way resize state (used if native subclass inactive)
        self._dragging_titlebar: bool = False
        self._drag_start_mouse: tuple[int, int] = (0, 0)
        self._drag_start_win: tuple[int, int] = (0, 0)
        self._resize_edge: str = ""
        self._resize_start_mouse: tuple[int, int] = (0, 0)
        self._resize_start_rect: tuple[int, int, int, int] = (0, 0, self.default_size[0], self.default_size[1])

    # ---- Public helpers for subclasses ----
    def request_theme(self, theme_name: str) -> None:
        """Queue a safe theme switch executed in ``pre_new_frame``."""
        self._pending_theme = get_theme(theme_name, default=self.theme.name)

    def get_theme_config(self) -> ThemeConfig | None:
        """Return app-pinned theme overrides applied on top of every selected theme."""
        return self.theme_config

    def set_theme_config(self, config: ThemeConfig | Mapping[str, Any] | None) -> None:
        """Update app-pinned theme overrides and queue a safe re-apply in ``pre_new_frame``."""
        self.theme_config = coerce_theme_config(config)
        self._pending_theme_reapply = True

    def _apply_current_theme(self) -> None:
        self.theme.apply()
        cfg = self.get_theme_config()
        if cfg is not None:
            palette = getattr(self.theme, "palette", self.theme)
            cfg.apply(imgui.get_style(), palette)

    def open_theme_popup(self) -> None:
        """Open the topbar theme picker popup on the next frame."""
        self._open_theme_popup = True

    def toast(
        self,
        message: str,
        tone: ToastTone = "info",
        *,
        duration: float = 3.0,
        title: str = "",
    ) -> int:
        """Show a non-blocking bottom-right toast notification (thread-safe)."""
        return self.toasts.show(message, tone, duration=duration, title=title)

    def save_settings(self) -> None:
        """Persist theme, fonts, optional window rect, and subclass settings."""
        self.settings.set("theme", self.theme.name)
        self.settings.set("ui_font_path", self.fonts.ui_path)
        self.settings.set("ui_font_size", float(self.fonts.ui_size))
        self.settings.set("mono_font_path", self.fonts.mono_path)
        self.settings.set("mono_font_size", float(self.fonts.mono_size))
        if self._hwnd and not self._hidden and not self._in_tray and not is_window_maximized(self._hwnd):
            rect = get_window_rect(self._hwnd)
            if rect is not None and rect[2] >= self.min_size[0] and rect[3] >= self.min_size[1]:
                self.settings.set("window_x", rect[0])
                self.settings.set("window_y", rect[1])
                self.settings.set("window_w", rect[2])
                self.settings.set("window_h", rect[3])
        self.on_settings_save()
        self.settings.save()

    def request_exit(self) -> None:
        """Request graceful termination of the application event loop."""
        self._web_exit_requested = True
        if self.runner_params is not None:
            self.runner_params.app_shall_exit = True

    def request_restart(self) -> None:
        """Request graceful exit followed by spawning a fresh process with ``sys.argv``."""
        self.restart_requested = True
        self.request_exit()

    def set_min_size(self, width: int, height: int) -> None:
        """Dynamically update minimum window size (synced to ``NativeFramelessWindow``)."""
        self.min_size = (max(1, int(width)), max(1, int(height)))
        if getattr(self, "_native_frameless", None) is not None:
            self._native_frameless.min_size = self.min_size

    def clear_input_state(self) -> None:
        """Clear ImGui's held keys and pending input event queue (prevents stuck keys across hide/show)."""
        try:
            io = imgui.get_io()
            io.clear_input_keys()
            io.clear_events_queue()
        except Exception:
            pass

    def _focus_for_external_command(self) -> None:
        if self._in_tray:
            self.restore_from_tray()
        elif self._hwnd and not self._hidden:
            restore_and_focus_window(self._hwnd)
        if self._hwnd and not self._hidden:
            force_focus_window(self._hwnd)

    def bind_command_palette(
        self,
        palette: Any,
        *,
        expose_external: bool = True,
        launch_argv: list[str] | tuple[str, ...] | None = None,
        cwd: str | os.PathLike[str] | None = None,
        app_name: str | None = None,
        registry_dir: str | os.PathLike[str] | None = None,
    ) -> None:
        """Bind a ``CommandPalette`` to this app and optionally expose it via the local Command Bus."""
        self._bound_palette = palette
        if not expose_external:
            self._command_bus = None
            return
        self._command_bus = CommandBusServer(
            app_id=self.app_id,
            app_name=app_name or self.title,
            palette=palette,
            launch_argv=launch_argv,
            cwd=cwd,
            icon_path=self.icon_path or self.ico_path,
            registry_dir=registry_dir,
            on_focus=self._focus_for_external_command,
            defer_to_ui=True,
        )

    def sync_external_commands(self) -> None:
        """Rewrite the command registry JSON manifest after dynamically updating palette commands."""
        if self._command_bus is not None:
            self._command_bus.sync_manifest()

    def dispatch_pending_external_command(self) -> bool:
        """Attempt to run any cold-start external command if registered in the bound palette.

        If the target command is not registered yet (e.g. async model/plugin loading),
        the pending command is preserved so the app can call this method again once ready.
        """
        pending = self._pending_external_cmd
        palette = self._bound_palette
        if pending is None or palette is None:
            return False
        item = palette.find_command(pending.command_id)
        if item is None or not getattr(item, "expose_external", True):
            return False
        self._pending_external_cmd = None
        from .widgets.command_palette import CommandContext, invoke_command

        ctx = CommandContext(
            source="external",
            caller=pending.caller,
            args=pending.args,
            cold_start=True,
        )
        invoke_command(item, ctx)
        palette.executed.emit(item)
        return True

    @property
    def is_web_only(self) -> bool:
        """Return ``True`` while running in headless Web-only mode (no OS window)."""
        return self._web_only_active

    @property
    def web_url(self) -> str | None:
        """Return the active Web UI URL if ``web_port`` is running, else ``None``."""
        return self._web_bridge.url if self._web_bridge is not None else None

    @property
    def is_in_tray(self) -> bool:
        """Return ``True`` while the main window is hidden in the system tray."""
        return self._in_tray

    def set_minimize_to_tray(self, enabled: bool) -> None:
        """Enable or disable minimizing to the Windows system tray at runtime.

        Enabling tray mode also ensures single-instance protection is active.
        """
        self.minimize_to_tray = bool(enabled)
        if self.minimize_to_tray:
            self.single_instance = True
            if not self._hidden:
                self._ensure_single_instance_acquired()
                if self._hwnd:
                    self._ensure_tray_icon()
        elif not self.close_to_tray:
            if self._in_tray:
                self.restore_from_tray()
            self._destroy_tray_icon()

    def set_close_to_tray(self, enabled: bool) -> None:
        """Enable or disable hiding to the system tray when clicking the Close button."""
        self.close_to_tray = bool(enabled)
        if self.close_to_tray:
            self.single_instance = True
            if not self._hidden:
                self._ensure_single_instance_acquired()
                if self._hwnd:
                    self._ensure_tray_icon()
        elif not self.minimize_to_tray:
            if self._in_tray:
                self.restore_from_tray()
            self._destroy_tray_icon()

    def hide_to_tray(self) -> bool:
        """Hide the main window into the Windows system tray.

        Returns ``True`` if the tray icon is active and the window was hidden.
        """
        if self._hidden or not self._hwnd:
            return False
        if not self._ensure_tray_icon():
            return False
        if not self._in_tray:
            self.save_settings()
        self.clear_input_state()
        self._in_tray = True
        hide_window(self._hwnd)
        return True

    def restore_from_tray(self) -> None:
        """Restore and focus the main window from the system tray or minimized state."""
        self._in_tray = False
        self.clear_input_state()
        if self._hwnd and not self._hidden:
            restore_and_focus_window(self._hwnd)

    def _tray_default_labels(self) -> tuple[str, str]:
        lang = normalize_lang(self.get_ui_language())
        if lang == "en":
            return ("Show Window", "Exit")
        if lang == "ja":
            return ("ウィンドウを表示", "終了")
        return ("显示窗口", "退出")

    def _ensure_single_instance_acquired(self) -> bool:
        if self._single_instance_guard is None:
            self._single_instance_guard = SingleInstanceGuard(self.app_id)
        if self._single_instance_guard.is_primary:
            return True
        self._single_instance_guard.set_on_activate(self._handle_posix_activate)
        ok = self._single_instance_guard.acquire()
        if ok and self._native_frameless.active and self._single_instance_guard.activate_message_id:
            self._native_frameless.set_message_handler(
                self._single_instance_guard.activate_message_id,
                self._handle_activate_message,
            )
        return ok

    def _handle_posix_activate(self) -> None:
        self._second_instance_pending = True

    def _release_single_instance(self) -> None:
        if self._single_instance_guard is not None:
            if self._single_instance_guard.activate_message_id:
                self._native_frameless.set_message_handler(self._single_instance_guard.activate_message_id, None)
            self._single_instance_guard.release()
            self._single_instance_guard = None

    def _ensure_tray_icon(self) -> bool:
        if self._hidden or not self._hwnd:
            return False
        if self._tray_icon is None:
            self._tray_icon = SystemTrayIcon(
                tooltip_text=self.tray_tooltip,
                on_restore=self.restore_from_tray,
                on_exit=self.request_exit,
                menu_items_provider=self.on_tray_menu_items,
                labels_provider=self._tray_default_labels,
            )
        hicon = self._icon_handles[0] if self._icon_handles else 0
        ok = self._tray_icon.install(self._hwnd, hicon=hicon, tooltip_text=self.tray_tooltip)
        if ok and self._native_frameless.active:
            self._native_frameless.set_message_handler(WM_TRAYICON, self._tray_icon.handle_tray_message)
            if self._tray_icon.taskbar_created_msg:
                self._native_frameless.set_message_handler(
                    self._tray_icon.taskbar_created_msg,
                    self._tray_icon.handle_taskbar_created,
                )
        return ok

    def _destroy_tray_icon(self) -> None:
        if self._tray_icon is not None:
            self._native_frameless.set_message_handler(WM_TRAYICON, None)
            if self._tray_icon.taskbar_created_msg:
                self._native_frameless.set_message_handler(self._tray_icon.taskbar_created_msg, None)
            self._tray_icon.destroy()
            self._tray_icon = None

    def _handle_activate_message(self, _hwnd: int, _wparam: int, _lparam: int) -> int:
        self.restore_from_tray()
        self._second_instance_pending = True
        return 0

    def _handle_native_minimize(self) -> bool:
        if self.minimize_to_tray:
            return self.hide_to_tray()
        return False

    # ---- Subclass hooks ----
    def on_post_init(self) -> None:
        """Lifecycle hook called once after the OpenGL/ImGui context is initialized."""
        pass

    def on_pre_new_frame(self) -> None:
        """Lifecycle hook called every frame before ``NewFrame()`` and after draining queued UI signals."""
        pass

    def on_before_exit(self) -> None:
        """Lifecycle hook called during shutdown before textures, icons, and Win32 hooks are released."""
        pass

    def on_theme_changed(self, theme: ThemePalette) -> None:
        """Lifecycle hook called immediately after a deferred theme switch is applied."""
        pass

    def on_fonts_reloaded(self) -> None:
        """Lifecycle hook called immediately after a live font reload completes."""
        pass

    def on_settings_save(self) -> None:
        """Lifecycle hook called right before persistent settings are written to disk."""
        pass

    def on_second_instance(self) -> None:
        """Lifecycle hook called on the UI thread after a second launch restores this window."""
        pass

    def on_tray_menu_items(self) -> list[tuple[str, Callable[[], None]]]:
        """Return optional extra ``(label, callback)`` entries for the system tray context menu.

        Use ``("-", None)`` to insert a visual separator.
        """
        return []

    def is_busy(self) -> bool:
        """Return ``True`` while background work or animations require full ``fps_max`` instead of idle FPS."""
        return False

    def measure_topbar_left(self) -> float:
        """Return pixel width needed for interactive controls right after the title (e.g. titlebar tabs)."""
        return 0.0

    def render_topbar_left(self) -> None:
        """Render interactive controls right after the app title in the topbar."""
        pass

    def measure_topbar_extra(self) -> float:
        """Return pixel width needed for custom controls in the topbar right slot."""
        return 0.0

    def render_topbar_extra(self) -> None:
        """Render custom controls to the left of the Theme / Font / Window buttons."""
        pass

    def render_body(self) -> None:
        """Render main application content below the integrated topbar."""
        pass

    def render_modals(self) -> None:
        """Render any additional app-specific popups/modals."""
        pass

    def get_topbar_title(self) -> str:
        """Return the visible titlebar text (may differ from the OS ``window_title``)."""
        return self.title

    def get_ui_language(self) -> str:
        """Return active UI language code ('zh', 'en', or 'ja'). Override for multi-language apps."""
        return "zh"

    def get_theme_button_label(self) -> str:
        """Return legacy text label for the topbar theme button (unused in compact icon mode)."""
        return "主题"

    def get_font_button_label(self) -> str:
        """Return legacy text label for the topbar font button (unused in compact icon mode)."""
        return "字体"

    # ---- Internal lifecycle ----
    def _apply_icon_and_corners(self) -> None:
        if self._hidden or self._web_only_active:
            return
        self._hwnd = apply_win32_window_icon(
            window_title=self.window_title,
            icon_path=self.icon_path,
            ico_path=self.ico_path,
            icon_handles_out=self._icon_handles,
        )
        if self._hwnd and self.borderless and not self._native_frameless.active:
            self._native_frameless.install(self._hwnd, is_dark=self.theme.is_dark)
        if self._hwnd and self._native_frameless.active:
            self._native_frameless.set_on_minimize(self._handle_native_minimize)
            if self._single_instance_guard is not None and self._single_instance_guard.activate_message_id:
                self._native_frameless.set_message_handler(
                    self._single_instance_guard.activate_message_id,
                    self._handle_activate_message,
                )
        if self._hwnd and (self.minimize_to_tray or self.close_to_tray):
            self._ensure_tray_icon()

    def _internal_post_init(self) -> None:
        self._apply_icon_and_corners()
        if self.icon_path and os.path.isfile(self.icon_path):
            try:
                tex = GLTexture(nearest=False)
                if tex.update_from_file(self.icon_path):
                    self._icon_tex = tex
                else:
                    tex.destroy()
            except Exception:
                self._icon_tex = None
        self.on_post_init()

    def _internal_pre_new_frame(self) -> None:
        if not self._hwnd and not self._hidden and not self._web_only_active:
            self._apply_icon_and_corners()

        if self._web_bridge is not None:
            self._web_bridge.drain_inputs()

        if self._pending_theme is not None:
            self.theme = self._pending_theme
            self._pending_theme = None
            self._pending_theme_reapply = False
            if self.runner_params is not None:
                sync_hello_imgui_theme(self.runner_params, self.theme)
            self._apply_current_theme()
            if self._hwnd and not self._hidden:
                apply_win11_dark_mode_border(self._hwnd, self.theme.is_dark)
            self.on_theme_changed(self.theme)
            if not self._hidden:
                self.save_settings()
        elif self._pending_theme_reapply:
            self._pending_theme_reapply = False
            self._apply_current_theme()

        if self.fonts.process_pending_reload():
            self.on_fonts_reloaded()
            if not self._hidden:
                self.save_settings()

        self.fonts.poll_dialog()
        self.dialogs.poll()
        drain_ui_signals()

        if self._command_bus is not None:
            self._command_bus.drain_ui_requests()

        if not self._cold_start_auto_tried and self._pending_external_cmd is not None and self._bound_palette is not None:
            self._cold_start_auto_tried = True
            self.dispatch_pending_external_command()

        if self._second_instance_pending:
            self._second_instance_pending = False
            self.on_second_instance()

        self.on_pre_new_frame()

        want_text = False
        try:
            want_text = bool(imgui.get_io().want_text_input)
        except Exception:
            want_text = False

        busy = (
            self._dragging_titlebar
            or bool(self._resize_edge)
            or want_text
            or self.fonts.is_dialog_active()
            or self.dialogs.is_active()
            or self.toasts.has_active
            or (self._web_bridge is not None and self._web_bridge.is_recently_active())
            or (self._command_bus is not None and self._command_bus.has_pending)
            or self.is_busy()
        )
        if self.runner_params is not None:
            self.runner_params.fps_idling.enable_idling = not busy
        try:
            live_rp = hello_imgui.get_runner_params()
            if live_rp is not None:
                live_rp.fps_idling.enable_idling = not busy
        except Exception:
            pass

    def _internal_post_new_frame(self) -> None:
        if self._web_bridge is not None and not self._web_only_active:
            self._web_bridge.apply_post_new_frame_pointer()

    def _internal_after_swap(self) -> None:
        if self._web_bridge is not None and not self._web_only_active:
            self._web_bridge.schedule_broadcast(imgui.get_draw_data())

    def _internal_before_exit(self) -> None:
        try:
            self.on_before_exit()
        finally:
            if not self._hidden:
                self.save_settings()
            if self._icon_tex is not None:
                self._icon_tex.destroy()
                self._icon_tex = None
            self._destroy_tray_icon()
            self._native_frameless.uninstall()
            destroy_icons(self._icon_handles)
            self._icon_handles.clear()
            self._release_single_instance()

    def _internal_render_gui(self) -> None:
        set_ui_context(
            theme=self.theme,
            lang=self.get_ui_language(),
            fonts=self.fonts,
            dialogs=self.dialogs,
        )
        vp = imgui.get_main_viewport()
        imgui.set_next_window_pos(vp.work_pos)
        imgui.set_next_window_size(vp.work_size)
        root_flags = (
            imgui.WindowFlags_.no_title_bar
            | imgui.WindowFlags_.no_resize
            | imgui.WindowFlags_.no_move
            | imgui.WindowFlags_.no_collapse
            | imgui.WindowFlags_.no_bring_to_front_on_focus
            | imgui.WindowFlags_.no_nav_focus
            | imgui.WindowFlags_.no_scrollbar
            | imgui.WindowFlags_.no_scroll_with_mouse
        )
        imgui.begin("##imgui_kit_root", None, root_flags)

        style = imgui.get_style()
        frame_h = imgui.get_frame_height()
        topbar_h = max(40.0, frame_h + style.window_padding.y * 1.4)

        self._render_topbar(topbar_h)
        imgui.spacing()
        self.render_body()

        self.fonts.render_modal(on_applied=lambda: (None if self._hidden else self.save_settings()))
        self.dialogs.render()
        self.render_modals()
        self.toasts.render(theme=self.theme)
        if self.borderless and not self._web_only_active and not self._native_frameless.active:
            self._handle_borderless_edge_resize(vp)

        imgui.end()

    def _render_topbar(self, height: float) -> None:
        style = imgui.get_style()
        no_scroll = imgui.WindowFlags_.no_scrollbar | imgui.WindowFlags_.no_scroll_with_mouse
        imgui.begin_child("##imgui_kit_topbar", imgui.ImVec2(0, height), imgui.ChildFlags_.borders, no_scroll)

        cur_y = imgui.get_cursor_pos_y()
        frame_h = imgui.get_frame_height()

        left_extra_w = max(0.0, float(self.measure_topbar_left()))
        extra_w = max(0.0, float(self.measure_topbar_extra()))
        icon_btn_w = max(32.0, frame_h + 6.0)
        w_theme = icon_btn_w if self.show_theme_button else 0.0
        w_font = icon_btn_w if self.show_font_button else 0.0
        w_win_btn = 36.0
        w_close_btn = 40.0
        win_gap = 2.0
        sep_gap = 10.0

        right_items_w = 0.0
        if extra_w > 0.0:
            right_items_w += extra_w + style.item_spacing.x
        if self.show_theme_button:
            right_items_w += w_theme + 6.0
        if self.show_font_button:
            right_items_w += w_font
        show_win_controls = self.borderless and not self._web_only_active
        win_controls_w = (sep_gap + w_win_btn * 2.0 + w_close_btn + win_gap * 2.0) if show_win_controls else 0.0
        total_r = right_items_w + win_controls_w
        right_x = imgui.get_window_width() - style.window_padding.x - total_r

        vp = imgui.get_main_viewport()
        tb_pos = imgui.get_window_pos()
        tb_top = max(0.0, tb_pos.y - vp.work_pos.y)
        tb_bottom = tb_top + height
        caption_rects: list[tuple[float, float, float, float]] = []
        native_drag = self._native_frameless.active

        def _handle_drag_item(btn_id: str, w: float) -> None:
            item_p0 = imgui.get_cursor_screen_pos()
            bw = max(1.0, w)
            imgui.invisible_button(btn_id, imgui.ImVec2(bw, frame_h))
            x0 = item_p0.x - vp.work_pos.x
            caption_rects.append((x0, 0.0, x0 + bw, tb_bottom))
            if native_drag:
                return
            if imgui.is_item_hovered() and imgui.is_mouse_double_clicked(imgui.MouseButton_.left):
                self._dragging_titlebar = False
                toggle_maximize_window(self._hwnd)
            elif not _IS_WIN:
                if imgui.is_item_active() and imgui.is_mouse_dragging(imgui.MouseButton_.left, 3.0) and not self._resize_edge:
                    if begin_x11_move_resize(""):
                        imgui.get_io().add_mouse_button_event(0, False)
            elif imgui.is_item_hovered() and imgui.is_mouse_clicked(imgui.MouseButton_.left) and not self._resize_edge:
                if not is_window_maximized(self._hwnd):
                    rect = get_window_rect(self._hwnd)
                    if rect is not None:
                        self._dragging_titlebar = True
                        self._drag_start_mouse = get_screen_cursor_pos()
                        self._drag_start_win = (rect[0], rect[1])

        dl = imgui.get_window_draw_list()
        drag_start_x = imgui.get_cursor_pos_x()
        p0 = imgui.get_cursor_screen_pos()
        ico_sz = min(24.0, height - 10.0) if (self._icon_tex is not None and self._icon_tex.tex_id) else 0.0
        ico_used = (ico_sz + 8.0) if ico_sz > 0.0 else 0.0
        raw_title = self.get_topbar_title()

        if left_extra_w > 0.0:
            # Left draggable title + interactive left slot (e.g. titlebar tabs) + middle draggable spacer
            title_nat_w = ico_used + imgui.calc_text_size(raw_title).x + 12.0
            max_title_w = max(80.0, right_x - drag_start_x - left_extra_w - 28.0)
            title_drag_w = min(title_nat_w, max_title_w)
            _handle_drag_item("##imgui_kit_titlebar_drag", title_drag_w)

            # Draw App Icon + Title inside left draggable region
            tx = p0.x
            if ico_sz > 0.0:
                iy = p0.y + max(0.0, (frame_h - ico_sz) * 0.5)
                dl.add_image(
                    imgui.ImTextureRef(self._icon_tex.tex_id),
                    imgui.ImVec2(tx, iy),
                    imgui.ImVec2(tx + ico_sz, iy + ico_sz),
                )
                tx += ico_sz + 8.0
            ty = p0.y + max(0.0, (frame_h - imgui.get_text_line_height()) * 0.5)
            title_text = trim_label(raw_title, max(40.0, title_drag_w - ico_used - 4.0))
            dl.add_text(imgui.ImVec2(tx, ty), u32(self.theme.text), title_text)

            # Interactive left slot (tabs, etc.)
            imgui.same_line(0, 8.0)
            imgui.set_cursor_pos_y(cur_y)
            self.render_topbar_left()

            # Middle draggable spacer covering all remaining space up to right controls
            imgui.same_line(0, 8.0)
            imgui.set_cursor_pos_y(cur_y)
            mid_x = imgui.get_cursor_pos_x()
            mid_drag_w = max(16.0, right_x - mid_x - 8.0)
            _handle_drag_item("##imgui_kit_titlebar_drag_mid", mid_drag_w)
        else:
            # Single full left + middle draggable titlebar region
            drag_w = max(60.0, right_x - drag_start_x - 8.0)
            _handle_drag_item("##imgui_kit_titlebar_drag", drag_w)

            tx = p0.x
            if ico_sz > 0.0:
                iy = p0.y + max(0.0, (frame_h - ico_sz) * 0.5)
                dl.add_image(
                    imgui.ImTextureRef(self._icon_tex.tex_id),
                    imgui.ImVec2(tx, iy),
                    imgui.ImVec2(tx + ico_sz, iy + ico_sz),
                )
                tx += ico_sz + 8.0
            ty = p0.y + max(0.0, (frame_h - imgui.get_text_line_height()) * 0.5)
            title_text = trim_label(raw_title, max(40.0, drag_w - ico_used - 4.0))
            dl.add_text(imgui.ImVec2(tx, ty), u32(self.theme.text), title_text)

        if native_drag:
            any_popup = imgui.is_popup_open("", imgui.PopupFlags_.any_popup_id)
            self._native_frameless.update_caption_rects(
                [] if any_popup else caption_rects,
                (vp.size.x, vp.size.y),
            )

        if self._dragging_titlebar:
            if not is_left_mouse_down():
                self._dragging_titlebar = False
            else:
                cx, cy = get_screen_cursor_pos()
                nx = self._drag_start_win[0] + (cx - self._drag_start_mouse[0])
                ny = self._drag_start_win[1] + (cy - self._drag_start_mouse[1])
                set_window_pos(self._hwnd, nx, ny)

        # Right-aligned toolbar + window controls
        if right_x > drag_start_x + 60.0:
            imgui.same_line(right_x)
        else:
            imgui.same_line()
        imgui.set_cursor_pos_y(cur_y)

        if extra_w > 0.0:
            self.render_topbar_extra()
            imgui.same_line()
            imgui.set_cursor_pos_y(cur_y)

        lang = normalize_lang(self.get_ui_language())

        # Compact icon button: Theme palette picker
        if self.show_theme_button:
            bp0 = imgui.get_cursor_screen_pos()
            if imgui.button("##imgui_kit_theme_btn", imgui.ImVec2(w_theme, frame_h)) or self._open_theme_popup:
                self._open_theme_popup = False
                imgui.open_popup("##imgui_kit_theme_popup")
            cur_theme_lbl = theme_display_name(self.theme, lang)
            if lang == "en":
                tooltip(f"Switch Theme (Current: {cur_theme_lbl})")
            elif lang == "ja":
                tooltip(f"テーマを切り替え（現在：{cur_theme_lbl}）")
            else:
                tooltip(f"切换主题（当前：{cur_theme_lbl}）")
            # Draw crisp painter's palette / theme icon
            cx = bp0.x + w_theme * 0.5
            cy = bp0.y + frame_h * 0.5
            r = min(w_theme, frame_h) * 0.30
            dl.add_circle(imgui.ImVec2(cx, cy), r, u32(self.theme.text), 20, 1.5)
            dl.add_circle_filled(imgui.ImVec2(cx - r * 0.38, cy - r * 0.25), 2.1, u32(self.theme.accent), 10)
            dl.add_circle_filled(imgui.ImVec2(cx + r * 0.35, cy - r * 0.28), 2.1, u32(self.theme.green), 10)
            dl.add_circle_filled(imgui.ImVec2(cx - r * 0.32, cy + r * 0.38), 2.1, u32(self.theme.amber), 10)
            dl.add_circle_filled(imgui.ImVec2(cx + r * 0.34, cy + r * 0.32), 2.3, u32(self.theme.card_bg), 10)
            dl.add_circle(imgui.ImVec2(cx + r * 0.34, cy + r * 0.32), 2.3, u32(self.theme.text), 10, 1.0)
            imgui.set_next_window_pos(
                imgui.ImVec2(bp0.x + w_theme, bp0.y + frame_h + 4.0),
                imgui.Cond_.appearing,
                imgui.ImVec2(1.0, 0.0),
            )
            render_theme_picker_popup("##imgui_kit_theme_popup", self.theme, self.request_theme, lang=lang)
            if self.show_font_button:
                imgui.same_line(0, 6.0)
                imgui.set_cursor_pos_y(cur_y)

        # Compact icon button: Font settings
        if self.show_font_button:
            fp0 = imgui.get_cursor_screen_pos()
            if imgui.button("##imgui_kit_font_btn", imgui.ImVec2(w_font, frame_h)):
                self.fonts.open_modal()
            if lang == "en":
                tooltip("Font & Size Settings")
            elif lang == "ja":
                tooltip("フォントとサイズ設定")
            else:
                tooltip("字体与字号设置")
            # Draw crisp "Aa" typography icon centered inside button
            aa = "Aa"
            aa_sz = imgui.calc_text_size(aa)
            dl.add_text(
                imgui.ImVec2(fp0.x + (w_font - aa_sz.x) * 0.5, fp0.y + (frame_h - aa_sz.y) * 0.5 - 1.0),
                u32(self.theme.text),
                aa,
            )
            bar_y = fp0.y + frame_h - 4.5
            dl.add_line(
                imgui.ImVec2(fp0.x + 7.0, bar_y),
                imgui.ImVec2(fp0.x + w_font - 7.0, bar_y),
                u32(self.theme.accent),
                1.6,
            )

        # Integrated modern Win11-style vector window controls: Minimize, Maximize/Restore, Close
        if show_win_controls:
            imgui.same_line(0, sep_gap)
            imgui.set_cursor_pos_y(cur_y)
            text_u32 = u32(self.theme.text)
            imgui.push_style_var(imgui.StyleVar_.frame_border_size, 0.0)
            with colored_button(
                imgui.ImVec4(0.0, 0.0, 0.0, 0.0),
                self.theme.btn_neutral_hover,
                self.theme.btn_neutral_active,
                self.theme.text,
            ):
                # Minimize button
                mp0 = imgui.get_cursor_screen_pos()
                if imgui.button("##imgui_kit_win_min", imgui.ImVec2(w_win_btn, frame_h)):
                    if self.minimize_to_tray:
                        if not self.hide_to_tray():
                            minimize_window(self._hwnd)
                    else:
                        minimize_window(self._hwnd)
                if self.minimize_to_tray:
                    tooltip("Minimize to Tray" if lang == "en" else ("トレイに最小化" if lang == "ja" else "最小化到托盘"))
                else:
                    tooltip("Minimize" if lang == "en" else ("最小化" if lang == "ja" else "最小化"))
                mcx = mp0.x + w_win_btn * 0.5
                mcy = mp0.y + frame_h * 0.5
                dl.add_line(imgui.ImVec2(mcx - 6.0, mcy + 0.5), imgui.ImVec2(mcx + 6.0, mcy + 0.5), text_u32, 1.5)

                imgui.same_line(0, win_gap)
                imgui.set_cursor_pos_y(cur_y)

                # Maximize / Restore button
                xp0 = imgui.get_cursor_screen_pos()
                maximized = is_window_maximized(self._hwnd)
                if imgui.button("##imgui_kit_win_max", imgui.ImVec2(w_win_btn, frame_h)):
                    toggle_maximize_window(self._hwnd)
                tooltip("还原" if maximized else "最大化")
                xcx = xp0.x + w_win_btn * 0.5
                xcy = xp0.y + frame_h * 0.5
                if maximized:
                    # Overlapping restore squares
                    dl.add_rect(
                        imgui.ImVec2(xcx - 3.0, xcy - 5.5),
                        imgui.ImVec2(xcx + 5.5, xcy + 3.0),
                        text_u32,
                        1.0,
                        1.4,
                    )
                    dl.add_rect_filled(
                        imgui.ImVec2(xcx - 5.5, xcy - 3.0),
                        imgui.ImVec2(xcx + 3.0, xcy + 5.5),
                        u32(self.theme.card_bg),
                        1.0,
                    )
                    dl.add_rect(
                        imgui.ImVec2(xcx - 5.5, xcy - 3.0),
                        imgui.ImVec2(xcx + 3.0, xcy + 5.5),
                        text_u32,
                        1.0,
                        1.4,
                    )
                else:
                    dl.add_rect(
                        imgui.ImVec2(xcx - 5.5, xcy - 5.5),
                        imgui.ImVec2(xcx + 5.5, xcy + 5.5),
                        text_u32,
                        1.2,
                        1.5,
                    )

            imgui.same_line(0, win_gap)
            imgui.set_cursor_pos_y(cur_y)
            with colored_button(
                imgui.ImVec4(0.0, 0.0, 0.0, 0.0),
                self.theme.red,
                self.theme.red_active,
                self.theme.text,
            ):
                cp0 = imgui.get_cursor_screen_pos()
                if imgui.button("##imgui_kit_win_close", imgui.ImVec2(w_close_btn, frame_h)):
                    if self.close_to_tray:
                        if not self.hide_to_tray():
                            self.request_exit()
                    else:
                        self.request_exit()
                close_hovered = imgui.is_item_hovered() or imgui.is_item_active()
                if self.close_to_tray:
                    tooltip("Hide to Tray" if lang == "en" else ("トレイに隠す" if lang == "ja" else "隐藏到托盘"))
                else:
                    tooltip("Close" if lang == "en" else ("閉じる" if lang == "ja" else "关闭"))
                ccx = cp0.x + w_close_btn * 0.5
                ccy = cp0.y + frame_h * 0.5
                close_col = u32(self.theme.text_on_danger) if close_hovered else text_u32
                dl.add_line(imgui.ImVec2(ccx - 5.5, ccy - 5.5), imgui.ImVec2(ccx + 5.5, ccy + 5.5), close_col, 1.6)
                dl.add_line(imgui.ImVec2(ccx + 5.5, ccy - 5.5), imgui.ImVec2(ccx - 5.5, ccy + 5.5), close_col, 1.6)
            imgui.pop_style_var()

        imgui.end_child()

    def _handle_borderless_edge_resize(self, vp) -> None:
        if (_IS_WIN and not self._hwnd) or self._hidden or is_window_maximized(self._hwnd):
            self._resize_edge = ""
            return

        if _IS_WIN and self._resize_edge:
            if not is_left_mouse_down():
                self._resize_edge = ""
                return
            imgui.set_mouse_cursor(_EDGE_CURSORS[self._resize_edge])
            cx, cy = get_screen_cursor_pos()
            dx = cx - self._resize_start_mouse[0]
            dy = cy - self._resize_start_mouse[1]
            sx, sy, sw, sh = self._resize_start_rect
            nx, ny, nw, nh = sx, sy, sw, sh
            min_w, min_h = self.min_size

            if "r" in self._resize_edge:
                nw = max(min_w, sw + dx)
            if "b" in self._resize_edge:
                nh = max(min_h, sh + dy)
            if "l" in self._resize_edge:
                nw = max(min_w, sw - dx)
                nx = sx + (sw - nw)
            if "t" in self._resize_edge:
                nh = max(min_h, sh - dy)
                ny = sy + (sh - nh)

            set_window_rect(self._hwnd, nx, ny, nw, nh)
            return

        if imgui.is_any_item_active() or imgui.is_popup_open("", imgui.PopupFlags_.any_popup_id):
            return

        mx, my = imgui.get_mouse_pos()
        x0, y0 = vp.work_pos.x, vp.work_pos.y
        x1, y1 = x0 + vp.work_size.x, y0 + vp.work_size.y
        margin = 7.0

        left = (x0 <= mx <= x0 + margin)
        right = (x1 - margin <= mx <= x1)
        top = (y0 <= my <= y0 + margin)
        bottom = (y1 - margin <= my <= y1)
        if not (left or right or top or bottom):
            return

        edge = ("t" if top else ("b" if bottom else "")) + ("l" if left else ("r" if right else ""))
        imgui.set_mouse_cursor(_EDGE_CURSORS[edge])
        if imgui.is_mouse_clicked(imgui.MouseButton_.left):
            if not _IS_WIN:
                if begin_x11_move_resize(edge):
                    imgui.get_io().add_mouse_button_event(0, False)
                return
            rect = get_window_rect(self._hwnd)
            if rect is not None:
                self._resize_edge = edge
                self._resize_start_mouse = get_screen_cursor_pos()
                self._resize_start_rect = rect

    # ---- Runner construction & launch ----
    def build_runner_params(
        self,
        *,
        hidden: bool = False,
        smoke_frames: int = 0,
        force_theme: str | None = None,
        on_frame=None,
    ) -> hello_imgui.RunnerParams:
        """Construct and configure ``hello_imgui.RunnerParams`` for this application."""
        self._hidden = hidden
        if force_theme:
            self.theme = get_theme(force_theme, default=self.theme.name)

        rp = hello_imgui.RunnerParams()
        self.runner_params = rp

        rp.app_window_params.window_title = self.window_title

        w, h = self.default_size
        if self.restore_geometry and not hidden:
            sw = self.settings.get("window_w")
            sh = self.settings.get("window_h")
            if isinstance(sw, (int, float)) and isinstance(sh, (int, float)):
                if sw >= self.min_size[0] and sh >= self.min_size[1]:
                    w, h = int(sw), int(sh)
            sx = self.settings.get("window_x")
            sy = self.settings.get("window_y")
            if isinstance(sx, (int, float)) and isinstance(sy, (int, float)):
                vx, vy, vw, vh = get_virtual_screen_bounds()
                if (vx - w + 80) <= sx <= (vx + vw - 80) and (vy - 20) <= sy <= (vy + vh - 80):
                    rp.app_window_params.window_geometry.position_mode = hello_imgui.WindowPositionMode.from_coords
                    rp.app_window_params.window_geometry.position = (int(sx), int(sy))

        rp.app_window_params.window_geometry.size = (w, h)
        rp.app_window_params.window_geometry.size_auto = False

        # Borderless shell: Win32 NativeFramelessWindow on Windows, EWMH _NET_WM_MOVERESIZE on Linux X11
        rp.app_window_params.borderless = self.borderless
        rp.app_window_params.borderless_movable = False
        rp.app_window_params.borderless_resizable = False
        rp.app_window_params.borderless_closable = False
        rp.app_window_params.hidden = hidden

        rp.ini_folder_type = hello_imgui.IniFolderType.app_user_config_folder
        if self.ini_filename:
            rp.ini_filename = self.ini_filename
        if hidden:
            rp.ini_disable = True

        rp.imgui_window_params.default_imgui_window_type = hello_imgui.DefaultImGuiWindowType.no_default_window
        sync_hello_imgui_theme(rp, self.theme)

        rp.fps_idling.enable_idling = True
        rp.fps_idling.fps_idle = self.fps_idle
        rp.fps_idling.time_active_after_last_event = 0.5
        rp.fps_idling.fps_max = self.fps_max

        frame_counter = [0]

        def _show_gui():
            if on_frame is not None:
                on_frame(frame_counter[0], self)
            self._internal_render_gui()
            frame_counter[0] += 1
            if smoke_frames > 0 and frame_counter[0] >= smoke_frames:
                rp.app_shall_exit = True

        rp.callbacks.load_additional_fonts = self.fonts.load_fonts
        rp.callbacks.setup_imgui_style = self._apply_current_theme
        rp.callbacks.post_init = self._internal_post_init
        rp.callbacks.pre_new_frame = self._internal_pre_new_frame
        rp.callbacks.post_new_frame = self._internal_post_new_frame
        rp.callbacks.show_gui = _show_gui
        rp.callbacks.after_swap = self._internal_after_swap
        rp.callbacks.before_exit = self._internal_before_exit
        return rp

    async def _run_web_only_loop(
        self,
        *,
        smoke_frames: int = 0,
        force_theme: str | None = None,
        on_frame=None,
    ) -> None:
        if force_theme:
            self.theme = get_theme(force_theme, default=self.theme.name)
        self._web_only_active = True
        self._web_exit_requested = False
        ctx = imgui.create_context()
        imgui.set_current_context(ctx)
        try:
            io = imgui.get_io()
            io.set_ini_filename("")
            io.backend_flags |= imgui.BackendFlags_.renderer_has_textures
            w, h = self.default_size
            io.display_size = imgui.ImVec2(float(w), float(h))
            io.display_framebuffer_scale = imgui.ImVec2(1.0, 1.0)
            io.delta_time = 1.0 / 60.0

            self.fonts.load_fonts()
            self._apply_current_theme()
            self._internal_post_init()

            frame_idx = 0
            last_t = time.perf_counter()
            while not self._web_exit_requested:
                now = time.perf_counter()
                io.delta_time = max(1.0 / 240.0, min(0.1, now - last_t))
                last_t = now

                self._internal_pre_new_frame()
                imgui.new_frame()
                if on_frame is not None:
                    on_frame(frame_idx, self)
                self._internal_render_gui()
                imgui.render()

                if self._web_bridge is not None:
                    await self._web_bridge.broadcast_now(imgui.get_draw_data())

                frame_idx += 1
                if smoke_frames > 0 and frame_idx >= smoke_frames:
                    break

                if self._web_bridge is not None:
                    await self._web_bridge.wait_next_frame(
                        active_fps=min(30.0, self.fps_max),
                        idle_timeout=1.0 / max(1.0, self.fps_idle),
                        busy=self.is_busy() or self.toasts.has_active,
                    )
                else:
                    await asyncio.sleep(1.0 / 30.0)
        finally:
            try:
                self._internal_before_exit()
            finally:
                imgui.destroy_context(ctx)
                self._web_only_active = False

    async def run_async(
        self,
        *,
        hidden: bool = False,
        smoke_frames: int = 0,
        force_theme: str | None = None,
        on_frame=None,
        web_port: int | None = None,
        web_host: str | None = None,
        web_only: bool | None = None,
        web_token: str | None = None,
    ) -> None:
        """Run the application asynchronously on the active asyncio event loop.

        Supports 3 modes:
        - Local desktop (default, ``web_port=None``)
        - Local + Web mirror (``web_port=PORT, web_only=False``)
        - Headless Web-only (``web_port=PORT, web_only=True``)
        """
        eff_port = self.web_port if web_port is None else int(web_port)
        eff_host = self.web_host if web_host is None else web_host
        eff_only = self.web_only if web_only is None else bool(web_only)
        eff_token = self.web_token if web_token is None else (web_token or None)
        if eff_only and eff_port is None:
            raise ValueError("web_only=True requires web_port to be set.")

        # Web mirror and headless Web-only modes always use the pure ImGui file dialog
        self.dialogs.mode = "imgui" if (eff_port is not None or eff_only) else self.file_dialog_mode

        if not eff_only and not hidden and self.single_instance:
            if not self._ensure_single_instance_acquired():
                if self._single_instance_guard is not None:
                    self._single_instance_guard.notify_existing(window_title=self.window_title)
                return

        if eff_port is not None and not hidden:
            from .web import WebBridge

            self._web_bridge = WebBridge(
                title=self.title,
                host=eff_host,
                port=eff_port,
                token=eff_token,
                mirror_mode=not eff_only,
            )
            try:
                await self._web_bridge.start()
            except Exception:
                self._web_bridge = None
                self._release_single_instance()
                raise
            mode_lbl = "Web-Only" if eff_only else "Local+Web Mirror"
            print(f"[imgui-kit] {mode_lbl} UI listening on {self._web_bridge.host}:{self._web_bridge.port} -> {self._web_bridge.url}")

        if self._command_bus is not None and not hidden:
            try:
                await self._command_bus.start()
            except Exception:
                pass

        if eff_only and eff_port is not None and not hidden:
            try:
                await self._run_web_only_loop(
                    smoke_frames=smoke_frames,
                    force_theme=force_theme,
                    on_frame=on_frame,
                )
            finally:
                if self._command_bus is not None:
                    await self._command_bus.stop()
                if self._web_bridge is not None:
                    await self._web_bridge.stop()
                    self._web_bridge = None
            return

        try:
            if not hidden:
                set_windows_app_id(self.app_id)
            rp = self.build_runner_params(
                hidden=hidden,
                smoke_frames=smoke_frames,
                force_theme=force_theme,
                on_frame=on_frame,
            )
            await immapp.run_async(rp)
        finally:
            if self._command_bus is not None:
                await self._command_bus.stop()
            self._destroy_tray_icon()
            self._release_single_instance()
            if self._web_bridge is not None:
                await self._web_bridge.stop()
                self._web_bridge = None

    def run(
        self,
        *,
        hidden: bool = False,
        smoke_frames: int = 0,
        force_theme: str | None = None,
        on_frame=None,
        web_port: int | None = None,
        web_host: str | None = None,
        web_only: bool | None = None,
        web_token: str | None = None,
    ) -> None:
        """Start the application event loop (blocking convenience wrapper around ``run_async``)."""
        asyncio.run(
            DesktopApp.run_async(
                self,
                hidden=hidden,
                smoke_frames=smoke_frames,
                force_theme=force_theme,
                on_frame=on_frame,
                web_port=web_port,
                web_host=web_host,
                web_only=web_only,
                web_token=web_token,
            )
        )
        if self.restart_requested and not hidden:
            flags = (
                getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
                | getattr(subprocess, "DETACHED_PROCESS", 0)
            )
            subprocess.Popen(
                [sys.executable, *sys.argv],
                creationflags=flags,
                close_fds=True,
            )
