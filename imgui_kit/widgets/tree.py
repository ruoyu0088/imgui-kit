"""Searchable hierarchical TreeView widget with selection, context menu, and Signals."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Sequence

from imgui_bundle import ImVec2, imgui

from ..signals import Signal
from ..theme import ThemePalette
from .base import TextOrFn, current_theme, resolve_text
from .form import SearchInput


@dataclass
class TreeNode:
    """Hierarchical node rendered inside a ``TreeView``."""
    key: str
    label: TextOrFn
    children: list["TreeNode"] = field(default_factory=list)
    data: Any = None
    badge: TextOrFn = ""
    expanded: bool = False


class TreeView:
    """Hierarchical expandable tree with optional search filter, selection, and Signals."""

    def __init__(
        self,
        id: str = "##tree_view",
        *,
        searchable: bool = False,
        on_select: Callable[[TreeNode], None] | None = None,
        on_activate: Callable[[TreeNode], None] | None = None,
        context_menu: Callable[[TreeNode], None] | None = None,
    ) -> None:
        self.id = id
        self.searchable = bool(searchable)
        self.context_menu = context_menu
        self._search = SearchInput(f"{id}_search")
        self._selected_key: str = ""

        self.selected: Signal[[TreeNode]] = Signal()
        self.activated: Signal[[TreeNode]] = Signal()
        if on_select is not None:
            self.selected.connect(on_select)
        if on_activate is not None:
            self.activated.connect(on_activate)

    @property
    def selected_key(self) -> str:
        """Key of the currently selected tree node."""
        return self._selected_key

    def select(self, key: str) -> None:
        """Programmatically select a tree node by ``key``."""
        self._selected_key = str(key)

    def _matches(self, node: TreeNode, q: str) -> bool:
        if not q:
            return True
        if q in resolve_text(node.label).lower():
            return True
        return any(self._matches(ch, q) for ch in node.children)

    def _draw_node(
        self,
        node: TreeNode,
        q: str,
        th: ThemePalette,
        sel_out: list[TreeNode],
        act_out: list[TreeNode],
    ) -> None:
        if q and not self._matches(node, q):
            return
        is_leaf = not node.children
        flags = imgui.TreeNodeFlags_.span_avail_width | imgui.TreeNodeFlags_.open_on_arrow
        if is_leaf:
            flags |= imgui.TreeNodeFlags_.leaf | imgui.TreeNodeFlags_.no_tree_push_on_open
        if node.key == self._selected_key:
            flags |= imgui.TreeNodeFlags_.selected
        if node.expanded or q:
            flags |= imgui.TreeNodeFlags_.default_open

        lbl = resolve_text(node.label)
        badge = resolve_text(node.badge) if node.badge else ""
        full_lbl = f"{lbl}  {badge}###{self.id}_n_{node.key}" if badge else f"{lbl}###{self.id}_n_{node.key}"
        opened = imgui.tree_node_ex(full_lbl, flags)

        if imgui.is_item_clicked() and not imgui.is_item_toggled_open():
            if self._selected_key != node.key:
                self._selected_key = node.key
                sel_out.append(node)
        if imgui.is_item_hovered() and imgui.is_mouse_double_clicked(imgui.MouseButton_.left):
            act_out.append(node)
        if self.context_menu is not None and imgui.begin_popup_context_item(f"##tctx_{node.key}"):
            self._selected_key = node.key
            self.context_menu(node)
            imgui.end_popup()

        if opened and not is_leaf:
            for ch in node.children:
                self._draw_node(ch, q, th, sel_out, act_out)
            imgui.tree_pop()

    def render(
        self,
        roots: Sequence[TreeNode],
        *,
        height: float = 0.0,
        bordered: bool = True,
        theme: ThemePalette | None = None,
    ) -> None:
        """Render the optional search bar and hierarchical tree view."""
        th = current_theme(theme)
        tree_h = float(height)
        if self.searchable:
            self._search.render(theme=th)
            if tree_h > 0.0:
                tree_h = max(60.0, tree_h - imgui.get_frame_height_with_spacing())

        q = self._search.value.strip().lower()
        sel_out: list[TreeNode] = []
        act_out: list[TreeNode] = []
        cflags = imgui.ChildFlags_.borders if bordered else imgui.ChildFlags_.none
        if imgui.begin_child(f"{self.id}_body", ImVec2(0, tree_h), cflags):
            for root in roots:
                self._draw_node(root, q, th, sel_out, act_out)
        imgui.end_child()

        for n in sel_out:
            self.selected.emit(n)
        for n in act_out:
            self.activated.emit(n)
