"""Bordered Card and CollapsibleCard (accordion) containers."""

from __future__ import annotations

from typing import Callable

from imgui_bundle import ImVec2, imgui

from ..signals import Signal
from ..theme import ThemePalette, u32
from .base import Renderable, TextOrFn, current_theme, render_content, resolve_text


class Card:
    """Rounded bordered section card with title, optional header slot, and no stray scrollbars.

    Declarative usage:

    ```python
    Card("##cfg", "Settings", content=self._draw_cfg).render()
    ```

    Context-manager usage:

    ```python
    with Card("##cfg", "Settings"):
        imgui.text("Inside card")
    ```
    """

    def __init__(
        self,
        id: str,
        title: TextOrFn = "",
        content: Renderable | None = None,
        *,
        header_extra: Renderable | None = None,
        auto_height: bool = True,
        height: float = 0.0,
        width: float = 0.0,
        scrollable: bool = False,
        padding: tuple[float, float] | None = None,
        muted_title: bool = False,
    ) -> None:
        self.id = id
        self.title = title
        self.content = content
        self.header_extra = header_extra
        self.auto_height = bool(auto_height) and height == 0.0
        self.height = float(height)
        self.width = float(width)
        self.scrollable = bool(scrollable)
        self.padding = padding
        self.muted_title = bool(muted_title)
        self._entered_open = False
        self._pushed_pad = False

    def _begin(self, theme: ThemePalette | None = None) -> bool:
        th = current_theme(theme)
        cflags = imgui.ChildFlags_.borders
        if self.auto_height:
            cflags |= imgui.ChildFlags_.auto_resize_y
        wflags = (
            imgui.WindowFlags_.none
            if self.scrollable
            else (imgui.WindowFlags_.no_scrollbar | imgui.WindowFlags_.no_scroll_with_mouse)
        )
        self._pushed_pad = False
        if self.padding is not None:
            imgui.push_style_var(imgui.StyleVar_.window_padding, ImVec2(self.padding[0], self.padding[1]))
            self._pushed_pad = True
        opened = imgui.begin_child(self.id, ImVec2(self.width, self.height), cflags, wflags)
        if self._pushed_pad:
            imgui.pop_style_var()
            self._pushed_pad = False

        if opened:
            t = resolve_text(self.title) if self.title else ""
            if t or self.header_extra is not None:
                if t:
                    if self.header_extra is not None:
                        imgui.align_text_to_frame_padding()
                    if self.muted_title:
                        imgui.text_colored(th.text_muted, t)
                    else:
                        imgui.text_unformatted(t)
                if self.header_extra is not None:
                    if t:
                        imgui.same_line()
                    render_content(self.header_extra)
                imgui.separator()
        return opened

    def __enter__(self) -> bool:
        self._entered_open = self._begin()
        return self._entered_open

    def __exit__(self, exc_type, exc, tb) -> None:
        imgui.end_child()
        self._entered_open = False

    def render(self, *, theme: ThemePalette | None = None) -> None:
        """Render the bordered card container and its ``content``."""
        if self._begin(theme=theme):
            render_content(self.content)
        imgui.end_child()


class CollapsibleCard:
    """Bordered accordion card whose body expands/collapses on header click.

    Example:

    ```python
    with CollapsibleCard("##adv", "Advanced Options") as opened:
        if opened:
            imgui.text("Hidden when collapsed")
    ```
    """

    def __init__(
        self,
        id: str,
        title: TextOrFn,
        content: Renderable | None = None,
        *,
        expanded: bool = True,
        on_toggle: Callable[[bool], None] | None = None,
    ) -> None:
        self.id = id
        self.title = title
        self.content = content
        self._expanded = bool(expanded)
        self._body_open = False

        self.toggled: Signal[[bool]] = Signal()
        if on_toggle is not None:
            self.toggled.connect(on_toggle)

    @property
    def expanded(self) -> bool:
        """Whether the collapsible card body is currently expanded."""
        return self._expanded

    @expanded.setter
    def expanded(self, value: bool) -> None:
        b = bool(value)
        if b != self._expanded:
            self._expanded = b
            self.toggled.emit(b)

    def _begin(self, theme: ThemePalette | None = None) -> bool:
        th = current_theme(theme)
        cflags = imgui.ChildFlags_.borders | imgui.ChildFlags_.auto_resize_y
        wflags = imgui.WindowFlags_.no_scrollbar | imgui.WindowFlags_.no_scroll_with_mouse
        if not imgui.begin_child(self.id, ImVec2(0, 0), cflags, wflags):
            return False

        frame_h = imgui.get_frame_height()
        p0 = imgui.get_cursor_screen_pos()
        avail_w = max(40.0, imgui.get_content_region_avail().x)
        if imgui.invisible_button(f"{self.id}_hdr", ImVec2(avail_w, frame_h)):
            self.expanded = not self._expanded

        dl = imgui.get_window_draw_list()
        if imgui.is_item_hovered():
            dl.add_rect_filled(p0, ImVec2(p0.x + avail_w, p0.y + frame_h), u32(th.btn_neutral_hover), 4.0)

        # Crisp vector chevron (down when expanded, right when collapsed)
        cx = p0.x + 10.0
        cy = p0.y + frame_h * 0.5
        col = u32(th.text)
        if self._expanded:
            dl.add_polyline([ImVec2(cx - 4.0, cy - 2.0), ImVec2(cx, cy + 2.5), ImVec2(cx + 4.0, cy - 2.0)], col, 1.5, 0)
        else:
            dl.add_polyline([ImVec2(cx - 2.0, cy - 4.0), ImVec2(cx + 2.5, cy), ImVec2(cx - 2.0, cy + 4.0)], col, 1.5, 0)

        ty = p0.y + (frame_h - imgui.get_text_line_height()) * 0.5
        dl.add_text(ImVec2(p0.x + 22.0, ty), col, resolve_text(self.title))

        if self._expanded:
            imgui.separator()
            return True
        return False

    def __enter__(self) -> bool:
        self._body_open = self._begin()
        return self._body_open

    def __exit__(self, exc_type, exc, tb) -> None:
        imgui.end_child()
        self._body_open = False

    def render(self, *, theme: ThemePalette | None = None) -> None:
        """Render the accordion header and, if expanded, its ``content``."""
        if self._begin(theme=theme):
            render_content(self.content)
        imgui.end_child()
