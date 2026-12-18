"""Reusable Dear ImGui widgets & high-level UI controls for imgui-kit."""

from .base import (
    BoolOrFn,
    Renderable,
    TextOrFn,
    Widget,
    current_dialogs,
    current_fonts,
    current_lang,
    current_theme,
    render_content,
    resolve_bool,
    resolve_text,
    set_ui_context,
)
from .card import Card
from .code_editor import CodeEditor
from .console import LogConsole, LogEntry, LogLevel
from .helpers import (
    center_next_modal,
    copy_text,
    draw_editor_line_highlight,
    int_stepper,
    open_in_explorer,
    render_theme_picker_popup,
    tooltip,
    trim_label,
)
from .image_preview import ImagePreview
from .modal import MessageDialog, ModalDialog, ProgressModal, ShortcutDialog
from .path_picker import PathMode, PathPicker
from .splitter import SplitPane
from .status import BadgeTone, StatusBadge, StatusBar
from .table import Column, DataTable
from .tabs import TabControl, TabItem, TabStyle
from .toolbar import BUILTIN_ICONS, ButtonVariant, IconButton, IconDrawFn, Toolbar, ToolbarButton, ToolbarCombo, ToolbarItem

__all__ = [
    # Base & context
    "Widget",
    "Renderable",
    "TextOrFn",
    "BoolOrFn",
    "render_content",
    "resolve_text",
    "resolve_bool",
    "set_ui_context",
    "current_theme",
    "current_lang",
    "current_fonts",
    "current_dialogs",
    # High-level P0 & P1 controls
    "TabItem",
    "TabControl",
    "TabStyle",
    "BUILTIN_ICONS",
    "ButtonVariant",
    "IconDrawFn",
    "IconButton",
    "ToolbarButton",
    "ToolbarCombo",
    "ToolbarItem",
    "Toolbar",
    "Column",
    "DataTable",
    "SplitPane",
    "LogEntry",
    "LogLevel",
    "LogConsole",
    "PathMode",
    "PathPicker",
    "Card",
    "CodeEditor",
    "ModalDialog",
    "MessageDialog",
    "ProgressModal",
    "ShortcutDialog",
    "BadgeTone",
    "StatusBadge",
    "StatusBar",
    "ImagePreview",
    # Low-level helpers (100% backwards-compatible)
    "trim_label",
    "center_next_modal",
    "tooltip",
    "copy_text",
    "open_in_explorer",
    "int_stepper",
    "render_theme_picker_popup",
    "draw_editor_line_highlight",
]
