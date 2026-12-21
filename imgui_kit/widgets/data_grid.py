"""Stateful DataGrid widget supporting dicts, dataclasses, pandas, polars, and numpy structured arrays.

Optional backends (``pandas``, ``polars``, ``numpy``) are detected strictly by
inspecting type metadata (``__module__`` / ``__name__``) and are imported lazily
only when an instance of that library is actually passed to :class:`DataGrid`.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Mapping, Sequence
from typing import Any, Callable

from ..signals import Signal
from ..theme import ThemePalette
from .base import TextOrFn, current_dialogs, current_lang
from .helpers import copy_text, rows_to_csv, save_rows_csv
from .table import Column, DataTable


# ---------------------------------------------------------------------------
# Lazy type detection (NEVER imports pandas / polars / numpy)
# ---------------------------------------------------------------------------
def _has_mro_type(obj: Any, module_prefix: str, class_name: str) -> bool:
    for cls in type(obj).__mro__:
        mod = getattr(cls, "__module__", "") or ""
        if cls.__name__ == class_name and (mod == module_prefix or mod.startswith(module_prefix + ".")):
            return True
    return False


def _detect_data_kind(data: Any) -> str:
    """Detect the data source kind without importing optional third-party packages."""
    if data is None:
        return "empty"
    if _has_mro_type(data, "polars", "DataFrame"):
        return "polars"
    if _has_mro_type(data, "pandas", "DataFrame"):
        return "pandas"
    if _has_mro_type(data, "numpy", "ndarray"):
        dtype = getattr(data, "dtype", None)
        if dtype is not None and getattr(dtype, "names", None):
            return "numpy_struct"
        ndim = getattr(data, "ndim", 0)
        if ndim == 2:
            return "numpy_2d"
        raise TypeError(
            "Unsupported numpy.ndarray for DataGrid: expected a 1D structured array "
            "(with dtype.names) or a 2D array."
        )
    if isinstance(data, (str, bytes, bytearray)):
        raise TypeError(f"Unsupported data type for DataGrid: {type(data).__name__}")
    if isinstance(data, Sequence):
        if len(data) == 0:
            return "empty"
        first = data[0]
        if isinstance(first, Mapping):
            return "dicts"
        if dataclasses.is_dataclass(first) and not isinstance(first, type):
            return "dataclasses"
        if isinstance(first, (tuple, list)):
            return "sequences"
        if hasattr(first, "__dict__") or hasattr(type(first), "__slots__"):
            return "objects"
        raise TypeError(f"Unsupported row element type for DataGrid: {type(first).__name__}")
    raise TypeError(f"Unsupported data type for DataGrid: {type(data).__name__}")


def _coerce_python_value(orig: Any, raw: Any) -> Any:
    """Coerce an edited value to match ``orig``'s Python scalar type when possible."""
    if isinstance(orig, bool):
        if isinstance(raw, bool):
            return raw
        return str(raw).strip().lower() in ("1", "true", "yes", "on")
    if isinstance(orig, int):
        if isinstance(raw, int) and not isinstance(raw, bool):
            return raw
        try:
            return int(str(raw).strip().replace(",", ""))
        except ValueError:
            return orig
    if isinstance(orig, float):
        if isinstance(raw, (int, float)) and not isinstance(raw, bool):
            return float(raw)
        try:
            return float(str(raw).strip().replace(",", ""))
        except ValueError:
            return orig
    return raw


# ---------------------------------------------------------------------------
# Internal data adapters
# ---------------------------------------------------------------------------
class _BaseAdapter:
    kind: str = "empty"

    def __init__(self, data: Any) -> None:
        self.data = data

    def row_count(self) -> int:
        return 0

    def column_names(self) -> list[str]:
        return []

    def is_numeric_col(self, col_key: str) -> bool:
        return False

    def get_cell(self, row_idx: int, col_key: str) -> Any:
        return None

    def set_cell(self, row_idx: int, col_key: str, value: Any) -> Any:
        return value

    def get_row(self, row_idx: int) -> Any:
        return None

    def is_col_readonly(self, col_key: str) -> bool:
        return False


class _EmptyAdapter(_BaseAdapter):
    kind = "empty"


class _DictListAdapter(_BaseAdapter):
    kind = "dicts"

    def __init__(self, data: Sequence[Mapping[str, Any]]) -> None:
        super().__init__(data)
        cols: list[str] = []
        seen: set[str] = set()
        for row in data[:64]:
            for k in row.keys():
                ks = str(k)
                if ks not in seen:
                    seen.add(ks)
                    cols.append(ks)
        self._cols = cols

    def row_count(self) -> int:
        return len(self.data)

    def column_names(self) -> list[str]:
        return list(self._cols)

    def is_numeric_col(self, col_key: str) -> bool:
        for row in self.data[:16]:
            v = row.get(col_key)
            if v is not None:
                return isinstance(v, (int, float)) and not isinstance(v, bool)
        return False

    def get_cell(self, row_idx: int, col_key: str) -> Any:
        return self.data[row_idx].get(col_key)

    def set_cell(self, row_idx: int, col_key: str, value: Any) -> Any:
        row = self.data[row_idx]
        coerced = _coerce_python_value(row.get(col_key), value)
        row[col_key] = coerced
        return coerced

    def get_row(self, row_idx: int) -> Any:
        return self.data[row_idx]


class _DataclassListAdapter(_BaseAdapter):
    kind = "dataclasses"

    def __init__(self, data: Sequence[Any]) -> None:
        super().__init__(data)
        self._cols = [f.name for f in dataclasses.fields(data[0])]

    def row_count(self) -> int:
        return len(self.data)

    def column_names(self) -> list[str]:
        return list(self._cols)

    def is_numeric_col(self, col_key: str) -> bool:
        for row in self.data[:16]:
            v = getattr(row, col_key, None)
            if v is not None:
                return isinstance(v, (int, float)) and not isinstance(v, bool)
        return False

    def get_cell(self, row_idx: int, col_key: str) -> Any:
        return getattr(self.data[row_idx], col_key, None)

    def set_cell(self, row_idx: int, col_key: str, value: Any) -> Any:
        row = self.data[row_idx]
        coerced = _coerce_python_value(getattr(row, col_key, None), value)
        setattr(row, col_key, coerced)
        return coerced

    def get_row(self, row_idx: int) -> Any:
        return self.data[row_idx]


class _ObjectListAdapter(_BaseAdapter):
    kind = "objects"

    def __init__(self, data: Sequence[Any]) -> None:
        super().__init__(data)
        first = data[0]
        if hasattr(first, "__dict__"):
            self._cols = [k for k in vars(first).keys() if not k.startswith("_")]
        else:
            slots: list[str] = []
            for cls in type(first).__mro__:
                s = getattr(cls, "__slots__", ())
                if isinstance(s, str):
                    s = (s,)
                for name in s:
                    if not name.startswith("_") and name not in slots:
                        slots.append(name)
            self._cols = slots

    def row_count(self) -> int:
        return len(self.data)

    def column_names(self) -> list[str]:
        return list(self._cols)

    def is_numeric_col(self, col_key: str) -> bool:
        for row in self.data[:16]:
            v = getattr(row, col_key, None)
            if v is not None:
                return isinstance(v, (int, float)) and not isinstance(v, bool)
        return False

    def get_cell(self, row_idx: int, col_key: str) -> Any:
        return getattr(self.data[row_idx], col_key, None)

    def set_cell(self, row_idx: int, col_key: str, value: Any) -> Any:
        row = self.data[row_idx]
        coerced = _coerce_python_value(getattr(row, col_key, None), value)
        setattr(row, col_key, coerced)
        return coerced

    def get_row(self, row_idx: int) -> Any:
        return self.data[row_idx]


class _SequenceListAdapter(_BaseAdapter):
    kind = "sequences"

    def __init__(self, data: Sequence[Sequence[Any]]) -> None:
        super().__init__(data)
        width = len(data[0]) if data else 0
        self._cols = [f"col_{i}" for i in range(width)]
        self._col_idx = {name: i for i, name in enumerate(self._cols)}

    def row_count(self) -> int:
        return len(self.data)

    def column_names(self) -> list[str]:
        return list(self._cols)

    def is_numeric_col(self, col_key: str) -> bool:
        idx = self._col_idx.get(col_key, -1)
        if idx < 0:
            return False
        for row in self.data[:16]:
            if idx < len(row) and row[idx] is not None:
                return isinstance(row[idx], (int, float)) and not isinstance(row[idx], bool)
        return False

    def get_cell(self, row_idx: int, col_key: str) -> Any:
        idx = self._col_idx[col_key]
        return self.data[row_idx][idx]

    def set_cell(self, row_idx: int, col_key: str, value: Any) -> Any:
        idx = self._col_idx[col_key]
        row = self.data[row_idx]
        coerced = _coerce_python_value(row[idx], value)
        if isinstance(row, list):
            row[idx] = coerced
        return coerced

    def get_row(self, row_idx: int) -> Any:
        return self.data[row_idx]


class _PandasAdapter(_BaseAdapter):
    kind = "pandas"
    _INDEX_KEY = "__index__"

    def __init__(self, df: Any, *, show_index: bool = False) -> None:
        import pandas as pd  # Lazy import: only runs when a pandas.DataFrame is passed

        super().__init__(df)
        self._pd = pd
        self._show_index = bool(show_index)
        self._col_map: dict[str, int] = {}
        cols: list[str] = []
        if self._show_index:
            cols.append(self._INDEX_KEY)
        for idx, c in enumerate(df.columns):
            cs = str(c)
            self._col_map[cs] = idx
            cols.append(cs)
        self._cols = cols

    def row_count(self) -> int:
        return int(len(self.data))

    def column_names(self) -> list[str]:
        return list(self._cols)

    def is_col_readonly(self, col_key: str) -> bool:
        return col_key == self._INDEX_KEY

    def is_numeric_col(self, col_key: str) -> bool:
        if col_key == self._INDEX_KEY:
            return False
        idx = self._col_map.get(col_key)
        if idx is None:
            return False
        dtype = self.data.dtypes.iloc[idx]
        return bool(self._pd.api.types.is_numeric_dtype(dtype) and not self._pd.api.types.is_bool_dtype(dtype))

    def get_cell(self, row_idx: int, col_key: str) -> Any:
        if col_key == self._INDEX_KEY:
            val = self.data.index[row_idx]
        else:
            val = self.data.iat[row_idx, self._col_map[col_key]]
        if self._pd.isna(val):
            return None
        return val.item() if hasattr(val, "item") else val

    def set_cell(self, row_idx: int, col_key: str, value: Any) -> Any:
        if col_key == self._INDEX_KEY:
            return self.get_cell(row_idx, col_key)
        col_i = self._col_map[col_key]
        dtype = self.data.dtypes.iloc[col_i]
        coerced = value
        if self._pd.api.types.is_bool_dtype(dtype):
            coerced = value if isinstance(value, bool) else str(value).strip().lower() in ("1", "true", "yes", "on")
        elif self._pd.api.types.is_integer_dtype(dtype):
            try:
                coerced = int(str(value).strip().replace(",", ""))
            except ValueError:
                coerced = self.get_cell(row_idx, col_key)
        elif self._pd.api.types.is_float_dtype(dtype):
            try:
                coerced = float(str(value).strip().replace(",", ""))
            except ValueError:
                coerced = self.get_cell(row_idx, col_key)
        self.data.iat[row_idx, col_i] = coerced
        return coerced

    def get_row(self, row_idx: int) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for cs, ci in self._col_map.items():
            v = self.data.iat[row_idx, ci]
            if self._pd.isna(v):
                out[cs] = None
            else:
                out[cs] = v.item() if hasattr(v, "item") else v
        return out


class _PolarsAdapter(_BaseAdapter):
    kind = "polars"

    def __init__(self, df: Any) -> None:
        import polars as pl  # Lazy import: only runs when a polars.DataFrame is passed

        super().__init__(df)
        self._pl = pl
        self._cols = list(df.columns)

    def row_count(self) -> int:
        return int(self.data.height)

    def column_names(self) -> list[str]:
        return list(self._cols)

    def is_numeric_col(self, col_key: str) -> bool:
        if col_key not in self.data.schema:
            return False
        dtype = self.data.schema[col_key]
        return bool(dtype.is_numeric())

    def get_cell(self, row_idx: int, col_key: str) -> Any:
        return self.data[col_key][row_idx]

    def set_cell(self, row_idx: int, col_key: str, value: Any) -> Any:
        pl = self._pl
        dtype = self.data.schema[col_key]
        coerced: Any = value
        if dtype == pl.Boolean:
            coerced = value if isinstance(value, bool) else str(value).strip().lower() in ("1", "true", "yes", "on")
        elif dtype.is_integer():
            try:
                coerced = int(str(value).strip().replace(",", ""))
            except ValueError:
                coerced = self.get_cell(row_idx, col_key)
        elif dtype.is_float():
            try:
                coerced = float(str(value).strip().replace(",", ""))
            except ValueError:
                coerced = self.get_cell(row_idx, col_key)

        # Polars DataFrames are immutable: rebuild the edited column into a new DataFrame
        col_vals = self.data[col_key].to_list()
        col_vals[row_idx] = coerced
        new_series = pl.Series(col_key, col_vals, dtype=dtype)
        self.data = self.data.with_columns(new_series)
        return coerced

    def get_row(self, row_idx: int) -> dict[str, Any]:
        return dict(self.data.row(row_idx, named=True))


class _NumpyStructAdapter(_BaseAdapter):
    kind = "numpy_struct"

    def __init__(self, arr: Any) -> None:
        import numpy as np  # Lazy import: only runs when a numpy.ndarray is passed

        super().__init__(arr)
        self._np = np
        self._cols = list(arr.dtype.names or ())

    def row_count(self) -> int:
        return int(len(self.data))

    def column_names(self) -> list[str]:
        return list(self._cols)

    def is_numeric_col(self, col_key: str) -> bool:
        np = self._np
        dt = self.data.dtype.fields[col_key][0]
        return bool(np.issubdtype(dt, np.number))

    def get_cell(self, row_idx: int, col_key: str) -> Any:
        val = self.data[col_key][row_idx]
        if isinstance(val, bytes):
            return val.decode("utf-8", errors="replace")
        return val.item() if hasattr(val, "item") else val

    def set_cell(self, row_idx: int, col_key: str, value: Any) -> Any:
        np = self._np
        dt = self.data.dtype.fields[col_key][0]
        coerced: Any = value
        if np.issubdtype(dt, np.bool_):
            coerced = value if isinstance(value, bool) else str(value).strip().lower() in ("1", "true", "yes", "on")
        elif np.issubdtype(dt, np.integer):
            try:
                coerced = int(str(value).strip().replace(",", ""))
            except ValueError:
                coerced = self.get_cell(row_idx, col_key)
        elif np.issubdtype(dt, np.floating):
            try:
                coerced = float(str(value).strip().replace(",", ""))
            except ValueError:
                coerced = self.get_cell(row_idx, col_key)
        elif np.issubdtype(dt, np.bytes_):
            coerced = str(value).encode("utf-8")
        self.data[col_key][row_idx] = coerced
        return self.get_cell(row_idx, col_key)

    def get_row(self, row_idx: int) -> Any:
        return self.data[row_idx]


class _Numpy2DAdapter(_BaseAdapter):
    kind = "numpy_2d"

    def __init__(self, arr: Any) -> None:
        import numpy as np  # Lazy import: only runs when a numpy.ndarray is passed

        super().__init__(arr)
        self._np = np
        self._cols = [f"col_{i}" for i in range(int(arr.shape[1]))]
        self._col_idx = {name: i for i, name in enumerate(self._cols)}

    def row_count(self) -> int:
        return int(self.data.shape[0])

    def column_names(self) -> list[str]:
        return list(self._cols)

    def is_numeric_col(self, col_key: str) -> bool:
        return bool(self._np.issubdtype(self.data.dtype, self._np.number))

    def get_cell(self, row_idx: int, col_key: str) -> Any:
        val = self.data[row_idx, self._col_idx[col_key]]
        return val.item() if hasattr(val, "item") else val

    def set_cell(self, row_idx: int, col_key: str, value: Any) -> Any:
        np = self._np
        dt = self.data.dtype
        ci = self._col_idx[col_key]
        coerced: Any = value
        if np.issubdtype(dt, np.bool_):
            coerced = value if isinstance(value, bool) else str(value).strip().lower() in ("1", "true", "yes", "on")
        elif np.issubdtype(dt, np.integer):
            try:
                coerced = int(str(value).strip().replace(",", ""))
            except ValueError:
                coerced = self.get_cell(row_idx, col_key)
        elif np.issubdtype(dt, np.floating):
            try:
                coerced = float(str(value).strip().replace(",", ""))
            except ValueError:
                coerced = self.get_cell(row_idx, col_key)
        self.data[row_idx, ci] = coerced
        return self.get_cell(row_idx, col_key)

    def get_row(self, row_idx: int) -> Any:
        return self.data[row_idx]


def _make_adapter(data: Any, *, show_index: bool = False) -> _BaseAdapter:
    kind = _detect_data_kind(data)
    if kind == "empty":
        return _EmptyAdapter(data)
    if kind == "dicts":
        return _DictListAdapter(data)
    if kind == "dataclasses":
        return _DataclassListAdapter(data)
    if kind == "objects":
        return _ObjectListAdapter(data)
    if kind == "sequences":
        return _SequenceListAdapter(data)
    if kind == "pandas":
        return _PandasAdapter(data, show_index=show_index)
    if kind == "polars":
        return _PolarsAdapter(data)
    if kind == "numpy_struct":
        return _NumpyStructAdapter(data)
    if kind == "numpy_2d":
        return _Numpy2DAdapter(data)
    raise TypeError(f"Unsupported data kind: {kind}")


# ---------------------------------------------------------------------------
# Public stateful DataGrid widget
# ---------------------------------------------------------------------------
class DataGrid:
    """Stateful, multi-backend table widget that owns its data source.

    Unlike :class:`DataTable` (which expects ``rows`` to be passed on every
    ``render(rows)`` call), ``DataGrid`` holds its data internally and implements
    the :class:`Widget` protocol (``grid.render()`` takes no required arguments),
    making it directly composable inside :class:`TabItem`, :class:`SplitPane`,
    and :class:`Card`.

    Supported data sources (detected without eagerly importing optional libraries):

    - ``list[dict]`` (or any ``Sequence[Mapping]``)
    - ``list[dataclass]`` (or any ``Sequence`` of Python objects)
    - ``pandas.DataFrame`` (lazily imports ``pandas`` only when passed)
    - ``polars.DataFrame`` (lazily imports ``polars`` only when passed)
    - ``numpy.ndarray`` structured array / 2D array (lazily imports ``numpy`` only when passed)

    Example:
        ```python
        grid = DataGrid(
            "##grid",
            data=df,           # list[dict], list[Dataclass], pd.DataFrame, pl.DataFrame, or np.ndarray
            searchable=True,
            editable=True,
        )
        # In render_body():
        grid.render()
        ```
    """

    def __init__(
        self,
        id: str,
        data: Any = None,
        *,
        columns: Sequence[Column[Any] | str] | None = None,
        show_index: bool = False,
        multi_select: bool = False,
        searchable: bool = False,
        editable: bool = False,
        show_csv_actions: bool = False,
        search_hint: TextOrFn = "",
        empty_text: TextOrFn = "",
        on_select: Callable[[list[Any]], None] | None = None,
        on_double_click: Callable[[Any], None] | None = None,
        on_cell_edited: Callable[[Any, str, Any], None] | None = None,
        on_data_changed: Callable[[Any], None] | None = None,
        context_menu: Callable[[Any, list[Any]], None] | None = None,
    ) -> None:
        """Create a stateful DataGrid bound to ``data``."""
        self.id = id
        self._show_index = bool(show_index)
        self._user_columns: list[Column[Any] | str] | None = list(columns) if columns is not None else None
        self._user_context_menu = context_menu
        self._multi_select = bool(multi_select)
        self._searchable = bool(searchable)
        self._editable = bool(editable)
        self._show_csv_actions = bool(show_csv_actions)
        self._search_hint = search_hint
        self._empty_text = empty_text

        self.selection_changed: Signal[[list[Any]]] = Signal()
        self.row_activated: Signal[[Any]] = Signal()
        self.cell_edited: Signal[[Any, str, Any]] = Signal()
        self.data_changed: Signal[[Any]] = Signal()

        if on_select is not None:
            self.selection_changed.connect(on_select)
        if on_double_click is not None:
            self.row_activated.connect(on_double_click)
        if on_cell_edited is not None:
            self.cell_edited.connect(on_cell_edited)
        if on_data_changed is not None:
            self.data_changed.connect(on_data_changed)

        self._adapter: _BaseAdapter = _EmptyAdapter(None)
        self._table: DataTable[int] = self._build_table([])
        self.set_data(data, columns=columns, reset_selection=True, _emit=False)

    # ---- Properties & state ----
    @property
    def data(self) -> Any:
        """Return the underlying data object (reflecting any inline edits)."""
        return self._adapter.data

    @data.setter
    def data(self, value: Any) -> None:
        self.set_data(value)

    @property
    def data_kind(self) -> str:
        """Return the detected backend kind (e.g. ``'dicts'``, ``'dataclasses'``, ``'pandas'``, ``'polars'``, ``'numpy_struct'``)."""
        return self._adapter.kind

    @property
    def row_count(self) -> int:
        """Return the total number of rows in the bound dataset."""
        return self._adapter.row_count()

    @property
    def column_names(self) -> list[str]:
        """Return the list of active column keys."""
        return [c.key for c in self._table.columns]

    @property
    def editable(self) -> bool:
        """Whether inline cell editing is currently enabled."""
        return self._table.editable

    @editable.setter
    def editable(self, value: bool) -> None:
        self.set_editable(value)

    @property
    def search_query(self) -> str:
        """Current search filter string."""
        return self._table.search_query

    @property
    def selected_indices(self) -> list[int]:
        """Return the sorted list of currently selected 0-based row indices."""
        indices: list[int] = []
        n = self._adapter.row_count()
        for k in self._table.selected_keys:
            try:
                i = int(k)
            except ValueError:
                continue
            if 0 <= i < n:
                indices.append(i)
        indices.sort()
        return indices

    @property
    def selected_rows(self) -> list[Any]:
        """Return the currently selected rows materialized via the active backend adapter."""
        return [self._adapter.get_row(i) for i in self.selected_indices]

    # ---- Mutators ----
    def set_editable(self, enabled: bool) -> None:
        """Enable or disable inline cell editing at runtime."""
        self._editable = bool(enabled)
        self._table.set_editable(enabled)

    def set_search(self, query: str) -> None:
        """Programmatically update the search filter string."""
        self._table.set_search(query)

    def clear_selection(self) -> None:
        """Clear all selected rows and emit ``selection_changed([])``."""
        self._table.clear_selection()

    def set_data(
        self,
        data: Any,
        *,
        columns: Sequence[Column[Any] | str] | None = None,
        reset_selection: bool = True,
        _emit: bool = True,
    ) -> None:
        """Bind a new data source (and optionally override column definitions)."""
        if columns is not None:
            self._user_columns = list(columns)
        self._adapter = _make_adapter(data, show_index=self._show_index)
        wrapped_cols = self._build_columns(self._adapter, self._user_columns)

        prev_search = self._table.search_query if hasattr(self, "_table") else ""
        prev_selected = self._table.selected_keys if (hasattr(self, "_table") and not reset_selection) else set()
        self._table = self._build_table(wrapped_cols)
        if prev_search:
            self._table.set_search(prev_search)
        if prev_selected:
            self._table._selected = set(prev_selected)

        if _emit:
            self.data_changed.emit(self._adapter.data)

    def refresh(self) -> None:
        """Rebuild the internal adapter and columns from the currently bound data object."""
        self.set_data(self._adapter.data, reset_selection=False, _emit=False)

    # ---- Internal wiring ----
    def _build_table(self, columns: list[Column[int]]) -> DataTable[int]:
        def _on_sel(indices: list[int]) -> None:
            self.selection_changed.emit([self._adapter.get_row(i) for i in indices])

        def _on_dbl(idx: int) -> None:
            self.row_activated.emit(self._adapter.get_row(idx))

        def _on_edit(idx: int, col_key: str, new_val: Any) -> None:
            actual = self._adapter.get_cell(idx, col_key) if col_key in self._adapter.column_names() else new_val
            self.cell_edited.emit(self._adapter.get_row(idx), col_key, actual)
            if self._adapter.kind == "polars":
                self.data_changed.emit(self._adapter.data)

        ctx_menu = None
        if self._user_context_menu is not None:
            user_ctx = self._user_context_menu

            def _wrapped_ctx(idx: int, sel_indices: list[int]) -> None:
                user_ctx(
                    self._adapter.get_row(idx),
                    [self._adapter.get_row(i) for i in sel_indices],
                )

            ctx_menu = _wrapped_ctx

        return DataTable[int](
            self.id,
            columns,
            row_key=lambda i: str(i),
            multi_select=self._multi_select,
            searchable=self._searchable,
            editable=self._editable,
            search_hint=self._search_hint,
            empty_text=self._empty_text,
            on_select=_on_sel,
            on_double_click=_on_dbl,
            on_cell_edited=_on_edit,
            context_menu=ctx_menu,
        )

    def _build_columns(
        self,
        adapter: _BaseAdapter,
        specs: Sequence[Column[Any] | str] | None,
    ) -> list[Column[int]]:
        if specs is None:
            col_names = adapter.column_names()
            specs = col_names

        out: list[Column[int]] = []
        for spec in specs:
            if isinstance(spec, str):
                key = spec
                title = "Index" if key == _PandasAdapter._INDEX_KEY else key
                readonly = adapter.is_col_readonly(key)
                align = "right" if adapter.is_numeric_col(key) else "left"
                out.append(
                    Column[int](
                        key=key,
                        title=title,
                        getter=self._make_getter(key),
                        setter=None if readonly else self._make_setter(key),
                        editable=False if readonly else None,
                        align=align,
                        stretch=True,
                    )
                )
            elif isinstance(spec, Column):
                key = spec.key
                readonly = adapter.is_col_readonly(key) or (spec.editable is False)
                user_getter = spec.getter
                user_setter = spec.setter
                user_sort_key = spec.sort_key
                user_renderer = spec.cell_renderer
                user_editor = spec.editor

                def _wrap_getter(g: Callable[[Any], Any], k: str) -> Callable[[int], Any]:
                    if g is not None:
                        return lambda i: g(self._adapter.get_row(i))
                    return self._make_getter(k)

                def _wrap_setter(s: Callable[[Any, Any], None] | None, k: str) -> Callable[[int, Any], None] | None:
                    if readonly:
                        return None
                    if s is not None:
                        return lambda i, v: s(self._adapter.get_row(i), v)
                    return self._make_setter(k)

                def _wrap_sort_key(sk: Callable[[Any], Any] | None) -> Callable[[int], Any] | None:
                    if sk is None:
                        return None
                    return lambda i: sk(self._adapter.get_row(i))

                def _wrap_renderer(r: Callable[[Any, int], None] | None) -> Callable[[int, int], None] | None:
                    if r is None:
                        return None
                    return lambda i, disp_i: r(self._adapter.get_row(i), disp_i)

                def _wrap_editor(
                    ed: Callable[[Any, int], tuple[bool, Any]] | None,
                ) -> Callable[[int, int], tuple[bool, Any]] | None:
                    if ed is None:
                        return None
                    return lambda i, disp_i: ed(self._adapter.get_row(i), disp_i)

                out.append(
                    Column[int](
                        key=key,
                        title=spec.title,
                        getter=_wrap_getter(user_getter, key),
                        width=spec.width,
                        stretch=spec.stretch,
                        sortable=spec.sortable,
                        align=spec.align,
                        sort_key=_wrap_sort_key(user_sort_key),
                        cell_renderer=_wrap_renderer(user_renderer),
                        editable=False if readonly else spec.editable,
                        setter=_wrap_setter(user_setter, key),
                        editor=_wrap_editor(user_editor),
                    )
                )
            else:
                raise TypeError(f"Column spec must be str or Column, got {type(spec).__name__}")
        return out

    def _make_getter(self, key: str) -> Callable[[int], Any]:
        return lambda i: self._adapter.get_cell(i, key)

    def _make_setter(self, key: str) -> Callable[[int, Any], None]:
        return lambda i, v: self._adapter.set_cell(i, key, v)

    def export_rows(self) -> list[dict[str, Any]]:
        """Return all grid rows as a list of ``dict[col_name, value]``."""
        cols = self._adapter.column_names()
        n = self._adapter.row_count()
        return [{c: self._adapter.get_cell(i, c) for c in cols} for i in range(n)]

    def export_csv(self) -> str:
        """Serialize all grid rows to a CSV string."""
        return rows_to_csv(self.export_rows())

    def save_csv(self, path: str) -> None:
        """Write all grid rows to ``path`` as UTF-8-SIG CSV."""
        save_rows_csv(path, self.export_rows())

    # ---- Rendering ----
    def render(
        self,
        *,
        height: float = 0.0,
        theme: ThemePalette | None = None,
        lang: str | None = None,
    ) -> None:
        """Render the bound dataset using the underlying virtualized :class:`DataTable`."""
        from imgui_bundle import imgui

        # Auto-hydrate if bound to an initially empty list that later received items
        if self._adapter.kind == "empty" and isinstance(self._adapter.data, Sequence) and len(self._adapter.data) > 0:
            self.set_data(self._adapter.data, reset_selection=False, _emit=False)

        if self._show_csv_actions and self._adapter.row_count() > 0:
            lc = current_lang(lang)
            lbl_copy = {"zh": "复制 CSV", "en": "Copy CSV", "ja": "CSV をコピー"}.get(lc, "Copy CSV")
            lbl_save = {"zh": "保存 CSV", "en": "Save CSV", "ja": "CSV を保存"}.get(lc, "Save CSV")
            dlg_title = {"zh": "保存表格为 CSV", "en": "Save Table as CSV", "ja": "テーブルを CSV で保存"}.get(lc, "Save CSV")
            imgui.push_id(f"csv_{self.id}")
            if imgui.small_button(lbl_copy):
                copy_text(self.export_csv())
            imgui.same_line()
            if imgui.small_button(lbl_save):
                dialogs = current_dialogs()
                if dialogs is not None:
                    dialogs.save_file(dlg_title, filters=["CSV", "*.csv"], callback=self.save_csv)
            imgui.pop_id()

        self._table.render(
            range(self._adapter.row_count()),
            height=height,
            theme=theme,
            lang=lang,
        )
