"""Composable TabControl widget with decoupled tab-strip and content rendering."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Literal

from imgui_bundle import imgui

from ..signals import Signal
from ..theme import ThemePalette, active_tab_text, colored_button, u32
from .base import BoolOrFn, Renderable, TextOrFn, current_theme, render_content, resolve_bool, resolve_text
from .helpers import tooltip

TabStyle = Literal["tabs", "pills", "underline"]


@dataclass
class TabItem:
    """Single tab definition for ``TabControl``."""

    key: str
    label: TextOrFn
    content: Renderable | None = None
    badge: TextOrFn = ""
    tooltip: TextOrFn = ""
    closable: bool = False
    disabled: BoolOrFn = False

    def display_label(self) -> str:
        """Return the resolved tab label concatenated with any resolved badge."""
        lbl = resolve_text(self.label)
        b = resolve_text(self.badge)
        return f"{lbl}{b}" if b else lbl


class TabControl:
    """Reusable tab control supporting decoupled tab-bar placement and Widget/callable content.

    Can be used in two modes:
    - **Decoupled**: call ``measure_tabs()`` / ``render_tabs("pills")`` in a titlebar or sidebar,
      and ``render_content()`` in the main body.
    - **Combined**: call ``render()`` to draw the tab bar directly above the content pane.
    """

    def __init__(
        self,
        id: str,
        tabs: list[TabItem] | None = None,
        *,
        active_key: str = "",
        on_change: Callable[[str], None] | None = None,
        on_close: Callable[[str], None] | None = None,
    ) -> None:
        self.id = id
        self._tabs: list[TabItem] = list(tabs or [])
        self._active_key: str = active_key or (self._tabs[0].key if self._tabs else "")
        self._pending_select: str | None = None

        self.changed: Signal[[str]] = Signal()
        self.closed: Signal[[str]] = Signal()
        if on_change is not None:
            self.changed.connect(on_change)
        if on_close is not None:
            self.closed.connect(on_close)

    @property
    def tabs(self) -> list[TabItem]:
        """List of registered ``TabItem`` objects."""
        return self._tabs

    @property
    def active_key(self) -> str:
        """Key of the currently active tab."""
        self._ensure_valid_active()
        return self._active_key

    def _ensure_valid_active(self) -> None:
        if not self._tabs:
            self._active_key = ""
            return
        if not any(t.key == self._active_key for t in self._tabs):
            self._active_key = self._tabs[0].key

    def select(self, key: str) -> None:
        """Programmatically select a tab by key."""
        if any(t.key == key for t in self._tabs):
            prev = self._active_key
            self._active_key = key
            self._pending_select = key
            if key != prev:
                self.changed.emit(key)

    def add_tab(self, tab: TabItem, *, select: bool = False) -> None:
        """Append a ``TabItem`` and optionally select it immediately."""
        self._tabs.append(tab)
        if select or not self._active_key:
            self.select(tab.key)

    def remove_tab(self, key: str) -> None:
        """Remove the tab with ``key`` and select an adjacent tab if it was active."""
        idx = next((i for i, t in enumerate(self._tabs) if t.key == key), -1)
        if idx < 0:
            return
        self._tabs.pop(idx)
        if self._active_key == key:
            if self._tabs:
                new_idx = min(idx, len(self._tabs) - 1)
                self._active_key = self._tabs[new_idx].key
                self._pending_select = self._active_key
                self.changed.emit(self._active_key)
            else:
                self._active_key = ""

    def active_tab(self) -> TabItem | None:
        """Return the currently active ``TabItem`` or ``None`` if empty."""
        self._ensure_valid_active()
        for t in self._tabs:
            if t.key == self._active_key:
                return t
        return None

    def measure_tabs(self, style: TabStyle = "pills", *, gap: float = 4.0) -> float:
        """Measure horizontal pixel width needed by ``render_tabs(style)``."""
        if not self._tabs:
            return 0.0
        st = imgui.get_style()
        pad_x = st.frame_padding.x * 2.0 + (12.0 if style == "pills" else 8.0)
        total = 0.0
        for i, tab in enumerate(self._tabs):
            w = imgui.calc_text_size(tab.display_label()).x + pad_x
            if tab.closable:
                w += 18.0
            total += max(56.0, w)
            if i > 0:
                total += gap
        return total

    def render_tabs(
        self,
        style: TabStyle = "pills",
        *,
        gap: float = 4.0,
        theme: ThemePalette | None = None,
    ) -> None:
        """Render only the tab strip (placeable in titlebars, toolbars, or headers)."""
        self._ensure_valid_active()
        if not self._tabs:
            return
        th = current_theme(theme)

        if style == "tabs":
            self._render_native_tab_bar(render_body_inline=False, theme=th)
            return

        frame_h = imgui.get_frame_height()
        st = imgui.get_style()
        pad_x = st.frame_padding.x * 2.0 + (12.0 if style == "pills" else 8.0)
        dl = imgui.get_window_draw_list()
        to_close: list[str] = []

        for idx, tab in enumerate(self._tabs):
            if idx > 0:
                imgui.same_line(0, gap)
            is_active = tab.key == self._active_key
            is_disabled = resolve_bool(tab.disabled)
            lbl = tab.display_label()
            btn_w = max(56.0, imgui.calc_text_size(lbl).x + pad_x + (18.0 if tab.closable else 0.0))

            imgui.begin_disabled(is_disabled)
            p0 = imgui.get_cursor_screen_pos()
            if style == "pills":
                if is_active:
                    bg, hov, act, fg = th.accent, th.accent_hover, th.accent_active, th.text_on_accent
                else:
                    bg, hov, act, fg = th.btn_neutral, th.btn_neutral_hover, th.btn_neutral_active, th.text
                with colored_button(bg, hov, act, fg):
                    clicked = imgui.button(f"{lbl}###{self.id}_pill_{tab.key}", imgui.ImVec2(btn_w, frame_h))
            else:  # underline
                transparent = imgui.ImVec4(0.0, 0.0, 0.0, 0.0)
                fg = th.text if is_active else th.text_muted
                imgui.push_style_var(imgui.StyleVar_.frame_border_size, 0.0)
                with colored_button(transparent, th.btn_neutral_hover, th.btn_neutral_active, fg):
                    clicked = imgui.button(f"{lbl}###{self.id}_ul_{tab.key}", imgui.ImVec2(btn_w, frame_h))
                imgui.pop_style_var()
                if is_active:
                    dl.add_line(
                        imgui.ImVec2(p0.x + 6.0, p0.y + frame_h - 1.5),
                        imgui.ImVec2(p0.x + btn_w - 6.0, p0.y + frame_h - 1.5),
                        u32(th.accent),
                        2.2,
                    )
            imgui.end_disabled()

            tip = resolve_text(tab.tooltip)
            if tip:
                tooltip(tip)

            if clicked and not is_active and not is_disabled:
                self._active_key = tab.key
                self._pending_select = tab.key
                self.changed.emit(tab.key)

            if tab.closable and imgui.is_item_hovered() and imgui.is_mouse_clicked(imgui.MouseButton_.middle):
                to_close.append(tab.key)

        for key in to_close:
            self.closed.emit(key)

    def render_content(self, *, bordered: bool = False, height: float = 0.0) -> None:
        """Render only the currently selected tab's content."""
        tab = self.active_tab()
        if tab is None:
            return
        if bordered or height != 0.0:
            flags = imgui.ChildFlags_.borders if bordered else imgui.ChildFlags_.none
            no_scroll = imgui.WindowFlags_.no_scrollbar | imgui.WindowFlags_.no_scroll_with_mouse
            if imgui.begin_child(f"{self.id}_content", imgui.ImVec2(0, height), flags, no_scroll):
                render_content(tab.content)
            imgui.end_child()
        else:
            render_content(tab.content)

    def _render_native_tab_bar(self, *, render_body_inline: bool, theme: ThemePalette) -> None:
        self._ensure_valid_active()
        to_close: list[str] = []
        if imgui.begin_tab_bar(f"{self.id}_bar"):
            for tab in self._tabs:
                flags = 0
                if self._pending_select == tab.key:
                    flags |= imgui.TabItemFlags_.set_selected
                    self._pending_select = None
                is_active = tab.key == self._active_key
                lbl = tab.display_label()
                is_disabled = resolve_bool(tab.disabled)
                imgui.begin_disabled(is_disabled)
                with active_tab_text(theme, is_active):
                    if tab.closable:
                        opened, still_open = imgui.begin_tab_item(
                            f"{lbl}###{self.id}_tab_{tab.key}", True, flags
                        )
                        if not still_open:
                            to_close.append(tab.key)
                    else:
                        opened, _ = imgui.begin_tab_item(
                            f"{lbl}###{self.id}_tab_{tab.key}", None, flags
                        )
                imgui.end_disabled()
                tip = resolve_text(tab.tooltip)
                if tip:
                    tooltip(tip)
                if opened:
                    if self._active_key != tab.key:
                        self._active_key = tab.key
                        self.changed.emit(tab.key)
                    if render_body_inline:
                        render_content(tab.content)
                    imgui.end_tab_item()
            imgui.end_tab_bar()

        for key in to_close:
            self.closed.emit(key)

    def render(
        self,
        *,
        tab_style: TabStyle = "tabs",
        height: float = 0.0,
        bordered: bool = True,
        use_child: bool = True,
        theme: ThemePalette | None = None,
    ) -> None:
        """Combined mode: render tab strip above content."""
        th = current_theme(theme)
        if use_child:
            child_flags = imgui.ChildFlags_.borders if bordered else imgui.ChildFlags_.none
            no_scroll = imgui.WindowFlags_.no_scrollbar | imgui.WindowFlags_.no_scroll_with_mouse
            if not imgui.begin_child(f"{self.id}_panel", imgui.ImVec2(0, height), child_flags, no_scroll):
                imgui.end_child()
                return

        if tab_style == "tabs":
            self._render_native_tab_bar(render_body_inline=True, theme=th)
        else:
            self.render_tabs(style=tab_style, theme=th)
            imgui.separator()
            self.render_content(bordered=False, height=0.0)

        if use_child:
            imgui.end_child()
