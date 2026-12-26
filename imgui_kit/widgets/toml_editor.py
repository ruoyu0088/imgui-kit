"""Multi-file TOML configuration editor panel with live tomllib syntax validation."""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
import inspect
import os
from pathlib import Path
from typing import Any, Callable

try:
    import tomllib
except ImportError:  # pragma: no cover - Python 3.10 fallback
    try:
        import tomli as tomllib  # type: ignore[no-redef]
    except ImportError:
        tomllib = None  # type: ignore[assignment]

from imgui_bundle import ImVec2, imgui

from ..theme import ThemePalette, accent_button, u32, with_alpha
from .base import current_lang, current_theme
from .code_editor import CodeEditor
from .helpers import open_in_explorer, trim_label

_TOML_I18N: dict[str, dict[str, str]] = {
    "zh": {
        "files_hdr": "配置文件",
        "refresh": "刷新",
        "default_sec": "配置",
        "save_btn": "校验并保存 (Ctrl+S)",
        "reload_btn": "从磁盘重载",
        "open_ext_btn": "外部打开",
        "valid": "✓ TOML 语法有效",
        "empty": "未找到 .toml 文件",
        "saved_ok": "已保存 {name}",
        "saved_err": "保存失败: {err}",
        "reloaded": "已从磁盘重新加载 {name}",
        "syntax_err": "TOML 语法错误: {err}",
    },
    "en": {
        "files_hdr": "Config Files",
        "refresh": "Refresh",
        "default_sec": "Config",
        "save_btn": "Validate & Save (Ctrl+S)",
        "reload_btn": "Reload from Disk",
        "open_ext_btn": "Open Externally",
        "valid": "✓ Valid TOML",
        "empty": "No .toml files found",
        "saved_ok": "Saved {name}",
        "saved_err": "Save failed: {err}",
        "reloaded": "Reloaded {name} from disk",
        "syntax_err": "TOML syntax error: {err}",
    },
    "ja": {
        "files_hdr": "設定ファイル",
        "refresh": "更新",
        "default_sec": "設定",
        "save_btn": "検証して保存 (Ctrl+S)",
        "reload_btn": "ディスクから再読込",
        "open_ext_btn": "外部で開く",
        "valid": "✓ TOML 構文有効",
        "empty": ".toml ファイルが見つかりません",
        "saved_ok": "{name} を保存しました",
        "saved_err": "保存に失敗しました: {err}",
        "reloaded": "{name} を再読み込みしました",
        "syntax_err": "TOML 構文エラー: {err}",
    },
}


@dataclass
class TomlFileEntry:
    """Metadata describing a single TOML file shown in ``TomlEditorPanel``."""

    path: Path
    rel_name: str
    section: str
    short_tag: str = ""
    desc: str = ""


class TomlEditorPanel:
    """Split-pane multi-file TOML configuration editor with live ``tomllib`` syntax validation.

    Parameters
    ----------
    configs_dir:
        Directory scanned for ``*.toml`` files.
    on_saved:
        Optional callback invoked on save. Supports either:
        - ``on_saved(path: Path) -> None`` (writes file automatically, then invokes callback)
        - ``on_saved(path: Path, text: str) -> tuple[bool, str] | None`` (delegates custom save/validation)
    toast:
        Optional ``(message, tone)`` notification callable.
    file_groups:
        Optional mapping of ``rel_posix_path -> (section, short_tag, desc)`` or a
        callable ``(configs_dir: Path, path: Path) -> TomlFileEntry``.
    section_order:
        Optional explicit ordering of section headings.
    file_order:
        Optional explicit ordering of relative POSIX file names within sections.
    exclude_names:
        Optional file names (e.g. ``{"launcher_mru.toml"}``) to skip when scanning.
    recursive:
        When ``True`` (default), scans subdirectories recursively as well as ``configs_dir``.
    """

    def __init__(
        self,
        configs_dir: Path | str,
        *,
        on_saved: Callable[..., Any] | None = None,
        toast: Callable[[str, str], None] | None = None,
        file_groups: Mapping[str, tuple[str, str, str]] | Callable[[Path, Path], TomlFileEntry] | None = None,
        section_order: Sequence[str] | None = None,
        file_order: Sequence[str] | None = None,
        exclude_names: Collection[str] | None = None,
        recursive: bool = True,
        id: str = "##imgui_kit_toml_editor",
    ) -> None:
        self.configs_dir = Path(configs_dir).resolve()
        self.on_saved = on_saved
        self.toast = toast
        self.file_groups = file_groups
        self.section_order = list(section_order) if section_order else []
        self.file_order = list(file_order) if file_order else []
        self.exclude_names = set(exclude_names or ())
        self.recursive = bool(recursive)
        self.id = id

        self._files: list[TomlFileEntry] = []
        self._current_path: Path | None = None
        self._syntax_error: str = ""
        self._last_checked_text: str = ""

        self.editor = CodeEditor(
            f"{self.id}_code",
            text="",
            language="TOML",
            show_toolbar=True,
            on_save=self._save_current,
        )
        self.refresh_file_list()

    @property
    def files(self) -> list[TomlFileEntry]:
        """Currently scanned TOML file entries."""
        return list(self._files)

    @property
    def current_path(self) -> Path | None:
        """Currently selected TOML file path, or ``None``."""
        return self._current_path

    @property
    def syntax_error(self) -> str:
        """Latest TOML syntax error message (empty string when valid)."""
        return self._syntax_error

    def _notify(self, msg: str, tone: str = "info") -> None:
        if self.toast is not None:
            self.toast(msg, tone)

    def _describe_file(self, p: Path) -> TomlFileEntry:
        if callable(self.file_groups):
            return self.file_groups(self.configs_dir, p)
        rel = p.relative_to(self.configs_dir).as_posix()
        if isinstance(self.file_groups, Mapping) and rel in self.file_groups:
            sec, tag, desc = self.file_groups[rel]
            return TomlFileEntry(path=p, rel_name=rel, section=sec, short_tag=tag, desc=desc)
        tr = _TOML_I18N.get(current_lang(), _TOML_I18N["zh"])
        if "/" in rel:
            sec = rel.rsplit("/", 1)[0]
        else:
            sec = tr["default_sec"]
        return TomlFileEntry(path=p, rel_name=rel, section=sec, short_tag="", desc=rel)

    def refresh_file_list(self) -> None:
        """Scan ``configs_dir`` for ``.toml`` files and update the grouped sidebar list."""
        found: list[Path] = []
        if self.configs_dir.exists():
            iterator = self.configs_dir.rglob("*.toml") if self.recursive else self.configs_dir.glob("*.toml")
            for p in sorted(iterator, key=lambda x: x.relative_to(self.configs_dir).as_posix().lower()):
                if not p.is_file() or p.name in self.exclude_names:
                    continue
                found.append(p)

        entries = [self._describe_file(p) for p in found]
        sec_ord = self.section_order
        file_ord = self.file_order
        entries.sort(
            key=lambda e: (
                sec_ord.index(e.section) if e.section in sec_ord else 999,
                file_ord.index(e.rel_name) if e.rel_name in file_ord else 999,
                e.section.lower(),
                e.rel_name.lower(),
            )
        )
        self._files = entries

        if self._current_path is None or not self._current_path.exists():
            if self._files:
                self.select_file(self._files[0].path)
            else:
                self._current_path = None
                self.editor.set_text("", mark_clean=True)
                self._syntax_error = ""
                self._last_checked_text = ""

    def select_file(self, path: Path | str) -> None:
        """Load ``path`` into the editor and validate its TOML syntax."""
        resolved = Path(path).resolve()
        self._current_path = resolved
        try:
            content = resolved.read_text(encoding="utf-8")
        except OSError as exc:
            content = f"# Failed to read file: {exc}\n"
        self.editor.set_text(content, mark_clean=True)
        self._last_checked_text = ""
        self.check_syntax(content)

    def check_syntax(self, text: str) -> bool:
        """Validate ``text`` with ``tomllib`` (cached against repeated calls with identical text)."""
        if text == self._last_checked_text:
            return not self._syntax_error
        self._last_checked_text = text
        if tomllib is None:
            self._syntax_error = ""
            return True
        try:
            tomllib.loads(text)
            self._syntax_error = ""
            return True
        except Exception as exc:
            self._syntax_error = str(exc).splitlines()[0]
            return False

    def _on_saved_accepts_text(self) -> bool:
        if self.on_saved is None:
            return False
        try:
            params = [
                p
                for p in inspect.signature(self.on_saved).parameters.values()
                if p.kind in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD)
            ]
            return len(params) >= 2
        except (TypeError, ValueError):
            return False

    def save_current(self, text: str | None = None) -> bool:
        """Validate and save the active TOML file, invoking ``on_saved`` if provided."""
        if self._current_path is None:
            return False
        tr = _TOML_I18N.get(current_lang(), _TOML_I18N["zh"])
        body = self.editor.text if text is None else text
        if not self.check_syntax(body):
            self._notify(tr["syntax_err"].format(err=self._syntax_error), "err")
            return False

        if self.on_saved is not None and self._on_saved_accepts_text():
            res = self.on_saved(self._current_path, body)
            if isinstance(res, tuple) and len(res) == 2:
                ok, msg = bool(res[0]), str(res[1] or "")
                if ok:
                    self.editor.mark_clean()
                    self._notify(msg or tr["saved_ok"].format(name=self._current_path.name), "ok")
                else:
                    self._notify(msg or tr["saved_err"].format(err=""), "err")
                return ok
            self.editor.mark_clean()
            self._notify(tr["saved_ok"].format(name=self._current_path.name), "ok")
            return True

        try:
            self._current_path.write_text(body, encoding="utf-8")
        except OSError as exc:
            self._notify(tr["saved_err"].format(err=exc), "err")
            return False

        self.editor.mark_clean()
        if self.on_saved is not None:
            try:
                self.on_saved(self._current_path)
            except Exception as exc:
                self._notify(tr["saved_err"].format(err=exc), "err")
                return False
        self._notify(tr["saved_ok"].format(name=self._current_path.name), "ok")
        return True

    def _save_current(self, text: str) -> None:
        self.save_current(text)

    def render(self, theme: ThemePalette | None = None, *, lang: str | None = None) -> None:
        """Render the split-pane TOML editor filling the available content region."""
        th = current_theme(theme)
        tr = _TOML_I18N.get(current_lang(lang), _TOML_I18N["zh"])

        avail = imgui.get_content_region_avail()
        gap = imgui.get_style().item_spacing.x
        left_w = max(210.0, min(275.0, avail.x * 0.24))
        right_w = max(280.0, avail.x - left_w - gap)
        h = max(200.0, avail.y)

        # Left: Compact single-line grouped TOML file list
        imgui.begin_child(f"{self.id}_list", ImVec2(left_w, h), imgui.ChildFlags_.borders)
        try:
            imgui.align_text_to_frame_padding()
            imgui.text_unformatted(tr["files_hdr"])
            imgui.same_line(max(110.0, left_w - 64.0))
            if imgui.small_button(f"{tr['refresh']}##{self.id}_ref"):
                self.refresh_file_list()
            imgui.separator()

            if not self._files:
                imgui.text_colored(th.text_muted, tr["empty"])
            else:
                dl = imgui.get_window_draw_list()
                cur_sec = ""
                row_h = max(26.0, imgui.get_text_line_height() + 10.0)
                for entry in self._files:
                    if entry.section != cur_sec:
                        if cur_sec:
                            imgui.spacing()
                        cur_sec = entry.section
                        imgui.text_colored(th.text_muted, cur_sec)

                    selected = self._current_path is not None and entry.path.resolve() == self._current_path
                    dirty = selected and getattr(self.editor, "is_dirty", False)

                    p0 = imgui.get_cursor_screen_pos()
                    row_w = imgui.get_content_region_avail().x
                    p1 = ImVec2(p0.x + row_w, p0.y + row_h)

                    if selected:
                        dl.add_rect_filled(p0, p1, u32(with_alpha(th.accent, 0.20 if th.is_dark else 0.13)), 5.0)
                        dl.add_rect_filled(
                            ImVec2(p0.x, p0.y + 4.0), ImVec2(p0.x + 3.0, p1.y - 4.0), u32(th.accent), 1.5
                        )

                    if imgui.invisible_button(f"##tf_{self.id}_{entry.rel_name}", ImVec2(row_w, row_h)):
                        if not selected:
                            self.select_file(entry.path)

                    if imgui.is_item_hovered():
                        if not selected:
                            dl.add_rect_filled(p0, p1, u32(with_alpha(th.text, 0.06)), 5.0)
                        tip = f"{entry.rel_name}\n{entry.desc}" if entry.desc and entry.desc != entry.rel_name else entry.rel_name
                        imgui.set_tooltip(tip)

                    ty = p0.y + (row_h - imgui.get_text_line_height()) * 0.5
                    if entry.short_tag:
                        tag_sz = imgui.calc_text_size(entry.short_tag)
                        tag_x = p1.x - tag_sz.x - 8.0
                        dl.add_text(
                            ImVec2(tag_x, ty),
                            u32(th.accent if selected else th.text_muted),
                            entry.short_tag,
                        )
                        max_name_w = max(60.0, tag_x - p0.x - 16.0)
                    else:
                        max_name_w = max(60.0, row_w - 18.0)

                    fname = entry.path.name + (" *" if dirty else "")
                    dl.add_text(ImVec2(p0.x + 10.0, ty), u32(th.text), trim_label(fname, max_name_w))
        finally:
            imgui.end_child()

        imgui.same_line()

        # Right: Toolbar + CodeEditor
        imgui.begin_child(
            f"{self.id}_pane",
            ImVec2(right_w, h),
            imgui.ChildFlags_.borders,
            imgui.WindowFlags_.no_scrollbar | imgui.WindowFlags_.no_scroll_with_mouse,
        )
        try:
            cur_text = self.editor.text
            valid = self.check_syntax(cur_text)

            with accent_button(th):
                if imgui.button(f"{tr['save_btn']}##{self.id}_save"):
                    self.save_current(cur_text)
            imgui.same_line()
            if imgui.button(f"{tr['reload_btn']}##{self.id}_reload") and self._current_path is not None:
                self.select_file(self._current_path)
                self._notify(tr["reloaded"].format(name=self._current_path.name), "info")
            imgui.same_line()
            if imgui.button(f"{tr['open_ext_btn']}##{self.id}_ext") and self._current_path is not None:
                try:
                    os.startfile(str(self._current_path))  # type: ignore[attr-defined]
                except Exception:
                    open_in_explorer(str(self._current_path.parent))
            imgui.same_line(0.0, 14.0)
            if valid:
                imgui.text_colored(th.green, tr["valid"])
            else:
                imgui.text_colored(th.red, f"✗ {self._syntax_error[:64]}")

            if self._current_path is not None:
                imgui.text_colored(th.text_muted, str(self._current_path))
            imgui.separator()

            ed_h = max(120.0, imgui.get_content_region_avail().y)
            self.editor.render(width=-1.0, height=ed_h)
        finally:
            imgui.end_child()
