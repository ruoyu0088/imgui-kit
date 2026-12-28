"""StatusBadge (semantic dot pill) and StatusBar (footer bar with progress & right slots)."""

from __future__ import annotations

from typing import Callable, Literal, Union

from imgui_bundle import ImVec2, imgui

from ..theme import ThemePalette, u32, with_alpha
from .base import Renderable, TextOrFn, current_theme, render_content, resolve_text
from .helpers import tooltip as _tooltip

BadgeTone = Literal["muted", "info", "ok", "warn", "err"]
ToneOrFn = Union[BadgeTone, Callable[[], BadgeTone]]


def _resolve_tone(tone: ToneOrFn) -> BadgeTone:
    return tone() if callable(tone) else tone


def _tone_color(tone: BadgeTone, th: ThemePalette):
    if tone == "ok":
        return th.green
    if tone == "warn":
        return th.amber
    if tone == "err":
        return th.red
    if tone == "info":
        return th.accent
    return th.text_muted


class StatusBadge:
    """Compact semantic status pill (dot + label) that also works inside a ``Toolbar``."""

    def __init__(
        self,
        text: TextOrFn,
        tone: ToneOrFn = "muted",
        *,
        show_dot: bool = True,
        tooltip: TextOrFn = "",
        tooltip_text: TextOrFn = "",
    ) -> None:
        self.text = text
        self.tone = tone
        self.show_dot = bool(show_dot)
        self.tooltip_text = tooltip or tooltip_text

    def measure_width(self) -> float:
        """Return the horizontal pixel width needed to render this badge."""
        txt = resolve_text(self.text)
        dot_w = 14.0 if self.show_dot else 0.0
        return imgui.calc_text_size(txt).x + dot_w + 18.0

    def render(self, *, theme: ThemePalette | None = None) -> None:
        """Render the semantic status pill with optional colored indicator dot."""
        th = current_theme(theme)
        txt = resolve_text(self.text)
        tone = _resolve_tone(self.tone)
        col = _tone_color(tone, th)

        frame_h = imgui.get_frame_height()
        text_h = imgui.get_text_line_height()
        w = self.measure_width()
        p0 = imgui.get_cursor_screen_pos()
        imgui.dummy(ImVec2(w, frame_h))

        tip = resolve_text(self.tooltip_text) if self.tooltip_text else ""
        if tip:
            _tooltip(tip)

        dl = imgui.get_window_draw_list()
        dl.add_rect_filled(p0, ImVec2(p0.x + w, p0.y + frame_h), u32(with_alpha(col, 0.14)), 6.0)
        dl.add_rect(p0, ImVec2(p0.x + w, p0.y + frame_h), u32(with_alpha(col, 0.45)), 6.0, 1.0)

        tx = p0.x + 9.0
        if self.show_dot:
            cy = p0.y + frame_h * 0.5
            dl.add_circle_filled(ImVec2(tx + 3.5, cy), 3.5, u32(col), 12)
            tx += 14.0
        ty = p0.y + (frame_h - text_h) * 0.5
        dl.add_text(ImVec2(tx, ty), u32(col if tone != "muted" else th.text_muted), txt)


class StatusBar:
    """Compact footer status bar with left status text, optional progress bar, and right slots."""

    def __init__(
        self,
        id: str = "##status_bar",
        *,
        text: TextOrFn = "",
        tone: ToneOrFn = "muted",
        right_items: list[TextOrFn | Renderable] | None = None,
        progress: Callable[[], float | None] | None = None,
    ) -> None:
        self.id = id
        self.text = text
        self.tone = tone
        self.right_items: list[TextOrFn | Renderable] = list(right_items or [])
        self.progress = progress

    def measure_height(self) -> float:
        """Return the recommended vertical height in pixels for the status bar."""
        st = imgui.get_style()
        return imgui.get_text_line_height() + st.window_padding.y * 1.6 + 2.0

    def set_status(self, text: str, tone: BadgeTone = "muted") -> None:
        """Update the left-hand status message text and semantic tone."""
        self.text = text
        self.tone = tone

    def render(self, *, height: float = 0.0, theme: ThemePalette | None = None) -> None:
        """Render the footer status bar with left message, optional progress bar, and right slots."""
        th = current_theme(theme)
        h = height if height > 0.0 else self.measure_height()
        no_scroll = imgui.WindowFlags_.no_scrollbar | imgui.WindowFlags_.no_scroll_with_mouse

        imgui.push_style_color(imgui.Col_.child_bg, th.card_bg)
        if imgui.begin_child(self.id, ImVec2(0, h), imgui.ChildFlags_.borders, no_scroll):
            tone = _resolve_tone(self.tone)
            col = _tone_color(tone, th)
            txt = resolve_text(self.text) if self.text else ""
            imgui.text_colored(col if tone != "muted" else th.text, txt)

            # Measure right-side items
            prog_val = self.progress() if self.progress is not None else None
            prog_w = 130.0 if prog_val is not None else 0.0
            sp_x = imgui.get_style().item_spacing.x

            right_w = 0.0
            if prog_w > 0.0:
                right_w += prog_w
            resolved_right: list[tuple[bool, object, float]] = []
            for item in self.right_items:
                if hasattr(item, "render") and callable(item.render):
                    iw = float(item.measure_width()) if hasattr(item, "measure_width") else 80.0
                    resolved_right.append((True, item, iw))
                else:
                    s = resolve_text(item)  # type: ignore[arg-type]
                    iw = imgui.calc_text_size(s).x
                    resolved_right.append((False, s, iw))
                if right_w > 0.0:
                    right_w += sp_x + 8.0
                right_w += iw

            if right_w > 0.0:
                win_w = imgui.get_window_width()
                rx = win_w - imgui.get_style().window_padding.x - right_w
                if rx > imgui.get_cursor_pos_x() + 12.0:
                    imgui.same_line(rx)
                else:
                    imgui.same_line()

                first = True
                if prog_val is not None:
                    imgui.progress_bar(max(0.0, min(1.0, float(prog_val))), ImVec2(prog_w, imgui.get_text_line_height() + 2.0))
                    first = False
                for is_widget, obj, _iw in resolved_right:
                    if not first:
                        imgui.same_line(0, 4.0)
                        imgui.text_colored(th.text_muted, "|")
                        imgui.same_line(0, 4.0)
                    first = False
                    if is_widget:
                        render_content(obj)  # type: ignore[arg-type]
                    else:
                        imgui.text_colored(th.text_muted, str(obj))
        imgui.end_child()
        imgui.pop_style_color()
