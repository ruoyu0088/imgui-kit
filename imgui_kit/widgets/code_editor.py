"""Theme-aware CodeEditor widget backed by imgui_color_text_edit.TextEditor."""

from __future__ import annotations

from pathlib import Path
from typing import Callable

from imgui_bundle import ImVec2, imgui, imgui_color_text_edit as cte

from ..signals import Signal
from ..theme import ThemePalette, accent_button
from .base import current_fonts, current_lang, current_theme
from .helpers import copy_text

_EXT_TO_LANG: dict[str, str] = {
    ".py": "Python",
    ".pyw": "Python",
    ".toml": "TOML",
    ".json": "JSON",
    ".c": "C",
    ".h": "C",
    ".cpp": "C++",
    ".hpp": "C++",
    ".cc": "C++",
    ".cxx": "C++",
    ".cs": "C#",
    ".sql": "SQL",
    ".glsl": "GLSL",
    ".hlsl": "HLSL",
    ".lua": "Lua",
    ".js": "JavaScript",
    ".ts": "TypeScript",
    ".sh": "Shell",
    ".yaml": "YAML",
    ".yml": "YAML",
    ".md": "Markdown",
}

_EDITOR_I18N: dict[str, dict[str, str]] = {
    "zh": {"save": "保存", "undo": "撤销", "redo": "重做", "find": "查找", "copy": "复制", "ln": "行", "col": "列"},
    "en": {"save": "Save", "undo": "Undo", "redo": "Redo", "find": "Find", "copy": "Copy", "ln": "Ln", "col": "Col"},
    "ja": {"save": "保存", "undo": "元に戻す", "redo": "やり直し", "find": "検索", "copy": "コピー", "ln": "行", "col": "列"},
}


class CodeEditor:
    """Syntax-highlighted code/config editor with automatic theme & mono-font sync.

    Features:
    - Automatic dark/light palette sync with the active ``ThemePalette``.
    - Automatic monospace font via ``current_fonts()``.
    - Crisp full-width current-line highlight band matched to ``theme.editor_line_fill/edge``.
    - Dirty tracking, ``Ctrl+S`` / ``Ctrl+F`` shortcuts, file load/save preserving line endings & BOM.
    - Optional compact trilingual toolbar (Save / Undo / Redo / Find / Copy + cursor Ln/Col).
    - Typed ``changed(text)`` and ``saved(text)`` Signals.
    """

    def __init__(
        self,
        id: str = "##code_editor",
        *,
        text: str = "",
        language: str = "Python",
        tab_size: int = 4,
        insert_spaces: bool = True,
        read_only: bool = False,
        show_line_numbers: bool = True,
        show_whitespaces: bool = False,
        show_toolbar: bool = False,
        highlight_current_line: bool = True,
        on_change: Callable[[str], None] | None = None,
        on_save: Callable[[str], None] | None = None,
    ) -> None:
        self.id = id
        self.show_toolbar = bool(show_toolbar)
        self.highlight_current_line = bool(highlight_current_line)

        self._editor = cte.TextEditor()
        self._editor.set_show_line_numbers_enabled(bool(show_line_numbers))
        self._editor.set_show_current_line_highlight_enabled(False)  # drawn cleanly by us
        self._editor.set_show_whitespaces_enabled(bool(show_whitespaces))
        self._editor.set_tab_size(max(1, int(tab_size)))
        self._editor.set_insert_spaces_on_tabs(bool(insert_spaces))
        self._editor.set_find_replace_enabled(True)
        self._editor.set_read_only_enabled(bool(read_only))

        self._language_name: str = ""
        if language:
            self.set_language(language)

        self._palette_is_dark: bool | None = None
        self._original_text: str = ""
        self._last_text: str = ""
        self._dirty: bool = False
        self._file_path: Path | None = None
        self._newline: str = "\n"
        self._bom: bool = False

        self.changed: Signal[[str]] = Signal()
        self.saved: Signal[[str]] = Signal()
        if on_change is not None:
            self.changed.connect(on_change)
        if on_save is not None:
            self.saved.connect(on_save)

        if text:
            self.set_text(text, mark_clean=True)

    @property
    def raw_editor(self) -> cte.TextEditor:
        """Direct access to the underlying ``imgui_color_text_edit.TextEditor``."""
        return self._editor

    @property
    def text(self) -> str:
        """Current full text content of the editor."""
        return self._editor.get_text()

    @text.setter
    def text(self, value: str) -> None:
        self.set_text(value, mark_clean=False)

    def set_text(self, value: str, *, mark_clean: bool = True) -> None:
        """Replace the editor text, optionally marking the buffer clean."""
        norm = str(value).replace("\r\n", "\n")
        self._editor.set_text(norm)
        self._last_text = norm
        if mark_clean:
            self._original_text = norm
            self._dirty = False
        else:
            self._dirty = norm != self._original_text

    @property
    def is_dirty(self) -> bool:
        """Return ``True`` if the current text differs from the last clean/saved snapshot."""
        return self._dirty

    def mark_clean(self) -> None:
        """Mark the current editor contents as clean (clears ``is_dirty``)."""
        cur = self._editor.get_text()
        self._original_text = cur
        self._last_text = cur
        self._dirty = False

    @property
    def read_only(self) -> bool:
        """Whether the editor is currently read-only."""
        return bool(self._editor.is_read_only_enabled())

    @read_only.setter
    def read_only(self, value: bool) -> None:
        self._editor.set_read_only_enabled(bool(value))

    @property
    def file_path(self) -> Path | None:
        """Path of the currently loaded or saved file, if any."""
        return self._file_path

    @property
    def language(self) -> str:
        """Name of the active syntax highlighting language."""
        return self._language_name

    def set_language(self, name: str) -> bool:
        """Set syntax highlighting language (e.g. 'Python', 'JSON', 'C++', 'C', 'C#', 'SQL', 'GLSL', 'Lua', 'Markdown')."""
        lang = cte.TextEditor.lookup_language(name) if name else None
        if lang is None and name and name.upper() == "TOML":
            lang = cte.TextEditor.lookup_language("Python")
        if lang is not None:
            self._editor.set_language(lang)
            self._language_name = name
            return True
        return False

    def load_file(self, path: str | Path, *, auto_language: bool = True) -> str:
        """Load a UTF-8 file into the editor, preserving its newline style and BOM."""
        p = Path(path)
        raw = p.read_bytes()
        self._bom = raw.startswith(b"\xef\xbb\xbf")
        decoded = raw.decode("utf-8-sig", errors="replace")
        self._newline = "\r\n" if "\r\n" in decoded else "\n"
        norm = decoded.replace("\r\n", "\n")
        self._file_path = p
        if auto_language:
            lang = _EXT_TO_LANG.get(p.suffix.lower())
            if lang:
                self.set_language(lang)
        self.set_text(norm, mark_clean=True)
        return norm

    def save_file(self, path: str | Path | None = None) -> Path:
        """Write current text to ``path`` (or the previously loaded ``file_path``)."""
        target = Path(path) if path is not None else self._file_path
        if target is None:
            raise ValueError("No target path specified for CodeEditor.save_file()")
        content = self._editor.get_text()
        out = content.replace("\n", self._newline).encode("utf-8")
        if self._bom:
            out = b"\xef\xbb\xbf" + out
        target.write_bytes(out)
        self._file_path = target
        self.mark_clean()
        self.saved.emit(content)
        return target

    def open_find_replace(self) -> None:
        """Open the built-in Find & Replace bar inside the editor."""
        self._editor.open_find_replace_window()

    def undo(self) -> None:
        """Undo the last edit if available."""
        if self._editor.can_undo():
            self._editor.undo()

    def redo(self) -> None:
        """Redo the last undone edit if available."""
        if self._editor.can_redo():
            self._editor.redo()

    @property
    def cursor_position(self) -> tuple[int, int]:
        """Return 1-based ``(line, column)`` of the primary cursor."""
        pos = self._editor.get_main_cursor_position()
        col = getattr(pos, "index", getattr(pos, "column", 0))
        return int(pos.line) + 1, int(col) + 1

    def _sync_palette(self, th: ThemePalette) -> None:
        if self._palette_is_dark != th.is_dark:
            self._palette_is_dark = th.is_dark
            if th.is_dark:
                self._editor.set_palette(cte.TextEditor.get_dark_palette())
            else:
                self._editor.set_palette(cte.TextEditor.get_light_palette())

    def _draw_line_highlight(self, th: ThemePalette) -> None:
        if not self.highlight_current_line or not imgui.is_item_visible():
            return
        cur = self._editor.get_main_cursor_position()
        line_pos = cte.TextEditor.DocPos(cur.line, 0)
        if not self._editor.is_doc_pos_visible(line_pos):
            return
        r_min = imgui.get_item_rect_min()
        r_max = imgui.get_item_rect_max()
        line_h = self._editor.get_line_height()
        if line_h <= 0.0:
            return
        y0 = self._editor.doc_pos2_screen_pos(line_pos).y
        y1 = y0 + line_h
        sb = imgui.get_style().scrollbar_size
        clip_top = r_min.y + 1.0
        clip_bottom = r_max.y - sb - 1.0
        if y1 <= clip_top or y0 >= clip_bottom:
            return
        y0 = max(clip_top, y0)
        y1 = min(clip_bottom, y1)
        x0 = r_min.x + max(0.0, self._editor.get_text_left_margin() - 4.0)
        x1 = r_max.x - sb - 2.0
        if x1 <= x0:
            return
        dl = imgui.get_window_draw_list()
        dl.add_rect_filled(ImVec2(x0, y0), ImVec2(x1, y1), imgui.get_color_u32(th.editor_line_fill))
        dl.add_line(ImVec2(x0, y0), ImVec2(x1, y0), imgui.get_color_u32(th.editor_line_edge), 1.0)
        dl.add_line(ImVec2(x0, y1), ImVec2(x1, y1), imgui.get_color_u32(th.editor_line_edge), 1.0)

    def render(
        self,
        *,
        width: float = -1.0,
        height: float = 0.0,
        theme: ThemePalette | None = None,
        lang: str | None = None,
    ) -> None:
        """Render the optional toolbar, syntax-highlighted editor surface, and current-line highlight."""
        th = current_theme(theme)
        lc = current_lang(lang)
        tr = _EDITOR_I18N.get(lc, _EDITOR_I18N["zh"])
        self._sync_palette(th)

        start_y = imgui.get_cursor_pos_y()
        if self.show_toolbar:
            with accent_button(th):
                if imgui.button(f"{tr['save']}###{self.id}_save"):
                    self.saved.emit(self._editor.get_text())
            imgui.same_line()
            imgui.begin_disabled(not self._editor.can_undo())
            if imgui.button(f"{tr['undo']}###{self.id}_undo"):
                self._editor.undo()
            imgui.end_disabled()
            imgui.same_line()
            imgui.begin_disabled(not self._editor.can_redo())
            if imgui.button(f"{tr['redo']}###{self.id}_redo"):
                self._editor.redo()
            imgui.end_disabled()
            imgui.same_line()
            if imgui.button(f"{tr['find']}###{self.id}_find"):
                self._editor.open_find_replace_window()
            imgui.same_line()
            if imgui.button(f"{tr['copy']}###{self.id}_copy"):
                copy_text(self._editor.get_text())

            ln, col = self.cursor_position
            meta = f"{self._language_name + '  |  ' if self._language_name else ''}{tr['ln']} {ln}, {tr['col']} {col}{'  *' if self._dirty else ''}"
            mw = imgui.calc_text_size(meta).x
            rx = imgui.get_window_width() - imgui.get_style().window_padding.x - mw
            if rx > imgui.get_cursor_pos_x() + 12.0:
                imgui.same_line(rx)
            else:
                imgui.same_line()
            imgui.text_colored(th.amber if self._dirty else th.text_muted, meta)

        used_toolbar_h = max(0.0, imgui.get_cursor_pos_y() - start_y) if self.show_toolbar else 0.0
        if height > 0.0:
            avail_h = max(40.0, height - used_toolbar_h)
        else:
            avail_h = max(100.0, imgui.get_content_region_avail().y)
        fonts = current_fonts()
        pushed_mono = bool(fonts is not None and fonts.push_mono())
        try:
            self._editor.render(self.id, ImVec2(width, avail_h))
            self._draw_line_highlight(th)
        finally:
            if pushed_mono:
                fonts.pop_mono()

        # Keyboard shortcuts when editor is focused
        io = imgui.get_io()
        if io.key_ctrl and imgui.is_item_focused():
            if imgui.is_key_pressed(imgui.Key.s, False):
                self.saved.emit(self._editor.get_text())
            elif imgui.is_key_pressed(imgui.Key.f, False):
                self._editor.open_find_replace_window()

        # Live change & dirty detection
        cur_text = self._editor.get_text()
        if cur_text != self._last_text:
            self._last_text = cur_text
            self._dirty = cur_text != self._original_text
            self.changed.emit(cur_text)
