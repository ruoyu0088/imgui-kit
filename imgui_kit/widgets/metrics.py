"""Zero-dependency vector Sparkline and dashboard MetricCard widgets."""

from __future__ import annotations

from typing import Literal, Sequence

from imgui_bundle import ImVec2, imgui

from ..theme import ThemePalette, u32, with_alpha
from .base import TextOrFn, current_theme, resolve_text
from .helpers import tooltip

MetricTone = Literal["accent", "ok", "warn", "err", "muted"]


def _metric_color(tone: MetricTone, th: ThemePalette):
    if tone == "ok":
        return th.green
    if tone == "warn":
        return th.amber
    if tone == "err":
        return th.red
    if tone == "muted":
        return th.text_muted
    return th.accent


class Sparkline:
    """Smooth zero-dependency vector line + translucent area chart drawn via ImDrawList."""

    def __init__(
        self,
        id: str = "##sparkline",
        *,
        tone: MetricTone = "accent",
        fill_area: bool = True,
        min_value: float | None = None,
        max_value: float | None = None,
        unit: str = "",
    ) -> None:
        self.id = id
        self.tone: MetricTone = tone
        self.fill_area = bool(fill_area)
        self.min_value = min_value
        self.max_value = max_value
        self.unit = unit

    def render(
        self,
        values: Sequence[float],
        *,
        width: float = -1.0,
        height: float = 44.0,
        theme: ThemePalette | None = None,
    ) -> None:
        """Render the vector sparkline polyline, translucent area fill, and hover tooltip."""
        th = current_theme(theme)
        avail_w = imgui.get_content_region_avail().x if width <= 0.0 else float(width)
        w = max(40.0, avail_w)
        h = max(20.0, float(height))
        p0 = imgui.get_cursor_screen_pos()
        p1 = ImVec2(p0.x + w, p0.y + h)
        imgui.invisible_button(self.id, ImVec2(w, h))

        dl = imgui.get_window_draw_list()
        dl.add_rect_filled(p0, p1, u32(th.stats_bg), 5.0)
        dl.add_rect(p0, p1, u32(with_alpha(th.border, 0.7)), 5.0, 1.0)

        n = len(values)
        if n < 2:
            return

        lo = float(self.min_value) if self.min_value is not None else float(min(values))
        hi = float(self.max_value) if self.max_value is not None else float(max(values))
        span = max(1e-6, hi - lo)

        pad_x, pad_y = 4.0, 5.0
        inner_w = max(1.0, w - pad_x * 2.0)
        inner_h = max(1.0, h - pad_y * 2.0)
        col = _metric_color(self.tone, th)

        pts: list[ImVec2] = []
        for i, v in enumerate(values):
            t = i / (n - 1)
            norm = max(0.0, min(1.0, (float(v) - lo) / span))
            x = p0.x + pad_x + t * inner_w
            y = p1.y - pad_y - norm * inner_h
            pts.append(ImVec2(x, y))

        if self.fill_area:
            fill_u32 = u32(with_alpha(col, 0.22))
            base_y = p1.y - pad_y
            for i in range(n - 1):
                a, b = pts[i], pts[i + 1]
                dl.add_quad_filled(a, b, ImVec2(b.x, base_y), ImVec2(a.x, base_y), fill_u32)

        dl.add_polyline(pts, u32(col), 1.8, 0)
        # Highlight latest point
        dl.add_circle_filled(pts[-1], 2.8, u32(col), 12)

        if imgui.is_item_hovered():
            mx = imgui.get_io().mouse_pos.x
            idx = max(0, min(n - 1, int(round(((mx - (p0.x + pad_x)) / inner_w) * (n - 1)))))
            hp = pts[idx]
            dl.add_line(ImVec2(hp.x, p0.y + 2.0), ImVec2(hp.x, p1.y - 2.0), u32(with_alpha(th.text_muted, 0.5)), 1.0)
            dl.add_circle_filled(hp, 3.2, u32(th.text), 12)
            u = f" {self.unit}" if self.unit else ""
            tooltip(f"{values[idx]:.2f}{u}  (min {lo:.1f} / max {hi:.1f})")


class MetricCard:
    """Dashboard KPI card showing title, primary value, optional trend delta, and Sparkline."""

    def __init__(
        self,
        id: str,
        title: TextOrFn,
        *,
        tone: MetricTone = "accent",
        unit: str = "",
        sparkline_height: float = 42.0,
    ) -> None:
        self.id = id
        self.title = title
        self.tone: MetricTone = tone
        self.unit = unit
        self.sparkline_height = float(sparkline_height)
        self._spark = Sparkline(f"{id}_spark", tone=tone, unit=unit)

    def render(
        self,
        value: TextOrFn,
        *,
        delta: str = "",
        delta_tone: MetricTone | None = None,
        history: Sequence[float] | None = None,
        width: float = 0.0,
        theme: ThemePalette | None = None,
    ) -> None:
        """Render the KPI metric card with value, optional trend delta, and sparkline."""
        th = current_theme(theme)
        self._spark.tone = self.tone
        cflags = imgui.ChildFlags_.borders | imgui.ChildFlags_.auto_resize_y
        wflags = imgui.WindowFlags_.no_scrollbar | imgui.WindowFlags_.no_scroll_with_mouse
        if imgui.begin_child(self.id, ImVec2(width, 0.0), cflags, wflags):
            imgui.text_colored(th.text_muted, resolve_text(self.title))
            val_txt = resolve_text(value)
            if self.unit:
                val_txt = f"{val_txt} {self.unit}"
            col = _metric_color(self.tone, th)
            imgui.text_colored(col, val_txt)
            if delta:
                imgui.same_line(0, 10.0)
                dt = delta_tone or ("ok" if delta.startswith("+") else ("err" if delta.startswith("-") else "muted"))
                imgui.text_colored(_metric_color(dt, th), delta)
            if history is not None:
                imgui.spacing()
                self._spark.render(history, height=self.sparkline_height, theme=th)
        imgui.end_child()
