"""Unit tests for DataGrid multi-backend support and strict lazy loading."""

from __future__ import annotations

import subprocess
import sys
import unittest
from dataclasses import dataclass

from imgui_kit import Column, DataGrid, Widget


@dataclass
class _Device:
    name: str
    port: int
    latency: float
    online: bool


class DataGridTests(unittest.TestCase):
    def test_dict_list_auto_columns_filter_sort_edit(self) -> None:
        rows = [
            {"name": "beta", "count": 20, "enabled": True},
            {"name": "alpha", "count": 5, "enabled": False},
            {"name": "gamma", "count": 12, "enabled": True},
        ]
        grid = DataGrid("##dg_dict", rows, searchable=True, editable=True)
        self.assertIsInstance(grid, Widget)
        self.assertEqual(grid.data_kind, "dicts")
        self.assertEqual(grid.row_count, 3)
        self.assertEqual(grid.column_names, ["name", "count", "enabled"])
        self.assertEqual(grid._table.columns[1].align, "right")
        self.assertEqual(grid._table.columns[0].align, "left")

        # Search
        grid.set_search("alp")
        filtered = grid._table._filter_rows(range(grid.row_count))
        self.assertEqual([i for _, i in filtered], [1])
        grid.set_search("")

        # Sort by count ascending
        grid._table._sort_col_idx = 1
        grid._table._sort_desc = False
        ordered = grid._table._sort_rows(grid._table._filter_rows(range(grid.row_count)))
        self.assertEqual([rows[i]["name"] for _, i in ordered], ["alpha", "gamma", "beta"])

        # Inline edit mutates original dict in place
        col_count = grid._table.columns[1]
        grid._table._apply_cell_edit(0, col_count, "99")
        self.assertEqual(rows[0]["count"], 99)

    def test_dataclass_list_and_custom_columns(self) -> None:
        devs = [
            _Device("X55", 22, 1.5, True),
            _Device("R36", 2222, 4.2, False),
        ]
        grid = DataGrid("##dg_dc", devs, editable=True)
        self.assertEqual(grid.data_kind, "dataclasses")
        self.assertEqual(grid.column_names, ["name", "port", "latency", "online"])
        self.assertEqual(grid._adapter.get_cell(0, "name"), "X55")

        # Edit dataclass field
        grid._adapter.set_cell(1, "port", "8080")
        grid._adapter.set_cell(1, "online", "true")
        self.assertEqual(devs[1].port, 8080)
        self.assertTrue(devs[1].online)

        # Custom Column subset & getter receives the dataclass instance
        custom = DataGrid(
            "##dg_dc_custom",
            devs,
            columns=[
                "name",
                Column("endpoint", "Endpoint", lambda d: f"{d.name}:{d.port}"),
            ],
        )
        self.assertEqual(custom.column_names, ["name", "endpoint"])
        self.assertEqual(custom._table.columns[1].getter(0), "X55:22")

    def test_empty_list_auto_hydrates_on_set_and_refresh(self) -> None:
        rows: list[dict] = []
        grid = DataGrid("##dg_empty", rows)
        self.assertEqual(grid.data_kind, "empty")
        self.assertEqual(grid.row_count, 0)

        rows.append({"k": "v", "n": 1})
        grid.refresh()
        self.assertEqual(grid.data_kind, "dicts")
        self.assertEqual(grid.row_count, 1)
        self.assertEqual(grid.column_names, ["k", "n"])

    def test_pandas_dataframe(self) -> None:
        try:
            import pandas as pd
        except ImportError:
            self.skipTest("pandas not installed")

        df = pd.DataFrame(
            {"pkg": ["numpy", "polars"], "ver": [2, 1], "mb": [15.5, 42.0]},
            index=["r0", "r1"],
        )
        grid = DataGrid("##dg_pd", df, show_index=True, editable=True)
        self.assertEqual(grid.data_kind, "pandas")
        self.assertEqual(grid.row_count, 2)
        self.assertEqual(grid.column_names, ["__index__", "pkg", "ver", "mb"])
        self.assertEqual(grid._adapter.get_cell(0, "__index__"), "r0")
        self.assertFalse(grid._table._is_col_editable(grid._table.columns[0]))

        # Edit mutates DataFrame in place
        grid._adapter.set_cell(0, "ver", "3")
        self.assertEqual(int(df.iat[0, 1]), 3)
        self.assertEqual(grid._adapter.get_row(0), {"pkg": "numpy", "ver": 3, "mb": 15.5})

    def test_polars_dataframe_immutable_edit(self) -> None:
        try:
            import polars as pl
        except ImportError:
            self.skipTest("polars not installed")

        df = pl.DataFrame({"city": ["Tokyo", "Osaka"], "pop": [1400, 275], "active": [True, False]})
        grid = DataGrid("##dg_pl", df, editable=True)
        self.assertEqual(grid.data_kind, "polars")
        self.assertEqual(grid.row_count, 2)
        self.assertEqual(grid.column_names, ["city", "pop", "active"])
        self.assertEqual(grid._adapter.get_cell(1, "city"), "Osaka")

        # Edit rebuilds Polars DataFrame and updates grid.data
        grid._adapter.set_cell(1, "pop", "300")
        self.assertEqual(grid.data["pop"][1], 300)
        self.assertEqual(grid._adapter.get_row(1), {"city": "Osaka", "pop": 300, "active": False})

    def test_numpy_structured_array_and_2d(self) -> None:
        import numpy as np

        dtype = np.dtype([("name", "U16"), ("age", "i4"), ("score", "f8"), ("ok", "?")])
        arr = np.array([("Alice", 30, 98.5, True), ("Bob", 25, 87.0, False)], dtype=dtype)
        grid = DataGrid("##dg_np", arr, editable=True)
        self.assertEqual(grid.data_kind, "numpy_struct")
        self.assertEqual(grid.row_count, 2)
        self.assertEqual(grid.column_names, ["name", "age", "score", "ok"])
        self.assertEqual(grid._adapter.get_cell(0, "name"), "Alice")

        grid._adapter.set_cell(1, "age", "28")
        grid._adapter.set_cell(1, "ok", "true")
        self.assertEqual(int(arr["age"][1]), 28)
        self.assertTrue(bool(arr["ok"][1]))

        # 2D numpy array
        mat = np.array([[1, 2], [3, 4]], dtype=np.int32)
        grid2d = DataGrid("##dg_np2d", mat, editable=True)
        self.assertEqual(grid2d.data_kind, "numpy_2d")
        self.assertEqual(grid2d.column_names, ["col_0", "col_1"])
        grid2d._adapter.set_cell(0, "col_1", "99")
        self.assertEqual(int(mat[0, 1]), 99)

    def test_lazy_imports_in_isolated_subprocesses(self) -> None:
        # 1. Plain Python data must NOT import numpy, pandas, or polars
        code_plain = """
import sys
from dataclasses import dataclass
from imgui_kit import DataGrid

@dataclass
class Item:
    name: str
    val: int

g1 = DataGrid("##g1", [{"a": 1, "b": "x"}])
g2 = DataGrid("##g2", [Item("k", 2)])
assert g1.row_count == 1 and g2.row_count == 1
for mod in ("numpy", "pandas", "polars"):
    assert mod not in sys.modules, f"{mod} should not be imported!"
"""
        res = subprocess.run([sys.executable, "-c", code_plain], capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, msg=res.stderr)

        import importlib.util

        # 2. Polars DataFrame must ONLY import polars (not pandas or numpy)
        if importlib.util.find_spec("polars") is not None:
            code_polars = """
import sys
import polars as pl
from imgui_kit import DataGrid

g = DataGrid("##gp", pl.DataFrame({"x": [1, 2], "y": ["a", "b"]}))
assert g.data_kind == "polars" and g.row_count == 2
assert "polars" in sys.modules
assert "pandas" not in sys.modules, "pandas should not be imported for polars!"
assert "numpy" not in sys.modules, "numpy should not be imported for polars!"
"""
            res = subprocess.run([sys.executable, "-c", code_polars], capture_output=True, text=True)
            self.assertEqual(res.returncode, 0, msg=res.stderr)

        # 3. Numpy structured array must NOT import pandas or polars
        if importlib.util.find_spec("numpy") is not None:
            code_numpy = """
import sys
import numpy as np
from imgui_kit import DataGrid

arr = np.array([("a", 1)], dtype=[("k", "U8"), ("v", "i4")])
g = DataGrid("##gn", arr)
assert g.data_kind == "numpy_struct" and g.row_count == 1
assert "numpy" in sys.modules
assert "pandas" not in sys.modules, "pandas should not be imported for numpy!"
assert "polars" not in sys.modules, "polars should not be imported for numpy!"
"""
            res = subprocess.run([sys.executable, "-c", code_numpy], capture_output=True, text=True)
            self.assertEqual(res.returncode, 0, msg=res.stderr)

        # 4. Pandas DataFrame must NOT import polars
        if importlib.util.find_spec("pandas") is not None:
            code_pandas = """
import sys
import pandas as pd
from imgui_kit import DataGrid

g = DataGrid("##gpd", pd.DataFrame({"x": [1, 2]}))
assert g.data_kind == "pandas" and g.row_count == 2
assert "pandas" in sys.modules
assert "polars" not in sys.modules, "polars should not be imported for pandas!"
"""
            res = subprocess.run([sys.executable, "-c", code_pandas], capture_output=True, text=True)
            self.assertEqual(res.returncode, 0, msg=res.stderr)


if __name__ == "__main__":
    unittest.main()
