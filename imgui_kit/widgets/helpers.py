"""Reusable Dear ImGui low-level widget helpers shared across workspace apps."""

from __future__ import annotations

import os
import subprocess
import sys
from typing import Callable

from imgui_bundle import imgui

from ..theme import ThemePalette, list_themes, normalize_lang, theme_display_name, u32


def trim_label(text: str, max_w: float) -> str:
    """Truncate ``text`` with an ellipsis so it fits within ``max_w`` pixels."""
    if max_w <= 4.0 or imgui.calc_text_size(text).x <= max_w:
        return text
    lo, hi = 1, len(text)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if imgui.calc_text_size(text[:mid] + "…").x <= max_w:
            lo = mid
        else:
            hi = mid - 1
    return text[:lo] + "…"


def center_next_modal(size: tuple[float, float] | None = None) -> None:
    """Center the next appearing popup/modal in the main viewport."""
    vp = imgui.get_main_viewport()
    imgui.set_next_window_pos(
        imgui.ImVec2(vp.work_pos.x + vp.work_size.x * 0.5, vp.work_pos.y + vp.work_size.y * 0.5),
        imgui.Cond_.appearing,
        imgui.ImVec2(0.5, 0.5),
    )
    if size is not None:
        imgui.set_next_window_size(imgui.ImVec2(float(size[0]), float(size[1])), imgui.Cond_.appearing)


def tooltip(text: str) -> None:
    """Show a wrapped tooltip if the previous item is hovered."""
    if text and imgui.is_item_hovered(imgui.HoveredFlags_.delay_short):
        imgui.begin_tooltip()
        imgui.push_text_wrap_pos(360.0)
        imgui.text_unformatted(text)
        imgui.pop_text_wrap_pos()
        imgui.end_tooltip()


def copy_text(text: str) -> None:
    """Copy ``text`` to the system clipboard via ImGui."""
    imgui.set_clipboard_text(text)


def open_in_explorer(path: str) -> None:
    """Open ``path`` in the platform file manager (Windows Explorer / Finder / xdg-open)."""
    if not path:
        return
    try:
        if sys.platform == "win32":
            os.startfile(path)
        elif sys.platform == "darwin":
            subprocess.Popen(["open", path])
        else:
            subprocess.Popen(["xdg-open", path])
    except Exception:
        pass


def int_stepper(
    label_id: str,
    value: int,
    min_val: int,
    max_val: int,
    step: int = 1,
    fast_step: int = 10,
    width: float = 110.0,
) -> tuple[bool, int]:
    """Keyboard-friendly integer stepper with Up/Down + Shift fast step + mouse wheel."""
    imgui.set_next_item_width(width)
    changed, new_val = imgui.input_int(label_id, int(value), step, fast_step)
    active = imgui.is_item_active()
    hovered = imgui.is_item_hovered()

    delta = 0
    if active or hovered:
        io = imgui.get_io()
        s = fast_step if io.key_shift else step
        if imgui.is_key_pressed(imgui.Key.up_arrow, True):
            delta += s
        elif imgui.is_key_pressed(imgui.Key.down_arrow, True):
            delta -= s
        elif hovered and not active and io.mouse_wheel != 0.0:
            delta += s if io.mouse_wheel > 0 else -s
        if delta != 0:
            new_val = int(new_val) + delta
            changed = True

    if delta != 0 or not active:
        clamped = max(int(min_val), min(int(max_val), int(new_val)))
    else:
        clamped = int(new_val)
    if clamped != int(value):
        changed = True

    if active and delta != 0:
        internal = getattr(imgui, "internal", None)
        if internal is not None:
            active_id = internal.get_active_id()
            if active_id:
                state = internal.get_input_text_state(active_id)
                if state is not None:
                    state.reload_user_buf_and_move_to_end()

    return changed, clamped


_THEME_GROUP_TITLES: dict[str, tuple[str, str]] = {
    "zh": ("暗色主题", "亮色主题"),
    "en": ("Dark Themes", "Light Themes"),
    "ja": ("ダークテーマ", "ライトテーマ"),
}


def render_theme_picker_popup(
    popup_id: str,
    current_theme: ThemePalette,
    on_select: Callable[[str], None],
    lang: str = "zh",
) -> None:
    """Render a sleek grouped popup with pixel-aligned color swatches for all registered themes."""
    if not imgui.begin_popup(popup_id):
        return

    lang_code = normalize_lang(lang)
    themes = list_themes()
    dark_themes = [t for t in themes if t.is_dark]
    light_themes = [t for t in themes if not t.is_dark]

    text_h = imgui.get_text_line_height()
    row_h = max(26.0, text_h + 10.0)
    dot_r = 5.0
    dot_x0 = 12.0
    dot_step = 13.0
    text_offset_x = dot_x0 + dot_step * 2.0 + dot_r + 12.0
    labels = {t.name: theme_display_name(t, lang_code) for t in themes}
    max_lbl_w = max((imgui.calc_text_size(lbl).x for lbl in labels.values()), default=180.0)
    row_w = max(220.0, text_offset_x + max_lbl_w + 30.0)

    def _draw_group(title: str, items: list[ThemePalette]) -> None:
        imgui.text_colored(current_theme.text_muted, title)
        imgui.separator()
        dl = imgui.get_window_draw_list()
        border_u32 = u32(current_theme.border)
        text_u32 = u32(current_theme.text)
        accent_u32 = u32(current_theme.accent)
        for t in items:
            selected = t.name == current_theme.name
            p0 = imgui.get_cursor_screen_pos()
            clicked = imgui.selectable(f"##thm_{t.name}", selected, 0, imgui.ImVec2(row_w, row_h))[0]

            cy = p0.y + row_h * 0.5
            for idx, col in enumerate((t.window_bg, t.card_bg, t.accent)):
                cx = p0.x + dot_x0 + idx * dot_step
                dl.add_circle_filled(imgui.ImVec2(cx, cy), dot_r, u32(col), 16)
                dl.add_circle(imgui.ImVec2(cx, cy), dot_r, border_u32, 16, 1.0)

            ty = p0.y + (row_h - text_h) * 0.5
            dl.add_text(imgui.ImVec2(p0.x + text_offset_x, ty), text_u32, labels[t.name])

            if selected:
                kx = p0.x + row_w - 16.0
                dl.add_line(imgui.ImVec2(kx - 4.0, cy), imgui.ImVec2(kx - 1.0, cy + 3.5), accent_u32, 1.8)
                dl.add_line(imgui.ImVec2(kx - 1.0, cy + 3.5), imgui.ImVec2(kx + 5.0, cy - 4.0), accent_u32, 1.8)

            if clicked and not selected:
                on_select(t.name)
                imgui.close_current_popup()

    dark_title, light_title = _THEME_GROUP_TITLES.get(lang_code, _THEME_GROUP_TITLES["zh"])
    _draw_group(dark_title, dark_themes)
    imgui.spacing()
    _draw_group(light_title, light_themes)
    imgui.end_popup()


def draw_editor_line_highlight(editor, theme: ThemePalette) -> None:
    """Draw a full-width translucent current-line band behind an imgui_color_text_edit.TextEditor."""
    try:
        cursor = editor.get_main_cursor_position()
        line_pos = editor.doc_pos2_screen_pos(cursor)
        line_h = editor.get_line_height()
        win_pos = imgui.get_window_pos()
        win_w = imgui.get_window_width()
        dl = imgui.get_window_draw_list()
        p0 = imgui.ImVec2(win_pos.x, line_pos.y)
        p1 = imgui.ImVec2(win_pos.x + win_w, line_pos.y + line_h)
        dl.add_rect_filled(p0, p1, u32(theme.editor_line_fill))
        dl.add_line(imgui.ImVec2(p0.x, p0.y), imgui.ImVec2(p1.x, p0.y), u32(theme.editor_line_edge), 1.0)
        dl.add_line(imgui.ImVec2(p0.x, p1.y), imgui.ImVec2(p1.x, p1.y), u32(theme.editor_line_edge), 1.0)
    except Exception:
        pass
