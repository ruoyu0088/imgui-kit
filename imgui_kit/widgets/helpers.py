"""Reusable Dear ImGui low-level widget helpers shared across workspace apps."""

from __future__ import annotations

import csv
import io
import os
import subprocess
import sys
from collections.abc import Mapping, Sequence
from typing import Any, Callable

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


def inline_label_row(
    label: str,
    *,
    tooltip_text: str = "",
    label_frac: float = 0.28,
    min_label_w: float = 96.0,
    max_label_w: float = 160.0,
) -> float:
    """Render a compact single-row ``[Label | Widget]`` prefix and return remaining widget width.

    Falls back to stacked layout only when the container is very narrow (< 260 px).
    """
    avail = max(120.0, imgui.get_content_region_avail().x)
    if avail < 260.0:
        imgui.text(label)
        if tooltip_text or label:
            tooltip(tooltip_text or label)
        return avail

    label_w = max(min_label_w, min(max_label_w, avail * label_frac))
    start_x = imgui.get_cursor_pos_x()
    imgui.align_text_to_frame_padding()
    shown = trim_label(label, label_w - 8.0)
    imgui.text(shown)
    if imgui.is_item_hovered(imgui.HoveredFlags_.delay_short):
        full_tip = f"{label}\n{tooltip_text}" if (tooltip_text and shown != label) else (tooltip_text or (label if shown != label else ""))
        if full_tip:
            imgui.begin_tooltip()
            imgui.push_text_wrap_pos(360.0)
            imgui.text_unformatted(full_tip)
            imgui.pop_text_wrap_pos()
            imgui.end_tooltip()
    imgui.same_line()
    imgui.set_cursor_pos_x(start_x + label_w)
    return max(100.0, avail - label_w)


def rows_to_csv(rows: Sequence[Mapping[str, Any]]) -> str:
    """Serialize a sequence of dict-like rows into a CSV string."""
    if not rows:
        return ""
    fieldnames: list[str] = []
    for r in rows:
        if isinstance(r, Mapping):
            for k in r.keys():
                ks = str(k)
                if ks not in fieldnames:
                    fieldnames.append(ks)
    if not fieldnames:
        return ""
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=fieldnames, extrasaction="ignore")
    writer.writeheader()
    for r in rows:
        if isinstance(r, Mapping):
            writer.writerow({str(k): v for k, v in r.items()})
    return buf.getvalue()


def save_rows_csv(path: str, rows: Sequence[Mapping[str, Any]]) -> None:
    """Write a sequence of dict-like rows to ``path`` as UTF-8-SIG CSV (Excel CJK friendly)."""
    if not path or not rows:
        return
    if not path.lower().endswith(".csv"):
        path += ".csv"
    text = rows_to_csv(rows)
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        f.write(text)


def _pil_to_rgb_white_bg(im: Any) -> Any:
    import numpy as np
    from PIL import Image

    if im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info):
        rgba = im.convert("RGBA")
        bg = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
        return np.array(Image.alpha_composite(bg, rgba).convert("RGB"), dtype=np.uint8)
    return np.array(im.convert("RGB"), dtype=np.uint8)


def load_image_rgb(path: str) -> Any:
    """Load an image file as ``(H, W, 3)`` uint8 RGB numpy array, compositing transparency onto white."""
    if not path or not os.path.isfile(path):
        return None
    try:
        from PIL import Image
        with Image.open(path) as im:
            return _pil_to_rgb_white_bg(im)
    except Exception:
        return None


def grab_clipboard_rgb() -> Any:
    """Grab an image (or copied image file path) from the system clipboard as ``(H, W, 3)`` uint8 RGB."""
    try:
        from PIL import Image, ImageGrab

        grabbed = ImageGrab.grabclipboard()
        if isinstance(grabbed, Image.Image):
            return _pil_to_rgb_white_bg(grabbed)
        if isinstance(grabbed, list):
            for p in grabbed:
                if isinstance(p, str) and os.path.isfile(p):
                    img = load_image_rgb(p)
                    if img is not None:
                        return img
    except Exception:
        pass
    return None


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


def inline_label_row(
    label: str,
    *,
    tooltip_text: str = "",
    label_frac: float = 0.28,
    min_label_w: float = 96.0,
    max_label_w: float = 160.0,
) -> float:
    """Render a compact single-row ``[Label | Widget]`` prefix and return remaining widget width.

    Falls back to stacked layout only when the container is very narrow (< 260 px).
    """
    avail = max(120.0, imgui.get_content_region_avail().x)
    if avail < 260.0:
        imgui.text(label)
        if tooltip_text or label:
            tooltip(tooltip_text or label)
        return avail

    label_w = max(min_label_w, min(max_label_w, avail * label_frac))
    start_x = imgui.get_cursor_pos_x()
    imgui.align_text_to_frame_padding()
    shown = trim_label(label, label_w - 8.0)
    imgui.text(shown)
    if imgui.is_item_hovered(imgui.HoveredFlags_.delay_short):
        full_tip = f"{label}\n{tooltip_text}" if (tooltip_text and shown != label) else (tooltip_text or (label if shown != label else ""))
        if full_tip:
            imgui.begin_tooltip()
            imgui.push_text_wrap_pos(360.0)
            imgui.text_unformatted(full_tip)
            imgui.pop_text_wrap_pos()
            imgui.end_tooltip()
    imgui.same_line()
    imgui.set_cursor_pos_x(start_x + label_w)
    return max(100.0, avail - label_w)


def rows_to_csv(rows: Sequence[Mapping[str, Any]]) -> str:
    """Serialize a sequence of dict-like rows into a CSV string."""
    if not rows:
        return ""
    fieldnames: list[str] = []
    for r in rows:
        if isinstance(r, Mapping):
            for k in r.keys():
                ks = str(k)
                if ks not in fieldnames:
                    fieldnames.append(ks)
    if not fieldnames:
        return ""
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=fieldnames, extrasaction="ignore")
    writer.writeheader()
    for r in rows:
        if isinstance(r, Mapping):
            writer.writerow({str(k): v for k, v in r.items()})
    return buf.getvalue()


def save_rows_csv(path: str, rows: Sequence[Mapping[str, Any]]) -> None:
    """Write a sequence of dict-like rows to ``path`` as UTF-8-SIG CSV (Excel CJK friendly)."""
    if not path or not rows:
        return
    if not path.lower().endswith(".csv"):
        path += ".csv"
    text = rows_to_csv(rows)
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        f.write(text)


def _pil_to_rgb_white_bg(im: Any) -> Any:
    import numpy as np
    from PIL import Image

    if im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info):
        rgba = im.convert("RGBA")
        bg = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
        return np.array(Image.alpha_composite(bg, rgba).convert("RGB"), dtype=np.uint8)
    return np.array(im.convert("RGB"), dtype=np.uint8)


def load_image_rgb(path: str) -> Any:
    """Load an image file as ``(H, W, 3)`` uint8 RGB numpy array, compositing transparency onto white."""
    if not path or not os.path.isfile(path):
        return None
    try:
        from PIL import Image
        with Image.open(path) as im:
            return _pil_to_rgb_white_bg(im)
    except Exception:
        return None


def grab_clipboard_rgb() -> Any:
    """Grab an image (or copied image file path) from the system clipboard as ``(H, W, 3)`` uint8 RGB."""
    try:
        from PIL import Image, ImageGrab

        grabbed = ImageGrab.grabclipboard()
        if isinstance(grabbed, Image.Image):
            return _pil_to_rgb_white_bg(grabbed)
        if isinstance(grabbed, list):
            for p in grabbed:
                if isinstance(p, str) and os.path.isfile(p):
                    img = load_image_rgb(p)
                    if img is not None:
                        return img
    except Exception:
        pass
    return None


def _coerce_pil_rgb(arr: Any, bg_color: tuple[int, int, int] = (255, 255, 255)) -> Any:
    """Convert a uint8 numpy array (H×W, H×W×3, H×W×4) or PIL.Image to an RGB PIL.Image."""
    from PIL import Image

    if arr is None:
        return None
    if isinstance(arr, Image.Image):
        im = arr
    else:
        import numpy as np

        a = np.asarray(arr)
        if a.size == 0:
            return None
        if a.dtype != np.uint8:
            a = np.clip(a, 0, 255).astype(np.uint8)
        if a.ndim == 2:
            im = Image.fromarray(a, mode="L")
        elif a.ndim == 3 and a.shape[2] == 3:
            im = Image.fromarray(a, mode="RGB")
        elif a.ndim == 3 and a.shape[2] == 4:
            im = Image.fromarray(a, mode="RGBA")
        else:
            return None

    bg_rgb = (int(bg_color[0]) & 0xFF, int(bg_color[1]) & 0xFF, int(bg_color[2]) & 0xFF)
    if im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info):
        rgba = im.convert("RGBA")
        bg = Image.new("RGBA", rgba.size, (*bg_rgb, 255))
        return Image.alpha_composite(bg, rgba).convert("RGB")
    return im.convert("RGB")


def copy_image_to_clipboard(
    arr: Any,
    *,
    bg_color: tuple[int, int, int] = (255, 255, 255),
) -> bool:
    """Copy a numpy image array (grayscale, RGB, RGBA) or ``PIL.Image.Image`` to the system clipboard.

    RGBA images are alpha-composited onto ``bg_color`` (default white) so transparent pixels
    do not turn black when pasted into external apps. Returns ``True`` on success, ``False`` on failure.
    """
    try:
        rgb_im = _coerce_pil_rgb(arr, bg_color=bg_color)
        if rgb_im is None:
            return False
    except Exception:
        return False

    if sys.platform != "win32":
        return False

    try:
        import ctypes
        import time

        buf = io.BytesIO()
        rgb_im.save(buf, format="BMP")
        raw_bmp = buf.getvalue()
        if len(raw_bmp) <= 14:
            return False
        dib_data = raw_bmp[14:]

        CF_DIB = 8
        GMEM_MOVEABLE = 0x0002

        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32

        user32.OpenClipboard.argtypes = [ctypes.c_void_p]
        user32.OpenClipboard.restype = ctypes.c_int
        user32.EmptyClipboard.argtypes = []
        user32.EmptyClipboard.restype = ctypes.c_int
        user32.SetClipboardData.argtypes = [ctypes.c_uint, ctypes.c_void_p]
        user32.SetClipboardData.restype = ctypes.c_void_p
        user32.CloseClipboard.argtypes = []
        user32.CloseClipboard.restype = ctypes.c_int

        kernel32.GlobalAlloc.argtypes = [ctypes.c_uint, ctypes.c_size_t]
        kernel32.GlobalAlloc.restype = ctypes.c_void_p
        kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
        kernel32.GlobalLock.restype = ctypes.c_void_p
        kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
        kernel32.GlobalUnlock.restype = ctypes.c_int
        kernel32.GlobalFree.argtypes = [ctypes.c_void_p]
        kernel32.GlobalFree.restype = ctypes.c_void_p

        opened = False
        for _ in range(4):
            if user32.OpenClipboard(None):
                opened = True
                break
            time.sleep(0.01)
        if not opened:
            return False

        try:
            user32.EmptyClipboard()
            hglobal = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(dib_data))
            if not hglobal:
                return False
            ptr = kernel32.GlobalLock(hglobal)
            if not ptr:
                kernel32.GlobalFree(hglobal)
                return False
            try:
                ctypes.memmove(ptr, dib_data, len(dib_data))
            finally:
                kernel32.GlobalUnlock(hglobal)

            if not user32.SetClipboardData(CF_DIB, hglobal):
                kernel32.GlobalFree(hglobal)
                return False
            return True
        finally:
            user32.CloseClipboard()
    except Exception:
        return False


def _calc_exact_text_width(text: str) -> float:
    return float(imgui.calc_text_size(text, False).x)


def _trim_exact_width(text: str, max_w: float) -> str:
    if max_w <= 8.0 or _calc_exact_text_width(text) <= max_w:
        return text
    lo, hi = 1, len(text)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if _calc_exact_text_width(text[:mid] + "…") <= max_w:
            lo = mid
        else:
            hi = mid - 1
    return text[:lo] + "…"


def wrap_lines_to_width(
    lines: list[str],
    max_w: float,
    max_lines: int,
    *,
    wrap: bool = True,
) -> list[str]:
    """Soft-wrap or truncate ``lines`` to fit ``max_w`` pixels within ``max_lines`` visual lines.

    Uses ``imgui.calc_text_size(text, False)`` so literal ``##`` substrings are measured
    accurately without ImGui ID truncation. Appends ``…`` on the last line when truncated.
    """
    limit = max(1, int(max_lines))
    if not lines:
        return [""]
    if not wrap or max_w <= 24.0:
        out = [_trim_exact_width(ln, max_w) for ln in lines[:limit]]
        if len(lines) > limit and out and not out[-1].endswith("…"):
            out[-1] = _trim_exact_width(out[-1] + " …", max_w)
        return out or [""]

    out: list[str] = []
    for r_idx, raw_ln in enumerate(lines):
        if len(out) >= limit:
            break
        if not raw_ln:
            out.append("")
            continue
        rem = raw_ln
        while rem and len(out) < limit:
            has_more_after = r_idx < len(lines) - 1
            is_last_slot = len(out) == limit - 1
            if _calc_exact_text_width(rem) <= max_w:
                if is_last_slot and has_more_after:
                    out.append(_trim_exact_width(rem + " …", max_w))
                else:
                    out.append(rem)
                rem = ""
                break
            if is_last_slot:
                out.append(_trim_exact_width(rem, max_w))
                rem = ""
                break
            lo, hi = 1, len(rem)
            while lo < hi:
                mid = (lo + hi + 1) // 2
                if _calc_exact_text_width(rem[:mid]) <= max_w:
                    lo = mid
                else:
                    hi = mid - 1
            out.append(rem[:lo])
            rem = rem[lo:]
    return out or [""]


def wrapped_tooltip(
    text: str,
    *,
    max_width: float = 480.0,
    max_chars: int = 2000,
    theme: ThemePalette | None = None,
) -> None:
    """Render an auto-wrapping hover tooltip for long text with a muted truncation footer."""
    if not text:
        return
    eff_limit = 20000 if max_chars <= 0 else max(1, int(max_chars))
    truncated = len(text) > eff_limit
    shown = text[:eff_limit] if truncated else text

    imgui.begin_tooltip()
    try:
        imgui.push_text_wrap_pos(float(max_width))
        try:
            imgui.text_unformatted(shown)
        finally:
            imgui.pop_text_wrap_pos()
        if truncated:
            imgui.separator()
            remaining = len(text) - eff_limit
            footer = f"…… 共 {len(text)} 字，已显示前 {eff_limit} 字（剩余 {remaining} 字）"
            if theme is not None:
                imgui.text_colored(theme.text_muted, footer)
            else:
                imgui.text_disabled(footer)
    finally:
        imgui.end_tooltip()
