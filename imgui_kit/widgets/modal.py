"""Centered ModalDialog base class and ready-to-use MessageDialog (info/confirm/error)."""

from __future__ import annotations

import threading
from typing import Callable, Sequence

from imgui_bundle import ImVec2, imgui

from ..signals import Signal
from ..theme import ThemePalette, accent_button, danger_button
from .base import Renderable, TextOrFn, current_lang, current_theme, render_content, resolve_text
from .helpers import center_next_modal

_MODAL_I18N: dict[str, dict[str, str]] = {
    "zh": {"ok": "确定", "cancel": "取消", "close": "关闭"},
    "en": {"ok": "OK", "cancel": "Cancel", "close": "Close"},
    "ja": {"ok": "OK", "cancel": "キャンセル", "close": "閉じる"},
}


class ModalDialog:
    """Centered Dear ImGui modal dialog with Esc-to-close, standard footer buttons, and Signals."""

    def __init__(
        self,
        id: str,
        title: TextOrFn,
        content: Renderable | None = None,
        *,
        size: tuple[float, float] = (460.0, 0.0),
        confirm_label: TextOrFn = "",
        cancel_label: TextOrFn = "",
        show_cancel: bool = True,
        danger: bool = False,
        on_confirm: Callable[[], None] | None = None,
        on_cancel: Callable[[], None] | None = None,
    ) -> None:
        self.id = id
        self.title = title
        self.content = content
        self.size = (float(size[0]), float(size[1]))
        self.confirm_label = confirm_label
        self.cancel_label = cancel_label
        self.show_cancel = bool(show_cancel)
        self.danger = bool(danger)

        self._open_requested = False
        self._close_requested = False

        self.confirmed: Signal[[]] = Signal()
        self.cancelled: Signal[[]] = Signal()
        if on_confirm is not None:
            self.confirmed.connect(on_confirm)
        if on_cancel is not None:
            self.cancelled.connect(on_cancel)

    def open(self) -> None:
        """Open the modal dialog on the next rendered frame."""
        self._open_requested = True
        self._close_requested = False

    def close(self) -> None:
        """Close the modal dialog if currently open."""
        self._close_requested = True

    def render(self, *, theme: ThemePalette | None = None, lang: str | None = None) -> None:
        """Render the centered modal dialog, its content, and OK/Cancel footer buttons."""
        th = current_theme(theme)
        lc = current_lang(lang)
        tr = _MODAL_I18N.get(lc, _MODAL_I18N["zh"])
        clean_id = self.id.lstrip("#") or "modal"
        popup_title = f"{resolve_text(self.title)}###{clean_id}"

        if self._open_requested:
            imgui.open_popup(popup_title)
            self._open_requested = False

        center_next_modal(self.size if self.size[1] > 0.0 else None)
        if self.size[0] > 0.0 and self.size[1] <= 0.0:
            imgui.set_next_window_size_constraints(
                ImVec2(self.size[0], 0.0),
                ImVec2(self.size[0], 900.0),
            )

        flags = imgui.WindowFlags_.no_saved_settings
        if self.size[1] <= 0.0:
            flags |= imgui.WindowFlags_.always_auto_resize
        opened, keep_open = imgui.begin_popup_modal(popup_title, True, flags)
        if not opened:
            return

        if not keep_open or imgui.is_key_pressed(imgui.Key.escape, False):
            imgui.close_current_popup()
            self.cancelled.emit()
            imgui.end_popup()
            return

        if self._close_requested:
            self._close_requested = False
            imgui.close_current_popup()
            imgui.end_popup()
            return

        render_content(self.content)

        imgui.spacing()
        imgui.separator()
        imgui.spacing()

        ok_lbl = resolve_text(self.confirm_label) if self.confirm_label else tr["ok"]
        cancel_lbl = resolve_text(self.cancel_label) if self.cancel_label else tr["cancel"]
        btn_w = 96.0
        sp_x = imgui.get_style().item_spacing.x
        total_w = btn_w + ((btn_w + sp_x) if self.show_cancel else 0.0)
        avail_x = imgui.get_content_region_avail().x
        if avail_x > total_w:
            imgui.set_cursor_pos_x(imgui.get_cursor_pos_x() + avail_x - total_w)

        ctx = danger_button(th) if self.danger else accent_button(th)
        with ctx:
            if imgui.button(f"{ok_lbl}###{self.id}_ok", ImVec2(btn_w, 0)):
                imgui.close_current_popup()
                self.confirmed.emit()

        if self.show_cancel:
            imgui.same_line()
            if imgui.button(f"{cancel_lbl}###{self.id}_cancel", ImVec2(btn_w, 0)):
                imgui.close_current_popup()
                self.cancelled.emit()

        imgui.end_popup()


class MessageDialog:
    """Reusable one-instance dialog controller for info / error / confirm prompts."""

    def __init__(self, id: str = "##msg_dialog") -> None:
        self.id = id
        self._message: str = ""
        self._is_error: bool = False
        self._modal = ModalDialog(id, "", content=self._render_body, size=(420.0, 0.0))

    def info(self, title: str, message: str, *, on_ok: Callable[[], None] | None = None) -> None:
        """Display an informational single-button message dialog."""
        self._show(title, message, show_cancel=False, danger=False, is_error=False, on_confirm=on_ok)

    def error(self, title: str, message: str, *, on_ok: Callable[[], None] | None = None) -> None:
        """Display an error message dialog with red emphasis."""
        self._show(title, message, show_cancel=False, danger=True, is_error=True, on_confirm=on_ok)

    def confirm(
        self,
        title: str,
        message: str,
        *,
        danger: bool = False,
        confirm_label: TextOrFn = "",
        cancel_label: TextOrFn = "",
        on_confirm: Callable[[], None] | None = None,
        on_cancel: Callable[[], None] | None = None,
    ) -> None:
        """Display a two-button confirmation dialog with optional danger styling."""
        self._show(
            title,
            message,
            show_cancel=True,
            danger=danger,
            is_error=False,
            confirm_label=confirm_label,
            cancel_label=cancel_label,
            on_confirm=on_confirm,
            on_cancel=on_cancel,
        )

    def _show(
        self,
        title: str,
        message: str,
        *,
        show_cancel: bool,
        danger: bool,
        is_error: bool,
        confirm_label: TextOrFn = "",
        cancel_label: TextOrFn = "",
        on_confirm: Callable[[], None] | None = None,
        on_cancel: Callable[[], None] | None = None,
    ) -> None:
        self._message = str(message)
        self._is_error = is_error
        self._modal.title = title
        self._modal.show_cancel = show_cancel
        self._modal.danger = danger
        self._modal.confirm_label = confirm_label
        self._modal.cancel_label = cancel_label
        self._modal.confirmed.clear()
        self._modal.cancelled.clear()
        if on_confirm is not None:
            self._modal.confirmed.connect(on_confirm)
        if on_cancel is not None:
            self._modal.cancelled.connect(on_cancel)
        self._modal.open()

    def _render_body(self) -> None:
        th = current_theme()
        if self._is_error:
            imgui.push_style_color(imgui.Col_.text, th.red)
            imgui.text_wrapped(self._message)
            imgui.pop_style_color()
        else:
            imgui.text_wrapped(self._message)

    def render(self, *, theme: ThemePalette | None = None, lang: str | None = None) -> None:
        """Render the message dialog when open (call inside ``render_modals()``)."""
        self._modal.render(theme=theme, lang=lang)


class ProgressModal:
    """Thread-safe non-dismissible busy progress modal for background tasks."""

    def __init__(self, id: str = "##progress_modal", *, width: float = 420.0) -> None:
        self.id = id
        self.width = float(width)
        self._lock = threading.Lock()
        self._active = False
        self._title = ""
        self._status = ""
        self._progress = 0.0

    @property
    def active(self) -> bool:
        """Return ``True`` while the progress modal is active."""
        with self._lock:
            return self._active

    def start(self, title: str, status: str = "", progress: float = 0.0) -> None:
        """Open the modal (safe from UI or background thread)."""
        with self._lock:
            self._title = str(title)
            self._status = str(status)
            self._progress = max(0.0, min(1.0, float(progress)))
            self._active = True

    def update(self, progress: float, status: str | None = None) -> None:
        """Thread-safe progress update (accepts 0.0..1.0 or 0..100 if > 1.0)."""
        val = float(progress)
        if val > 1.0:
            val = val / 100.0
        with self._lock:
            self._progress = max(0.0, min(1.0, val))
            if status is not None:
                self._status = str(status)

    def finish(self) -> None:
        """Close the modal (safe from UI or background thread)."""
        with self._lock:
            self._active = False

    def render(self, *, theme: ThemePalette | None = None) -> None:
        """Render the non-dismissible busy progress modal when active."""
        th = current_theme(theme)
        with self._lock:
            active = self._active
            title = self._title
            status = self._status
            prog = self._progress

        if not active:
            if imgui.is_popup_open(self.id):
                if imgui.begin_popup_modal(self.id, None, imgui.WindowFlags_.no_title_bar | imgui.WindowFlags_.no_resize)[0]:
                    imgui.close_current_popup()
                    imgui.end_popup()
            return

        if not imgui.is_popup_open(self.id):
            imgui.open_popup(self.id)

        center_next_modal((self.width, 0.0))
        imgui.set_next_window_size_constraints(
            ImVec2(self.width, 0.0),
            ImVec2(self.width, 600.0),
        )
        flags = (
            imgui.WindowFlags_.no_title_bar
            | imgui.WindowFlags_.no_resize
            | imgui.WindowFlags_.always_auto_resize
            | imgui.WindowFlags_.no_saved_settings
        )
        if imgui.begin_popup_modal(self.id, None, flags)[0]:
            imgui.text_unformatted(title)
            imgui.spacing()
            pct = int(round(prog * 100.0))
            imgui.progress_bar(prog, ImVec2(-1.0, 22.0), f"{pct}%")
            if status:
                imgui.spacing()
                imgui.text_colored(th.text_muted, status)
            imgui.end_popup()


class ShortcutDialog:
    """Grouped keyboard-shortcuts cheatsheet modal dialog."""

    def __init__(
        self,
        id: str = "##shortcuts_modal",
        title: TextOrFn = "Keyboard Shortcuts",
        groups: Sequence[tuple[str, Sequence[tuple[str, str]]]] = (),
        *,
        size: tuple[float, float] = (540.0, 440.0),
        key_col_width: float = 190.0,
    ) -> None:
        self.id = id
        self.title = title
        self.groups = [(str(g), [(str(k), str(d)) for k, d in items]) for g, items in groups]
        self.size = (float(size[0]), float(size[1]))
        self.key_col_width = float(key_col_width)
        self._open_requested = False

    def open(self) -> None:
        """Open the keyboard shortcuts modal on the next frame."""
        self._open_requested = True

    def render(self, *, theme: ThemePalette | None = None, lang: str | None = None) -> None:
        """Render the grouped keyboard shortcuts modal when open."""
        th = current_theme(theme)
        lc = current_lang(lang)
        tr = _MODAL_I18N.get(lc, _MODAL_I18N["zh"])
        clean_id = self.id.lstrip("#") or "shortcuts"
        popup_title = f"{resolve_text(self.title)}###{clean_id}"

        if self._open_requested:
            imgui.open_popup(popup_title)
            self._open_requested = False

        center_next_modal(self.size)
        opened, keep_open = imgui.begin_popup_modal(
            popup_title,
            True,
            imgui.WindowFlags_.no_resize | imgui.WindowFlags_.no_saved_settings,
        )
        if not opened:
            return
        if not keep_open or imgui.is_key_pressed(imgui.Key.escape, False):
            imgui.close_current_popup()
            imgui.end_popup()
            return

        list_h = max(120.0, self.size[1] - 92.0)
        if imgui.begin_child(f"{self.id}_list", ImVec2(-1.0, list_h), imgui.ChildFlags_.borders):
            for g_idx, (group_name, items) in enumerate(self.groups):
                if g_idx > 0:
                    imgui.spacing()
                imgui.text_colored(th.accent, group_name)
                imgui.separator()
                for key_txt, desc in items:
                    imgui.text_unformatted(key_txt)
                    imgui.same_line(self.key_col_width)
                    imgui.text_colored(th.text_muted, desc)
        imgui.end_child()

        imgui.spacing()
        if imgui.button(f"{tr['close']}###{self.id}_close", ImVec2(100.0, 0.0)):
            imgui.close_current_popup()
        imgui.end_popup()
