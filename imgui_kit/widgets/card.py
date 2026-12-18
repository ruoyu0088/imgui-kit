"""Bordered Card / SectionPanel container supporting both callable and context-manager usage."""

from __future__ import annotations

from imgui_bundle import ImVec2, imgui

from ..theme import ThemePalette
from .base import Renderable, TextOrFn, current_theme, render_content, resolve_text


class Card:
    """Rounded bordered section card with title, optional header slot, and no stray scrollbars.

    Usage (declarative):
        Card("##cfg", "Settings", content=self._draw_cfg).render()

    Usage (context manager):
        with Card("##cfg", "Settings"):
            imgui.text("Inside card")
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
        if self._begin(theme=theme):
            render_content(self.content)
        imgui.end_child()
