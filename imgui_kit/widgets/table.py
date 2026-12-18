"""Virtualized, sortable, searchable DataTable widget."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Generic, Literal, Sequence, TypeVar

from imgui_bundle import ImVec2, imgui

from ..signals import Signal
from ..theme import ThemePalette
from .base import TextOrFn, current_lang, current_theme, resolve_text

T = TypeVar("T")

_TABLE_I18N: dict[str, dict[str, str]] = {
    "zh": {"search": "搜索...", "empty": "暂无数据", "clear": "清空"},
    "en": {"search": "Search...", "empty": "No items", "clear": "Clear"},
    "ja": {"search": "検索...", "empty": "データなし", "clear": "クリア"},
}


@dataclass
class Column(Generic[T]):
    """Column specification for ``DataTable``."""

    key: str
    title: TextOrFn
    getter: Callable[[T], Any]
    width: float = 0.0
    stretch: bool = False
    sortable: bool = True
    align: Literal["left", "right", "center"] = "left"
    sort_key: Callable[[T], Any] | None = None
    cell_renderer: Callable[[T, int], None] | None = None


class DataTable(Generic[T]):
    """Virtualized Dear ImGui table with sorting, search, selection, and signals."""

    def __init__(
        self,
        id: str,
        columns: list[Column[T]],
        *,
        row_key: Callable[[T], str] | None = None,
        multi_select: bool = False,
        searchable: bool = False,
        search_hint: TextOrFn = "",
        empty_text: TextOrFn = "",
        on_select: Callable[[list[T]], None] | None = None,
        on_double_click: Callable[[T], None] | None = None,
        context_menu: Callable[[T, list[T]], None] | None = None,
    ) -> None:
        self.id = id
        self.columns: list[Column[T]] = list(columns)
        self.row_key_fn = row_key
        self.multi_select = bool(multi_select)
        self.searchable = bool(searchable)
        self.search_hint = search_hint
        self.empty_text = empty_text
        self.context_menu = context_menu

        self._search: str = ""
        self._selected: set[str] = set()
        self._sort_col_idx: int = -1
        self._sort_desc: bool = False

        self.selection_changed: Signal[[list[T]]] = Signal()
        self.row_activated: Signal[[T]] = Signal()
        if on_select is not None:
            self.selection_changed.connect(on_select)
        if on_double_click is not None:
            self.row_activated.connect(on_double_click)

    @property
    def selected_keys(self) -> set[str]:
        return set(self._selected)

    @property
    def search_query(self) -> str:
        return self._search

    def set_search(self, query: str) -> None:
        self._search = str(query)

    def clear_selection(self) -> None:
        if self._selected:
            self._selected.clear()
            self.selection_changed.emit([])

    def _key_for(self, row: T, idx: int) -> str:
        if self.row_key_fn is not None:
            return str(self.row_key_fn(row))
        return str(idx)

    def _filter_rows(self, rows: Sequence[T]) -> list[tuple[str, T]]:
        q = self._search.strip().lower()
        result: list[tuple[str, T]] = []
        for idx, row in enumerate(rows):
            if q:
                matched = False
                for col in self.columns:
                    val = col.getter(row)
                    if val is not None and q in str(val).lower():
                        matched = True
                        break
                if not matched:
                    continue
            result.append((self._key_for(row, idx), row))
        return result

    def _sort_rows(self, items: list[tuple[str, T]]) -> list[tuple[str, T]]:
        if not (0 <= self._sort_col_idx < len(self.columns)):
            return items
        col = self.columns[self._sort_col_idx]
        if not col.sortable:
            return items

        def _safe_key(pair: tuple[str, T]):
            raw = col.sort_key(pair[1]) if col.sort_key is not None else col.getter(pair[1])
            if raw is None:
                return (1, "")
            if isinstance(raw, (int, float)):
                return (0, raw)
            return (0, str(raw).lower())

        try:
            return sorted(items, key=_safe_key, reverse=self._sort_desc)
        except TypeError:
            return sorted(items, key=lambda p: str(col.getter(p[1]) or "").lower(), reverse=self._sort_desc)

    def render(
        self,
        rows: Sequence[T],
        *,
        height: float = 0.0,
        theme: ThemePalette | None = None,
        lang: str | None = None,
    ) -> None:
        th = current_theme(theme)
        lc = current_lang(lang)
        tr = _TABLE_I18N.get(lc, _TABLE_I18N["zh"])

        table_h = float(height)
        if self.searchable:
            hint = resolve_text(self.search_hint) if self.search_hint else tr["search"]
            clear_w = 56.0 if self._search else 0.0
            imgui.set_next_item_width(-(clear_w + 6.0) if clear_w else -1.0)
            _, self._search = imgui.input_text_with_hint(f"{self.id}_search", hint, self._search)
            if self._search:
                imgui.same_line()
                if imgui.button(f"{tr['clear']}###{self.id}_clr", ImVec2(clear_w, 0)):
                    self._search = ""
            if table_h > 0.0:
                table_h = max(60.0, table_h - imgui.get_frame_height_with_spacing())

        filtered = self._filter_rows(rows)
        if not filtered:
            empty_msg = resolve_text(self.empty_text) if self.empty_text else tr["empty"]
            if imgui.begin_child(f"{self.id}_empty", ImVec2(0, table_h), imgui.ChildFlags_.borders):
                imgui.text_colored(th.text_muted, empty_msg)
            imgui.end_child()
            return

        display_items = self._sort_rows(filtered)
        by_key = {k: r for k, r in display_items}

        tbl_flags = (
            imgui.TableFlags_.borders_inner_h
            | imgui.TableFlags_.borders_outer
            | imgui.TableFlags_.row_bg
            | imgui.TableFlags_.resizable
            | imgui.TableFlags_.scroll_y
            | imgui.TableFlags_.sizing_fixed_fit
            | imgui.TableFlags_.sortable
        )

        if not imgui.begin_table(self.id, len(self.columns), tbl_flags, ImVec2(0, table_h)):
            return

        imgui.table_setup_scroll_freeze(0, 1)
        for col in self.columns:
            cflags = 0
            if col.stretch:
                cflags |= imgui.TableColumnFlags_.width_stretch
            elif col.width > 0.0:
                cflags |= imgui.TableColumnFlags_.width_fixed
            else:
                cflags |= imgui.TableColumnFlags_.width_stretch
            if not col.sortable:
                cflags |= imgui.TableColumnFlags_.no_sort
            imgui.table_setup_column(resolve_text(col.title), cflags, col.width)
        imgui.table_headers_row()

        # Sync ImGui sort specs
        sort_specs = imgui.table_get_sort_specs()
        if sort_specs is not None and sort_specs.specs_dirty:
            if sort_specs.specs_count > 0:
                sp = sort_specs.get_specs(0)
                self._sort_col_idx = int(sp.column_index)
                self._sort_desc = sp.sort_direction == imgui.SortDirection.descending
            else:
                self._sort_col_idx = -1
            sort_specs.specs_dirty = False
            display_items = self._sort_rows(filtered)

        clipper = imgui.ListClipper()
        clipper.begin(len(display_items))
        sel_changed = False
        activated_row: T | None = None

        while clipper.step():
            for row_i in range(clipper.display_start, clipper.display_end):
                rkey, row = display_items[row_i]
                is_sel = rkey in self._selected
                imgui.table_next_row()

                for col_i, col in enumerate(self.columns):
                    imgui.table_set_column_index(col_i)
                    if col_i == 0:
                        sel_flags = (
                            imgui.SelectableFlags_.span_all_columns
                            | imgui.SelectableFlags_.allow_overlap
                        )
                        clicked, _ = imgui.selectable(f"##row_{rkey}", is_sel, sel_flags)
                        if clicked:
                            io = imgui.get_io()
                            if self.multi_select and io.key_ctrl:
                                if is_sel:
                                    self._selected.discard(rkey)
                                else:
                                    self._selected.add(rkey)
                            else:
                                self._selected = {rkey}
                            sel_changed = True
                        if imgui.is_item_hovered() and imgui.is_mouse_double_clicked(imgui.MouseButton_.left):
                            activated_row = row
                        if self.context_menu is not None and imgui.begin_popup_context_item(f"##ctx_{rkey}"):
                            if rkey not in self._selected:
                                self._selected = {rkey}
                                sel_changed = True
                            sel_rows = [by_key[k] for k in self._selected if k in by_key]
                            self.context_menu(row, sel_rows)
                            imgui.end_popup()
                        imgui.same_line(0, 0)

                    if col.cell_renderer is not None:
                        col.cell_renderer(row, row_i)
                    else:
                        txt = "" if col.getter(row) is None else str(col.getter(row))
                        if col.align == "right":
                            avail_x = imgui.get_content_region_avail().x
                            tw = imgui.calc_text_size(txt).x
                            if avail_x > tw:
                                imgui.set_cursor_pos_x(imgui.get_cursor_pos_x() + avail_x - tw)
                        elif col.align == "center":
                            avail_x = imgui.get_content_region_avail().x
                            tw = imgui.calc_text_size(txt).x
                            if avail_x > tw:
                                imgui.set_cursor_pos_x(imgui.get_cursor_pos_x() + (avail_x - tw) * 0.5)
                        imgui.text_unformatted(txt)

        clipper.end()
        imgui.end_table()

        if sel_changed:
            sel_rows = [by_key[k] for k in self._selected if k in by_key]
            self.selection_changed.emit(sel_rows)
        if activated_row is not None:
            self.row_activated.emit(activated_row)
