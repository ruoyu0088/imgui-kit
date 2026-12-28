"""FormGrid (two-column aligned property form), SearchInput, and ColorPickerButton."""

from __future__ import annotations

from typing import Callable

from imgui_bundle import ImVec2, imgui

from ..signals import Signal
from ..theme import ThemePalette, u32
from .base import BoolOrFn, Renderable, TextOrFn, current_lang, current_theme, render_content, resolve_bool, resolve_text
from .helpers import copy_text, tooltip as _tooltip

_FORM_I18N: dict[str, dict[str, str]] = {
    "zh": {"search": "搜索...", "copy": "复制", "copied": "点击复制"},
    "en": {"search": "Search...", "copy": "Copy", "copied": "Click to copy"},
    "ja": {"search": "検索...", "copy": "コピー", "copied": "クリックしてコピー"},
}


class FormGrid:
    """Two-column aligned property/form container (fixed label column + full-width control column).

    Example:

    ```python
    with FormGrid("##cfg_form", label_width=120) as form:
        form.section("General")
        form.kv("Workspace", "/path/to/ws", copyable=True)
        form.row("Timeout", lambda: imgui.input_int("##to", val))
    ```
    """

    def __init__(self, id: str, *, label_width: float = 120.0, borders: bool = False) -> None:
        self.id = id
        self.label_width = float(label_width)
        self.borders = bool(borders)
        self._opened = False

    def __enter__(self) -> "FormGrid":
        flags = imgui.TableFlags_.sizing_fixed_fit
        if self.borders:
            flags |= imgui.TableFlags_.borders_inner_h
        self._opened = bool(imgui.begin_table(self.id, 2, flags))
        if self._opened:
            imgui.table_setup_column("##lbl", imgui.TableColumnFlags_.width_fixed, self.label_width)
            imgui.table_setup_column("##val", imgui.TableColumnFlags_.width_stretch)
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        if self._opened:
            imgui.end_table()
            self._opened = False

    def section(self, title: TextOrFn, *, theme: ThemePalette | None = None) -> None:
        """Render a section heading row spanning both columns."""
        if not self._opened:
            return
        th = current_theme(theme)
        imgui.table_next_row()
        imgui.table_set_column_index(0)
        imgui.spacing()
        imgui.text_colored(th.accent, resolve_text(title))
        imgui.table_set_column_index(1)
        imgui.spacing()
        imgui.separator()

    def row(
        self,
        label: TextOrFn,
        control: Renderable,
        *,
        align_label: bool = True,
        tooltip: TextOrFn = "",
        tooltip_text: TextOrFn = "",
    ) -> None:
        """Render a labeled control row (left label column + full-width right widget/callable)."""
        if not self._opened:
            return
        th = current_theme()
        imgui.table_next_row()
        imgui.table_set_column_index(0)
        if align_label:
            imgui.align_text_to_frame_padding()
        imgui.text_colored(th.text_muted, resolve_text(label))
        tip = tooltip or tooltip_text
        if tip:
            _tooltip(resolve_text(tip))
        imgui.table_set_column_index(1)
        imgui.set_next_item_width(-1.0)
        render_content(control)

    def kv(self, label: TextOrFn, value: TextOrFn, *, copyable: bool = False, muted: bool = False, lang: str | None = None) -> bool:
        """Render a read-only key/value row (optionally click-to-copy). Returns True if copied."""
        if not self._opened:
            return False
        th = current_theme()
        tr = _FORM_I18N.get(current_lang(lang), _FORM_I18N["zh"])
        val_txt = resolve_text(value)
        copied = False
        imgui.table_next_row()
        imgui.table_set_column_index(0)
        imgui.text_colored(th.text_muted, resolve_text(label))
        imgui.table_set_column_index(1)
        if muted:
            imgui.text_colored(th.text_muted, val_txt)
        else:
            imgui.text_unformatted(val_txt)
        if copyable and val_txt:
            _tooltip(tr["copied"])
            if imgui.is_item_clicked():
                copy_text(val_txt)
                copied = True
        return copied


class SearchInput:
    """Compact search box with magnifying-glass icon, auto clear button, and Signals."""

    def __init__(
        self,
        id: str = "##search_input",
        *,
        hint: TextOrFn = "",
        value: str = "",
        ctrl_f_focus: bool = False,
        on_change: Callable[[str], None] | None = None,
        on_submit: Callable[[str], None] | None = None,
    ) -> None:
        self.id = id
        self.hint = hint
        self._value = str(value)
        self.ctrl_f_focus = bool(ctrl_f_focus)

        self.changed: Signal[[str]] = Signal()
        self.submitted: Signal[[str]] = Signal()
        if on_change is not None:
            self.changed.connect(on_change)
        if on_submit is not None:
            self.submitted.connect(on_submit)

    @property
    def value(self) -> str:
        """Current search query string."""
        return self._value

    @value.setter
    def value(self, text: str) -> None:
        s = str(text or "")
        if s != self._value:
            self._value = s
            self.changed.emit(s)

    def clear(self) -> None:
        """Clear the search input and emit ``changed('')`` if non-empty."""
        self.value = ""

    def render(self, *, width: float = -1.0, theme: ThemePalette | None = None, lang: str | None = None) -> bool:
        """Render the search box with magnifying-glass icon and auto clear button."""
        th = current_theme(theme)
        tr = _FORM_I18N.get(current_lang(lang), _FORM_I18N["zh"])
        frame_h = imgui.get_frame_height()
        clear_w = frame_h if self._value else 0.0
        sp_x = imgui.get_style().item_spacing.x

        if self.ctrl_f_focus and imgui.get_io().key_ctrl and imgui.is_key_pressed(imgui.Key.f, False):
            imgui.set_keyboard_focus_here()

        avail = width if width > 0.0 else imgui.get_content_region_avail().x
        inp_w = max(80.0, avail - (clear_w + sp_x if clear_w > 0.0 else 0.0))

        p0 = imgui.get_cursor_screen_pos()
        hint_txt = resolve_text(self.hint) if self.hint else tr["search"]
        # Leave small left padding for magnifying glass icon
        imgui.push_style_var(imgui.StyleVar_.frame_padding, ImVec2(24.0, imgui.get_style().frame_padding.y))
        imgui.set_next_item_width(inp_w)
        flags = imgui.InputTextFlags_.enter_returns_true
        submitted, new_val = imgui.input_text_with_hint(self.id, hint_txt, self._value, flags)
        imgui.pop_style_var()

        # Draw subtle magnifying glass on the left inside input frame
        dl = imgui.get_window_draw_list()
        cx = p0.x + 11.5
        cy = p0.y + frame_h * 0.5 - 0.5
        m_col = u32(th.text_muted)
        dl.add_circle(ImVec2(cx - 1.0, cy - 1.0), 3.8, m_col, 16, 1.3)
        dl.add_line(ImVec2(cx + 1.8, cy + 1.8), ImVec2(cx + 5.0, cy + 5.0), m_col, 1.4)

        changed = False
        if new_val != self._value:
            self._value = new_val
            self.changed.emit(new_val)
            changed = True
        if submitted:
            self.submitted.emit(self._value)

        if self._value:
            imgui.same_line()
            bp = imgui.get_cursor_screen_pos()
            if imgui.button(f"##clr_{self.id}", ImVec2(clear_w, frame_h)):
                self._value = ""
                self.changed.emit("")
                changed = True
            xc = bp.x + clear_w * 0.5
            yc = bp.y + frame_h * 0.5
            r = 3.8
            dl.add_line(ImVec2(xc - r, yc - r), ImVec2(xc + r, yc + r), u32(th.text), 1.4)
            dl.add_line(ImVec2(xc + r, yc - r), ImVec2(xc - r, yc + r), u32(th.text), 1.4)

        return changed


class ColorPickerButton:
    """Compact color swatch + hex label button opening an ImGui color picker popup."""

    def __init__(
        self,
        id: str,
        color: tuple[float, float, float, float] | str = "#3B82F6",
        *,
        label: TextOrFn = "",
        show_hex: bool = True,
        alpha: bool = False,
        disabled: BoolOrFn = False,
        on_change: Callable[[tuple[float, float, float, float]], None] | None = None,
    ) -> None:
        self.id = id
        self.label = label
        self.show_hex = bool(show_hex)
        self.alpha = bool(alpha)
        self.disabled = disabled
        self._rgba: tuple[float, float, float, float] = self._parse_color(color)

        self.changed: Signal[[tuple[float, float, float, float]]] = Signal()
        if on_change is not None:
            self.changed.connect(on_change)

    @staticmethod
    def _parse_color(c: tuple[float, float, float, float] | str) -> tuple[float, float, float, float]:
        if isinstance(c, str):
            s = c.strip().lstrip("#")
            if len(s) == 6:
                return int(s[0:2], 16) / 255.0, int(s[2:4], 16) / 255.0, int(s[4:6], 16) / 255.0, 1.0
            if len(s) == 8:
                return int(s[0:2], 16) / 255.0, int(s[2:4], 16) / 255.0, int(s[4:6], 16) / 255.0, int(s[6:8], 16) / 255.0
            return 0.23, 0.51, 0.96, 1.0
        return float(c[0]), float(c[1]), float(c[2]), float(c[3]) if len(c) > 3 else 1.0

    @property
    def rgba(self) -> tuple[float, float, float, float]:
        """Current color as a normalized ``(r, g, b, a)`` float tuple in ``0.0..1.0``."""
        return self._rgba

    @rgba.setter
    def rgba(self, val: tuple[float, float, float, float] | str) -> None:
        parsed = self._parse_color(val)
        if parsed != self._rgba:
            self._rgba = parsed
            self.changed.emit(parsed)

    @property
    def hex(self) -> str:
        """Current color formatted as ``#RRGGBB`` (or ``#RRGGBBAA`` when ``alpha=True``)."""
        r, g, b, a = [max(0, min(255, int(round(v * 255)))) for v in self._rgba]
        return f"#{r:02X}{g:02X}{b:02X}{a:02X}" if self.alpha else f"#{r:02X}{g:02X}{b:02X}"

    def render(self, *, theme: ThemePalette | None = None) -> bool:
        """Render the color swatch button, optional hex label, and picker popup."""
        th = current_theme(theme)
        lbl = resolve_text(self.label) if self.label else ""
        if lbl:
            imgui.align_text_to_frame_padding()
            imgui.text_unformatted(lbl)
            imgui.same_line()

        imgui.begin_disabled(resolve_bool(self.disabled))
        frame_h = imgui.get_frame_height()
        popup_id = f"{self.id}_picker"
        if imgui.color_button(self.id, imgui.ImVec4(*self._rgba), 0, ImVec2(frame_h * 1.2, frame_h)):
            imgui.open_popup(popup_id)
        if self.show_hex:
            imgui.same_line(0, 6.0)
            imgui.align_text_to_frame_padding()
            imgui.text_colored(th.text_muted, self.hex)
        imgui.end_disabled()

        changed = False
        if imgui.begin_popup(popup_id):
            if self.alpha:
                ch, new_c = imgui.color_picker4(f"##cp_{self.id}", list(self._rgba))
                if ch:
                    self._rgba = (float(new_c[0]), float(new_c[1]), float(new_c[2]), float(new_c[3]))
                    self.changed.emit(self._rgba)
                    changed = True
            else:
                ch, new_c = imgui.color_picker3(f"##cp_{self.id}", list(self._rgba[:3]))
                if ch:
                    self._rgba = (float(new_c[0]), float(new_c[1]), float(new_c[2]), 1.0)
                    self.changed.emit(self._rgba)
                    changed = True
            imgui.end_popup()
        return changed
