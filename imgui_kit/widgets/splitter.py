"""Draggable, collapsible horizontal/vertical SplitPane layout widget."""

from __future__ import annotations

from typing import Callable, Literal

from imgui_bundle import ImVec2, imgui

from ..signals import Signal
from .base import Renderable, render_content


class SplitPane:
    """Two-pane resizable split container with collapse support and Signals."""

    def __init__(
        self,
        id: str,
        first: Renderable,
        second: Renderable,
        *,
        orientation: Literal["horizontal", "vertical"] = "horizontal",
        size: float = 280.0,
        fixed_pane: Literal["first", "second"] = "first",
        min_size: float = 140.0,
        max_size: float = 640.0,
        min_other: float = 200.0,
        collapsed: bool = False,
        splitter_thickness: float = 6.0,
        bordered: bool = False,
        on_resize: Callable[[float], None] | None = None,
        on_collapsed_changed: Callable[[bool], None] | None = None,
    ) -> None:
        self.id = id
        self.first = first
        self.second = second
        self.orientation = orientation
        self._size = float(size)
        self.fixed_pane = fixed_pane
        self.min_size = float(min_size)
        self.max_size = float(max_size)
        self.min_other = float(min_other)
        self._collapsed = bool(collapsed)
        self.splitter_thickness = float(splitter_thickness)
        self.bordered = bool(bordered)

        self.resized: Signal[[float]] = Signal()
        self.collapsed_changed: Signal[[bool]] = Signal()
        if on_resize is not None:
            self.resized.connect(on_resize)
        if on_collapsed_changed is not None:
            self.collapsed_changed.connect(on_collapsed_changed)

    @property
    def pane_size(self) -> float:
        """Current pixel size of the fixed pane (clamped to ``min_size..max_size``)."""
        return self._size

    @pane_size.setter
    def pane_size(self, value: float) -> None:
        clamped = max(self.min_size, min(self.max_size, float(value)))
        if clamped != self._size:
            self._size = clamped
            self.resized.emit(clamped)

    @property
    def collapsed(self) -> bool:
        """Whether the fixed pane is currently collapsed."""
        return self._collapsed

    @collapsed.setter
    def collapsed(self, val: bool) -> None:
        b = bool(val)
        if b != self._collapsed:
            self._collapsed = b
            self.collapsed_changed.emit(b)

    def toggle_collapsed(self) -> None:
        """Toggle the collapsed state of the fixed pane."""
        self.collapsed = not self._collapsed

    def render(self, width: float = 0.0, height: float = 0.0) -> None:
        """Render both panes and the interactive drag splitter."""
        no_scroll = imgui.WindowFlags_.no_scrollbar | imgui.WindowFlags_.no_scroll_with_mouse
        cflags = imgui.ChildFlags_.borders if self.bordered else imgui.ChildFlags_.none

        if not imgui.begin_child(self.id, ImVec2(width, height), imgui.ChildFlags_.none, no_scroll):
            imgui.end_child()
            return

        avail = imgui.get_content_region_avail()
        sp = self.splitter_thickness

        if self.orientation == "horizontal":
            total = max(1.0, avail.x)
            if self._collapsed:
                target = self.second if self.fixed_pane == "first" else self.first
                if imgui.begin_child(f"{self.id}_only", ImVec2(avail.x, avail.y), cflags, no_scroll):
                    render_content(target)
                imgui.end_child()
                imgui.end_child()
                return

            max_allowed = max(self.min_size, min(self.max_size, total - self.min_other - sp))
            fixed_w = max(self.min_size, min(max_allowed, self._size))
            if self.fixed_pane == "first":
                w1, w2 = fixed_w, max(1.0, total - fixed_w - sp)
            else:
                w2, w1 = fixed_w, max(1.0, total - fixed_w - sp)

            if imgui.begin_child(f"{self.id}_p1", ImVec2(w1, avail.y), cflags, no_scroll):
                render_content(self.first)
            imgui.end_child()

            imgui.same_line(0, 0)
            imgui.invisible_button(f"{self.id}_split", ImVec2(sp, avail.y))
            if imgui.is_item_hovered() or imgui.is_item_active():
                imgui.set_mouse_cursor(imgui.MouseCursor_.resize_ew)
            if imgui.is_item_active():
                dx = imgui.get_io().mouse_delta.x
                if dx != 0.0:
                    delta = dx if self.fixed_pane == "first" else -dx
                    new_sz = max(self.min_size, min(max_allowed, fixed_w + delta))
                    if new_sz != self._size:
                        self._size = new_sz
                        self.resized.emit(new_sz)

            imgui.same_line(0, 0)
            if imgui.begin_child(f"{self.id}_p2", ImVec2(w2, avail.y), cflags, no_scroll):
                render_content(self.second)
            imgui.end_child()
        else:
            total = max(1.0, avail.y)
            if self._collapsed:
                target = self.second if self.fixed_pane == "first" else self.first
                if imgui.begin_child(f"{self.id}_only", ImVec2(avail.x, avail.y), cflags, no_scroll):
                    render_content(target)
                imgui.end_child()
                imgui.end_child()
                return

            spacing_y = imgui.get_style().item_spacing.y
            usable = max(1.0, total - sp - spacing_y * 2.0)
            max_allowed = max(self.min_size, min(self.max_size, usable - self.min_other))
            fixed_h = max(self.min_size, min(max_allowed, self._size))
            if self.fixed_pane == "first":
                h1, h2 = fixed_h, max(1.0, usable - fixed_h)
            else:
                h2, h1 = fixed_h, max(1.0, usable - fixed_h)

            if imgui.begin_child(f"{self.id}_p1", ImVec2(avail.x, h1), cflags, no_scroll):
                render_content(self.first)
            imgui.end_child()

            imgui.invisible_button(f"{self.id}_split", ImVec2(avail.x, sp))
            if imgui.is_item_hovered() or imgui.is_item_active():
                imgui.set_mouse_cursor(imgui.MouseCursor_.resize_ns)
            if imgui.is_item_active():
                dy = imgui.get_io().mouse_delta.y
                if dy != 0.0:
                    delta = dy if self.fixed_pane == "first" else -dy
                    new_sz = max(self.min_size, min(max_allowed, fixed_h + delta))
                    if new_sz != self._size:
                        self._size = new_sz
                        self.resized.emit(new_sz)

            if imgui.begin_child(f"{self.id}_p2", ImVec2(avail.x, h2), cflags, no_scroll):
                render_content(self.second)
            imgui.end_child()

        imgui.end_child()
