"""Multi-file TOML configuration editor panel with live tomllib syntax validation and optional two-layer store."""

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

from ..config_store import LayeredConfigStore
from ..theme import ThemePalette, accent_button, u32, with_alpha
from .base import current_lang, current_theme
from .code_editor import CodeEditor
from .helpers import open_in_explorer, trim_label
from .modal import MessageDialog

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
        "layer_local": "本地增量 Alt+1",
        "layer_repo": "仓库默认 Alt+2",
        "reset_local": "清除本地增量",
        "open_local_dir": "打开本地目录",
        "legend_default": "默认",
        "legend_override": "+本地",
        "legend_local": "仅本地",
        "confirm_repo_title": "确认修改仓库默认配置",
        "confirm_repo_btn": "确认保存到仓库",
        "cancel": "取消",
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
        "layer_local": "Local Override Alt+1",
        "layer_repo": "Repo Default Alt+2",
        "reset_local": "Reset to Default",
        "open_local_dir": "Open Local Dir",
        "legend_default": "Default",
        "legend_override": "+Local",
        "legend_local": "Local",
        "confirm_repo_title": "Confirm Repo Default Save",
        "confirm_repo_btn": "Save to Repo",
        "cancel": "Cancel",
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
        "layer_local": "ローカル差分 Alt+1",
        "layer_repo": "既定値 Alt+2",
        "reset_local": "ローカル差分を削除",
        "open_local_dir": "ローカルを開く",
        "legend_default": "既定",
        "legend_override": "+差分",
        "legend_local": "ローカル",
        "confirm_repo_title": "既定設定の上書き確認",
        "confirm_repo_btn": "既定に保存",
        "cancel": "キャンセル",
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


def _draw_layer_status_dot(
    dl: imgui.ImDrawList,
    cx: float,
    cy: float,
    kind: str,
    th: ThemePalette,
) -> None:
    """Draw a crisp vector status indicator: ○ default, ● override, ◆ local_only."""
    if kind == "override":
        dl.add_circle_filled(ImVec2(cx, cy), 4.0, u32(th.teal), 12)
    elif kind == "local_only":
        r = 4.3
        dl.add_quad_filled(
            ImVec2(cx, cy - r),
            ImVec2(cx + r, cy),
            ImVec2(cx, cy + r),
            ImVec2(cx - r, cy),
            u32(th.amber),
        )
    else:
        dl.add_circle(ImVec2(cx, cy), 3.6, u32(th.text_muted), 12, 1.4)


def _default_local_placeholder(rel: str, user_dir_label: str) -> str:
    return (
        f"# Local override: {user_dir_label}/{rel}\n"
        f"# Add only keys you want to override or append; merged automatically on save.\n\n"
    )


class TomlEditorPanel:
    """Split-pane multi-file TOML configuration editor with live ``tomllib`` syntax validation.

    Supports both single-directory mode (``configs_dir``) and two-layer Copy-on-Write
    mode (``config_store=LayeredConfigStore(...)``) with ``Alt+1`` / ``Alt+2`` layer
    switching, vector status dots, and confirmation before modifying repo defaults.
    """

    def __init__(
        self,
        configs_dir: Path | str | None = None,
        *,
        config_store: LayeredConfigStore | None = None,
        on_saved: Callable[..., Any] | None = None,
        on_reload_rel: Callable[[str], str] | None = None,
        toast: Callable[[str, str], None] | None = None,
        file_groups: Mapping[str, tuple[str, str, str]] | Callable[[Path, Path], TomlFileEntry] | None = None,
        section_order: Sequence[str] | None = None,
        file_order: Sequence[str] | None = None,
        exclude_names: Collection[str] | None = None,
        recursive: bool = True,
        id: str = "##imgui_kit_toml_editor",
    ) -> None:
        if config_store is not None:
            self.config_store: LayeredConfigStore | None = config_store
            self.configs_dir = config_store.user_dir
        elif configs_dir is not None:
            self.config_store = None
            self.configs_dir = Path(configs_dir).resolve()
        else:
            raise ValueError("TomlEditorPanel requires either configs_dir or config_store.")

        self.on_saved = on_saved
        self.on_reload_rel = on_reload_rel
        self.toast = toast
        self.file_groups = file_groups
        self.section_order = list(section_order) if section_order else []
        self.file_order = list(file_order) if file_order else []
        self.exclude_names = set(exclude_names or ())
        self.recursive = bool(recursive)
        self.id = id

        self._files: list[TomlFileEntry] = []
        self._current_path: Path | None = None
        self._current_rel_name: str | None = None
        self._view_layer: str = "local"  # "local" | "repo"
        self._syntax_error: str = ""
        self._last_checked_text: str = ""
        self._confirm_dialog = MessageDialog(f"{self.id}_confirm_repo")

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
    def current_rel_name(self) -> str | None:
        """Relative POSIX path of the active file (in layered or single-dir mode)."""
        return self._current_rel_name

    @property
    def view_layer(self) -> str:
        """Active layer when ``config_store`` is enabled: ``'local'`` or ``'repo'``."""
        return self._view_layer

    @property
    def syntax_error(self) -> str:
        """Latest TOML syntax error message (empty string when valid)."""
        return self._syntax_error

    def _notify(self, msg: str, tone: str = "info") -> None:
        if self.toast is not None:
            self.toast(msg, tone)

    def _is_repo_path(self, p: Path) -> bool:
        if self.config_store is None:
            return False
        try:
            p.resolve().relative_to(self.config_store.repo_dir)
            return True
        except ValueError:
            return False

    def _describe_file(self, p: Path, rel_override: str | None = None) -> TomlFileEntry:
        if callable(self.file_groups):
            base_dir = self.config_store.repo_dir if self.config_store is not None else self.configs_dir
            return self.file_groups(base_dir, p)
        rel = rel_override if rel_override is not None else p.relative_to(self.configs_dir).as_posix()
        if isinstance(self.file_groups, Mapping) and rel in self.file_groups:
            sec, tag, desc = self.file_groups[rel]
            return TomlFileEntry(path=p, rel_name=rel, section=sec, short_tag=tag, desc=desc)
        tr = _TOML_I18N.get(current_lang(), _TOML_I18N["zh"])
        sec = rel.rsplit("/", 1)[0] if "/" in rel else tr["default_sec"]
        return TomlFileEntry(path=p, rel_name=rel, section=sec, short_tag="", desc=rel)

    def refresh_file_list(self) -> None:
        """Scan config directories for ``.toml`` files and update the grouped sidebar list."""
        entries: list[TomlFileEntry] = []
        if self.config_store is not None:
            merged = self.config_store.list_toml_files(
                recursive=self.recursive,
                exclude_names=self.exclude_names,
            )
            entries = [self._describe_file(p, rel_override=rel) for rel, p in merged]
        else:
            if self.configs_dir.exists():
                iterator = self.configs_dir.rglob("*.toml") if self.recursive else self.configs_dir.glob("*.toml")
                for p in sorted(iterator, key=lambda x: x.relative_to(self.configs_dir).as_posix().lower()):
                    if not p.is_file() or p.name in self.exclude_names:
                        continue
                    entries.append(self._describe_file(p))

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

        if self._current_rel_name is not None and any(e.rel_name == self._current_rel_name for e in self._files):
            return

        if self._current_path is None or not self._current_path.exists():
            if self._files:
                self.select_file(self._files[0].path)
            else:
                self._current_path = None
                self._current_rel_name = None
                self.editor.set_text("", mark_clean=True)
                self._syntax_error = ""
                self._last_checked_text = ""

    def select_file(self, path: Path | str) -> None:
        """Load ``path`` into the editor and validate its TOML syntax."""
        resolved = Path(path).resolve()
        self._current_path = resolved

        if self.config_store is not None:
            try:
                rel = self.config_store.rel_path(resolved)
                self._current_rel_name = rel
                if self.config_store.is_direct_repo_mode or self._is_repo_path(resolved):
                    self._view_layer = "repo"
                else:
                    self._view_layer = "local"
            except ValueError:
                self._current_rel_name = resolved.name
        else:
            try:
                self._current_rel_name = resolved.relative_to(self.configs_dir).as_posix()
            except ValueError:
                self._current_rel_name = resolved.name

        if resolved.exists():
            try:
                content = resolved.read_text(encoding="utf-8")
            except OSError as exc:
                content = f"# Failed to read file: {exc}\n"
        elif self.config_store is not None and self._view_layer == "local" and self._current_rel_name:
            content = _default_local_placeholder(self._current_rel_name, self.config_store.display_user_dir())
        else:
            content = f"# File not found: {resolved}\n"

        self.editor.set_text(content, mark_clean=True)
        self._last_checked_text = ""
        self.check_syntax(content)

    def switch_layer(self, layer: str) -> bool:
        """Switch between ``'local'`` override and ``'repo'`` default when ``config_store`` is active."""
        store = self.config_store
        if store is None or not self._current_rel_name or store.is_direct_repo_mode:
            return False
        rel = self._current_rel_name
        if layer == "repo":
            if not store.has_repo_default(rel):
                return False
            self.select_file(store.repo_path(rel))
            return True
        self.select_file(store.user_path(rel))
        return True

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

    def _commit_save(self, body: str) -> bool:
        if self._current_path is None:
            return False
        tr = _TOML_I18N.get(current_lang(), _TOML_I18N["zh"])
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
            self._current_path.parent.mkdir(parents=True, exist_ok=True)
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

    def save_current(self, text: str | None = None, *, confirm_repo: bool = True) -> bool:
        """Validate and save the active TOML file (confirming before writing to ``repo_dir``)."""
        if self._current_path is None:
            return False
        tr = _TOML_I18N.get(current_lang(), _TOML_I18N["zh"])
        body = self.editor.text if text is None else text
        if not self.check_syntax(body):
            self._notify(tr["syntax_err"].format(err=self._syntax_error), "err")
            return False

        if (
            confirm_repo
            and self.config_store is not None
            and not self.config_store.is_direct_repo_mode
            and self._is_repo_path(self._current_path)
        ):
            rel = self._current_rel_name or self._current_path.name
            saved_body = body
            self._confirm_dialog.confirm(
                tr["confirm_repo_title"],
                f"{rel}\n\n{self._current_path}",
                danger=True,
                confirm_label=tr["confirm_repo_btn"],
                cancel_label=tr["cancel"],
                on_confirm=lambda: self._commit_save(saved_body),
            )
            return True

        return self._commit_save(body)

    def _save_current(self, text: str) -> None:
        self.save_current(text)

    def _render_legend(self, th: ThemePalette, tr: dict[str, str]) -> None:
        dl = imgui.get_window_draw_list()
        lh = imgui.get_text_line_height()
        p = imgui.get_cursor_screen_pos()
        cy = p.y + lh * 0.5
        x = p.x + 6.0

        for kind, label in (
            ("default", tr["legend_default"]),
            ("override", tr["legend_override"]),
            ("local_only", tr["legend_local"]),
        ):
            _draw_layer_status_dot(dl, x, cy, kind, th)
            x += 8.0
            dl.add_text(ImVec2(x, p.y), u32(th.text_muted), label)
            x += imgui.calc_text_size(label).x + 14.0

        imgui.dummy(ImVec2(max(1.0, x - p.x), lh + 2.0))

    def render(self, theme: ThemePalette | None = None, *, lang: str | None = None) -> None:
        """Render the split-pane TOML editor filling the available content region."""
        th = current_theme(theme)
        lc = current_lang(lang)
        tr = _TOML_I18N.get(lc, _TOML_I18N["zh"])
        store = self.config_store
        cur_rel = self._current_rel_name
        io = imgui.get_io()
        no_popup = not imgui.is_popup_open("", imgui.PopupFlags_.any_popup_id)

        # Two-layer top bar & Alt+1 / Alt+2 shortcuts when config_store is provided
        if store is not None:
            if no_popup and io.key_alt and not io.key_ctrl and not io.key_shift:
                if imgui.is_key_pressed(imgui.Key._1, False):
                    self.switch_layer("local")
                elif imgui.is_key_pressed(imgui.Key._2, False):
                    self.switch_layer("repo")

            imgui.align_text_to_frame_padding()
            if store.is_direct_repo_mode:
                imgui.text_colored(th.amber, f"{store.display_user_dir()}")
            elif cur_rel:
                in_local = self._view_layer == "local"
                has_repo = store.has_repo_default(cur_rel)
                if in_local:
                    with accent_button(th):
                        imgui.small_button(f"{tr['layer_local']}##{self.id}_ll")
                elif imgui.small_button(f"{tr['layer_local']}##{self.id}_ll"):
                    self.switch_layer("local")

                imgui.same_line()
                imgui.begin_disabled(not has_repo)
                if not in_local:
                    with accent_button(th):
                        imgui.small_button(f"{tr['layer_repo']}##{self.id}_lr")
                elif imgui.small_button(f"{tr['layer_repo']}##{self.id}_lr"):
                    self.switch_layer("repo")
                imgui.end_disabled()

                can_reset = store.source_kind(cur_rel) == "override"
                imgui.same_line(0.0, 10.0)
                imgui.begin_disabled(not can_reset)
                if imgui.small_button(f"{tr['reset_local']}##{self.id}_rst"):
                    ok, msg = store.reset_to_default(cur_rel, lang=lc)
                    if ok:
                        self.refresh_file_list()
                        self.select_file(store.repo_path(cur_rel))
                        if self.on_reload_rel is not None:
                            extra = self.on_reload_rel(cur_rel)
                            if extra:
                                msg = f"{msg} · {extra}"
                        self._notify(msg, "ok")
                    else:
                        self._notify(msg, "warn")
                imgui.end_disabled()

            imgui.same_line()
            if imgui.small_button(f"{tr['open_local_dir']}##{self.id}_odir"):
                store.ensure_user_dir()
                open_in_explorer(str(store.user_dir))
            imgui.separator()

        avail = imgui.get_content_region_avail()
        gap = imgui.get_style().item_spacing.x
        left_w = max(210.0, min(285.0, avail.x * 0.25))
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
            if store is not None and not store.is_direct_repo_mode:
                self._render_legend(th, tr)
            imgui.separator()

            if not self._files:
                imgui.text_colored(th.text_muted, tr["empty"])
            else:
                dl = imgui.get_window_draw_list()
                cur_sec = ""
                row_h = max(26.0, imgui.get_text_line_height() + 10.0)
                show_dots = store is not None and not store.is_direct_repo_mode
                for entry in self._files:
                    if entry.section != cur_sec:
                        if cur_sec:
                            imgui.spacing()
                        cur_sec = entry.section
                        imgui.text_colored(th.text_muted, cur_sec)

                    if store is not None:
                        selected = self._current_rel_name == entry.rel_name
                    else:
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

                    cy = p0.y + row_h * 0.5
                    ty = p0.y + (row_h - imgui.get_text_line_height()) * 0.5
                    name_x = p0.x + (24.0 if show_dots else 10.0)
                    if show_dots and store is not None:
                        _draw_layer_status_dot(dl, p0.x + 13.0, cy, store.source_kind(entry.rel_name), th)

                    if entry.short_tag:
                        tag_sz = imgui.calc_text_size(entry.short_tag)
                        tag_x = p1.x - tag_sz.x - 8.0
                        dl.add_text(
                            ImVec2(tag_x, ty),
                            u32(th.accent if selected else th.text_muted),
                            entry.short_tag,
                        )
                        max_name_w = max(60.0, tag_x - name_x - 10.0)
                    else:
                        max_name_w = max(60.0, row_w - (name_x - p0.x) - 8.0)

                    fname = entry.path.name + (" *" if dirty else "")
                    dl.add_text(ImVec2(name_x, ty), u32(th.text), trim_label(fname, max_name_w))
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
                if self._current_path.exists():
                    try:
                        os.startfile(str(self._current_path))  # type: ignore[attr-defined]
                    except Exception:
                        open_in_explorer(str(self._current_path.parent))
                else:
                    if store is not None:
                        store.ensure_user_dir()
                    open_in_explorer(str(self._current_path.parent))
            imgui.same_line(0.0, 14.0)
            if valid:
                imgui.text_colored(th.green, tr["valid"])
            else:
                imgui.text_colored(th.red, f"✗ {self._syntax_error[:64]}")

            if self._current_path is not None:
                imgui.text_colored(th.text_muted, str(self._current_path))
            imgui.separator()

            self.editor.render(width=-1.0, height=0.0)
        finally:
            imgui.end_child()

        self._confirm_dialog.render()

        if no_popup and io.key_ctrl and not io.key_alt and imgui.is_key_pressed(imgui.Key.s, False):
            self.save_current()
