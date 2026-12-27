"""Reusable Dear ImGui widgets & high-level UI controls for imgui-kit."""

from .annotation_canvas import (
    ANNOTATION_COLORS,
    Annotation,
    AnnotationHistory,
    AnnotationKind,
    ImageAnnotationCanvas,
    RGBA,
    annotation_bbox,
    get_annotation_handles,
    hit_test_annotation,
    hit_test_handle,
    move_annotation,
    render_annotations_pil,
    resize_annotation,
    sample_mosaic_grid,
)
from .audio_waveform import AudioWaveformWidget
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
from .card import Card, CollapsibleCard
from .code_editor import CodeEditor
from .command_palette import CommandItem, CommandPalette
from .console import LogConsole, LogEntry, LogLevel
from .data_form import DataForm, FieldEditor, FieldSpec
from .data_grid import DataGrid
from .form import ColorPickerButton, FormGrid, SearchInput
from .helpers import (
    center_next_modal,
    copy_text,
    draw_editor_line_highlight,
    grab_clipboard_rgb,
    inline_label_row,
    int_stepper,
    load_image_rgb,
    open_in_explorer,
    render_theme_picker_popup,
    rows_to_csv,
    save_rows_csv,
    tooltip,
    trim_label,
    wrap_lines_to_width,
    wrapped_tooltip,
)
from .icons import (
    COLOR_KEYS,
    ICON_KEYS,
    color_picker_combo,
    draw_gear_icon,
    draw_pin_icon,
    draw_vector_icon,
    icon_picker_combo,
    resolve_semantic_color,
)
from .image_canvas import ImageCompareView, InteractiveImageCanvas, draw_pixel_magnifier
from .image_preview import ImagePreview
from .metrics import MetricCard, MetricTone, Sparkline
from .modal import MessageDialog, ModalDialog, ProgressModal, ShortcutDialog
from .path_picker import PathMode, PathPicker
from .splitter import SplitPane
from .status import BadgeTone, StatusBadge, StatusBar
from .stepped_slider import SteppedSlider
from .svg_viewer import SvgViewer, repair_svg_xml
from .table import Column, DataTable
from .tabs import TabControl, TabItem, TabStyle
from .toast import ToastItem, ToastManager, ToastTone
from .toml_editor import TomlEditorPanel, TomlFileEntry
from .toolbar import (
    BUILTIN_ICONS,
    ButtonVariant,
    IconButton,
    IconDrawFn,
    Toolbar,
    ToolbarButton,
    ToolbarCombo,
    ToolbarItem,
    draw_builtin_icon,
    icon_tool_button,
    toolbar_separator,
)
from .tree import TreeNode, TreeView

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
    "draw_builtin_icon",
    "icon_tool_button",
    "toolbar_separator",
    "ToolbarButton",
    "ToolbarCombo",
    "ToolbarItem",
    "Toolbar",
    "Column",
    "DataTable",
    "DataGrid",
    "SplitPane",
    "LogEntry",
    "LogLevel",
    "LogConsole",
    "PathMode",
    "PathPicker",
    "Card",
    "CollapsibleCard",
    "CodeEditor",
    "CommandItem",
    "CommandPalette",
    "FormGrid",
    "DataForm",
    "FieldSpec",
    "FieldEditor",
    "SearchInput",
    "ColorPickerButton",
    "ModalDialog",
    "MessageDialog",
    "ProgressModal",
    "ShortcutDialog",
    "BadgeTone",
    "StatusBadge",
    "StatusBar",
    "ImagePreview",
    "InteractiveImageCanvas",
    "ImageCompareView",
    "draw_pixel_magnifier",
    "ANNOTATION_COLORS",
    "AnnotationKind",
    "RGBA",
    "Annotation",
    "AnnotationHistory",
    "ImageAnnotationCanvas",
    "annotation_bbox",
    "get_annotation_handles",
    "hit_test_handle",
    "hit_test_annotation",
    "move_annotation",
    "resize_annotation",
    "sample_mosaic_grid",
    "render_annotations_pil",
    "AudioWaveformWidget",
    "SteppedSlider",
    "SvgViewer",
    "repair_svg_xml",
    "ToastTone",
    "ToastItem",
    "ToastManager",
    "TomlFileEntry",
    "TomlEditorPanel",
    "TreeNode",
    "TreeView",
    "MetricTone",
    "Sparkline",
    "MetricCard",
    # Vector icons & pickers
    "ICON_KEYS",
    "COLOR_KEYS",
    "resolve_semantic_color",
    "draw_vector_icon",
    "draw_gear_icon",
    "draw_pin_icon",
    "icon_picker_combo",
    "color_picker_combo",
    # Low-level helpers (100% backwards-compatible)
    "trim_label",
    "wrap_lines_to_width",
    "center_next_modal",
    "tooltip",
    "wrapped_tooltip",
    "copy_text",
    "open_in_explorer",
    "int_stepper",
    "inline_label_row",
    "rows_to_csv",
    "save_rows_csv",
    "load_image_rgb",
    "grab_clipboard_rgb",
    "render_theme_picker_popup",
    "draw_editor_line_highlight",
]
