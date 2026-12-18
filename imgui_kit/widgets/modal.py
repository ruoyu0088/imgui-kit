"""Centered ModalDialog base class and ready-to-use MessageDialog (info/confirm/error)."""

from __future__ import annotations

from typing import Callable

from imgui_bundle import ImVec2, imgui

from ..signals import Signal
from ..theme import ThemePalette, accent_button, danger_button
from .base import Renderable, TextOrFn, current_lang, current_theme, render_content, resolve_text
from .helpers import center_next_modal

_MODAL_I18N: dict[str, dict[str, str]] = {
    "zh": {"ok": "确定", "cancel": "取消"},
    "en": {"ok": "OK", "cancel": "Cancel"},
    "ja": {"ok": "OK", "cancel": "キャンセル"},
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
        self._open_requested = True
        self._close_requested = False

    def close(self) -> None:
        self._close_requested = True

    def render(self, *, theme: ThemePalette | None = None, lang: str | None = None) -> None:
        th = current_theme(theme)
        lc = current_lang(lang)
        tr = _MODAL_I18N.get(lc, _MODAL_I18N["zh"])
        popup_title = f"{resolve_text(self.title)}###{self.id}"

        if self._open_requested:
            imgui.open_popup(popup_title)
            self._open_requested = False

        center_next_modal(self.size if self.size[1] > 0.0 else None)
        if self.size[0] > 0.0 and self.size[1] <= 0.0:
            imgui.set_next_window_size(ImVec2(self.size[0], 0.0), imgui.Cond_.appearing)

        flags = imgui.WindowFlags_.always_auto_resize if self.size[1] <= 0.0 else imgui.WindowFlags_.none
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
        self._show(title, message, show_cancel=False, danger=False, is_error=False, on_confirm=on_ok)

    def error(self, title: str, message: str, *, on_ok: Callable[[], None] | None = None) -> None:
        self._show(title, message, show_cancel=False, danger=True, is_error=True, on_confirm=on_ok)

    def confirm(
        self,
        title: str,
        message: str,
        *,
        danger: bool = False,
        confirm_label: TextOrFn = "",
        on_confirm: Callable[[], None] | None = None,
        on_cancel: Callable[[], None] | None = None,
    ) -> None:
        self._show(
            title,
            message,
            show_cancel=True,
            danger=danger,
            is_error=False,
            confirm_label=confirm_label,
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
        on_confirm: Callable[[], None] | None = None,
        on_cancel: Callable[[], None] | None = None,
    ) -> None:
        self._message = str(message)
        self._is_error = is_error
        self._modal.title = title
        self._modal.show_cancel = show_cancel
        self._modal.danger = danger
        self._modal.confirm_label = confirm_label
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
        self._modal.render(theme=theme, lang=lang)
