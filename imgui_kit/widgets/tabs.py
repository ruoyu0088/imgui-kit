"""Composable TabControl widget with decoupled tab-strip and content rendering."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Literal

from imgui_bundle import imgui

from ..signals import Signal
from ..theme import ThemePalette, active_tab_text, colored_button, u32, with_alpha
from .base import BoolOrFn, Renderable, TextOrFn, current_theme, render_content, resolve_bool, resolve_text
from .helpers import tooltip
from .toolbar import IconDrawFn, draw_builtin_icon

TabStyle = Literal["tabs", "pills", "underline", "icon_compact"]

_FKEYS: tuple[imgui.Key, ...] = (
    imgui.Key.f1,
    imgui.Key.f2,
    imgui.Key.f3,
    imgui.Key.f4,
    imgui.Key.f5,
    imgui.Key.f6,
    imgui.Key.f7,
    imgui.Key.f8,
    imgui.Key.f9,
    imgui.Key.f10,
    imgui.Key.f11,
    imgui.Key.f12,
)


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
    icon: str | IconDrawFn = ""
    short_label: TextOrFn = ""

    def display_label(self) -> str:
        """Return the resolved tab label concatenated with any resolved badge."""
        lbl = resolve_text(self.label)
        b = resolve_text(self.badge)
        return f"{lbl}{b}" if b else lbl

    def compact_label(self) -> str:
        """Return the short label used when expanded in ``icon_compact`` style."""
        return resolve_text(self.short_label) if self.short_label else self.display_label()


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
        group_every: int = 0,
        fkey_shortcuts: bool = False,
        on_change: Callable[[str], None] | None = None,
        on_close: Callable[[str], None] | None = None,
    ) -> None:
        self.id = id
        self._tabs: list[TabItem] = list(tabs or [])
        self._active_key: str = active_key or (self._tabs[0].key if self._tabs else "")
        self._pending_select: str | None = None
        self.group_every: int = max(0, int(group_every))
        self.fkey_shortcuts: bool = bool(fkey_shortcuts)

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

    def _compact_gap_before(self, idx: int, gap: float, group_every: int, group_gap: float) -> float:
        if idx <= 0:
            return 0.0
        if group_every > 0 and idx % group_every == 0:
            return group_gap
        return gap

    def _compact_tab_width(self, tab: TabItem, *, icon_btn_w: float = 32.0) -> float:
        if tab.key == self._active_key:
            lbl = tab.compact_label()
            return 26.0 + imgui.calc_text_size(lbl).x + 10.0
        return icon_btn_w

    def handle_fkey_shortcuts(self) -> bool:
        """Process ``F1``–``F12`` tab-switch shortcuts when ``fkey_shortcuts=True``."""
        if not self.fkey_shortcuts or not self._tabs:
            return False
        io = imgui.get_io()
        if io.want_text_input or io.key_ctrl or io.key_alt or io.key_shift:
            return False
        if imgui.is_popup_open("", imgui.PopupFlags_.any_popup_id):
            return False
        for idx, tab in enumerate(self._tabs[: len(_FKEYS)]):
            if imgui.is_key_pressed(_FKEYS[idx], False) and not resolve_bool(tab.disabled):
                self.select(tab.key)
                return True
        return False

    def measure_tabs(
        self,
        style: TabStyle = "pills",
        *,
        gap: float = 4.0,
        group_every: int | None = None,
        group_gap: float = 14.0,
    ) -> float:
        """Measure horizontal pixel width needed by ``render_tabs(style)``."""
        if not self._tabs:
            return 0.0
        eff_group = self.group_every if group_every is None else max(0, int(group_every))
        if style == "icon_compact":
            total = sum(self._compact_tab_width(t) for t in self._tabs)
            gaps = sum(self._compact_gap_before(i, gap, eff_group, group_gap) for i in range(1, len(self._tabs)))
            return total + gaps
        st = imgui.get_style()
        pad_x = st.frame_padding.x * 2.0 + (12.0 if style == "pills" else 8.0)
        total = 0.0
        for i, tab in enumerate(self._tabs):
            w = imgui.calc_text_size(tab.display_label()).x + pad_x
            if tab.closable:
                w += 18.0
            total += max(56.0, w)
            if i > 0:
                total += self._compact_gap_before(i, gap, eff_group, group_gap)
        return total

    def measure_width(
        self,
        style: TabStyle = "icon_compact",
        *,
        gap: float = 4.0,
        group_every: int | None = None,
        group_gap: float = 14.0,
    ) -> float:
        """Convenience alias for ``measure_tabs(style, ...)`` (ideal for titlebar slots)."""
        return self.measure_tabs(style, gap=gap, group_every=group_every, group_gap=group_gap)

    def render_tabs(
        self,
        style: TabStyle = "pills",
        *,
        gap: float = 4.0,
        group_every: int | None = None,
        group_gap: float = 14.0,
        height: float = 0.0,
        theme: ThemePalette | None = None,
    ) -> None:
        """Render only the tab strip (placeable in titlebars, toolbars, or headers)."""
        self._ensure_valid_active()
        if not self._tabs:
            return
        th = current_theme(theme)
        self.handle_fkey_shortcuts()

        if style == "tabs":
            self._render_native_tab_bar(render_body_inline=False, theme=th)
            return

        eff_group = self.group_every if group_every is None else max(0, int(group_every))

        if style == "icon_compact":
            btn_h = height if height > 0.0 else max(26.0, imgui.get_frame_height())
            dl = imgui.get_window_draw_list()
            to_close: list[str] = []
            for idx, tab in enumerate(self._tabs):
                if idx > 0:
                    g = self._compact_gap_before(idx, gap, eff_group, group_gap)
                    imgui.same_line(0.0, g)
                is_active = tab.key == self._active_key
                is_disabled = resolve_bool(tab.disabled)
                w = self._compact_tab_width(tab)
                p0 = imgui.get_cursor_screen_pos()
                p1 = imgui.ImVec2(p0.x + w, p0.y + btn_h)

                if idx > 0 and eff_group > 0 and idx % eff_group == 0:
                    gx = p0.x - group_gap * 0.5
                    dl.add_line(
                        imgui.ImVec2(gx, p0.y + 6.0),
                        imgui.ImVec2(gx, p1.y - 6.0),
                        u32(with_alpha(th.text_muted, 0.28)),
                        1.0,
                    )

                imgui.begin_disabled(is_disabled)
                clicked = imgui.invisible_button(f"##{self.id}_ic_{tab.key}", imgui.ImVec2(w, btn_h))
                imgui.end_disabled()
                hovered = imgui.is_item_hovered(imgui.HoveredFlags_.allow_when_disabled)

                if is_active:
                    bg = with_alpha(th.accent, 0.24 if th.is_dark else 0.16)
                    dl.add_rect_filled(p0, p1, u32(bg), 6.0)
                    dl.add_rect(p0, p1, u32(with_alpha(th.accent, 0.55)), 6.0, 1.0)
                    fg = u32(th.accent)
                elif hovered and not is_disabled:
                    dl.add_rect_filled(p0, p1, u32(with_alpha(th.text, 0.09)), 6.0)
                    fg = u32(th.text)
                else:
                    fg = u32(with_alpha(th.text_muted, 0.50 if is_disabled else 1.0))

                cy = p0.y + btn_h * 0.5
                icon_ref = tab.icon if tab.icon else tab.key
                if is_active:
                    lbl = tab.compact_label()
                    if not draw_builtin_icon(dl, icon_ref, p0.x + 14.0, cy, fg):
                        dl.add_circle_filled(imgui.ImVec2(p0.x + 14.0, cy), 3.0, fg, 8)
                    ty = p0.y + (btn_h - imgui.get_text_line_height()) * 0.5
                    dl.add_text(imgui.ImVec2(p0.x + 25.0, ty), u32(th.text), lbl)
                else:
                    if not draw_builtin_icon(dl, icon_ref, p0.x + w * 0.5, cy, fg):
                        ch = (tab.compact_label()[:1] or tab.key[:1]).upper()
                        csz = imgui.calc_text_size(ch)
                        dl.add_text(imgui.ImVec2(p0.x + (w - csz.x) * 0.5, p0.y + (btn_h - csz.y) * 0.5), fg, ch)

                if hovered:
                    name = tab.compact_label()
                    desc = resolve_text(tab.tooltip)
                    fkey = f"F{idx + 1}" if (self.fkey_shortcuts and idx < 12) else ""
                    hdr = f"{name} ({fkey})" if fkey else name
                    tip_txt = f"{hdr}\n{desc}" if desc else hdr
                    imgui.set_tooltip(tip_txt)

                if clicked and not is_active and not is_disabled:
                    self.select(tab.key)
                if tab.closable and hovered and imgui.is_mouse_clicked(imgui.MouseButton_.middle):
                    to_close.append(tab.key)

            for key in to_close:
                self.closed.emit(key)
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
