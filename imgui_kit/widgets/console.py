"""Thread-safe, virtualized, theme-aware LogConsole widget."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
import threading
from typing import Callable, Literal

from imgui_bundle import ImVec2, imgui

from ..signals import Signal
from ..theme import ThemePalette
from .base import TextOrFn, current_fonts, current_lang, current_theme, resolve_text
from .helpers import copy_text

LogLevel = Literal["info", "cmd", "ok", "warn", "err", "muted"]

_CONSOLE_I18N: dict[str, dict[str, str]] = {
    "zh": {"auto_scroll": "自动滚动", "copy": "复制", "clear": "清空", "filter": "过滤日志...", "select": "可选文本"},
    "en": {"auto_scroll": "Auto-scroll", "copy": "Copy", "clear": "Clear", "filter": "Filter logs...", "select": "Select Text"},
    "ja": {"auto_scroll": "自動スクロール", "copy": "コピー", "clear": "クリア", "filter": "ログを絞り込み...", "select": "テキスト選択"},
}


@dataclass(slots=True)
class LogEntry:
    """Single timestamp-free log line with semantic severity level."""
    text: str
    level: LogLevel = "info"


class LogConsole:
    """Thread-safe ring-buffered log console with virtualized rendering and mono font."""

    def __init__(
        self,
        id: str = "##log_console",
        *,
        max_lines: int = 20000,
        auto_scroll: bool = True,
        selectable: bool = True,
        show_toolbar: bool = True,
        show_filter: bool = False,
        title: TextOrFn = "",
        on_clear: Callable[[], None] | None = None,
    ) -> None:
        self.id = id
        self.max_lines = max(100, int(max_lines))
        self.auto_scroll = bool(auto_scroll)
        self.selectable = bool(selectable)
        self.show_toolbar = bool(show_toolbar)
        self.show_filter = bool(show_filter)
        self.title = title

        self._lock = threading.Lock()
        self._lines: deque[LogEntry] = deque(maxlen=self.max_lines)
        self._filter: str = ""
        self._scroll_to_bottom: bool = False
        self._version: int = 0
        self._cached_key: tuple[int, str] = (-1, "")
        self._cached_text: str = ""

        self.cleared: Signal[[]] = Signal()
        if on_clear is not None:
            self.cleared.connect(on_clear)

    def append(self, text: str, level: LogLevel = "info") -> None:
        """Thread-safe append (splits multi-line strings automatically)."""
        if not text:
            return
        parts = str(text).splitlines()
        with self._lock:
            for line in parts:
                self._lines.append(LogEntry(line, level))
            self._version += 1
            if self.auto_scroll:
                self._scroll_to_bottom = True

    def clear(self) -> None:
        """Clear all buffered log entries and emit the ``cleared`` signal."""
        with self._lock:
            self._lines.clear()
            self._version += 1
        self.cleared.emit()

    def get_text(self) -> str:
        """Return all buffered log lines joined by newlines."""
        with self._lock:
            return "\n".join(e.text for e in self._lines)

    def __len__(self) -> int:
        with self._lock:
            return len(self._lines)

    def _level_color(self, level: LogLevel, th: ThemePalette):
        if level == "cmd":
            return th.log_cmd
        if level == "ok":
            return th.log_ok
        if level == "warn":
            return th.amber
        if level == "err":
            return th.log_err
        if level == "muted":
            return th.log_dim
        return th.log_text

    def render(
        self,
        height: float = 0.0,
        *,
        theme: ThemePalette | None = None,
        lang: str | None = None,
        bordered: bool = True,
    ) -> None:
        """Render the optional toolbar and selectable or color-coded virtualized log view."""
        th = current_theme(theme)
        lc = current_lang(lang)
        tr = _CONSOLE_I18N.get(lc, _CONSOLE_I18N["zh"])
        no_scroll = imgui.WindowFlags_.no_scrollbar | imgui.WindowFlags_.no_scroll_with_mouse
        cflags = imgui.ChildFlags_.borders if bordered else imgui.ChildFlags_.none

        if not imgui.begin_child(self.id, ImVec2(0, height), cflags, no_scroll):
            imgui.end_child()
            return

        if self.show_toolbar:
            title_txt = resolve_text(self.title) if self.title else ""
            if title_txt:
                imgui.align_text_to_frame_padding()
                imgui.text_unformatted(title_txt)
                imgui.same_line()
            _, self.auto_scroll = imgui.checkbox(f"{tr['auto_scroll']}###{self.id}_as", self.auto_scroll)
            imgui.same_line()
            _, self.selectable = imgui.checkbox(f"{tr['select']}###{self.id}_sel", self.selectable)
            imgui.same_line()
            if imgui.button(f"{tr['copy']}###{self.id}_cp"):
                copy_text(self.get_text())
            imgui.same_line()
            if imgui.button(f"{tr['clear']}###{self.id}_cl"):
                self.clear()
            if self.show_filter:
                imgui.same_line()
                imgui.set_next_item_width(-1.0)
                _, self._filter = imgui.input_text_with_hint(f"{self.id}_flt", tr["filter"], self._filter)
            imgui.separator()

        with self._lock:
            ver = self._version
            snapshot = list(self._lines)
            should_scroll = self._scroll_to_bottom
            self._scroll_to_bottom = False

        q = self._filter.strip().lower()
        if q:
            snapshot = [e for e in snapshot if q in e.text.lower()]

        fonts = current_fonts()
        pushed_mono = bool(fonts is not None and fonts.push_mono())
        try:
            if self.selectable:
                cache_key = (ver, q)
                if cache_key != self._cached_key:
                    self._cached_text = "\n".join(e.text for e in snapshot)
                    self._cached_key = cache_key
                imgui.push_style_color(imgui.Col_.frame_bg, th.stats_bg)
                imgui.push_style_var(imgui.StyleVar_.frame_border_size, 0.0)
                imgui.input_text_multiline(
                    f"{self.id}_sel_box",
                    self._cached_text,
                    ImVec2(-1.0, -1.0),
                    imgui.InputTextFlags_.read_only,
                )
                imgui.pop_style_var()
                imgui.pop_style_color()
            else:
                imgui.push_style_color(imgui.Col_.child_bg, th.stats_bg)
                if imgui.begin_child(
                    f"{self.id}_body",
                    ImVec2(0, 0),
                    imgui.ChildFlags_.none,
                    imgui.WindowFlags_.horizontal_scrollbar,
                ):
                    clipper = imgui.ListClipper()
                    clipper.begin(len(snapshot))
                    while clipper.step():
                        for i in range(clipper.display_start, clipper.display_end):
                            entry = snapshot[i]
                            imgui.text_colored(self._level_color(entry.level, th), entry.text)
                    clipper.end()
                    if should_scroll or (self.auto_scroll and imgui.get_scroll_y() >= imgui.get_scroll_max_y() - 4.0):
                        imgui.set_scroll_here_y(1.0)
                imgui.end_child()
                imgui.pop_style_color()
        finally:
            if pushed_mono:
                fonts.pop_mono()
        imgui.end_child()
