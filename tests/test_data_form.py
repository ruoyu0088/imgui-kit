"""Unit tests for DataForm and FieldSpec."""

from __future__ import annotations

import datetime
import enum
import pathlib
import unittest
from dataclasses import dataclass
from typing import Literal

from imgui_bundle import ImVec2, ImVec4

from imgui_kit import DataForm, FieldSpec, Widget
from imgui_kit.widgets.data_form import (
    _color_to_vec4,
    _format_date_back,
    _format_datetime_back,
    _format_time_back,
    _parse_date,
    _parse_datetime,
    _parse_time,
    _repack_vec,
    _vec4_to_color,
)


class _RenderMode(enum.Enum):
    FAST = "fast"
    BALANCED = "balanced"
    ULTRA = "ultra"


@dataclass
class _SceneConfig:
    title: str = "Demo Scene"
    samples: int = 64
    exposure: float = 1.25
    enabled: bool = True
    mode: _RenderMode = _RenderMode.BALANCED
    quality: Literal["low", "med", "high"] = "high"
    offset_2d: tuple[float, float] = (10.0, 20.0)
    position_3d: tuple[float, float, float] = (1.0, 2.0, 3.0)
    screen_pt: ImVec2 = None  # type: ignore[assignment]
    bg_rgba: ImVec4 = None  # type: ignore[assignment]
    accent_hex: str = "#3B82F6"
    release_date: datetime.date = datetime.date(2026, 12, 18)
    start_time: datetime.time = datetime.time(9, 30, 0)
    updated_at: datetime.datetime = datetime.datetime(2026, 12, 18, 14, 15, 0)
    output_dir: pathlib.Path = pathlib.Path("C:/tmp/out")
    notes: str = "line 1\nline 2"

    def __post_init__(self) -> None:
        if self.screen_pt is None:
            self.screen_pt = ImVec2(640.0, 360.0)
        if self.bg_rgba is None:
            self.bg_rgba = ImVec4(0.1, 0.2, 0.3, 1.0)


class DataFormTests(unittest.TestCase):
    def test_dataclass_auto_inference_and_signals(self) -> None:
        cfg = _SceneConfig()
        events: list[tuple[str, object]] = []
        changed_count = [0]

        form = DataForm(
            "##scene_form",
            cfg,
            on_field_changed=lambda k, v: events.append((k, v)),
            on_changed=lambda _d: changed_count.__setitem__(0, changed_count[0] + 1),
        )
        self.assertIsInstance(form, Widget)
        self.assertEqual(form.get_editor_kind("title"), "text")
        self.assertEqual(form.get_editor_kind("samples"), "int")
        self.assertEqual(form.get_editor_kind("exposure"), "float")
        self.assertEqual(form.get_editor_kind("enabled"), "checkbox")
        self.assertEqual(form.get_editor_kind("mode"), "combo")
        self.assertEqual(form.get_editor_kind("quality"), "combo")
        self.assertEqual(form.get_editor_kind("offset_2d"), "vec2")
        self.assertEqual(form.get_editor_kind("position_3d"), "vec3")
        self.assertEqual(form.get_editor_kind("screen_pt"), "vec2")
        self.assertEqual(form.get_editor_kind("bg_rgba"), "color4")
        self.assertEqual(form.get_editor_kind("accent_hex"), "color")
        self.assertEqual(form.get_editor_kind("release_date"), "date_picker")
        self.assertEqual(form.get_editor_kind("start_time"), "time_input")
        self.assertEqual(form.get_editor_kind("updated_at"), "datetime")
        self.assertEqual(form.get_editor_kind("output_dir"), "path")
        self.assertEqual(form.get_editor_kind("notes"), "multiline")

        # Mutation & signals
        form.set_value("samples", 128)
        self.assertEqual(cfg.samples, 128)
        self.assertEqual(events, [("samples", 128)])
        self.assertEqual(changed_count[0], 1)
        self.assertEqual(form.to_dict()["samples"], 128)

    def test_dict_and_explicit_field_overrides(self) -> None:
        data = {
            "username": "alice",
            "password": "secret",
            "volume": 75,
            "gain": 0.5,
            "role": "admin",
            "birthday": "1995-05-20",
            "alarm": "07:45:00",
            "pos": [1, 2],
            "internal_id": "abc-123",
        }
        form = DataForm(
            "##dict_form",
            data,
            fields={
                "password": "password",
                "volume": FieldSpec(editor="slider_int", min_val=0, max_val=100),
                "gain": FieldSpec(min_val=0.0, max_val=2.0),  # auto-upgrades to slider_float!
                "role": FieldSpec(editor="radio", options=["user", "admin", "guest"]),
                "birthday": "date_input",
                "alarm": "time_input",
                "pos": "drag_vec2",
                "internal_id": FieldSpec(hidden=True),
            },
        )
        self.assertNotIn("internal_id", form.field_names)
        self.assertEqual(form.get_editor_kind("username"), "text")
        self.assertEqual(form.get_editor_kind("password"), "password")
        self.assertEqual(form.get_editor_kind("volume"), "slider_int")
        self.assertEqual(form.get_editor_kind("gain"), "slider_float")
        self.assertEqual(form.get_editor_kind("role"), "radio")
        self.assertEqual(form.get_editor_kind("birthday"), "date_input")
        self.assertEqual(form.get_editor_kind("alarm"), "time_input")
        self.assertEqual(form.get_editor_kind("pos"), "drag_vec2")

        form.set_value("volume", 42)
        self.assertEqual(data["volume"], 42)

    def test_color_vec_and_datetime_round_trips(self) -> None:
        # Hex6
        v, tag = _color_to_vec4("#3B82F6")
        self.assertEqual(tag, "hex6")
        self.assertEqual(_vec4_to_color(v, tag), "#3B82F6")

        # 255 tuple
        v2, tag2 = _color_to_vec4((255, 128, 0))
        self.assertEqual(_vec4_to_color(v2, tag2), (255, 128, 0))

        # ImVec4
        v3, tag3 = _color_to_vec4(ImVec4(0.5, 0.25, 0.75, 0.9))
        out3 = _vec4_to_color(v3, tag3)
        self.assertIsInstance(out3, ImVec4)
        self.assertAlmostEqual(out3.w, 0.9, places=3)

        # Vec container preservation
        self.assertEqual(_repack_vec((1, 2), [3, 4], force_int=True), (3, 4))
        self.assertEqual(_repack_vec([1.0, 2.0, 3.0], [4.5, 5.5, 6.5]), [4.5, 5.5, 6.5])
        self.assertIsInstance(_repack_vec(ImVec2(1.0, 2.0), [3.0, 4.0]), ImVec2)

        # Date / Time / Datetime
        d, dk = _parse_date("2026-12-18")
        self.assertEqual(_format_date_back(d, dk, "2026-12-18"), "2026-12-18")
        t, tk = _parse_time(datetime.time(8, 15, 30))
        self.assertEqual(_format_time_back(t, tk, datetime.time(8, 15, 30), True), datetime.time(8, 15, 30))
        dt, dtk = _parse_datetime("2026-12-18 14:30:00")
        self.assertEqual(_format_datetime_back(dt, dtk, True), "2026-12-18 14:30:00")


if __name__ == "__main__":
    unittest.main()
