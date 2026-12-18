"""Non-blocking PathPicker widget (text input + native Browse + optional Open button)."""

from __future__ import annotations

import os
from typing import Callable, Literal

from imgui_bundle import ImVec2, imgui

from ..signals import Signal
from .base import BoolOrFn, TextOrFn, current_dialogs, current_lang, resolve_bool, resolve_text
from .helpers import open_in_explorer, tooltip

PathMode = Literal["file", "folder", "save"]

_PATH_I18N: dict[str, dict[str, str]] = {
    "zh": {"browse": "浏览...", "open": "打开目录", "title_file": "选择文件", "title_folder": "选择文件夹", "title_save": "保存文件"},
    "en": {"browse": "Browse...", "open": "Open", "title_file": "Select File", "title_folder": "Select Folder", "title_save": "Save File"},
    "ja": {"browse": "参照...", "open": "開く", "title_file": "ファイルを選択", "title_folder": "フォルダーを選択", "title_save": "ファイルを保存"},
}


class PathPicker:
    """Path input field with non-blocking native file/folder dialog and optional Explorer button."""

    def __init__(
        self,
        id: str,
        *,
        value: str = "",
        mode: PathMode = "file",
        label: TextOrFn = "",
        hint: TextOrFn = "",
        dialog_title: TextOrFn = "",
        filters: list[str] | None = None,
        show_open_btn: bool = False,
        disabled: BoolOrFn = False,
        on_change: Callable[[str], None] | None = None,
        dialogs=None,
    ) -> None:
        self.id = id
        self._value = str(value)
        self.mode: PathMode = mode
        self.label = label
        self.hint = hint
        self.dialog_title = dialog_title
        self.filters = list(filters) if filters else None
        self.show_open_btn = bool(show_open_btn)
        self.disabled = disabled
        self._dialogs = dialogs

        self.changed: Signal[[str]] = Signal()
        if on_change is not None:
            self.changed.connect(on_change)

    @property
    def value(self) -> str:
        """Current selected file or folder path string."""
        return self._value

    @value.setter
    def value(self, path: str) -> None:
        s = str(path or "")
        if s != self._value:
            self._value = s
            self.changed.emit(s)

    def _on_dialog_result(self, result) -> None:
        if not result:
            return
        chosen = result[0] if isinstance(result, (list, tuple)) else str(result)
        if chosen:
            self.value = str(chosen)

    def _open_dialog(self, tr: dict[str, str]) -> None:
        mgr = self._dialogs if self._dialogs is not None else current_dialogs()
        if mgr is None:
            return
        start = self._value
        if start and os.path.isfile(start):
            start = os.path.dirname(start)
        elif start and not os.path.isdir(start):
            parent = os.path.dirname(start)
            start = parent if os.path.isdir(parent) else ""

        if self.mode == "folder":
            title = resolve_text(self.dialog_title) if self.dialog_title else tr["title_folder"]
            mgr.select_folder(title, start, self._on_dialog_result)
        elif self.mode == "save":
            title = resolve_text(self.dialog_title) if self.dialog_title else tr["title_save"]
            mgr.save_file(title, self._value or start, self.filters, self._on_dialog_result)
        else:
            title = resolve_text(self.dialog_title) if self.dialog_title else tr["title_file"]
            mgr.open_file(title, start, self.filters, self._on_dialog_result)

    def render(self, *, width: float = 0.0, lang: str | None = None) -> bool:
        """Render the path input field, native Browse button, and optional Open button."""
        lc = current_lang(lang)
        tr = _PATH_I18N.get(lc, _PATH_I18N["zh"])
        st = imgui.get_style()
        pad_x = st.frame_padding.x * 2.0
        sp_x = st.item_spacing.x

        lbl = resolve_text(self.label) if self.label else ""
        if lbl:
            imgui.align_text_to_frame_padding()
            imgui.text_unformatted(lbl)
            imgui.same_line()

        browse_lbl = tr["browse"]
        open_lbl = tr["open"]
        browse_w = max(68.0, imgui.calc_text_size(browse_lbl).x + pad_x)
        open_w = max(60.0, imgui.calc_text_size(open_lbl).x + pad_x) if self.show_open_btn else 0.0
        extra_w = browse_w + sp_x + ((open_w + sp_x) if self.show_open_btn else 0.0)

        avail_w = width if width > 0.0 else imgui.get_content_region_avail().x
        input_w = max(80.0, avail_w - extra_w)

        is_disabled = resolve_bool(self.disabled)
        imgui.begin_disabled(is_disabled)
        imgui.set_next_item_width(input_w)
        hint_txt = resolve_text(self.hint) if self.hint else ""
        if hint_txt:
            edited, new_val = imgui.input_text_with_hint(self.id, hint_txt, self._value)
        else:
            edited, new_val = imgui.input_text(self.id, self._value)
        if edited and new_val != self._value:
            self._value = new_val
            self.changed.emit(new_val)

        imgui.same_line()
        if imgui.button(f"{browse_lbl}###{self.id}_br", ImVec2(browse_w, 0)):
            self._open_dialog(tr)
        imgui.end_disabled()

        if self.show_open_btn:
            imgui.same_line()
            target = self._value
            if target and os.path.isfile(target):
                target = os.path.dirname(target)
            can_open = bool(target and os.path.exists(target))
            imgui.begin_disabled(not can_open)
            if imgui.button(f"{open_lbl}###{self.id}_op", ImVec2(open_w, 0)):
                open_in_explorer(target)
            imgui.end_disabled()
            if can_open:
                tooltip(target)

        return edited
