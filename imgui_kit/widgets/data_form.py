"""Stateful DataForm editor widget for dicts and dataclasses with automatic and custom field editors.

Supports automatic editor selection from Python values / dataclass type hints as
well as explicit per-field overrides via :class:`FieldSpec`:

- Integers: ``"int"``, ``"stepper"``, ``"slider_int"``, ``"drag_int"``
- Floats: ``"float"``, ``"slider_float"``, ``"drag_float"``
- Strings & Paths: ``"text"``, ``"password"``, ``"multiline"``, ``"path"``, ``"file"``, ``"folder"``
- Booleans & Choices: ``"checkbox"``, ``"combo"``, ``"radio"``
- 2D / 3D Coordinates: ``"vec2"``, ``"vec3"``, ``"drag_vec2"``, ``"drag_vec3"``
- Colors: ``"color"``, ``"color3"``, ``"color4"`` (supports ``#RRGGBB``/``#RRGGBBAA``, ``ImVec4``, RGB/RGBA tuples/lists)
- Date & Time: ``"date_picker"`` (interactive calendar popup), ``"date_input"``, ``"time_input"`` / ``"time"``, ``"datetime"``
- Read-only / Custom: ``"readonly"`` or ``FieldSpec(renderer=...)``
"""

from __future__ import annotations

import calendar
import dataclasses
import datetime
import enum
import pathlib
import re
import typing
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Callable, Literal

from imgui_bundle import ImVec2, ImVec4, imgui

from ..signals import Signal
from ..theme import ThemePalette, hex_to_vec4
from .base import TextOrFn, current_lang, current_theme, resolve_text
from .form import FormGrid
from .helpers import int_stepper
from .path_picker import PathPicker

FieldEditor = Literal[
    "auto",
    "text",
    "password",
    "multiline",
    "path",
    "file",
    "folder",
    "int",
    "stepper",
    "slider_int",
    "drag_int",
    "float",
    "slider_float",
    "drag_float",
    "checkbox",
    "combo",
    "radio",
    "vec2",
    "vec3",
    "drag_vec2",
    "drag_vec3",
    "color",
    "color3",
    "color4",
    "date_picker",
    "date_input",
    "time_input",
    "time",
    "datetime",
    "readonly",
]

_HEX_COLOR_RE = re.compile(r"^#(?:[0-9a-fA-F]{6}|[0-9a-fA-F]{8})$")

_DATE_I18N: dict[str, dict[str, Any]] = {
    "zh": {
        "weekdays": ["一", "二", "三", "四", "五", "六", "日"],
        "today": "今天",
        "now": "现在",
        "pick_date": "选择日期",
        "months": [f"{m}月" for m in range(1, 13)],
    },
    "en": {
        "weekdays": ["Mo", "Tu", "We", "Th", "Fr", "Sa", "Su"],
        "today": "Today",
        "now": "Now",
        "pick_date": "Pick Date",
        "months": ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"],
    },
    "ja": {
        "weekdays": ["月", "火", "水", "木", "金", "土", "日"],
        "today": "今日",
        "now": "現在",
        "pick_date": "日付選択",
        "months": [f"{m}月" for m in range(1, 13)],
    },
}


@dataclass
class FieldSpec:
    """Configuration for a single field in :class:`DataForm`.

    When passed inside a ``dict[str, FieldSpec]`` to ``DataForm(..., fields=...)``,
    ``key`` may be omitted and is populated automatically from the dictionary key.
    """

    key: str = ""
    label: TextOrFn = ""
    editor: FieldEditor = "auto"
    section: TextOrFn = ""
    tooltip: TextOrFn = ""
    hint: TextOrFn = ""
    options: Sequence[Any] | None = None
    min_val: float | int | None = None
    max_val: float | int | None = None
    step: float | int | None = None
    fast_step: float | int | None = None
    speed: float = 0.1
    fmt: str = ""
    multiline_height: float = 76.0
    show_seconds: bool = True
    alpha: bool = True
    filters: list[str] | None = None
    readonly: bool = False
    copyable: bool = False
    hidden: bool = False
    renderer: Callable[[Any], tuple[bool, Any]] | None = None


# ---------------------------------------------------------------------------
# Conversion & inference helpers
# ---------------------------------------------------------------------------
def _unwrap_optional(hint: Any) -> Any:
    origin = typing.get_origin(hint)
    if origin is typing.Union or (hasattr(typing, "UnionType") and origin is getattr(typing, "UnionType")):
        args = [a for a in typing.get_args(hint) if a is not type(None)]
        if len(args) == 1:
            return args[0]
    return hint


def _extract_literal_options(hint: Any) -> list[Any] | None:
    hint = _unwrap_optional(hint)
    if typing.get_origin(hint) is Literal:
        return list(typing.get_args(hint))
    return None


def _is_numeric_seq(val: Any, length: int) -> bool:
    if not isinstance(val, (tuple, list)) or len(val) != length:
        return False
    return all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in val)


def _infer_editor(value: Any, hint: Any, spec: FieldSpec) -> tuple[str, list[Any] | None]:
    """Infer editor kind and optional choices from ``value``, type ``hint``, and ``spec``."""
    options = list(spec.options) if spec.options is not None else None
    unwrapped = _unwrap_optional(hint)

    # Extract enum / Literal choices automatically
    if options is None:
        lit = _extract_literal_options(unwrapped)
        if lit:
            options = lit
        elif isinstance(value, enum.Enum):
            options = list(type(value))
        elif isinstance(unwrapped, type) and issubclass(unwrapped, enum.Enum):
            options = list(unwrapped)

    if spec.readonly:
        return "readonly", options
    if spec.editor and spec.editor != "auto":
        return str(spec.editor), options
    if options is not None:
        return "combo", options

    # Value-driven inference
    if isinstance(value, bool) or unwrapped is bool:
        return "checkbox", None
    if isinstance(value, datetime.datetime) or unwrapped is datetime.datetime:
        return "datetime", None
    if isinstance(value, datetime.date) or unwrapped is datetime.date:
        return "date_picker", None
    if isinstance(value, datetime.time) or unwrapped is datetime.time:
        return "time_input", None
    if isinstance(value, pathlib.PurePath) or (isinstance(unwrapped, type) and issubclass(unwrapped, pathlib.PurePath)):
        return "path", None
    if isinstance(value, ImVec2):
        return "vec2", None
    if isinstance(value, ImVec4):
        return "color4", None
    if isinstance(value, int) or unwrapped is int:
        if spec.min_val is not None and spec.max_val is not None:
            return "slider_int", None
        return "int", None
    if isinstance(value, float) or unwrapped is float:
        if spec.min_val is not None and spec.max_val is not None:
            return "slider_float", None
        return "float", None
    if _is_numeric_seq(value, 2):
        return "vec2", None
    if _is_numeric_seq(value, 3):
        return "vec3", None
    if _is_numeric_seq(value, 4):
        return "color4", None
    if isinstance(value, str):
        if _HEX_COLOR_RE.match(value.strip()):
            return "color", None
        if "\n" in value:
            return "multiline", None
        return "text", None
    if unwrapped is str:
        return "text", None
    return "text", None


def _color_to_vec4(value: Any) -> tuple[ImVec4, str]:
    """Convert any supported color representation to ``(ImVec4, format_tag)``."""
    if isinstance(value, ImVec4):
        return ImVec4(value.x, value.y, value.z, value.w), "imvec4"
    if isinstance(value, str):
        s = value.strip()
        if _HEX_COLOR_RE.match(s):
            return hex_to_vec4(s), ("hex8" if len(s) == 9 else "hex6")
        return ImVec4(0.23, 0.51, 0.96, 1.0), "hex6"
    if isinstance(value, (tuple, list)):
        n = len(value)
        is_int_255 = all(isinstance(x, int) and not isinstance(x, bool) for x in value) and any(x > 1 for x in value)
        scale = 255.0 if is_int_255 else 1.0
        vals = [max(0.0, min(1.0, float(x) / scale)) for x in value[:4]]
        while len(vals) < 3:
            vals.append(0.0)
        if len(vals) == 3:
            vals.append(1.0)
        container = "list" if isinstance(value, list) else "tuple"
        kind = f"{container}_{'255' if is_int_255 else 'f'}_{3 if n == 3 else 4}"
        return ImVec4(vals[0], vals[1], vals[2], vals[3]), kind
    return ImVec4(0.23, 0.51, 0.96, 1.0), "hex6"


def _vec4_to_color(c: ImVec4, fmt_tag: str) -> Any:
    """Convert ``ImVec4`` back into the original color representation."""
    r = max(0.0, min(1.0, float(c.x)))
    g = max(0.0, min(1.0, float(c.y)))
    b = max(0.0, min(1.0, float(c.z)))
    a = max(0.0, min(1.0, float(c.w)))
    if fmt_tag == "imvec4":
        return ImVec4(r, g, b, a)
    if fmt_tag == "hex6":
        return f"#{int(round(r * 255)):02X}{int(round(g * 255)):02X}{int(round(b * 255)):02X}"
    if fmt_tag == "hex8":
        return f"#{int(round(r * 255)):02X}{int(round(g * 255)):02X}{int(round(b * 255)):02X}{int(round(a * 255)):02X}"
    parts = fmt_tag.split("_")
    if len(parts) == 3:
        container, scale_kind, count_s = parts
        count = int(count_s)
        raw = [r, g, b, a][:count]
        vals = [int(round(v * 255)) for v in raw] if scale_kind == "255" else raw
        return list(vals) if container == "list" else tuple(vals)
    return f"#{int(round(r * 255)):02X}{int(round(g * 255)):02X}{int(round(b * 255)):02X}"


def _parse_date(value: Any) -> tuple[datetime.date, str]:
    """Parse ``datetime.date`` / ``datetime.datetime`` / ISO string into ``(date, kind)``."""
    if isinstance(value, datetime.datetime):
        return value.date(), "datetime"
    if isinstance(value, datetime.date):
        return value, "date"
    if isinstance(value, str):
        s = value.strip()
        try:
            return datetime.date.fromisoformat(s[:10]), "str"
        except ValueError:
            pass
    return datetime.date.today(), "str" if isinstance(value, str) else "date"


def _format_date_back(d: datetime.date, kind: str, orig: Any) -> Any:
    if kind == "datetime" and isinstance(orig, datetime.datetime):
        return datetime.datetime.combine(d, orig.time(), tzinfo=orig.tzinfo)
    if kind == "str":
        return d.isoformat()
    return d


def _parse_time(value: Any) -> tuple[datetime.time, str]:
    """Parse ``datetime.time`` / ``datetime.datetime`` / ``HH:MM[:SS]`` string into ``(time, kind)``."""
    if isinstance(value, datetime.datetime):
        return value.time().replace(microsecond=0), "datetime"
    if isinstance(value, datetime.time):
        return value.replace(microsecond=0), "time"
    if isinstance(value, str):
        s = value.strip()
        try:
            return datetime.time.fromisoformat(s).replace(microsecond=0), "str"
        except ValueError:
            pass
    return datetime.time(0, 0, 0), "str" if isinstance(value, str) else "time"


def _format_time_back(t: datetime.time, kind: str, orig: Any, show_seconds: bool) -> Any:
    if kind == "datetime" and isinstance(orig, datetime.datetime):
        return datetime.datetime.combine(orig.date(), t, tzinfo=orig.tzinfo)
    if kind == "str":
        return t.strftime("%H:%M:%S" if show_seconds else "%H:%M")
    return t


def _parse_datetime(value: Any) -> tuple[datetime.datetime, str]:
    if isinstance(value, datetime.datetime):
        return value.replace(microsecond=0), "datetime"
    if isinstance(value, str):
        s = value.strip().replace(" ", "T")
        try:
            return datetime.datetime.fromisoformat(s).replace(microsecond=0), "str"
        except ValueError:
            pass
    return datetime.datetime.now().replace(microsecond=0), "str" if isinstance(value, str) else "datetime"


def _format_datetime_back(dt: datetime.datetime, kind: str, show_seconds: bool) -> Any:
    if kind == "str":
        return dt.strftime("%Y-%m-%d %H:%M:%S" if show_seconds else "%Y-%m-%d %H:%M")
    return dt


def _repack_vec(orig: Any, vals: Sequence[float | int], force_int: bool = False) -> Any:
    """Repack 2D/3D coordinates preserving the original container and scalar type."""
    if isinstance(orig, ImVec2) and len(vals) == 2:
        return ImVec2(float(vals[0]), float(vals[1]))
    cast_fn = int if force_int else float
    converted = [cast_fn(v) for v in vals]
    if isinstance(orig, list):
        return converted
    return tuple(converted)


# ---------------------------------------------------------------------------
# Stateful DataForm widget
# ---------------------------------------------------------------------------
class DataForm:
    """Stateful data-bound form editor for ``dict`` and ``dataclass`` objects.

    ``DataForm`` owns a reference to ``data`` (a ``dict`` or ``dataclass``
    instance), automatically selects appropriate ImGui editors for each field
    (or uses explicit overrides from ``fields``), mutates ``data`` in place on
    user edits, and implements the :class:`Widget` protocol (``form.render()``).

    Example:
        ```python
        @dataclass
        class CameraConfig:
            name: str = "MainCam"
            fov: float = 60.0
            position: tuple[float, float, float] = (0.0, 2.0, -5.0)
            tint: str = "#3B82F6"
            enabled: bool = True

        form = DataForm(
            "##cam_form",
            data=CameraConfig(),
            fields={
                "fov": FieldSpec(editor="slider_float", min_val=20.0, max_val=120.0),
            },
            on_field_changed=lambda k, v: print(k, "->", v),
        )
        # Inside render_body():
        form.render()
        ```
    """

    def __init__(
        self,
        id: str,
        data: Any,
        *,
        fields: Sequence[FieldSpec | str] | Mapping[str, FieldSpec | FieldEditor] | None = None,
        label_width: float = 130.0,
        borders: bool = False,
        readonly: bool = False,
        on_field_changed: Callable[[str, Any], None] | None = None,
        on_changed: Callable[[Any], None] | None = None,
    ) -> None:
        """Create a stateful form editor bound to a ``dict`` or ``dataclass`` instance."""
        self.id = id
        self.label_width = float(label_width)
        self.borders = bool(borders)
        self._readonly = bool(readonly)
        self._raw_fields = fields

        self.field_changed: Signal[[str, Any]] = Signal()
        self.changed: Signal[[Any]] = Signal()
        if on_field_changed is not None:
            self.field_changed.connect(on_field_changed)
        if on_changed is not None:
            self.changed.connect(on_changed)

        self._data: Any = None
        self._is_dict: bool = False
        self._type_hints: dict[str, Any] = {}
        self._resolved_fields: list[tuple[FieldSpec, str, list[Any] | None]] = []
        self._text_bufs: dict[str, str] = {}
        self._cal_view: dict[str, tuple[int, int]] = {}
        self._path_pickers: dict[str, PathPicker] = {}

        self.set_data(data, fields=fields)

    # ---- Properties & data access ----
    @property
    def data(self) -> Any:
        """Return the bound ``dict`` or ``dataclass`` instance."""
        return self._data

    @data.setter
    def data(self, value: Any) -> None:
        self.set_data(value)

    @property
    def readonly(self) -> bool:
        """Whether the entire form is currently read-only."""
        return self._readonly

    @readonly.setter
    def readonly(self, value: bool) -> None:
        self.set_readonly(value)

    @property
    def field_names(self) -> list[str]:
        """Return the ordered list of visible field keys."""
        return [spec.key for spec, _, _ in self._resolved_fields if not spec.hidden]

    def set_readonly(self, readonly: bool) -> None:
        """Enable or disable global read-only mode at runtime."""
        self._readonly = bool(readonly)

    def get_editor_kind(self, key: str) -> str:
        """Return the resolved editor kind string for field ``key``."""
        for spec, kind, _ in self._resolved_fields:
            if spec.key == key:
                return kind
        raise KeyError(f"Unknown form field: {key!r}")

    def get_value(self, key: str) -> Any:
        """Read the current value of field ``key`` from the bound data object."""
        if self._is_dict:
            return self._data.get(key)
        return getattr(self._data, key)

    def set_value(self, key: str, value: Any, *, emit: bool = True) -> None:
        """Write ``value`` to field ``key`` on the bound data object and optionally emit signals."""
        if self._is_dict:
            self._data[key] = value
        else:
            setattr(self._data, key, value)
        self._text_bufs.pop(key, None)
        if emit:
            self.field_changed.emit(key, value)
            self.changed.emit(self._data)

    def to_dict(self) -> dict[str, Any]:
        """Return a shallow dictionary snapshot of all bound fields."""
        if self._is_dict:
            return dict(self._data)
        return {f.name: getattr(self._data, f.name) for f in dataclasses.fields(self._data)}

    def set_data(
        self,
        data: Any,
        *,
        fields: Sequence[FieldSpec | str] | Mapping[str, FieldSpec | FieldEditor] | None = None,
    ) -> None:
        """Bind a new ``dict`` or ``dataclass`` instance and rebuild field definitions."""
        if isinstance(data, Mapping):
            self._is_dict = True
            self._type_hints = {}
            all_keys = [str(k) for k in data.keys()]
        elif dataclasses.is_dataclass(data) and not isinstance(data, type):
            self._is_dict = False
            try:
                self._type_hints = typing.get_type_hints(type(data))
            except Exception:
                self._type_hints = {f.name: f.type for f in dataclasses.fields(data)}
            all_keys = [f.name for f in dataclasses.fields(data)]
        else:
            raise TypeError(
                f"DataForm expects a dict or dataclass instance, got {type(data).__name__}"
            )

        self._data = data
        if fields is not None:
            self._raw_fields = fields
        self._text_bufs.clear()
        self._cal_view.clear()
        self._path_pickers.clear()
        self._resolved_fields = self._build_fields(all_keys, self._raw_fields)

    def _build_fields(
        self,
        all_keys: list[str],
        raw_fields: Sequence[FieldSpec | str] | Mapping[str, FieldSpec | FieldEditor] | None,
    ) -> list[tuple[FieldSpec, str, list[Any] | None]]:
        specs: list[FieldSpec] = []
        if raw_fields is None:
            specs = [FieldSpec(key=k) for k in all_keys]
        elif isinstance(raw_fields, Mapping):
            overrides: dict[str, FieldSpec] = {}
            for k, v in raw_fields.items():
                if isinstance(v, FieldSpec):
                    s = dataclasses.replace(v, key=v.key or str(k))
                elif isinstance(v, str):
                    s = FieldSpec(key=str(k), editor=v)  # type: ignore[arg-type]
                else:
                    raise TypeError(f"Field override for {k!r} must be FieldSpec or str, got {type(v).__name__}")
                overrides[str(k)] = s
            for k in all_keys:
                specs.append(overrides.pop(k, FieldSpec(key=k)))
            for leftover in overrides.values():
                specs.append(leftover)
        else:
            for item in raw_fields:
                if isinstance(item, str):
                    specs.append(FieldSpec(key=item))
                elif isinstance(item, FieldSpec):
                    specs.append(item)
                else:
                    raise TypeError(f"Field entry must be FieldSpec or str, got {type(item).__name__}")

        resolved: list[tuple[FieldSpec, str, list[Any] | None]] = []
        for spec in specs:
            if spec.hidden:
                continue
            val = self.get_value(spec.key) if (self._is_dict or hasattr(self._data, spec.key)) else None
            hint = self._type_hints.get(spec.key)
            kind, options = _infer_editor(val, hint, spec)
            resolved.append((spec, kind, options))
        return resolved

    # ---- Rendering ----
    def render(
        self,
        *,
        theme: ThemePalette | None = None,
        lang: str | None = None,
    ) -> None:
        """Render the two-column form editor for the bound ``dict`` or ``dataclass``."""
        th = current_theme(theme)
        lc = current_lang(lang)
        last_section = ""

        with FormGrid(self.id, label_width=self.label_width, borders=self.borders) as fg:
            for spec, kind, options in self._resolved_fields:
                sec = resolve_text(spec.section) if spec.section else ""
                if sec and sec != last_section:
                    fg.section(sec, theme=th)
                    last_section = sec

                lbl = resolve_text(spec.label) if spec.label else spec.key.replace("_", " ").title()
                effective_readonly = self._readonly or spec.readonly or kind == "readonly"

                if effective_readonly and spec.renderer is None:
                    val = self.get_value(spec.key)
                    fg.kv(lbl, "" if val is None else str(val), copyable=spec.copyable, lang=lc)
                    continue

                def _draw_row(
                    _spec: FieldSpec = spec,
                    _kind: str = kind,
                    _opts: list[Any] | None = options,
                ) -> None:
                    self._render_field(_spec, _kind, _opts, th, lc)

                fg.row(lbl, _draw_row, align_label=(kind != "multiline"), tooltip_text=spec.tooltip)

    def _render_field(
        self,
        spec: FieldSpec,
        kind: str,
        options: list[Any] | None,
        th: ThemePalette,
        lc: str,
    ) -> None:
        key = spec.key
        wid = f"##{self.id}_{key}"
        val = self.get_value(key)

        # Custom renderer hook
        if spec.renderer is not None:
            changed, new_val = spec.renderer(val)
            if changed:
                self.set_value(key, new_val)
            return

        # ---- Booleans ----
        if kind == "checkbox":
            ch, nv = imgui.checkbox(wid, bool(val))
            if ch:
                self.set_value(key, bool(nv))
            return

        # ---- Choices: Combo / Radio ----
        if kind in ("combo", "radio"):
            opts = options or []
            opt_vals: list[Any] = []
            opt_labels: list[str] = []
            for item in opts:
                if isinstance(item, tuple) and len(item) == 2:
                    opt_vals.append(item[0])
                    opt_labels.append(str(item[1]))
                elif isinstance(item, enum.Enum):
                    opt_vals.append(item)
                    opt_labels.append(item.name)
                else:
                    opt_vals.append(item)
                    opt_labels.append(str(item))
            if not opt_vals:
                imgui.text_colored(th.text_muted, "(no options)")
                return
            try:
                cur_idx = opt_vals.index(val)
            except ValueError:
                cur_idx = 0
            if kind == "combo":
                ch, new_idx = imgui.combo(wid, cur_idx, opt_labels)
                if ch and 0 <= new_idx < len(opt_vals):
                    self.set_value(key, opt_vals[new_idx])
            else:
                for i, lbl in enumerate(opt_labels):
                    if i > 0:
                        imgui.same_line()
                    if imgui.radio_button(f"{lbl}{wid}_{i}", i == cur_idx):
                        self.set_value(key, opt_vals[i])
            return

        # ---- Integers ----
        if kind == "int":
            step = int(spec.step) if spec.step is not None else 1
            fast = int(spec.fast_step) if spec.fast_step is not None else max(10, step * 10)
            ch, nv = imgui.input_int(wid, int(val or 0), step, fast)
            if ch:
                if spec.min_val is not None:
                    nv = max(int(spec.min_val), nv)
                if spec.max_val is not None:
                    nv = min(int(spec.max_val), nv)
                self.set_value(key, int(nv))
            return

        if kind == "stepper":
            mn = int(spec.min_val) if spec.min_val is not None else -1_000_000_000
            mx = int(spec.max_val) if spec.max_val is not None else 1_000_000_000
            step = int(spec.step) if spec.step is not None else 1
            fast = int(spec.fast_step) if spec.fast_step is not None else max(5, step * 5)
            ch, nv = int_stepper(wid, int(val or 0), mn, mx, step=step, fast_step=fast, width=140.0)
            if ch:
                self.set_value(key, int(nv))
            return

        if kind == "slider_int":
            mn = int(spec.min_val) if spec.min_val is not None else 0
            mx = int(spec.max_val) if spec.max_val is not None else 100
            fmt = spec.fmt or "%d"
            ch, nv = imgui.slider_int(wid, int(val or 0), mn, mx, fmt)
            if ch:
                self.set_value(key, int(nv))
            return

        if kind == "drag_int":
            mn = int(spec.min_val) if spec.min_val is not None else 0
            mx = int(spec.max_val) if spec.max_val is not None else 0
            fmt = spec.fmt or "%d"
            ch, nv = imgui.drag_int(wid, int(val or 0), float(spec.speed or 1.0), mn, mx, fmt)
            if ch:
                self.set_value(key, int(nv))
            return

        # ---- Floats ----
        if kind == "float":
            step = float(spec.step) if spec.step is not None else 0.0
            fast = float(spec.fast_step) if spec.fast_step is not None else 0.0
            fmt = spec.fmt or "%.3f"
            ch, nv = imgui.input_float(wid, float(val or 0.0), step, fast, fmt)
            if ch:
                if spec.min_val is not None:
                    nv = max(float(spec.min_val), nv)
                if spec.max_val is not None:
                    nv = min(float(spec.max_val), nv)
                self.set_value(key, float(nv))
            return

        if kind == "slider_float":
            mn = float(spec.min_val) if spec.min_val is not None else 0.0
            mx = float(spec.max_val) if spec.max_val is not None else 1.0
            fmt = spec.fmt or "%.3f"
            ch, nv = imgui.slider_float(wid, float(val or 0.0), mn, mx, fmt)
            if ch:
                self.set_value(key, float(nv))
            return

        if kind == "drag_float":
            mn = float(spec.min_val) if spec.min_val is not None else 0.0
            mx = float(spec.max_val) if spec.max_val is not None else 0.0
            fmt = spec.fmt or "%.3f"
            ch, nv = imgui.drag_float(wid, float(val or 0.0), float(spec.speed or 0.1), mn, mx, fmt)
            if ch:
                self.set_value(key, float(nv))
            return

        # ---- 2D / 3D Coordinates ----
        if kind in ("vec2", "drag_vec2"):
            is_int_vec = isinstance(val, (tuple, list)) and len(val) == 2 and all(
                isinstance(x, int) and not isinstance(x, bool) for x in val
            )
            if isinstance(val, ImVec2):
                xy = [float(val.x), float(val.y)]
            elif isinstance(val, (tuple, list)) and len(val) >= 2:
                xy = [val[0], val[1]]
            else:
                xy = [0.0, 0.0]

            fmt = spec.fmt or "%.3f"
            if kind == "drag_vec2":
                mn = float(spec.min_val) if spec.min_val is not None else 0.0
                mx = float(spec.max_val) if spec.max_val is not None else 0.0
                ch, nv = imgui.drag_float2(wid, [float(xy[0]), float(xy[1])], float(spec.speed or 0.1), mn, mx, fmt)
                if ch:
                    self.set_value(key, _repack_vec(val, nv, force_int=is_int_vec))
            elif is_int_vec:
                ch, nv = imgui.input_int2(wid, [int(xy[0]), int(xy[1])])
                if ch:
                    self.set_value(key, _repack_vec(val, nv, force_int=True))
            else:
                ch, nv2 = imgui.input_float2(wid, ImVec2(float(xy[0]), float(xy[1])), fmt)
                if ch:
                    self.set_value(key, _repack_vec(val, [nv2.x, nv2.y], force_int=False))
            return

        if kind in ("vec3", "drag_vec3"):
            is_int_vec = isinstance(val, (tuple, list)) and len(val) == 3 and all(
                isinstance(x, int) and not isinstance(x, bool) for x in val
            )
            if isinstance(val, (tuple, list)) and len(val) >= 3:
                xyz = [val[0], val[1], val[2]]
            else:
                xyz = [0.0, 0.0, 0.0]

            fmt = spec.fmt or "%.3f"
            if kind == "drag_vec3":
                mn = float(spec.min_val) if spec.min_val is not None else 0.0
                mx = float(spec.max_val) if spec.max_val is not None else 0.0
                ch, nv = imgui.drag_float3(wid, [float(xyz[0]), float(xyz[1]), float(xyz[2])], float(spec.speed or 0.1), mn, mx, fmt)
                if ch:
                    self.set_value(key, _repack_vec(val, nv, force_int=is_int_vec))
            elif is_int_vec:
                ch, nv = imgui.input_int3(wid, [int(xyz[0]), int(xyz[1]), int(xyz[2])])
                if ch:
                    self.set_value(key, _repack_vec(val, nv, force_int=True))
            else:
                ch, nv = imgui.input_float3(wid, [float(xyz[0]), float(xyz[1]), float(xyz[2])], fmt)
                if ch:
                    self.set_value(key, _repack_vec(val, nv, force_int=False))
            return

        # ---- Colors ----
        if kind in ("color", "color3", "color4"):
            vec, fmt_tag = _color_to_vec4(val)
            use_alpha = (kind == "color4") or (kind == "color" and spec.alpha and fmt_tag in ("imvec4", "hex8", "tuple_f_4", "list_f_4", "tuple_255_4", "list_255_4"))
            if use_alpha:
                ch, nc = imgui.color_edit4(wid, vec)
                if ch:
                    self.set_value(key, _vec4_to_color(nc, fmt_tag))
            else:
                ch, nc3 = imgui.color_edit3(wid, [vec.x, vec.y, vec.z])
                if ch:
                    self.set_value(key, _vec4_to_color(ImVec4(nc3[0], nc3[1], nc3[2], vec.w), fmt_tag))
            return

        # ---- Date & Time ----
        if kind in ("date_input", "date_picker"):
            d, dkind = _parse_date(val)
            buf = self._text_bufs.get(key, d.isoformat())
            has_popup = kind == "date_picker"
            btn_w = imgui.get_frame_height() + 8.0 if has_popup else 0.0
            sp_x = imgui.get_style().item_spacing.x
            if has_popup:
                imgui.set_next_item_width(max(80.0, imgui.get_content_region_avail().x - btn_w - sp_x))
            ch, new_buf = imgui.input_text_with_hint(wid, "YYYY-MM-DD", buf)
            if ch:
                self._text_bufs[key] = new_buf
                try:
                    parsed = datetime.date.fromisoformat(new_buf.strip())
                    self.set_value(key, _format_date_back(parsed, dkind, val))
                except ValueError:
                    pass
            elif imgui.is_item_deactivated():
                self._text_bufs.pop(key, None)

            if has_popup:
                imgui.same_line()
                pop_id = f"{wid}_cal"
                if imgui.button(f"v{wid}_calbtn", ImVec2(btn_w, 0)):
                    self._cal_view[key] = (d.year, d.month)
                    imgui.open_popup(pop_id)
                picked = self._render_calendar_popup(pop_id, key, d, th, lc)
                if picked is not None:
                    self.set_value(key, _format_date_back(picked, dkind, val))
            return

        if kind in ("time_input", "time"):
            t, tkind = _parse_time(val)
            new_t = self._render_time_fields(wid, t, spec.show_seconds, lc)
            if new_t is not None:
                self.set_value(key, _format_time_back(new_t, tkind, val, spec.show_seconds))
            return

        if kind == "datetime":
            dt, dtkind = _parse_datetime(val)
            avail = imgui.get_content_region_avail().x
            sp_x = imgui.get_style().item_spacing.x
            btn_w = imgui.get_frame_height() + 4.0
            date_w = max(100.0, min(140.0, avail * 0.42))

            buf = self._text_bufs.get(key, dt.date().isoformat())
            imgui.set_next_item_width(date_w)
            ch_d, new_buf = imgui.input_text_with_hint(f"{wid}_d", "YYYY-MM-DD", buf)
            if ch_d:
                self._text_bufs[key] = new_buf
                try:
                    nd = datetime.date.fromisoformat(new_buf.strip())
                    self.set_value(key, _format_datetime_back(datetime.datetime.combine(nd, dt.time()), dtkind, spec.show_seconds))
                except ValueError:
                    pass
            elif imgui.is_item_deactivated():
                self._text_bufs.pop(key, None)

            imgui.same_line(0, 4.0)
            pop_id = f"{wid}_dtcal"
            if imgui.button(f"v{wid}_dtbtn", ImVec2(btn_w, 0)):
                self._cal_view[key] = (dt.year, dt.month)
                imgui.open_popup(pop_id)
            picked = self._render_calendar_popup(pop_id, key, dt.date(), th, lc)
            if picked is not None:
                self.set_value(key, _format_datetime_back(datetime.datetime.combine(picked, dt.time()), dtkind, spec.show_seconds))

            imgui.same_line(0, sp_x)
            new_t = self._render_time_fields(f"{wid}_t", dt.time(), spec.show_seconds, lc)
            if new_t is not None:
                self.set_value(key, _format_datetime_back(datetime.datetime.combine(dt.date(), new_t), dtkind, spec.show_seconds))
            return

        # ---- Paths ----
        if kind in ("path", "file", "folder"):
            picker = self._path_pickers.get(key)
            if picker is None:
                pmode = "folder" if kind == "folder" else "file"
                is_path_obj = isinstance(val, pathlib.PurePath)

                def _on_path_change(new_p: str, _k: str = key, _as_path: bool = is_path_obj) -> None:
                    self.set_value(_k, pathlib.Path(new_p) if _as_path else new_p)

                picker = PathPicker(
                    wid,
                    value="" if val is None else str(val),
                    mode=pmode,  # type: ignore[arg-type]
                    hint=spec.hint,
                    filters=spec.filters,
                    on_change=_on_path_change,
                )
                self._path_pickers[key] = picker
            else:
                cur_str = "" if val is None else str(val)
                if picker.value != cur_str:
                    picker._value = cur_str
            picker.render()
            return

        # ---- Strings (text / password / multiline) ----
        sval = "" if val is None else str(val)
        if kind == "multiline":
            ch, nv = imgui.input_text_multiline(wid, sval, ImVec2(-1.0, float(spec.multiline_height)))
            if ch:
                self.set_value(key, nv)
            return

        flags = imgui.InputTextFlags_.password if kind == "password" else 0
        hint = resolve_text(spec.hint) if spec.hint else ""
        ch, nv = imgui.input_text_with_hint(wid, hint, sval, flags)
        if ch:
            self.set_value(key, nv)

    def _render_time_fields(
        self,
        wid: str,
        t: datetime.time,
        show_seconds: bool,
        lc: str,
    ) -> datetime.time | None:
        tr = _DATE_I18N.get(lc, _DATE_I18N["zh"])
        h, m, s = t.hour, t.minute, t.second
        changed = False
        part_w = 48.0

        imgui.set_next_item_width(part_w)
        ch_h, nh = imgui.drag_int(f"{wid}_h", h, 0.2, 0, 23, "%02d")
        if ch_h:
            h = max(0, min(23, int(nh)))
            changed = True
        imgui.same_line(0, 3.0)
        imgui.text_unformatted(":")
        imgui.same_line(0, 3.0)

        imgui.set_next_item_width(part_w)
        ch_m, nm = imgui.drag_int(f"{wid}_m", m, 0.2, 0, 59, "%02d")
        if ch_m:
            m = max(0, min(59, int(nm)))
            changed = True

        if show_seconds:
            imgui.same_line(0, 3.0)
            imgui.text_unformatted(":")
            imgui.same_line(0, 3.0)
            imgui.set_next_item_width(part_w)
            ch_s, ns = imgui.drag_int(f"{wid}_s", s, 0.2, 0, 59, "%02d")
            if ch_s:
                s = max(0, min(59, int(ns)))
                changed = True

        imgui.same_line(0, 6.0)
        if imgui.small_button(f"{tr['now']}{wid}_now"):
            now_t = datetime.datetime.now().time().replace(microsecond=0)
            return now_t if show_seconds else now_t.replace(second=0)

        return datetime.time(h, m, s if show_seconds else 0) if changed else None

    def _render_calendar_popup(
        self,
        pop_id: str,
        key: str,
        selected: datetime.date,
        th: ThemePalette,
        lc: str,
    ) -> datetime.date | None:
        if not imgui.begin_popup(pop_id):
            return None
        tr = _DATE_I18N.get(lc, _DATE_I18N["zh"])
        year, month = self._cal_view.get(key, (selected.year, selected.month))
        picked: datetime.date | None = None

        # Header navigation: << < YYYY-MM > >>
        if imgui.small_button(f"<<##{pop_id}_py"):
            year = max(1900, year - 1)
        imgui.same_line(0, 4.0)
        if imgui.small_button(f"<##{pop_id}_pm"):
            month -= 1
            if month < 1:
                month = 12
                year = max(1900, year - 1)
        imgui.same_line(0, 8.0)
        imgui.text_colored(th.accent, f"{year} {tr['months'][month - 1]}")
        imgui.same_line(0, 8.0)
        if imgui.small_button(f">##{pop_id}_nm"):
            month += 1
            if month > 12:
                month = 1
                year = min(2999, year + 1)
        imgui.same_line(0, 4.0)
        if imgui.small_button(f">>##{pop_id}_ny"):
            year = min(2999, year + 1)
        self._cal_view[key] = (year, month)

        imgui.separator()
        if imgui.begin_table(f"{pop_id}_grid", 7, imgui.TableFlags_.sizing_fixed_same):
            for wd in tr["weekdays"]:
                imgui.table_setup_column(wd, imgui.TableColumnFlags_.width_fixed, 28.0)
            imgui.table_headers_row()

            today = datetime.date.today()
            for week in calendar.monthcalendar(year, month):
                imgui.table_next_row()
                for col_i, day in enumerate(week):
                    imgui.table_set_column_index(col_i)
                    if day == 0:
                        imgui.dummy(ImVec2(26.0, 22.0))
                        continue
                    cur_d = datetime.date(year, month, day)
                    is_sel = cur_d == selected
                    is_today = cur_d == today
                    if is_sel:
                        imgui.push_style_color(imgui.Col_.button, th.accent)
                    elif is_today:
                        imgui.push_style_color(imgui.Col_.button, th.bg_card)
                    if imgui.button(f"{day:2d}##{pop_id}_{day}", ImVec2(26.0, 22.0)):
                        picked = cur_d
                        imgui.close_current_popup()
                    if is_sel or is_today:
                        imgui.pop_style_color()
            imgui.end_table()

        imgui.separator()
        if imgui.small_button(f"{tr['today']}##{pop_id}_td"):
            picked = datetime.date.today()
            imgui.close_current_popup()

        imgui.end_popup()
        return picked
