"""Declarative Toolbar and crisp vector IconButton controls."""

from __future__ import annotations

from typing import Callable, Literal, Union

from imgui_bundle import ImVec2, imgui

from ..signals import Signal
from ..theme import ThemePalette, accent_button, danger_button, u32, with_alpha
from .base import BoolOrFn, TextOrFn, current_theme, resolve_bool, resolve_text
from .helpers import tooltip as _tooltip
from .icons import BUILTIN_ICONS, IconDrawFn, draw_builtin_icon

ButtonVariant = Literal["default", "accent", "danger"]


def icon_tool_button(
    btn_id: str,
    icon: str | IconDrawFn,
    theme: ThemePalette | None = None,
    *,
    active: bool = False,
    tone: str = "accent",
    disabled: bool = False,
    badge: str = "",
    label: str = "",
    tooltip_text: str = "",
    tooltip: str = "",
    height: float = 26.0,
) -> bool:
    """Render a compact vector-icon tool button with optional shortcut badge, expanded label, and disabled tooltip."""
    th = current_theme(theme)
    dl = imgui.get_window_draw_list()
    if label:
        w = 24.0 + imgui.calc_text_size(label).x + 8.0
    elif badge:
        w = 34.0
    else:
        w = 28.0

    p0 = imgui.get_cursor_screen_pos()
    p1 = ImVec2(p0.x + w, p0.y + height)

    if disabled:
        imgui.begin_disabled(True)
    clicked = imgui.invisible_button(btn_id, ImVec2(w, height))
    if disabled:
        imgui.end_disabled()

    hovered = imgui.is_item_hovered(imgui.HoveredFlags_.allow_when_disabled)
    accent_col = th.teal if tone == "teal" else th.accent

    if disabled:
        dl.add_rect_filled(p0, p1, u32(with_alpha(th.text, 0.03)), 5.0)
        fg = u32(with_alpha(th.text_muted, 0.45))
    elif active:
        bg = with_alpha(accent_col, 0.26 if th.is_dark else 0.18)
        dl.add_rect_filled(p0, p1, u32(bg), 5.0)
        dl.add_rect(p0, p1, u32(with_alpha(accent_col, 0.65)), 5.0, 1.1)
        fg = u32(accent_col)
    elif hovered:
        dl.add_rect_filled(p0, p1, u32(with_alpha(th.text, 0.10)), 5.0)
        fg = u32(th.text)
    else:
        dl.add_rect_filled(p0, p1, u32(with_alpha(th.text, 0.04)), 5.0)
        fg = u32(th.text_muted)

    cy = p0.y + height * 0.5
    if label:
        draw_builtin_icon(dl, icon, p0.x + 13.0, cy, fg)
        ty = p0.y + (height - imgui.get_text_line_height()) * 0.5
        txt_col = u32(th.text) if not disabled else fg
        dl.add_text(ImVec2(p0.x + 24.0, ty), txt_col, label)
    elif badge:
        draw_builtin_icon(dl, icon, p0.x + 12.0, cy, fg)
        fnt = imgui.get_font()
        dl.add_text(
            fnt,
            max(9.0, imgui.get_font_size() * 0.72),
            ImVec2(p0.x + 22.0, p0.y + height - 13.0),
            fg,
            badge,
        )
    else:
        draw_builtin_icon(dl, icon, p0.x + w * 0.5, cy, fg)

    tip = tooltip_text or tooltip
    if hovered and tip:
        imgui.set_tooltip(tip)
    return (not disabled) and clicked


def toolbar_separator(theme: ThemePalette | None = None, height: float = 20.0) -> None:
    """Draw a subtle vertical separator bar inside a horizontal icon toolbar."""
    th = current_theme(theme)
    imgui.same_line(0.0, 6.0)
    p = imgui.get_cursor_screen_pos()
    dl = imgui.get_window_draw_list()
    y0 = p.y + 3.0
    dl.add_line(ImVec2(p.x + 1.0, y0), ImVec2(p.x + 1.0, y0 + height), u32(with_alpha(th.text_muted, 0.30)), 1.0)
    imgui.dummy(ImVec2(3.0, height + 6.0))
    imgui.same_line(0.0, 6.0)


class IconButton:
    """Compact fixed-width vector icon button with Signal, active highlight, and optional popup."""

    def __init__(
        self,
        id: str,
        icon: str | IconDrawFn,
        on_click: Callable[[], None] | None = None,
        *,
        tooltip: TextOrFn = "",
        tooltip_text: TextOrFn = "",
        variant: ButtonVariant = "default",
        active: BoolOrFn = False,
        disabled: BoolOrFn = False,
        popup_renderer: Callable[[], None] | None = None,
        width: float = 0.0,
        badge: TextOrFn = "",
    ) -> None:
        self.id = id
        self.icon = icon
        self.tooltip_text = tooltip or tooltip_text
        self.variant = variant
        self.active = active
        self.disabled = disabled
        self.popup_renderer = popup_renderer
        self.width = float(width)
        self.badge = badge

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
        if tip and imgui.is_item_hovered(imgui.HoveredFlags_.allow_when_disabled):
            imgui.set_tooltip(tip)

        dl = imgui.get_window_draw_list()
        badge_txt = resolve_text(self.badge) if self.badge else ""
        cx = bp.x + (12.0 if badge_txt else btn_w * 0.5)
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

        draw_builtin_icon(dl, self.icon, cx, cy, stroke)
        if badge_txt:
            dl.add_text(
                imgui.get_font(),
                max(9.0, imgui.get_font_size() * 0.72),
                ImVec2(bp.x + btn_w - 12.0, bp.y + frame_h - 13.0),
                stroke,
                badge_txt,
            )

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
        tooltip_text: TextOrFn = "",
        disabled: BoolOrFn = False,
        width: float = 0.0,
    ) -> None:
        self.id = id
        self.label = label
        self.variant = variant
        self.tooltip_text = tooltip or tooltip_text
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
            _tooltip(tip)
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
        tooltip_text: TextOrFn = "",
        disabled: BoolOrFn = False,
    ) -> None:
        self.id = id
        self.items_fn = items
        self.selected_index_fn = selected_index
        self.width = float(width)
        self.tooltip_text = tooltip or tooltip_text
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
            _tooltip(tip)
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
