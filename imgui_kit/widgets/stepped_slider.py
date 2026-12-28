"""Ergonomic keyboard-friendly SteppedSlider widget (slider + direct input + [-]/[+] + arrow keys)."""

from __future__ import annotations

from typing import Callable

from imgui_bundle import ImVec2, imgui

from ..signals import Signal
from ..theme import ThemePalette
from .base import TextOrFn, current_theme, resolve_text
from .helpers import inline_label_row, tooltip as _tooltip


class SteppedSlider:
    """Ergonomic slider combining mouse drag, direct numeric entry, ``[-]``/``[+]`` buttons, and arrow keys.

    Arrow keys nudge the value when the slider or input box is hovered/focused (not actively typing):
    - ``Left`` / ``Down``: ``-step``
    - ``Right`` / ``Up``: ``+step``
    - Hold ``Shift``: ``10x`` step; hold ``Ctrl`` (float mode): ``0.1x`` step.
    """

    def __init__(
        self,
        id: str,
        label: TextOrFn = "",
        *,
        value: float = 0.5,
        min_val: float = 0.0,
        max_val: float = 1.0,
        step: float = 0.05,
        is_int: bool = False,
        fmt: str = "",
        tooltip: TextOrFn = "",
        tooltip_text: TextOrFn = "",
        inline_label: bool = True,
        on_change: Callable[[int | float], None] | None = None,
    ) -> None:
        self.id = id
        self.label = label
        self.min_val = float(min_val)
        self.max_val = float(max_val)
        self.step = float(max(1e-6, step))
        self.is_int = bool(is_int)
        self.fmt = fmt or ("%d" if is_int else "%.2f")
        self.tooltip_text = tooltip or tooltip_text
        self.inline_label = bool(inline_label)
        self._value: float = float(value)
        self.changed: Signal[[int | float]] = Signal()
        if on_change is not None:
            self.changed.connect(on_change)

    @property
    def value(self) -> int | float:
        return int(round(self._value)) if self.is_int else float(self._value)

    @value.setter
    def value(self, val: int | float) -> None:
        self.set_value(val, emit=False)

    def _clamp(self, v: float) -> float:
        v = max(self.min_val, min(self.max_val, float(v)))
        return float(int(round(v))) if self.is_int else v

    def set_value(self, val: int | float, *, emit: bool = False) -> None:
        clamped = self._clamp(float(val))
        diff = clamped != self._value
        self._value = clamped
        if emit and diff:
            self.changed.emit(self.value)

    def _handle_arrow_keys(self) -> bool:
        if not (imgui.is_item_focused() or imgui.is_item_hovered()):
            return False
        if imgui.is_item_active():
            return False
        io = imgui.get_io()
        delta = 0
        if imgui.is_key_pressed(imgui.Key.right_arrow) or imgui.is_key_pressed(imgui.Key.up_arrow):
            delta = 1
        elif imgui.is_key_pressed(imgui.Key.left_arrow) or imgui.is_key_pressed(imgui.Key.down_arrow):
            delta = -1
        if delta == 0:
            return False
        mult = 10.0 if io.key_shift else (0.1 if io.key_ctrl and not self.is_int else 1.0)
        eff = max(1.0, round(self.step * mult)) if self.is_int else (self.step * mult)
        nv = self._clamp(self._value + delta * eff)
        if nv != self._value:
            self._value = nv
            return True
        return False

    def render(self, *, theme: ThemePalette | None = None) -> bool:
        """Render the stepped slider and return ``True`` if its value changed this frame."""
        _ = current_theme(theme)
        changed = False
        lbl = resolve_text(self.label)
        tip = resolve_text(self.tooltip_text)

        imgui.push_id(self.id)
        try:
            if lbl and self.inline_label:
                avail = inline_label_row(lbl, tooltip_text=tip)
            else:
                if lbl:
                    imgui.text(lbl)
                    if tip:
                        _tooltip(tip)
                avail = max(120.0, imgui.get_content_region_avail().x)

            btn_w = 24.0
            input_w = 68.0
            spacing = imgui.get_style().item_spacing.x
            slider_w = max(72.0, avail - input_w - btn_w * 2.0 - spacing * 3.0)

            imgui.set_next_item_width(slider_w)
            if self.is_int:
                c, nv = imgui.slider_int("##sl", int(round(self._value)), int(self.min_val), int(self.max_val))
                if c:
                    self._value = self._clamp(float(nv))
                    changed = True
            else:
                c, nv = imgui.slider_float("##sl", float(self._value), self.min_val, self.max_val, self.fmt)
                if c:
                    self._value = self._clamp(float(nv))
                    changed = True
            changed |= self._handle_arrow_keys()
            if tip:
                _tooltip(tip)

            imgui.same_line()
            imgui.set_next_item_width(input_w)
            if self.is_int:
                c2, nv2 = imgui.input_int("##in", int(round(self._value)), 0, 0)
                if c2:
                    self._value = self._clamp(float(nv2))
                    changed = True
            else:
                c2, nv2 = imgui.input_float("##in", float(self._value), 0.0, 0.0, self.fmt)
                if c2:
                    self._value = self._clamp(float(nv2))
                    changed = True
            changed |= self._handle_arrow_keys()

            imgui.same_line()
            if imgui.button("-##dec", ImVec2(btn_w, 0.0)):
                mult = 10.0 if imgui.get_io().key_shift else 1.0
                self._value = self._clamp(self._value - self.step * mult)
                changed = True
            imgui.same_line()
            if imgui.button("+##inc", ImVec2(btn_w, 0.0)):
                mult = 10.0 if imgui.get_io().key_shift else 1.0
                self._value = self._clamp(self._value + self.step * mult)
                changed = True
        finally:
            imgui.pop_id()

        if changed:
            self.changed.emit(self.value)
        return changed
