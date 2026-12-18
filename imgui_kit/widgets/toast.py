"""Non-blocking stacked ToastManager notification overlay."""

from __future__ import annotations

from dataclasses import dataclass
import threading
import time
from typing import Literal

from imgui_bundle import ImVec2, imgui

from ..theme import ThemePalette, u32, with_alpha
from .base import current_theme

ToastTone = Literal["info", "ok", "warn", "err"]


@dataclass
class ToastItem:
    """Single toast notification payload managed by ``ToastManager``."""
    id: int
    message: str
    tone: ToastTone = "info"
    title: str = ""
    created_at: float = 0.0
    duration: float = 3.0


class ToastManager:
    """Thread-safe bottom-right stacked toast notifications with smooth fade-out."""

    def __init__(self, *, max_visible: int = 5, width: float = 320.0, margin: float = 16.0) -> None:
        self.max_visible = max(1, int(max_visible))
        self.width = float(width)
        self.margin = float(margin)
        self._lock = threading.Lock()
        self._items: list[ToastItem] = []
        self._next_id = 1

    @property
    def has_active(self) -> bool:
        """Return ``True`` if at least one toast notification is currently visible."""
        with self._lock:
            return bool(self._items)

    def show(
        self,
        message: str,
        tone: ToastTone = "info",
        *,
        duration: float = 3.0,
        title: str = "",
    ) -> int:
        """Enqueue a toast notification (safe from any thread)."""
        now = time.monotonic()
        with self._lock:
            tid = self._next_id
            self._next_id += 1
            self._items.append(
                ToastItem(
                    id=tid,
                    message=str(message),
                    tone=tone,
                    title=str(title),
                    created_at=now,
                    duration=max(0.8, float(duration)),
                )
            )
            if len(self._items) > self.max_visible * 2:
                self._items = self._items[-self.max_visible * 2 :]
            return tid

    def dismiss(self, toast_id: int) -> None:
        """Immediately dismiss the toast with ``toast_id``."""
        with self._lock:
            self._items = [t for t in self._items if t.id != toast_id]

    def clear(self) -> None:
        """Dismiss all active toast notifications."""
        with self._lock:
            self._items.clear()

    def _tone_color(self, tone: ToastTone, th: ThemePalette):
        if tone == "ok":
            return th.green
        if tone == "warn":
            return th.amber
        if tone == "err":
            return th.red
        return th.accent

    def render(self, *, theme: ThemePalette | None = None) -> None:
        """Render all active stacked toast notifications on the foreground draw list."""
        now = time.monotonic()
        with self._lock:
            self._items = [t for t in self._items if (now - t.created_at) < t.duration]
            visible = list(self._items[-self.max_visible :])
        if not visible:
            return

        th = current_theme(theme)
        vp = imgui.get_main_viewport()
        dl = imgui.get_foreground_draw_list()
        pad_x, pad_y = 14.0, 10.0
        gap = 8.0
        cur_bottom = vp.work_pos.y + vp.work_size.y - self.margin
        x1 = vp.work_pos.x + vp.work_size.x - self.margin
        x0 = x1 - self.width
        io = imgui.get_io()
        mx, my = io.mouse_pos.x, io.mouse_pos.y
        clicked_left = imgui.is_mouse_clicked(imgui.MouseButton_.left)
        dismiss_ids: list[int] = []

        for item in reversed(visible):
            remaining = item.duration - (now - item.created_at)
            alpha = 1.0 if remaining > 0.35 else max(0.0, remaining / 0.35)
            accent_col = self._tone_color(item.tone, th)

            wrap_w = self.width - pad_x * 2.0 - 8.0
            msg_sz = imgui.calc_text_size(item.message, wrap_width=wrap_w)
            title_h = (imgui.get_text_line_height() + 3.0) if item.title else 0.0
            box_h = max(40.0, pad_y * 2.0 + title_h + msg_sz.y)
            y1 = cur_bottom
            y0 = y1 - box_h
            cur_bottom = y0 - gap

            # Card background + border + left semantic accent bar
            dl.add_rect_filled(ImVec2(x0, y0), ImVec2(x1, y1), u32(with_alpha(th.card_bg, 0.96 * alpha)), 8.0)
            dl.add_rect(ImVec2(x0, y0), ImVec2(x1, y1), u32(with_alpha(th.border, alpha)), 8.0, 1.2)
            dl.add_rect_filled(ImVec2(x0 + 1.0, y0 + 4.0), ImVec2(x0 + 5.0, y1 - 4.0), u32(with_alpha(accent_col, alpha)), 2.0)

            tx = x0 + pad_x + 4.0
            ty = y0 + pad_y
            if item.title:
                dl.add_text(ImVec2(tx, ty), u32(with_alpha(accent_col, alpha)), item.title)
                ty += title_h
            dl.add_text(imgui.get_font(), imgui.get_font_size(), ImVec2(tx, ty), u32(with_alpha(th.text, alpha)), item.message, wrap_width=wrap_w)

            if clicked_left and x0 <= mx <= x1 and y0 <= my <= y1:
                dismiss_ids.append(item.id)

        for tid in dismiss_ids:
            self.dismiss(tid)
