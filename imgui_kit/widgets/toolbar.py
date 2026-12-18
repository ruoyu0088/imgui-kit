"""Declarative Toolbar and crisp vector IconButton controls."""

from __future__ import annotations

from dataclasses import dataclass, field
import math
from typing import Callable, Literal, Union

from imgui_bundle import ImVec2, imgui

from ..signals import Signal
from ..theme import ThemePalette, accent_button, danger_button, u32, with_alpha
from .base import BoolOrFn, TextOrFn, current_theme, resolve_bool, resolve_text
from .helpers import tooltip

IconDrawFn = Callable[[imgui.ImDrawList, float, float, int], None]
ButtonVariant = Literal["default", "accent", "danger"]


# ---------------------------------------------------------------------------
# Built-in crisp ImDrawList vector icons (14x14 centered at cx, cy)
# ---------------------------------------------------------------------------
def _draw_folder(dl: imgui.ImDrawList, cx: float, cy: float, col: int) -> None:
    dl.add_polyline(
        [
            ImVec2(cx - 6.5, cy - 4.5),
            ImVec2(cx - 2.0, cy - 4.5),
            ImVec2(cx - 0.5, cy - 2.8),
            ImVec2(cx + 6.5, cy - 2.8),
            ImVec2(cx + 6.5, cy + 5.0),
            ImVec2(cx - 6.5, cy + 5.0),
        ],
        col,
        1.5,
        imgui.ImDrawFlags_.closed,
    )


def _draw_clock(dl: imgui.ImDrawList, cx: float, cy: float, col: int) -> None:
    dl.add_circle(ImVec2(cx, cy), 6.2, col, 20, 1.5)
    dl.add_line(ImVec2(cx, cy), ImVec2(cx, cy - 3.6), col, 1.5)
    dl.add_line(ImVec2(cx, cy), ImVec2(cx + 2.8, cy + 1.6), col, 1.5)


def _draw_layers(dl: imgui.ImDrawList, cx: float, cy: float, col: int) -> None:
    dl.add_polyline(
        [ImVec2(cx, cy - 6.0), ImVec2(cx + 6.5, cy - 2.3), ImVec2(cx, cy + 1.2), ImVec2(cx - 6.5, cy - 2.3)],
        col,
        1.4,
        imgui.ImDrawFlags_.closed,
    )
    dl.add_polyline([ImVec2(cx - 6.2, cy + 1.0), ImVec2(cx, cy + 4.2), ImVec2(cx + 6.2, cy + 1.0)], col, 1.4, 0)
    dl.add_polyline([ImVec2(cx - 6.2, cy + 3.8), ImVec2(cx, cy + 7.0), ImVec2(cx + 6.2, cy + 3.8)], col, 1.4, 0)


def _draw_refresh(dl: imgui.ImDrawList, cx: float, cy: float, col: int) -> None:
    r = 5.6
    dl.path_clear()
    dl.path_arc_to(ImVec2(cx, cy), r, -math.pi * 0.25, math.pi * 1.35, 18)
    dl.path_stroke(col, 1.55, 0)
    ax = cx + r * math.cos(-math.pi * 0.25)
    ay = cy + r * math.sin(-math.pi * 0.25)
    dl.add_polyline(
        [ImVec2(ax - 3.6, ay - 0.6), ImVec2(ax + 0.5, ay + 0.2), ImVec2(ax - 0.5, ay - 3.8)],
        col,
        1.5,
        0,
    )


def _draw_sidebar(dl: imgui.ImDrawList, cx: float, cy: float, col: int) -> None:
    rx0, ry0, rx1, ry1 = cx - 6.8, cy - 5.2, cx + 6.8, cy + 5.2
    sx = rx0 + 4.4
    dl.add_rect(ImVec2(rx0, ry0), ImVec2(rx1, ry1), col, 2.0, 1.4)
    dl.add_line(ImVec2(sx, ry0), ImVec2(sx, ry1), col, 1.3)


def _draw_console(dl: imgui.ImDrawList, cx: float, cy: float, col: int) -> None:
    rx0, ry0, rx1, ry1 = cx - 6.8, cy - 5.2, cx + 6.8, cy + 5.2
    sy = ry1 - 3.8
    dl.add_rect(ImVec2(rx0, ry0), ImVec2(rx1, ry1), col, 2.0, 1.4)
    dl.add_line(ImVec2(rx0, sy), ImVec2(rx1, sy), col, 1.3)


def _draw_settings(dl: imgui.ImDrawList, cx: float, cy: float, col: int) -> None:
    for dy, kx in ((-4.2, -2.5), (0.0, 2.5), (4.2, -1.0)):
        ly = cy + dy
        dl.add_line(ImVec2(cx - 6.2, ly), ImVec2(cx + 6.2, ly), col, 1.4)
        dl.add_circle_filled(ImVec2(cx + kx, ly), 2.0, col, 10)


def _draw_play(dl: imgui.ImDrawList, cx: float, cy: float, col: int) -> None:
    dl.add_triangle_filled(
        ImVec2(cx - 4.0, cy - 5.5),
        ImVec2(cx + 5.5, cy),
        ImVec2(cx - 4.0, cy + 5.5),
        col,
    )


def _draw_stop(dl: imgui.ImDrawList, cx: float, cy: float, col: int) -> None:
    dl.add_rect_filled(ImVec2(cx - 4.5, cy - 4.5), ImVec2(cx + 4.5, cy + 4.5), col, 1.5)


def _draw_plus(dl: imgui.ImDrawList, cx: float, cy: float, col: int) -> None:
    dl.add_line(ImVec2(cx - 5.5, cy), ImVec2(cx + 5.5, cy), col, 1.7)
    dl.add_line(ImVec2(cx, cy - 5.5), ImVec2(cx, cy + 5.5), col, 1.7)


def _draw_trash(dl: imgui.ImDrawList, cx: float, cy: float, col: int) -> None:
    dl.add_line(ImVec2(cx - 5.5, cy - 3.5), ImVec2(cx + 5.5, cy - 3.5), col, 1.4)
    dl.add_line(ImVec2(cx - 2.0, cy - 5.5), ImVec2(cx + 2.0, cy - 5.5), col, 1.4)
    dl.add_rect(ImVec2(cx - 4.2, cy - 3.5), ImVec2(cx + 4.2, cy + 5.5), col, 1.2, 1.4)
    dl.add_line(ImVec2(cx - 1.5, cy - 1.2), ImVec2(cx - 1.5, cy + 3.2), col, 1.2)
    dl.add_line(ImVec2(cx + 1.5, cy - 1.2), ImVec2(cx + 1.5, cy + 3.2), col, 1.2)


def _draw_copy(dl: imgui.ImDrawList, cx: float, cy: float, col: int) -> None:
    dl.add_rect(ImVec2(cx - 2.2, cy - 5.2), ImVec2(cx + 5.2, cy + 2.8), col, 1.5, 1.4)
    dl.add_polyline(
        [
            ImVec2(cx - 2.5, cy - 2.0),
            ImVec2(cx - 5.2, cy - 2.0),
            ImVec2(cx - 5.2, cy + 5.5),
            ImVec2(cx + 2.2, cy + 5.5),
            ImVec2(cx + 2.2, cy + 3.0),
        ],
        col,
        1.4,
        0,
    )


def _draw_search(dl: imgui.ImDrawList, cx: float, cy: float, col: int) -> None:
    dl.add_circle(ImVec2(cx - 1.4, cy - 1.4), 4.4, col, 18, 1.5)
    dl.add_line(ImVec2(cx + 1.8, cy + 1.8), ImVec2(cx + 5.8, cy + 5.8), col, 1.6)


def _draw_download(dl: imgui.ImDrawList, cx: float, cy: float, col: int) -> None:
    dl.add_line(ImVec2(cx, cy - 5.5), ImVec2(cx, cy + 2.2), col, 1.6)
    dl.add_polyline(
        [ImVec2(cx - 3.5, cy - 1.0), ImVec2(cx, cy + 2.6), ImVec2(cx + 3.5, cy - 1.0)],
        col,
        1.6,
        0,
    )
    dl.add_line(ImVec2(cx - 5.5, cy + 5.2), ImVec2(cx + 5.5, cy + 5.2), col, 1.6)


BUILTIN_ICONS: dict[str, IconDrawFn] = {
    "folder": _draw_folder,
    "clock": _draw_clock,
    "layers": _draw_layers,
    "refresh": _draw_refresh,
    "sidebar": _draw_sidebar,
    "console": _draw_console,
    "settings": _draw_settings,
    "play": _draw_play,
    "stop": _draw_stop,
    "plus": _draw_plus,
    "trash": _draw_trash,
    "copy": _draw_copy,
    "search": _draw_search,
    "download": _draw_download,
}


class IconButton:
    """Compact fixed-width vector icon button with Signal, active highlight, and optional popup."""

    def __init__(
        self,
        id: str,
        icon: str | IconDrawFn,
        on_click: Callable[[], None] | None = None,
        *,
        tooltip: TextOrFn = "",
        variant: ButtonVariant = "default",
        active: BoolOrFn = False,
        disabled: BoolOrFn = False,
        popup_renderer: Callable[[], None] | None = None,
        width: float = 0.0,
    ) -> None:
        self.id = id
        self.icon = icon
        self.tooltip_text = tooltip
        self.variant = variant
        self.active = active
        self.disabled = disabled
        self.popup_renderer = popup_renderer
        self.width = float(width)

        self.clicked: Signal[[]] = Signal()
        if on_click is not None:
            self.clicked.connect(on_click)

    def measure_width(self) -> float:
        """Return the horizontal pixel width of this icon button."""
        if self.width > 0.0:
            return self.width
        return max(32.0, imgui.get_frame_height() + 6.0)

    def render(self, *, theme: ThemePalette | None = None) -> bool:
        """Render the vector icon button, active highlight, tooltip, and optional popup menu."""
        th = current_theme(theme)
        frame_h = imgui.get_frame_height()
        btn_w = self.measure_width()
        is_disabled = resolve_bool(self.disabled)
        is_active = resolve_bool(self.active)
        bp = imgui.get_cursor_screen_pos()

        imgui.begin_disabled(is_disabled)
        if self.variant == "accent":
            with accent_button(th):
                hit = imgui.button(self.id, ImVec2(btn_w, frame_h))
        elif self.variant == "danger":
            with danger_button(th):
                hit = imgui.button(self.id, ImVec2(btn_w, frame_h))
        else:
            hit = imgui.button(self.id, ImVec2(btn_w, frame_h))
        imgui.end_disabled()

        tip = resolve_text(self.tooltip_text)
        if tip:
            tooltip(tip)

        dl = imgui.get_window_draw_list()
        cx = bp.x + btn_w * 0.5
        cy = bp.y + frame_h * 0.5

        if self.variant in ("accent", "danger"):
            stroke = u32(th.text_on_accent)
        elif is_disabled:
            stroke = u32(th.text_muted)
        elif is_active:
            stroke = u32(th.accent)
            dl.add_rect_filled(
                ImVec2(bp.x + 2.0, bp.y + 2.0),
                ImVec2(bp.x + btn_w - 2.0, bp.y + frame_h - 2.0),
                u32(with_alpha(th.accent, 0.16)),
                4.0,
            )
        else:
            stroke = u32(th.text)

        draw_fn = self.icon if callable(self.icon) else BUILTIN_ICONS.get(str(self.icon))
        if draw_fn is not None:
            draw_fn(dl, cx, cy, stroke)

        popup_id = f"{self.id}_popup"
        if hit:
            if self.popup_renderer is not None:
                imgui.open_popup(popup_id)
            self.clicked.emit()

        if self.popup_renderer is not None:
            imgui.set_next_window_pos(
                ImVec2(bp.x + btn_w, bp.y + frame_h + 4.0),
                imgui.Cond_.appearing,
                ImVec2(1.0, 0.0),
            )
            if imgui.begin_popup(popup_id):
                self.popup_renderer()
                imgui.end_popup()
        return hit


class ToolbarButton:
    """Standard labeled button for use inside a ``Toolbar``."""

    def __init__(
        self,
        id: str,
        label: TextOrFn,
        on_click: Callable[[], None] | None = None,
        *,
        variant: ButtonVariant = "default",
        tooltip: TextOrFn = "",
        disabled: BoolOrFn = False,
        width: float = 0.0,
    ) -> None:
        self.id = id
        self.label = label
        self.variant = variant
        self.tooltip_text = tooltip
        self.disabled = disabled
        self.width = float(width)

        self.clicked: Signal[[]] = Signal()
        if on_click is not None:
            self.clicked.connect(on_click)

    def measure_width(self) -> float:
        """Return the horizontal pixel width of this labeled toolbar button."""
        if self.width > 0.0:
            return self.width
        st = imgui.get_style()
        return imgui.calc_text_size(resolve_text(self.label)).x + st.frame_padding.x * 2.0

    def render(self, *, theme: ThemePalette | None = None) -> bool:
        """Render the labeled button and emit ``clicked`` when pressed."""
        th = current_theme(theme)
        lbl = f"{resolve_text(self.label)}###{self.id}"
        w = self.measure_width()
        h = imgui.get_frame_height()
        imgui.begin_disabled(resolve_bool(self.disabled))
        if self.variant == "accent":
            with accent_button(th):
                hit = imgui.button(lbl, ImVec2(w, h))
        elif self.variant == "danger":
            with danger_button(th):
                hit = imgui.button(lbl, ImVec2(w, h))
        else:
            hit = imgui.button(lbl, ImVec2(w, h))
        imgui.end_disabled()
        tip = resolve_text(self.tooltip_text)
        if tip:
            tooltip(tip)
        if hit:
            self.clicked.emit()
        return hit


class ToolbarCombo:
    """Fixed-width combo box for use inside a ``Toolbar`` (never shifts neighbor icons)."""

    def __init__(
        self,
        id: str,
        items: Callable[[], list[str]],
        selected_index: Callable[[], int],
        on_change: Callable[[int, str], None] | None = None,
        *,
        width: float = 165.0,
        tooltip: TextOrFn = "",
        disabled: BoolOrFn = False,
    ) -> None:
        self.id = id
        self.items_fn = items
        self.selected_index_fn = selected_index
        self.width = float(width)
        self.tooltip_text = tooltip
        self.disabled = disabled

        self.changed: Signal[[int, str]] = Signal()
        if on_change is not None:
            self.changed.connect(on_change)

    def measure_width(self) -> float:
        """Return the fixed horizontal pixel width of this combo box."""
        return self.width

    def render(self, *, theme: ThemePalette | None = None) -> None:
        """Render the fixed-width combo box and emit ``changed`` on selection change."""
        opts = self.items_fn() or [""]
        idx = max(0, min(len(opts) - 1, int(self.selected_index_fn())))
        imgui.begin_disabled(resolve_bool(self.disabled))
        imgui.set_next_item_width(self.width)
        changed, new_idx = imgui.combo(self.id, idx, opts)
        imgui.end_disabled()
        tip = resolve_text(self.tooltip_text)
        if tip:
            tooltip(tip)
        if changed and 0 <= new_idx < len(opts):
            self.changed.emit(new_idx, opts[new_idx])


ToolbarItem = Union[IconButton, ToolbarButton, ToolbarCombo, Literal["|"]]


class Toolbar:
    """Horizontal declarative toolbar with exact ``measure_width()`` for topbar/header slots."""

    def __init__(self, items: list[ToolbarItem], *, gap: float = 6.0) -> None:
        self.items: list[ToolbarItem] = list(items)
        self.gap = float(gap)

    def measure_width(self) -> float:
        """Return the exact total horizontal pixel width of all items and gaps."""
        if not self.items:
            return 0.0
        total = 0.0
        for i, item in enumerate(self.items):
            if i > 0:
                total += self.gap
            if item == "|":
                total += 6.0
            else:
                total += item.measure_width()
        return total

    def render(self, *, theme: ThemePalette | None = None) -> None:
        """Render all toolbar items horizontally in a single row."""
        th = current_theme(theme)
        cur_y = imgui.get_cursor_pos_y()
        frame_h = imgui.get_frame_height()
        dl = imgui.get_window_draw_list()

        for i, item in enumerate(self.items):
            if i > 0:
                imgui.same_line(0, self.gap)
                imgui.set_cursor_pos_y(cur_y)
            if item == "|":
                p0 = imgui.get_cursor_screen_pos()
                imgui.dummy(ImVec2(6.0, frame_h))
                dl.add_line(
                    ImVec2(p0.x + 3.0, p0.y + 4.0),
                    ImVec2(p0.x + 3.0, p0.y + frame_h - 4.0),
                    u32(th.border),
                    1.0,
                )
            else:
                item.render(theme=th)
