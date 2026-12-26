"""File/folder dialog system: built-in pure Dear ImGui dialog + optional native pfd fallback.

Provides:
- ``ImGuiFileDialog``: Cross-platform, theme-aware pure Dear ImGui file/folder picker
  that works identically in desktop, Web mirror (``web_port``), and headless Web-only
  (``web_only``) modes with zero OS dialog dependencies.
- ``NativeFileDialogManager``: Backward-compatible manager exposed as ``DesktopApp.dialogs``
  and ``current_dialogs()``. Defaults to ``mode="imgui"`` and optionally supports
  ``mode="native"`` (``portable_file_dialogs``) on local desktop.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import ctypes
import fnmatch
import os
import re
import stat
import sys
import threading
import time
import uuid
from typing import Any, Callable, Literal

from imgui_bundle import ImVec2, imgui

from .theme import ThemePalette, accent_button, danger_button, u32, with_alpha
from .widgets.base import current_lang, current_theme
from .widgets.helpers import center_next_modal, tooltip

FileDialogMode = Literal["imgui", "native"]
FileDialogKind = Literal["open_file", "save_file", "select_folder", "open_path"]

_IS_WIN = sys.platform == "win32"

_I18N: dict[str, dict[str, str]] = {
    "zh": {
        "back": "后退",
        "forward": "前进",
        "up": "上级目录",
        "refresh": "刷新 (F5)",
        "edit_path": "编辑路径 (Ctrl+L)",
        "search_hint": "过滤文件名...",
        "new_folder": "新建文件夹",
        "new_folder_hint": "输入文件夹名称...",
        "create": "创建",
        "show_hidden": "显示隐藏文件",
        "quick_access": "常用位置",
        "bookmarks": "书签",
        "drives": "驱动器",
        "places_home": "用户目录",
        "places_desktop": "桌面",
        "places_downloads": "下载",
        "places_documents": "文档",
        "col_name": "名称",
        "col_modified": "修改时间",
        "col_size": "大小",
        "filename": "文件名:",
        "path_label": "路径:",
        "folder_label": "文件夹:",
        "filter_label": "类型:",
        "open": "打开",
        "save": "保存",
        "select_file": "选择文件",
        "select_folder": "选择文件夹",
        "select_items": "选择 ({n} 项)",
        "cancel": "取消",
        "empty_dir": "此文件夹为空",
        "no_matches": "没有匹配的文件",
        "items_count": "{n} 项",
        "selected_count": "已选 {n} 项",
        "overwrite_title": "确认覆盖",
        "overwrite_msg": "文件 \"{name}\" 已存在，是否覆盖？",
        "overwrite_yes": "覆盖",
        "err_invalid_path": "路径不存在或无法访问: {path}",
        "err_permission": "没有权限访问此目录: {path}",
        "err_mkdir": "创建文件夹失败: {err}",
        "err_empty_name": "请输入有效的文件名",
        "err_not_found": "目标不存在: {name}",
        "all_files": "所有文件 (*.*)",
    },
    "en": {
        "back": "Back",
        "forward": "Forward",
        "up": "Parent Folder",
        "refresh": "Refresh (F5)",
        "edit_path": "Edit Path (Ctrl+L)",
        "search_hint": "Filter by name...",
        "new_folder": "New Folder",
        "new_folder_hint": "Folder name...",
        "create": "Create",
        "show_hidden": "Show Hidden",
        "quick_access": "Quick Access",
        "bookmarks": "Bookmarks",
        "drives": "Drives",
        "places_home": "Home",
        "places_desktop": "Desktop",
        "places_downloads": "Downloads",
        "places_documents": "Documents",
        "col_name": "Name",
        "col_modified": "Modified",
        "col_size": "Size",
        "filename": "File name:",
        "path_label": "Path:",
        "folder_label": "Folder:",
        "filter_label": "Type:",
        "open": "Open",
        "save": "Save",
        "select_file": "Select File",
        "select_folder": "Select Folder",
        "select_items": "Select ({n} items)",
        "cancel": "Cancel",
        "empty_dir": "This folder is empty",
        "no_matches": "No matching files",
        "items_count": "{n} items",
        "selected_count": "{n} selected",
        "overwrite_title": "Confirm Overwrite",
        "overwrite_msg": "File \"{name}\" already exists. Overwrite it?",
        "overwrite_yes": "Overwrite",
        "err_invalid_path": "Path does not exist or is inaccessible: {path}",
        "err_permission": "Permission denied: {path}",
        "err_mkdir": "Failed to create folder: {err}",
        "err_empty_name": "Please enter a valid file name",
        "err_not_found": "Target does not exist: {name}",
        "all_files": "All Files (*.*)",
    },
    "ja": {
        "back": "戻る",
        "forward": "進む",
        "up": "上のフォルダー",
        "refresh": "更新 (F5)",
        "edit_path": "パスを編集 (Ctrl+L)",
        "search_hint": "名前で絞り込み...",
        "new_folder": "新しいフォルダー",
        "new_folder_hint": "フォルダー名...",
        "create": "作成",
        "show_hidden": "隠しファイルを表示",
        "quick_access": "クイックアクセス",
        "bookmarks": "ブックマーク",
        "drives": "ドライブ",
        "places_home": "ホーム",
        "places_desktop": "デスクトップ",
        "places_downloads": "ダウンロード",
        "places_documents": "ドキュメント",
        "col_name": "名前",
        "col_modified": "更新日時",
        "col_size": "サイズ",
        "filename": "ファイル名:",
        "path_label": "パス:",
        "folder_label": "フォルダー:",
        "filter_label": "種類:",
        "open": "開く",
        "save": "保存",
        "select_file": "ファイルを選択",
        "select_folder": "フォルダーを選択",
        "select_items": "選択 ({n} 件)",
        "cancel": "キャンセル",
        "empty_dir": "このフォルダーは空です",
        "no_matches": "一致するファイルがありません",
        "items_count": "{n} 項目",
        "selected_count": "{n} 件選択中",
        "overwrite_title": "上書き確認",
        "overwrite_msg": "ファイル \"{name}\" は既に存在します。上書きしますか？",
        "overwrite_yes": "上書き",
        "err_invalid_path": "パスが存在しないかアクセスできません: {path}",
        "err_permission": "アクセス権限がありません: {path}",
        "err_mkdir": "フォルダーの作成に失敗しました: {err}",
        "err_empty_name": "有効なファイル名を入力してください",
        "err_not_found": "対象が存在しません: {name}",
        "all_files": "すべてのファイル (*.*)",
    },
}


# ---------------------------------------------------------------------------
# Pure logic & filesystem helpers (unit-testable without a GL/ImGui context)
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class FilterSpec:
    """Parsed file-extension filter entry (portable_file_dialogs compatible)."""

    label: str
    patterns: tuple[str, ...]

    @property
    def is_wildcard_all(self) -> bool:
        return any(p in ("*", "*.*") for p in self.patterns)

    @property
    def default_extension(self) -> str:
        """Return ``'.ext'`` when the filter specifies a single concrete extension, else ``''``."""
        if self.is_wildcard_all or len(self.patterns) != 1:
            return ""
        pat = self.patterns[0]
        if pat.startswith("*.") and "*" not in pat[2:] and "?" not in pat[2:]:
            return pat[1:]
        return ""


@dataclass(frozen=True)
class DirEntryInfo:
    """Cached metadata for a single filesystem entry scanned via ``os.scandir``."""

    name: str
    path: str
    is_dir: bool
    is_hidden: bool
    size: int
    mtime: float
    mtime_str: str
    size_str: str


def parse_pfd_filters(filters: list[str] | tuple[str, ...] | None, *, all_label: str = "All Files (*.*)") -> list[FilterSpec]:
    """Parse ``portable_file_dialogs`` filter lists into structured ``FilterSpec`` objects.

    Supports:
    - ``["TOML (*.toml)", "*.toml", "All Files", "*.*"]`` (standard pfd label/pattern pairs)
    - Multi-pattern strings separated by whitespace, semicolons, or commas: ``"*.png *.jpg;*.jpeg"``
    - ``None`` or empty list -> single catch-all filter.
    """
    if not filters:
        return [FilterSpec(all_label, ("*",))]

    items = [str(x).strip() for x in filters if str(x).strip()]
    if not items:
        return [FilterSpec(all_label, ("*",))]

    specs: list[FilterSpec] = []
    i = 0
    while i < len(items):
        if i + 1 < len(items):
            label = items[i]
            raw_pat = items[i + 1]
            i += 2
        else:
            label = items[i]
            raw_pat = items[i]
            i += 1
        tokens = [t.strip() for t in re.split(r"[\s;,]+", raw_pat) if t.strip()]
        if not tokens:
            tokens = ["*"]
        specs.append(FilterSpec(label=label, patterns=tuple(tokens)))

    return specs or [FilterSpec(all_label, ("*",))]


def matches_filter(filename: str, spec: FilterSpec | None) -> bool:
    """Return ``True`` if ``filename`` matches ``spec`` (case-insensitive)."""
    if spec is None or spec.is_wildcard_all:
        return True
    low = filename.lower()
    for pat in spec.patterns:
        plow = pat.lower()
        if plow in ("*", "*.*"):
            return True
        if fnmatch.fnmatchcase(low, plow):
            return True
    return False


def format_file_size(size: int) -> str:
    """Format byte count as a compact human-readable string."""
    if size < 0:
        return ""
    if size < 1024:
        return f"{size} B"
    val = float(size)
    for unit in ("KB", "MB", "GB", "TB"):
        val /= 1024.0
        if val < 100.0:
            return f"{val:.1f} {unit}"
        if val < 1024.0:
            return f"{val:.0f} {unit}"
    return f"{val:.1f} PB"


def _is_entry_hidden(entry: os.DirEntry[str], st: os.stat_result | None) -> bool:
    if entry.name.startswith("."):
        return True
    if _IS_WIN and st is not None:
        attrs = getattr(st, "st_file_attributes", 0)
        if attrs & (stat.FILE_ATTRIBUTE_HIDDEN | stat.FILE_ATTRIBUTE_SYSTEM):
            return True
    return False


def scan_directory(directory: str) -> tuple[list[DirEntryInfo], str]:
    """Scan ``directory`` once using ``os.scandir()``. Returns ``(entries, error_message)``."""
    entries: list[DirEntryInfo] = []
    try:
        with os.scandir(directory) as it:
            for de in it:
                try:
                    is_dir = de.is_dir(follow_symlinks=True)
                except OSError:
                    is_dir = False
                st: os.stat_result | None = None
                try:
                    st = de.stat(follow_symlinks=True)
                except OSError:
                    try:
                        st = de.stat(follow_symlinks=False)
                    except OSError:
                        st = None
                hidden = _is_entry_hidden(de, st)
                size = 0 if is_dir or st is None else int(st.st_size)
                mtime = 0.0 if st is None else float(st.st_mtime)
                if mtime > 0.0:
                    try:
                        mtime_str = datetime.fromtimestamp(mtime).strftime("%Y-%m-%d %H:%M")
                    except (OSError, OverflowError, ValueError):
                        mtime_str = ""
                else:
                    mtime_str = ""
                entries.append(
                    DirEntryInfo(
                        name=de.name,
                        path=de.path,
                        is_dir=is_dir,
                        is_hidden=hidden,
                        size=size,
                        mtime=mtime,
                        mtime_str=mtime_str,
                        size_str="" if is_dir else format_file_size(size),
                    )
                )
        return entries, ""
    except PermissionError:
        return [], "permission"
    except OSError as exc:
        return [], str(exc)


def resolve_initial_dir_and_name(initial_path: str) -> tuple[str, str]:
    """Resolve an arbitrary ``initial_path`` into ``(existing_directory, initial_filename)``."""
    raw = os.path.expanduser(str(initial_path or "").strip())
    if raw:
        abs_p = os.path.abspath(raw)
        if os.path.isdir(abs_p):
            return abs_p, ""
        if os.path.isfile(abs_p):
            return os.path.dirname(abs_p), os.path.basename(abs_p)
        parent = os.path.dirname(abs_p)
        base = os.path.basename(abs_p)
        if parent and os.path.isdir(parent):
            return parent, base
        # Walk up to nearest existing ancestor directory
        cur = parent
        while cur:
            if os.path.isdir(cur):
                return cur, base
            nxt = os.path.dirname(cur)
            if nxt == cur:
                break
            cur = nxt
    try:
        cwd = os.getcwd()
        if os.path.isdir(cwd):
            return cwd, ""
    except OSError:
        pass
    home = os.path.expanduser("~")
    if os.path.isdir(home):
        return home, ""
    return ("C:\\" if _IS_WIN else "/"), ""


def split_breadcrumbs(directory: str) -> list[tuple[str, str]]:
    """Split a directory path into clickable ``(label, full_path)`` breadcrumb segments."""
    norm = os.path.normpath(os.path.abspath(directory))
    drive, tail = os.path.splitdrive(norm)
    segments: list[tuple[str, str]] = []

    if drive:
        root = drive + os.sep
        segments.append((drive + "\\", root))
        rest = tail.lstrip("\\/")
        acc = root
        if rest:
            for part in rest.split(os.sep):
                if not part:
                    continue
                acc = os.path.join(acc, part)
                segments.append((part, acc))
    else:
        segments.append(("/", "/"))
        rest = tail.lstrip("/")
        acc = "/"
        if rest:
            for part in rest.split("/"):
                if not part:
                    continue
                acc = os.path.join(acc, part)
                segments.append((part, acc))
    return segments


def parent_directory(directory: str) -> str:
    """Return the parent directory of ``directory``, or ``directory`` itself if at root."""
    norm = os.path.normpath(os.path.abspath(directory))
    parent = os.path.dirname(norm)
    return parent if parent else norm


def list_system_drives() -> list[tuple[str, str]]:
    """Return available logical drives on Windows or filesystem root on POSIX."""
    if _IS_WIN:
        drives: list[tuple[str, str]] = []
        try:
            mask = int(ctypes.windll.kernel32.GetLogicalDrives())
            get_type = ctypes.windll.kernel32.GetDriveTypeW
            for idx in range(26):
                if mask & (1 << idx):
                    letter = chr(ord("A") + idx)
                    root = f"{letter}:\\"
                    # 2=REMOVABLE, 3=FIXED, 4=REMOTE, 5=CDROM, 6=RAMDISK
                    dtype = int(get_type(root))
                    if dtype in (2, 3, 4, 6):
                        drives.append((f"{letter}:\\", root))
        except Exception:
            if os.path.isdir("C:\\"):
                drives.append(("C:\\", "C:\\"))
        return drives

    roots: list[tuple[str, str]] = [("/", "/")]
    for mount_parent in ("/mnt", "/media"):
        if os.path.isdir(mount_parent):
            try:
                for de in sorted(os.scandir(mount_parent), key=lambda e: e.name.lower()):
                    if de.is_dir():
                        roots.append((f"{mount_parent}/{de.name}", de.path))
            except OSError:
                pass
    return roots


_WIN_QA_LOCK = threading.Lock()
_WIN_QA_CACHE: list[tuple[str, str]] | None = None
_WIN_QA_TS: float = 0.0
_WIN_QA_GEN: int = 0
_WIN_QA_LOADING: bool = False


def list_windows_quick_access() -> list[tuple[str, str]]:
    """Query Windows Explorer's Quick Access pinned/frequent folders via COM (zero extra deps).

    Returns ``[(display_name, abs_folder_path), ...]`` on Windows, or ``[]`` on other OSes.
    """
    if not _IS_WIN:
        return []
    try:
        from ctypes import wintypes

        class _GUID(ctypes.Structure):
            _fields_ = [
                ("Data1", wintypes.DWORD),
                ("Data2", wintypes.WORD),
                ("Data3", wintypes.WORD),
                ("Data4", ctypes.c_ubyte * 8),
            ]

        def _guid(s: str) -> _GUID:
            return _GUID.from_buffer_copy(uuid.UUID(s).bytes_le)

        iid_shell_item = _guid("{43826d1e-e718-42ee-bc55-a1e261c37bfe}")
        iid_enum_items = _guid("{70629033-e363-4a28-a567-0db78006e6d7}")
        bhid_enum_items = _guid("{94f60519-2850-4924-aa5a-d15e84868039}")
        sigdn_normal = 0x00000000
        sigdn_fs_path = 0x80058000
        sfgao_folder = 0x20000000
        sfgao_fs = 0x40000000

        ole32 = ctypes.windll.ole32
        shell32 = ctypes.windll.shell32
        ole32.CoTaskMemFree.argtypes = [ctypes.c_void_p]
        shell32.SHCreateItemFromParsingName.argtypes = [
            wintypes.LPCWSTR,
            ctypes.c_void_p,
            ctypes.POINTER(_GUID),
            ctypes.POINTER(ctypes.c_void_p),
        ]
        shell32.SHCreateItemFromParsingName.restype = ctypes.HRESULT

        def _vtbl(obj_ptr: ctypes.c_void_p, idx: int, restype: Any, *argtypes: Any) -> Any:
            vtbl = ctypes.cast(obj_ptr, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
            return ctypes.WINFUNCTYPE(restype, ctypes.c_void_p, *argtypes)(vtbl[idx])

        co_hr = ole32.CoInitializeEx(None, 2)  # COINIT_APARTMENTTHREADED
        need_uninit = co_hr in (0, 1)
        root = ctypes.c_void_p()
        enum = ctypes.c_void_p()
        results: list[tuple[str, str]] = []
        seen: set[str] = set()
        try:
            hr = shell32.SHCreateItemFromParsingName(
                "shell:::{679f85cb-0220-4080-b29b-5540cc05aab6}",
                None,
                ctypes.byref(iid_shell_item),
                ctypes.byref(root),
            )
            if hr != 0 or not root.value:
                return []

            bind_fn = _vtbl(
                root,
                3,
                ctypes.HRESULT,
                ctypes.c_void_p,
                ctypes.POINTER(_GUID),
                ctypes.POINTER(_GUID),
                ctypes.POINTER(ctypes.c_void_p),
            )
            if bind_fn(root, None, ctypes.byref(bhid_enum_items), ctypes.byref(iid_enum_items), ctypes.byref(enum)) != 0 or not enum.value:
                return []

            next_fn = _vtbl(
                enum,
                3,
                ctypes.HRESULT,
                wintypes.ULONG,
                ctypes.POINTER(ctypes.c_void_p),
                ctypes.POINTER(wintypes.ULONG),
            )
            while True:
                item = ctypes.c_void_p()
                fetched = wintypes.ULONG(0)
                if next_fn(enum, 1, ctypes.byref(item), ctypes.byref(fetched)) != 0 or fetched.value == 0:
                    break
                try:
                    attrs = wintypes.DWORD(0)
                    get_attr = _vtbl(item, 6, ctypes.HRESULT, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD))
                    get_attr(item, sfgao_folder | sfgao_fs, ctypes.byref(attrs))
                    if (attrs.value & (sfgao_folder | sfgao_fs)) != (sfgao_folder | sfgao_fs):
                        continue
                    get_name = _vtbl(item, 5, ctypes.HRESULT, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p))
                    p_path = ctypes.c_void_p()
                    if get_name(item, sigdn_fs_path, ctypes.byref(p_path)) == 0 and p_path.value:
                        fpath = ctypes.wstring_at(p_path.value)
                        ole32.CoTaskMemFree(p_path)
                        if not fpath or not os.path.isdir(fpath):
                            continue
                        norm = os.path.normcase(os.path.abspath(fpath))
                        if norm in seen:
                            continue
                        seen.add(norm)
                        dname = os.path.basename(fpath.rstrip("\\/")) or fpath
                        p_disp = ctypes.c_void_p()
                        if get_name(item, sigdn_normal, ctypes.byref(p_disp)) == 0 and p_disp.value:
                            dname = ctypes.wstring_at(p_disp.value) or dname
                            ole32.CoTaskMemFree(p_disp)
                        results.append((dname, os.path.abspath(fpath)))
                finally:
                    if item.value:
                        _vtbl(item, 2, wintypes.ULONG)(item)
            return results
        finally:
            if enum.value:
                _vtbl(enum, 2, wintypes.ULONG)(enum)
            if root.value:
                _vtbl(root, 2, wintypes.ULONG)(root)
            if need_uninit:
                ole32.CoUninitialize()
    except Exception:
        return []


def _trigger_windows_quick_access_refresh(ttl_sec: float = 60.0) -> None:
    """Kick off a background COM query for Windows Explorer Quick Access if cache is stale."""
    global _WIN_QA_LOADING
    if not _IS_WIN:
        return
    now = time.monotonic()
    with _WIN_QA_LOCK:
        if _WIN_QA_LOADING:
            return
        if _WIN_QA_CACHE is not None and (now - _WIN_QA_TS) < ttl_sec:
            return
        _WIN_QA_LOADING = True

    def _worker() -> None:
        global _WIN_QA_CACHE, _WIN_QA_TS, _WIN_QA_GEN, _WIN_QA_LOADING
        try:
            items = list_windows_quick_access()
        except Exception:
            items = []
        with _WIN_QA_LOCK:
            _WIN_QA_CACHE = items
            _WIN_QA_TS = time.monotonic()
            _WIN_QA_GEN += 1
            _WIN_QA_LOADING = False

    threading.Thread(target=_worker, name="imgui-kit-win-qa", daemon=True).start()


def list_quick_places(lang: str = "zh", *, include_windows_quick_access: bool = True) -> list[tuple[str, str, str]]:
    """Return ``(icon_kind, label, path)`` for standard user directories (+ Windows Quick Access)."""
    tr = _I18N.get(lang, _I18N["zh"])
    home = os.path.expanduser("~")
    out: list[tuple[str, str, str]] = []
    seen: set[str] = set()

    def _push(kind: str, label: str, path: str) -> None:
        if path and os.path.isdir(path):
            abs_p = os.path.abspath(path)
            key = os.path.normcase(abs_p)
            if key not in seen:
                seen.add(key)
                out.append((kind, label, abs_p))

    _push("home", tr["places_home"], home)

    if _IS_WIN and include_windows_quick_access:
        with _WIN_QA_LOCK:
            qa = list(_WIN_QA_CACHE) if _WIN_QA_CACHE else []
        if qa:
            for label, path in qa:
                _push("folder", label, path)
            return out

    for kind, label, path in (
        ("desktop", tr["places_desktop"], os.path.join(home, "Desktop")),
        ("downloads", tr["places_downloads"], os.path.join(home, "Downloads")),
        ("documents", tr["places_documents"], os.path.join(home, "Documents")),
    ):
        _push(kind, label, path)
    return out


# ---------------------------------------------------------------------------
# Vector icon drawing helpers (zero font-glyph dependency, theme-aware)
# ---------------------------------------------------------------------------
def _draw_nav_icon(dl: Any, kind: str, cx: float, cy: float, r: float, col: int) -> None:
    t = 1.6
    if kind == "back":
        dl.add_line(ImVec2(cx + r * 0.7, cy), ImVec2(cx - r * 0.65, cy), col, t)
        dl.add_line(ImVec2(cx - r * 0.65, cy), ImVec2(cx - r * 0.05, cy - r * 0.6), col, t)
        dl.add_line(ImVec2(cx - r * 0.65, cy), ImVec2(cx - r * 0.05, cy + r * 0.6), col, t)
    elif kind == "forward":
        dl.add_line(ImVec2(cx - r * 0.7, cy), ImVec2(cx + r * 0.65, cy), col, t)
        dl.add_line(ImVec2(cx + r * 0.65, cy), ImVec2(cx + r * 0.05, cy - r * 0.6), col, t)
        dl.add_line(ImVec2(cx + r * 0.65, cy), ImVec2(cx + r * 0.05, cy + r * 0.6), col, t)
    elif kind == "up":
        dl.add_line(ImVec2(cx, cy + r * 0.7), ImVec2(cx, cy - r * 0.65), col, t)
        dl.add_line(ImVec2(cx, cy - r * 0.65), ImVec2(cx - r * 0.6, cy - r * 0.05), col, t)
        dl.add_line(ImVec2(cx, cy - r * 0.65), ImVec2(cx + r * 0.6, cy - r * 0.05), col, t)
    elif kind == "refresh":
        dl.path_clear()
        dl.path_arc_to(ImVec2(cx, cy), r * 0.68, -2.4, 2.1, 14)
        dl.path_stroke(col, t, 0)
        # Small arrowhead at end of arc
        ax, ay = cx - r * 0.35, cy - r * 0.56
        dl.add_line(ImVec2(ax, ay), ImVec2(ax + r * 0.48, ay - r * 0.06), col, t)
        dl.add_line(ImVec2(ax, ay), ImVec2(ax + r * 0.08, ay + r * 0.45), col, t)
    elif kind == "edit":
        # Diagonal pencil glyph
        dl.add_line(ImVec2(cx - r * 0.55, cy + r * 0.55), ImVec2(cx + r * 0.45, cy - r * 0.45), col, t)
        dl.add_line(ImVec2(cx - r * 0.62, cy + r * 0.62), ImVec2(cx - r * 0.22, cy + r * 0.52), col, t)
        dl.add_line(ImVec2(cx + r * 0.2, cy - r * 0.6), ImVec2(cx + r * 0.6, cy - r * 0.2), col, t)
    elif kind == "new_folder":
        # Mini folder with plus
        x0, y0 = cx - r * 0.72, cy - r * 0.52
        x1, y1 = cx + r * 0.72, cy + r * 0.58
        dl.add_rect(ImVec2(x0, y0 + r * 0.22), ImVec2(x1, y1), col, 2.0, 1.3)
        dl.add_line(ImVec2(x0, y0 + r * 0.22), ImVec2(x0 + r * 0.55, y0 + r * 0.22), col, 1.3)
        dl.add_line(ImVec2(x0 + r * 0.08, y0), ImVec2(x0 + r * 0.52, y0), col, 1.3)
        dl.add_line(ImVec2(cx, cy - r * 0.1), ImVec2(cx, cy + r * 0.34), col, 1.4)
        dl.add_line(ImVec2(cx - r * 0.22, cy + r * 0.12), ImVec2(cx + r * 0.22, cy + r * 0.12), col, 1.4)


def _draw_entry_icon(dl: Any, x: float, y: float, size: float, is_dir: bool, name: str, theme: ThemePalette) -> None:
    """Draw a crisp vector folder or file icon at ``(x, y)`` of size ``size x size``."""
    if is_dir:
        fill = u32(theme.amber)
        tab_fill = u32(with_alpha(theme.amber, 0.82))
        border = u32(with_alpha(theme.text, 0.25))
        # Folder tab
        dl.add_rect_filled(
            ImVec2(x + 1.0, y + size * 0.14),
            ImVec2(x + size * 0.52, y + size * 0.36),
            tab_fill,
            2.0,
        )
        # Folder body
        dl.add_rect_filled(
            ImVec2(x + 1.0, y + size * 0.28),
            ImVec2(x + size - 1.0, y + size * 0.88),
            fill,
            2.5,
        )
        dl.add_rect(
            ImVec2(x + 1.0, y + size * 0.28),
            ImVec2(x + size - 1.0, y + size * 0.88),
            border,
            2.5,
            1.0,
        )
    else:
        ext = os.path.splitext(name)[1].lower()
        if ext in (".png", ".jpg", ".jpeg", ".bmp", ".webp", ".gif", ".svg", ".ico"):
            accent = theme.teal
        elif ext in (".py", ".js", ".ts", ".c", ".cpp", ".h", ".rs", ".go", ".json", ".toml", ".yaml", ".yml"):
            accent = theme.accent
        elif ext in (".zip", ".7z", ".tar", ".gz", ".rar"):
            accent = theme.purple
        elif ext in (".ttf", ".ttc", ".otf", ".woff", ".woff2"):
            accent = theme.green
        else:
            accent = theme.text_muted

        body_col = u32(with_alpha(accent, 0.22))
        edge_col = u32(with_alpha(accent, 0.92))
        x0, y0 = x + size * 0.16, y + size * 0.08
        x1, y1 = x + size * 0.84, y + size * 0.92
        fold = size * 0.24
        pts = [
            ImVec2(x0, y0),
            ImVec2(x1 - fold, y0),
            ImVec2(x1, y0 + fold),
            ImVec2(x1, y1),
            ImVec2(x0, y1),
        ]
        dl.add_convex_poly_filled(pts, body_col)
        dl.add_polyline(pts, edge_col, 1.25, imgui.ImDrawFlags_.closed)
        dl.add_line(ImVec2(x1 - fold, y0), ImVec2(x1 - fold, y0 + fold), edge_col, 1.1)
        dl.add_line(ImVec2(x1 - fold, y0 + fold), ImVec2(x1, y0 + fold), edge_col, 1.1)


def _draw_place_icon(dl: Any, kind: str, x: float, y: float, size: float, theme: ThemePalette) -> None:
    col = u32(theme.accent if kind in ("home", "bookmark") else theme.text_muted)
    cx, cy = x + size * 0.5, y + size * 0.52
    r = size * 0.36
    if kind == "drive":
        dl.add_rect(ImVec2(x + 1.5, y + size * 0.26), ImVec2(x + size - 1.5, y + size * 0.78), col, 2.0, 1.3)
        dl.add_circle_filled(ImVec2(x + size - 4.5, y + size * 0.52), 1.6, u32(theme.green))
    elif kind == "home":
        dl.add_line(ImVec2(cx, y + size * 0.16), ImVec2(x + 1.5, cy), col, 1.4)
        dl.add_line(ImVec2(cx, y + size * 0.16), ImVec2(x + size - 1.5, cy), col, 1.4)
        dl.add_rect(ImVec2(x + size * 0.24, cy), ImVec2(x + size * 0.76, y + size * 0.86), col, 1.0, 1.3)
    elif kind == "bookmark":
        pts = [
            ImVec2(x + size * 0.24, y + size * 0.14),
            ImVec2(x + size * 0.76, y + size * 0.14),
            ImVec2(x + size * 0.76, y + size * 0.88),
            ImVec2(cx, y + size * 0.66),
            ImVec2(x + size * 0.24, y + size * 0.88),
        ]
        dl.add_polyline(pts, u32(theme.amber), 1.35, imgui.ImDrawFlags_.closed)
    else:
        _draw_entry_icon(dl, x, y, size, True, "", theme)


# ---------------------------------------------------------------------------
# Pure Dear ImGui File / Folder Dialog
# ---------------------------------------------------------------------------
class ImGuiFileDialog:
    """Built-in, pure Dear ImGui file/folder dialog (desktop + Web mirror + Web-only).

    Supports ``open_file``, ``save_file``, ``select_folder``, and ``open_path``
    (combined file-or-folder picker) with breadcrumb navigation, path editing,
    real-time name filtering, Windows drives / Linux root + quick places + custom
    bookmarks, directory-first sorting, keyboard navigation, hidden-file toggle,
    new folder creation, and overwrite confirmation.
    """

    def __init__(
        self,
        popup_id: str = "imgui_kit_file_dialog",
        *,
        bookmarks: list[tuple[str, str]] | None = None,
    ) -> None:
        self._popup_id = popup_id.lstrip("#") or "imgui_kit_file_dialog"
        self._bookmarks: list[tuple[str, str]] = list(bookmarks or [])

        # Session state
        self._open_requested: bool = False
        self._is_open: bool = False
        self._close_requested: bool = False
        self._kind: FileDialogKind = "open_file"
        self._title: str = "Select File"
        self._multiselect: bool = False
        self._callback: Callable[[Any], None] | None = None
        self._filters: list[FilterSpec] = [FilterSpec("All Files (*.*)", ("*",))]
        self._active_filter_idx: int = 0

        # Directory & navigation state
        self._current_dir: str = ""
        self._history: list[str] = []
        self._history_idx: int = -1
        self._raw_entries: list[DirEntryInfo] = []
        self._view_entries: list[DirEntryInfo] = []
        self._view_dirty: bool = True
        self._dir_error: str = ""
        self._status_error: str = ""

        # Filtering, sorting, selection
        self._search_query: str = ""
        self._show_hidden: bool = False
        self._sort_col: int = 0  # 0=name, 1=mtime, 2=size
        self._sort_asc: bool = True
        self._selected_paths: set[str] = set()
        self._selection_anchor: int = -1
        self._focused_idx: int = -1
        self._scroll_to_focused: bool = False
        self._filename_buf: str = ""

        # Path bar edit & New Folder inline UI
        self._editing_path: bool = False
        self._path_edit_buf: str = ""
        self._focus_path_edit: bool = False
        self._creating_folder: bool = False
        self._new_folder_buf: str = ""
        self._focus_new_folder: bool = False

        # Overwrite confirmation state (save_file)
        self._confirm_overwrite_path: str = ""
        self._open_overwrite_popup: bool = False

        # Cached sidebar items (refreshed when dialog opens or Windows Quick Access updates)
        self._cached_places: list[tuple[str, str, str]] = []
        self._cached_places_lang: str = ""
        self._cached_qa_gen: int = -1
        self._cached_drives: list[tuple[str, str]] = []
        self._last_rendered_frame: int = -1

    # ---- Public properties & bookmark helpers ----
    @property
    def is_open(self) -> bool:
        """Return ``True`` while the dialog is pending open or currently visible."""
        return self._open_requested or self._is_open

    @property
    def current_dir(self) -> str:
        """Currently browsed directory path."""
        return self._current_dir

    @property
    def entries(self) -> list[DirEntryInfo]:
        """Filtered & sorted entries currently visible in the file list."""
        self._ensure_view()
        return self._view_entries

    def add_bookmark(self, label: str, path: str) -> None:
        """Add a custom bookmark shown in the left quick-places sidebar."""
        norm = os.path.abspath(os.path.expanduser(path))
        self._bookmarks = [(lbl, p) for lbl, p in self._bookmarks if os.path.normcase(p) != os.path.normcase(norm)]
        self._bookmarks.append((str(label), norm))

    def set_bookmarks(self, bookmarks: list[tuple[str, str]]) -> None:
        """Replace custom sidebar bookmarks."""
        self._bookmarks = [(str(lbl), os.path.abspath(os.path.expanduser(p))) for lbl, p in bookmarks]

    # ---- Open APIs ----
    def _begin_session(
        self,
        *,
        kind: FileDialogKind,
        title: str,
        initial_path: str,
        filters: list[str] | None,
        callback: Callable[[Any], None] | None,
        multiselect: bool,
    ) -> None:
        lang = current_lang()
        tr = _I18N.get(lang, _I18N["zh"])
        self._kind = kind
        self._title = str(title or tr["select_file"])
        self._multiselect = bool(multiselect) if kind in ("open_file", "open_path") else False
        self._callback = callback
        self._filters = parse_pfd_filters(filters, all_label=tr["all_files"])
        self._active_filter_idx = 0

        self._search_query = ""
        self._editing_path = False
        self._creating_folder = False
        self._new_folder_buf = ""
        self._status_error = ""
        self._confirm_overwrite_path = ""
        self._open_overwrite_popup = False
        self._selected_paths.clear()
        self._selection_anchor = -1
        self._focused_idx = -1

        _trigger_windows_quick_access_refresh()
        self._cached_places = list_quick_places(lang)
        self._cached_places_lang = lang
        self._cached_qa_gen = _WIN_QA_GEN
        self._cached_drives = list_system_drives()

        start_dir, init_name = resolve_initial_dir_and_name(initial_path)
        self._history = []
        self._history_idx = -1
        self._navigate_to(start_dir, push_history=True)
        self._filename_buf = init_name
        if init_name:
            target = os.path.join(self._current_dir, init_name)
            norm_t = os.path.normcase(os.path.abspath(target))
            self._ensure_view()
            for idx, item in enumerate(self._view_entries):
                if os.path.normcase(os.path.abspath(item.path)) == norm_t:
                    self._selected_paths = {item.path}
                    self._focused_idx = idx
                    self._selection_anchor = idx
                    break

        self._close_requested = False
        self._open_requested = True

    def open_file(
        self,
        title: str,
        initial_path: str = "",
        filters: list[str] | None = None,
        callback: Callable[[Any], None] | None = None,
        multiselect: bool = False,
    ) -> None:
        """Open the dialog to select one or multiple existing files."""
        self._begin_session(
            kind="open_file",
            title=title,
            initial_path=initial_path,
            filters=filters,
            callback=callback,
            multiselect=multiselect,
        )

    def save_file(
        self,
        title: str,
        initial_path: str = "",
        filters: list[str] | None = None,
        callback: Callable[[str], None] | None = None,
    ) -> None:
        """Open the dialog to choose a destination file path for saving."""
        self._begin_session(
            kind="save_file",
            title=title,
            initial_path=initial_path,
            filters=filters,
            callback=callback,
            multiselect=False,
        )

    def select_folder(
        self,
        title: str,
        initial_path: str = "",
        callback: Callable[[str], None] | None = None,
    ) -> None:
        """Open the dialog to choose a directory."""
        self._begin_session(
            kind="select_folder",
            title=title,
            initial_path=initial_path,
            filters=None,
            callback=callback,
            multiselect=False,
        )

    def open_path(
        self,
        title: str,
        initial_path: str = "",
        filters: list[str] | None = None,
        callback: Callable[[Any], None] | None = None,
        multiselect: bool = False,
    ) -> None:
        """Open the dialog allowing the user to select either files or folders."""
        self._begin_session(
            kind="open_path",
            title=title,
            initial_path=initial_path,
            filters=filters,
            callback=callback,
            multiselect=multiselect,
        )

    def cancel(self) -> None:
        """Cancel and close the dialog without invoking the callback."""
        self._close_requested = True
        self._open_requested = False
        self._is_open = False
        self._callback = None
        self._confirm_overwrite_path = ""

    # ---- Navigation & directory scanning ----
    def _navigate_to(self, directory: str, *, push_history: bool = True) -> bool:
        target = os.path.normpath(os.path.abspath(os.path.expanduser(directory)))
        if not os.path.isdir(target):
            tr = _I18N.get(current_lang(), _I18N["zh"])
            self._status_error = tr["err_invalid_path"].format(path=directory)
            return False

        self._current_dir = target
        self._status_error = ""
        self._editing_path = False
        self._creating_folder = False
        self._selected_paths.clear()
        self._selection_anchor = -1
        self._focused_idx = -1
        if self._kind != "save_file":
            self._filename_buf = ""

        if push_history:
            if self._history_idx < len(self._history) - 1:
                self._history = self._history[: self._history_idx + 1]
            if not self._history or os.path.normcase(self._history[-1]) != os.path.normcase(target):
                self._history.append(target)
                self._history_idx = len(self._history) - 1

        self.refresh()
        return True

    def refresh(self) -> None:
        """Re-scan the current directory once via ``os.scandir``."""
        self._raw_entries, self._dir_error = scan_directory(self._current_dir)
        self._view_dirty = True

    def go_back(self) -> None:
        if self._history_idx > 0:
            self._history_idx -= 1
            self._navigate_to(self._history[self._history_idx], push_history=False)

    def go_forward(self) -> None:
        if self._history_idx + 1 < len(self._history):
            self._history_idx += 1
            self._navigate_to(self._history[self._history_idx], push_history=False)

    def go_up(self) -> None:
        parent = parent_directory(self._current_dir)
        if os.path.normcase(parent) != os.path.normcase(self._current_dir):
            self._navigate_to(parent, push_history=True)

    def set_search_query(self, query: str) -> None:
        if query != self._search_query:
            self._search_query = query
            self._view_dirty = True

    def set_show_hidden(self, show: bool) -> None:
        if bool(show) != self._show_hidden:
            self._show_hidden = bool(show)
            self._view_dirty = True

    def set_active_filter(self, index: int) -> None:
        if 0 <= index < len(self._filters) and index != self._active_filter_idx:
            self._active_filter_idx = index
            self._view_dirty = True

    def _active_filter_spec(self) -> FilterSpec | None:
        if self._kind == "select_folder" or not self._filters:
            return None
        if 0 <= self._active_filter_idx < len(self._filters):
            return self._filters[self._active_filter_idx]
        return None

    def _ensure_view(self) -> None:
        if not self._view_dirty:
            return
        self._view_dirty = False
        q = self._search_query.strip().lower()
        flt = self._active_filter_spec()
        dirs: list[DirEntryInfo] = []
        files: list[DirEntryInfo] = []

        for e in self._raw_entries:
            if not self._show_hidden and e.is_hidden:
                continue
            if q and q not in e.name.lower():
                continue
            if e.is_dir:
                dirs.append(e)
            else:
                if self._kind == "select_folder":
                    continue
                if matches_filter(e.name, flt):
                    files.append(e)

        reverse = not self._sort_asc
        if self._sort_col == 1:
            dirs.sort(key=lambda e: (e.mtime, e.name.lower()), reverse=reverse)
            files.sort(key=lambda e: (e.mtime, e.name.lower()), reverse=reverse)
        elif self._sort_col == 2:
            dirs.sort(key=lambda e: e.name.lower(), reverse=reverse)
            files.sort(key=lambda e: (e.size, e.name.lower()), reverse=reverse)
        else:
            dirs.sort(key=lambda e: e.name.lower(), reverse=reverse)
            files.sort(key=lambda e: e.name.lower(), reverse=reverse)

        self._view_entries = dirs + files
        valid_paths = {e.path for e in self._view_entries}
        self._selected_paths.intersection_update(valid_paths)
        if self._focused_idx >= len(self._view_entries):
            self._focused_idx = len(self._view_entries) - 1

    # ---- Selection & Confirmation ----
    def _selected_entries(self) -> list[DirEntryInfo]:
        self._ensure_view()
        if not self._selected_paths:
            return []
        return [e for e in self._view_entries if e.path in self._selected_paths]

    def _sync_filename_from_selection(self) -> None:
        sel = self._selected_entries()
        if not sel:
            if self._kind != "save_file":
                self._filename_buf = ""
            return
        if len(sel) == 1:
            if self._kind == "save_file" and sel[0].is_dir:
                return
            self._filename_buf = sel[0].name
        else:
            self._filename_buf = " ".join(f'"{e.name}"' for e in sel)

    def _select_index(self, idx: int, *, ctrl: bool = False, shift: bool = False) -> None:
        self._ensure_view()
        if not (0 <= idx < len(self._view_entries)):
            return
        entry = self._view_entries[idx]
        if self._multiselect and shift and 0 <= self._selection_anchor < len(self._view_entries):
            lo, hi = min(self._selection_anchor, idx), max(self._selection_anchor, idx)
            self._selected_paths = {
                self._view_entries[i].path
                for i in range(lo, hi + 1)
                if (self._kind == "open_path" or not self._view_entries[i].is_dir)
            }
        elif self._multiselect and ctrl:
            if entry.path in self._selected_paths:
                self._selected_paths.discard(entry.path)
            else:
                self._selected_paths.add(entry.path)
            self._selection_anchor = idx
        else:
            self._selected_paths = {entry.path}
            self._selection_anchor = idx
        self._focused_idx = idx
        self._status_error = ""
        self._sync_filename_from_selection()

    def _finish(self, result: Any) -> None:
        cb = self._callback
        self._callback = None
        self._close_requested = True
        self._open_requested = False
        self._is_open = False
        self._confirm_overwrite_path = ""
        if cb is not None:
            cb(result)

    def confirm(self, *, force_overwrite: bool = False) -> bool:
        """Validate and confirm the current selection. Returns ``True`` if dialog completed."""
        tr = _I18N.get(current_lang(), _I18N["zh"])
        self._status_error = ""
        sel = self._selected_entries()

        if self._kind == "select_folder":
            if len(sel) == 1 and sel[0].is_dir:
                self._finish(sel[0].path)
                return True
            typed = self._filename_buf.strip()
            if typed:
                cand = typed if os.path.isabs(typed) else os.path.join(self._current_dir, typed)
                cand = os.path.normpath(os.path.abspath(os.path.expanduser(cand)))
                if os.path.isdir(cand):
                    self._finish(cand)
                    return True
                self._status_error = tr["err_not_found"].format(name=typed)
                return False
            self._finish(self._current_dir)
            return True

        if self._kind == "open_file":
            files = [e.path for e in sel if not e.is_dir]
            if not files:
                # If a single directory is selected, enter it instead of failing
                if len(sel) == 1 and sel[0].is_dir:
                    self._navigate_to(sel[0].path, push_history=True)
                    return False
                typed = self._filename_buf.strip().strip('"')
                if not typed:
                    self._status_error = tr["err_empty_name"]
                    return False
                cand = typed if os.path.isabs(typed) else os.path.join(self._current_dir, typed)
                cand = os.path.normpath(os.path.abspath(os.path.expanduser(cand)))
                if os.path.isdir(cand):
                    self._navigate_to(cand, push_history=True)
                    return False
                if os.path.isfile(cand):
                    files = [cand]
                else:
                    self._status_error = tr["err_not_found"].format(name=typed)
                    return False
            self._finish(list(files) if self._multiselect else files[0])
            return True

        if self._kind == "open_path":
            if sel:
                paths = [e.path for e in sel]
                self._finish(paths if self._multiselect else paths[0])
                return True
            typed = self._filename_buf.strip().strip('"')
            if typed:
                cand = typed if os.path.isabs(typed) else os.path.join(self._current_dir, typed)
                cand = os.path.normpath(os.path.abspath(os.path.expanduser(cand)))
                if os.path.exists(cand):
                    self._finish([cand] if self._multiselect else cand)
                    return True
                self._status_error = tr["err_not_found"].format(name=typed)
                return False
            # Nothing selected -> confirm current directory
            self._finish([self._current_dir] if self._multiselect else self._current_dir)
            return True

        # save_file
        typed = self._filename_buf.strip()
        if not typed:
            self._status_error = tr["err_empty_name"]
            return False
        cand = typed if os.path.isabs(typed) else os.path.join(self._current_dir, typed)
        cand = os.path.normpath(os.path.abspath(os.path.expanduser(cand)))
        if os.path.isdir(cand):
            self._navigate_to(cand, push_history=True)
            return False
        # Auto-append single concrete extension when user omitted one
        flt = self._active_filter_spec()
        if flt is not None and flt.default_extension and not os.path.splitext(cand)[1]:
            cand = cand + flt.default_extension
        if os.path.exists(cand) and not force_overwrite:
            self._confirm_overwrite_path = cand
            self._open_overwrite_popup = True
            return False
        self._finish(cand)
        return True

    def create_folder(self, name: str) -> bool:
        """Create a subfolder inside ``current_dir`` and refresh."""
        tr = _I18N.get(current_lang(), _I18N["zh"])
        clean = name.strip()
        if not clean or any(sep in clean for sep in ("/", "\\")):
            self._status_error = tr["err_empty_name"]
            return False
        target = os.path.join(self._current_dir, clean)
        try:
            os.makedirs(target, exist_ok=False)
        except OSError as exc:
            self._status_error = tr["err_mkdir"].format(err=exc)
            return False
        self._creating_folder = False
        self._new_folder_buf = ""
        self._status_error = ""
        self.refresh()
        self._ensure_view()
        norm_t = os.path.normcase(os.path.abspath(target))
        for idx, item in enumerate(self._view_entries):
            if os.path.normcase(os.path.abspath(item.path)) == norm_t:
                self._selected_paths = {item.path}
                self._focused_idx = idx
                self._selection_anchor = idx
                self._scroll_to_focused = True
                break
        return True

    # ---- Dynamic confirm button label ----
    def _confirm_button_label(self, tr: dict[str, str]) -> str:
        if self._kind == "save_file":
            return tr["save"]
        if self._kind == "select_folder":
            return tr["select_folder"]
        if self._kind == "open_file":
            sel = [e for e in self._selected_entries() if not e.is_dir]
            if self._multiselect and len(sel) > 1:
                return tr["select_items"].format(n=len(sel))
            return tr["open"]
        # open_path: dynamically indicate file vs folder vs multi
        sel = self._selected_entries()
        if not sel:
            return tr["select_folder"]
        if len(sel) == 1:
            return tr["select_folder"] if sel[0].is_dir else tr["select_file"]
        if all(e.is_dir for e in sel):
            return f"{tr['select_folder']} ({len(sel)})"
        if all(not e.is_dir for e in sel):
            return f"{tr['select_file']} ({len(sel)})"
        return tr["select_items"].format(n=len(sel))

    # ---- ImGui Rendering ----
    def render(self) -> None:
        """Render the ImGui file dialog modal when active (safe to call once per frame)."""
        frame = imgui.get_frame_count()
        if frame == self._last_rendered_frame:
            return
        self._last_rendered_frame = frame

        if not self._open_requested and not self._is_open:
            return

        popup_title = f"{self._title}###{self._popup_id}"
        if self._open_requested:
            imgui.open_popup(popup_title)
            self._open_requested = False
            self._is_open = True

        vp = imgui.get_main_viewport()
        w = min(860.0, max(560.0, vp.work_size.x - 48.0))
        h = min(560.0, max(400.0, vp.work_size.y - 48.0))
        center_next_modal((w, h))
        imgui.set_next_window_size_constraints(ImVec2(540.0, 360.0), ImVec2(vp.work_size.x, vp.work_size.y))

        opened, keep_open = imgui.begin_popup_modal(
            popup_title,
            True,
            imgui.WindowFlags_.no_scrollbar | imgui.WindowFlags_.no_scroll_with_mouse,
        )
        if not opened:
            self._is_open = False
            self._callback = None
            return

        if not keep_open or self._close_requested:
            self.cancel()
            imgui.close_current_popup()
            imgui.end_popup()
            return

        theme = current_theme()
        lang = current_lang()
        tr = _I18N.get(lang, _I18N["zh"])
        if lang != self._cached_places_lang or _WIN_QA_GEN != self._cached_qa_gen:
            self._cached_places = list_quick_places(lang)
            self._cached_places_lang = lang
            self._cached_qa_gen = _WIN_QA_GEN
        self._ensure_view()

        # Global keyboard shortcuts inside the dialog (only when no text input is active)
        self._handle_keyboard(tr)

        # 1. Top Navigation Bar (Back / Forward / Up / Refresh / Breadcrumbs or Path Input / Search)
        self._render_top_bar(theme, tr)

        # 2. Compact Utility Row (New Folder / Show Hidden / Item Count)
        self._render_utility_bar(theme, tr)

        # 3. Main Split Area (Left Quick Places | Right File List Table)
        st = imgui.get_style()
        frame_h = imgui.get_frame_height()
        footer_h = frame_h * 2.0 + st.item_spacing.y * 3.0 + 10.0
        body_h = max(140.0, imgui.get_content_region_avail().y - footer_h)
        sidebar_w = 172.0

        self._render_sidebar(sidebar_w, body_h, theme, tr)
        imgui.same_line()
        self._render_file_table(body_h, theme, tr)

        imgui.spacing()

        # 4. Bottom Bar (Filename + Filter + Confirm/Cancel)
        self._render_bottom_bar(theme, tr)

        # 5. Nested Overwrite Confirmation Modal (save_file)
        self._render_overwrite_modal(theme, tr)

        if self._close_requested:
            imgui.close_current_popup()
            self._close_requested = False
            self._is_open = False

        imgui.end_popup()

    def _handle_keyboard(self, tr: dict[str, str]) -> None:
        io = imgui.get_io()
        if self._confirm_overwrite_path:
            return
        # Ctrl+L -> focus path edit bar
        if io.key_ctrl and imgui.is_key_pressed(imgui.Key.l, False):
            self._editing_path = True
            self._path_edit_buf = self._current_dir
            self._focus_path_edit = True
            return
        # F5 -> refresh
        if imgui.is_key_pressed(imgui.Key.f5, False):
            self.refresh()
            return
        # Esc -> exit sub-editors first, else cancel dialog
        if imgui.is_key_pressed(imgui.Key.escape, False):
            if self._editing_path:
                self._editing_path = False
                return
            if self._creating_folder:
                self._creating_folder = False
                return
            if not io.want_text_input:
                self.cancel()
                return
        if io.want_text_input:
            return
        # Backspace -> parent directory
        if imgui.is_key_pressed(imgui.Key.backspace, False):
            self.go_up()
            return
        # Up / Down -> navigate list
        count = len(self._view_entries)
        if count > 0:
            if imgui.is_key_pressed(imgui.Key.down_arrow, True):
                nxt = 0 if self._focused_idx < 0 else min(count - 1, self._focused_idx + 1)
                self._select_index(nxt)
                self._scroll_to_focused = True
            elif imgui.is_key_pressed(imgui.Key.up_arrow, True):
                nxt = count - 1 if self._focused_idx < 0 else max(0, self._focused_idx - 1)
                self._select_index(nxt)
                self._scroll_to_focused = True
            elif imgui.is_key_pressed(imgui.Key.enter, False) or imgui.is_key_pressed(imgui.Key.keypad_enter, False):
                sel = self._selected_entries()
                if len(sel) == 1 and sel[0].is_dir and self._kind != "select_folder":
                    self._navigate_to(sel[0].path, push_history=True)
                else:
                    self.confirm()

    def _icon_btn(self, btn_id: str, icon_kind: str, tip: str, *, disabled: bool = False, theme: ThemePalette) -> bool:
        h = imgui.get_frame_height()
        imgui.begin_disabled(disabled)
        clicked = imgui.button(f"##{btn_id}", ImVec2(h, h))
        rmin = imgui.get_item_rect_min()
        rmax = imgui.get_item_rect_max()
        col = u32(theme.text_muted if disabled else theme.text)
        _draw_nav_icon(
            imgui.get_window_draw_list(),
            icon_kind,
            (rmin.x + rmax.x) * 0.5,
            (rmin.y + rmax.y) * 0.5,
            h * 0.34,
            col,
        )
        imgui.end_disabled()
        if not disabled:
            tooltip(tip)
        return clicked

    def _render_top_bar(self, theme: ThemePalette, tr: dict[str, str]) -> None:
        st = imgui.get_style()
        btn_h = imgui.get_frame_height()
        sp = 4.0

        imgui.push_style_var(imgui.StyleVar_.item_spacing, ImVec2(sp, st.item_spacing.y))
        if self._icon_btn("fd_back", "back", tr["back"], disabled=self._history_idx <= 0, theme=theme):
            self.go_back()
        imgui.same_line()
        if self._icon_btn(
            "fd_fwd",
            "forward",
            tr["forward"],
            disabled=self._history_idx + 1 >= len(self._history),
            theme=theme,
        ):
            self.go_forward()
        imgui.same_line()
        at_root = os.path.normcase(parent_directory(self._current_dir)) == os.path.normcase(self._current_dir)
        if self._icon_btn("fd_up", "up", tr["up"], disabled=at_root, theme=theme):
            self.go_up()
        imgui.same_line()
        if self._icon_btn("fd_ref", "refresh", tr["refresh"], theme=theme):
            self.refresh()
        imgui.same_line()

        # Flexible middle path bar + right search box
        search_w = 180.0
        avail_x = imgui.get_content_region_avail().x
        path_w = max(140.0, avail_x - search_w - sp)

        if self._editing_path:
            imgui.set_next_item_width(path_w)
            if self._focus_path_edit:
                imgui.set_keyboard_focus_here()
                self._focus_path_edit = False
            submitted, new_path = imgui.input_text(
                "##fd_path_edit",
                self._path_edit_buf,
                imgui.InputTextFlags_.enter_returns_true | imgui.InputTextFlags_.auto_select_all,
            )
            self._path_edit_buf = new_path
            if submitted:
                if self._navigate_to(new_path, push_history=True):
                    self._editing_path = False
            elif not imgui.is_item_active() and imgui.is_mouse_clicked(0) and not imgui.is_item_hovered():
                self._editing_path = False
        else:
            # Breadcrumb container + right edit button
            bc_w = max(80.0, path_w - btn_h - sp)
            imgui.push_style_var(imgui.StyleVar_.window_padding, ImVec2(4.0, 0.0))
            imgui.push_style_color(imgui.Col_.child_bg, theme.input_bg)
            imgui.begin_child(
                "##fd_breadcrumbs",
                ImVec2(bc_w, btn_h),
                imgui.ChildFlags_.borders,
                imgui.WindowFlags_.no_scrollbar | imgui.WindowFlags_.no_scroll_with_mouse,
            )
            segs = split_breadcrumbs(self._current_dir)
            # Keep last segments visible if path is very deep
            max_segs = 6
            if len(segs) > max_segs:
                shown = [segs[0], ("…", "")] + segs[-(max_segs - 2) :]
            else:
                shown = segs
            imgui.push_style_color(imgui.Col_.button, imgui.ImVec4(0, 0, 0, 0))
            imgui.push_style_color(imgui.Col_.button_hovered, with_alpha(theme.accent, 0.22))
            imgui.push_style_color(imgui.Col_.button_active, with_alpha(theme.accent, 0.35))
            imgui.push_style_var(imgui.StyleVar_.frame_padding, ImVec2(4.0, 2.0))
            imgui.push_style_var(imgui.StyleVar_.frame_border_size, 0.0)
            for i, (lbl, full_p) in enumerate(shown):
                if i > 0:
                    imgui.same_line(0, 1.0)
                    imgui.text_disabled("›")
                    imgui.same_line(0, 1.0)
                if not full_p:
                    imgui.text_disabled(lbl)
                else:
                    if imgui.button(f"{lbl}##bc_{i}"):
                        self._navigate_to(full_p, push_history=True)
            imgui.pop_style_var(2)
            imgui.pop_style_color(3)
            # Clicking empty area in breadcrumb box enters edit mode
            if imgui.is_window_hovered() and not imgui.is_any_item_hovered() and imgui.is_mouse_clicked(0):
                self._editing_path = True
                self._path_edit_buf = self._current_dir
                self._focus_path_edit = True
            imgui.end_child()
            imgui.pop_style_color()
            imgui.pop_style_var()

            imgui.same_line()
            if self._icon_btn("fd_edit", "edit", tr["edit_path"], theme=theme):
                self._editing_path = True
                self._path_edit_buf = self._current_dir
                self._focus_path_edit = True

        imgui.same_line()
        # Right search filter box
        has_q = bool(self._search_query)
        clear_w = (btn_h + sp) if has_q else 0.0
        imgui.set_next_item_width(max(60.0, search_w - clear_w))
        changed, new_q = imgui.input_text_with_hint("##fd_search", tr["search_hint"], self._search_query)
        if changed:
            self.set_search_query(new_q)
        if has_q:
            imgui.same_line()
            if imgui.button("×##fd_clr_search", ImVec2(btn_h, btn_h)):
                self.set_search_query("")
        imgui.pop_style_var()

    def _render_utility_bar(self, theme: ThemePalette, tr: dict[str, str]) -> None:
        if self._creating_folder:
            imgui.set_next_item_width(220.0)
            if self._focus_new_folder:
                imgui.set_keyboard_focus_here()
                self._focus_new_folder = False
            submitted, name = imgui.input_text_with_hint(
                "##fd_new_dir_inp",
                tr["new_folder_hint"],
                self._new_folder_buf,
                imgui.InputTextFlags_.enter_returns_true,
            )
            self._new_folder_buf = name
            imgui.same_line()
            if submitted or imgui.button(f"{tr['create']}##fd_mk_ok"):
                self.create_folder(self._new_folder_buf)
            imgui.same_line()
            if imgui.button(f"{tr['cancel']}##fd_mk_cancel"):
                self._creating_folder = False
                self._new_folder_buf = ""
        else:
            if imgui.button(f"+ {tr['new_folder']}##fd_new_dir"):
                self._creating_folder = True
                self._new_folder_buf = ""
                self._focus_new_folder = True

        imgui.same_line()
        changed_h, new_hidden = imgui.checkbox(f"{tr['show_hidden']}##fd_hidden", self._show_hidden)
        if changed_h:
            self.set_show_hidden(new_hidden)

        # Right-aligned count summary
        cnt_txt = tr["items_count"].format(n=len(self._view_entries))
        if self._selected_paths:
            cnt_txt = f"{tr['selected_count'].format(n=len(self._selected_paths))}  ·  {cnt_txt}"
        tw = imgui.calc_text_size(cnt_txt).x
        rx = imgui.get_content_region_avail().x
        if rx > tw + 12.0:
            imgui.same_line(imgui.get_cursor_pos_x() + rx - tw - 4.0)
        else:
            imgui.same_line()
        imgui.align_text_to_frame_padding()
        imgui.text_disabled(cnt_txt)

    def _render_sidebar(self, width: float, height: float, theme: ThemePalette, tr: dict[str, str]) -> None:
        imgui.begin_child("##fd_sidebar", ImVec2(width, height), imgui.ChildFlags_.borders)
        cur_norm = os.path.normcase(os.path.abspath(self._current_dir))
        row_h = max(22.0, imgui.get_text_line_height() + 6.0)
        icon_sz = max(13.0, imgui.get_text_line_height() - 1.0)

        def _place_row(icon_kind: str, label: str, path: str, uid: str) -> None:
            selected = os.path.normcase(os.path.abspath(path)) == cur_norm
            p0 = imgui.get_cursor_screen_pos()
            if imgui.selectable(f"     {label}##{uid}", selected, 0, ImVec2(0, row_h))[0]:
                self._navigate_to(path, push_history=True)
            _draw_place_icon(
                imgui.get_window_draw_list(),
                icon_kind,
                p0.x + 3.0,
                p0.y + (row_h - icon_sz) * 0.5,
                icon_sz,
                theme,
            )
            tooltip(path)

        if self._cached_places:
            imgui.text_disabled(tr["quick_access"])
            for i, (kind, label, path) in enumerate(self._cached_places):
                _place_row(kind, label, path, f"qp_{i}")

        valid_bm = [(lbl, p) for lbl, p in self._bookmarks if os.path.isdir(p)]
        if valid_bm:
            imgui.spacing()
            imgui.separator()
            imgui.text_disabled(tr["bookmarks"])
            for i, (label, path) in enumerate(valid_bm):
                _place_row("bookmark", label, path, f"bm_{i}")

        if self._cached_drives:
            imgui.spacing()
            imgui.separator()
            imgui.text_disabled(tr["drives"])
            for i, (label, path) in enumerate(self._cached_drives):
                _place_row("drive", label, path, f"drv_{i}")

        imgui.end_child()

    def _render_file_table(self, height: float, theme: ThemePalette, tr: dict[str, str]) -> None:
        if self._dir_error:
            imgui.begin_child("##fd_err_box", ImVec2(0, height), imgui.ChildFlags_.borders)
            msg = (
                tr["err_permission"].format(path=self._current_dir)
                if self._dir_error == "permission"
                else tr["err_invalid_path"].format(path=f"{self._current_dir} ({self._dir_error})")
            )
            imgui.push_style_color(imgui.Col_.text, theme.red)
            imgui.text_wrapped(msg)
            imgui.pop_style_color()
            imgui.end_child()
            return

        flags = (
            imgui.TableFlags_.sortable
            | imgui.TableFlags_.resizable
            | imgui.TableFlags_.row_bg
            | imgui.TableFlags_.scroll_y
            | imgui.TableFlags_.borders_outer
            | imgui.TableFlags_.borders_inner_v
            | imgui.TableFlags_.sizing_stretch_prop
        )
        if not imgui.begin_table("##fd_table", 3, flags, ImVec2(0, height)):
            return

        imgui.table_setup_scroll_freeze(0, 1)
        imgui.table_setup_column(tr["col_name"], imgui.TableColumnFlags_.default_sort | imgui.TableColumnFlags_.width_stretch, 1.0, 0)
        imgui.table_setup_column(tr["col_modified"], imgui.TableColumnFlags_.width_fixed, 138.0, 1)
        imgui.table_setup_column(tr["col_size"], imgui.TableColumnFlags_.width_fixed, 86.0, 2)
        imgui.table_headers_row()

        sort_specs = imgui.table_get_sort_specs()
        if sort_specs is not None and sort_specs.specs_dirty:
            if sort_specs.specs_count > 0:
                sp = sort_specs.get_specs(0)
                self._sort_col = int(sp.column_user_id)
                self._sort_asc = sp.sort_direction == imgui.SortDirection.ascending
                self._view_dirty = True
                self._ensure_view()
            sort_specs.specs_dirty = False

        if not self._view_entries:
            imgui.table_next_row()
            imgui.table_set_column_index(0)
            imgui.text_disabled(tr["no_matches"] if self._search_query.strip() else tr["empty_dir"])
            imgui.end_table()
            return

        io = imgui.get_io()
        row_h = max(22.0, imgui.get_text_line_height() + 4.0)
        icon_sz = max(14.0, imgui.get_text_line_height())
        dl = imgui.get_window_draw_list()

        clipper = imgui.ListClipper()
        clipper.begin(len(self._view_entries), row_h)
        while clipper.step():
            for idx in range(clipper.display_start, clipper.display_end):
                entry = self._view_entries[idx]
                selected = entry.path in self._selected_paths

                imgui.table_next_row(0, row_h)
                imgui.table_set_column_index(0)

                p0 = imgui.get_cursor_screen_pos()
                sel_flags = imgui.SelectableFlags_.span_all_columns | imgui.SelectableFlags_.allow_double_click
                clicked, _ = imgui.selectable(f"     {entry.name}##row_{idx}", selected, sel_flags, ImVec2(0, row_h))
                _draw_entry_icon(dl, p0.x + 2.0, p0.y + (row_h - icon_sz) * 0.5, icon_sz, entry.is_dir, entry.name, theme)

                if self._scroll_to_focused and idx == self._focused_idx:
                    imgui.set_scroll_here_y(0.5)
                    self._scroll_to_focused = False

                if clicked:
                    if imgui.is_mouse_double_clicked(0):
                        if entry.is_dir:
                            self._navigate_to(entry.path, push_history=True)
                            break
                        else:
                            self._select_index(idx)
                            self.confirm()
                            break
                    else:
                        self._select_index(idx, ctrl=bool(io.key_ctrl), shift=bool(io.key_shift))

                imgui.table_set_column_index(1)
                imgui.text_disabled(entry.mtime_str)

                imgui.table_set_column_index(2)
                if entry.size_str:
                    tw = imgui.calc_text_size(entry.size_str).x
                    cx = imgui.get_cursor_pos_x()
                    cw = imgui.get_content_region_avail().x
                    if cw > tw:
                        imgui.set_cursor_pos_x(cx + cw - tw - 4.0)
                    imgui.text_disabled(entry.size_str)

        clipper.end()
        imgui.end_table()

    def _render_bottom_bar(self, theme: ThemePalette, tr: dict[str, str]) -> None:
        st = imgui.get_style()
        show_filter = self._kind != "select_folder" and len(self._filters) > 0
        filter_w = 210.0 if show_filter else 0.0

        lbl = (
            tr["folder_label"]
            if self._kind == "select_folder"
            else (tr["path_label"] if self._kind == "open_path" else tr["filename"])
        )
        imgui.align_text_to_frame_padding()
        imgui.text_unformatted(lbl)
        imgui.same_line()

        avail = imgui.get_content_region_avail().x
        inp_w = max(120.0, avail - (filter_w + st.item_spacing.x if show_filter else 0.0))
        imgui.set_next_item_width(inp_w)
        submitted, new_name = imgui.input_text(
            "##fd_filename",
            self._filename_buf,
            imgui.InputTextFlags_.enter_returns_true,
        )
        if new_name != self._filename_buf:
            self._filename_buf = new_name
            self._status_error = ""
            if self._kind == "save_file":
                self._selected_paths.clear()
        if submitted:
            self.confirm()

        if show_filter:
            imgui.same_line()
            imgui.set_next_item_width(filter_w)
            cur_lbl = self._filters[self._active_filter_idx].label
            if imgui.begin_combo("##fd_filter", cur_lbl):
                for i, spec in enumerate(self._filters):
                    if imgui.selectable(f"{spec.label}##flt_{i}", i == self._active_filter_idx)[0]:
                        self.set_active_filter(i)
                imgui.end_combo()

        # Second footer row: error message on left, Confirm + Cancel buttons on right
        confirm_lbl = self._confirm_button_label(tr)
        cancel_lbl = tr["cancel"]
        confirm_w = max(100.0, imgui.calc_text_size(confirm_lbl).x + 26.0)
        cancel_w = max(84.0, imgui.calc_text_size(cancel_lbl).x + 24.0)
        btns_total = confirm_w + cancel_w + st.item_spacing.x

        if self._status_error:
            imgui.align_text_to_frame_padding()
            imgui.push_style_color(imgui.Col_.text, theme.red)
            imgui.text_unformatted(self._status_error)
            imgui.pop_style_color()
            imgui.same_line()

        avail2 = imgui.get_content_region_avail().x
        if avail2 > btns_total:
            imgui.set_cursor_pos_x(imgui.get_cursor_pos_x() + avail2 - btns_total)

        with accent_button(theme):
            if imgui.button(f"{confirm_lbl}##fd_confirm", ImVec2(confirm_w, 0)):
                self.confirm()
        imgui.same_line()
        if imgui.button(f"{cancel_lbl}##fd_cancel", ImVec2(cancel_w, 0)):
            self.cancel()

    def _render_overwrite_modal(self, theme: ThemePalette, tr: dict[str, str]) -> None:
        ov_id = f"{tr['overwrite_title']}###fd_overwrite_confirm"
        if self._open_overwrite_popup:
            imgui.open_popup(ov_id)
            self._open_overwrite_popup = False

        center_next_modal((380.0, 0.0))
        opened, _ = imgui.begin_popup_modal(ov_id, None, imgui.WindowFlags_.always_auto_resize)
        if not opened:
            return

        fname = os.path.basename(self._confirm_overwrite_path)
        imgui.text_wrapped(tr["overwrite_msg"].format(name=fname))
        imgui.spacing()
        with danger_button(theme):
            if imgui.button(f"{tr['overwrite_yes']}##fd_ov_yes", ImVec2(100, 0)):
                imgui.close_current_popup()
                self.confirm(force_overwrite=True)
        imgui.same_line()
        if imgui.button(f"{tr['cancel']}##fd_ov_no", ImVec2(90, 0)) or imgui.is_key_pressed(imgui.Key.escape, False):
            self._confirm_overwrite_path = ""
            imgui.close_current_popup()
        imgui.end_popup()


# ---------------------------------------------------------------------------
# Unified Dialog Manager (DesktopApp.dialogs & current_dialogs())
# ---------------------------------------------------------------------------
class NativeFileDialogManager:
    """Unified file/folder dialog manager for ``DesktopApp``.

    Defaults to ``mode="imgui"`` (pure Dear ImGui ``ImGuiFileDialog`` that works
    identically in local desktop, Web mirror, and Web-only modes). Set
    ``mode="native"`` to use ``portable_file_dialogs`` on local desktop; note that
    ``open_path()`` always uses ``ImGuiFileDialog`` since OS native dialogs do not
    support selecting both files and folders in one picker.
    """

    def __init__(
        self,
        mode: FileDialogMode = "imgui",
        *,
        bookmarks: list[tuple[str, str]] | None = None,
    ) -> None:
        self.mode: FileDialogMode = "native" if mode == "native" else "imgui"
        self.imgui_dialog = ImGuiFileDialog(bookmarks=bookmarks)
        self._pending: list[tuple[object, Callable, str]] = []

    def add_bookmark(self, label: str, path: str) -> None:
        """Add a custom bookmark to the built-in ImGui file dialog sidebar."""
        self.imgui_dialog.add_bookmark(label, path)

    def set_bookmarks(self, bookmarks: list[tuple[str, str]]) -> None:
        """Replace custom sidebar bookmarks in the built-in ImGui file dialog."""
        self.imgui_dialog.set_bookmarks(bookmarks)

    def is_active(self) -> bool:
        """Return ``True`` if an ImGui or native file/folder dialog is currently open."""
        return bool(self._pending) or self.imgui_dialog.is_open

    def open_file(
        self,
        title: str,
        initial_path: str = "",
        filters: list[str] | None = None,
        callback: Callable[[Any], None] | None = None,
        multiselect: bool = False,
    ) -> None:
        """Open a non-blocking file picker and invoke ``callback`` with the selected path(s)."""
        if self.mode == "imgui":
            self.imgui_dialog.open_file(title, initial_path, filters, callback, multiselect=multiselect)
            return
        from imgui_bundle import portable_file_dialogs as pfd

        flt = filters or ["All Files", "*.*"]
        opts = pfd.opt.multiselect if multiselect else pfd.opt.none
        dlg = pfd.open_file(title, initial_path, flt, opts)
        if callback is not None:
            self._pending.append((dlg, callback, "multi" if multiselect else "single"))

    def save_file(
        self,
        title: str,
        initial_path: str = "",
        filters: list[str] | None = None,
        callback: Callable[[str], None] | None = None,
    ) -> None:
        """Open a non-blocking save-file dialog and invoke ``callback`` with the chosen path."""
        if self.mode == "imgui":
            self.imgui_dialog.save_file(title, initial_path, filters, callback)
            return
        from imgui_bundle import portable_file_dialogs as pfd

        flt = filters or ["All Files", "*.*"]
        dlg = pfd.save_file(title, initial_path, flt)
        if callback is not None:
            self._pending.append((dlg, callback, "str"))

    def select_folder(
        self,
        title: str,
        initial_path: str = "",
        callback: Callable[[str], None] | None = None,
    ) -> None:
        """Open a non-blocking folder picker and invoke ``callback`` with the chosen directory."""
        if self.mode == "imgui":
            self.imgui_dialog.select_folder(title, initial_path, callback)
            return
        from imgui_bundle import portable_file_dialogs as pfd

        dlg = pfd.select_folder(title, initial_path)
        if callback is not None:
            self._pending.append((dlg, callback, "str"))

    def open_path(
        self,
        title: str,
        initial_path: str = "",
        filters: list[str] | None = None,
        callback: Callable[[Any], None] | None = None,
        multiselect: bool = False,
    ) -> None:
        """Open a dialog that allows selecting either files or folders in the same picker."""
        self.imgui_dialog.open_path(title, initial_path, filters, callback, multiselect=multiselect)

    def render(self) -> None:
        """Render the built-in ImGui file dialog when open (called automatically by ``DesktopApp``)."""
        self.imgui_dialog.render()

    def poll(self) -> bool:
        """Poll active native OS dialogs in ``pre_new_frame``. Returns True if any completed."""
        if not self._pending:
            return False
        still: list[tuple[object, Callable, str]] = []
        handled = False
        for dlg, cb, mode in self._pending:
            if dlg.ready(0):
                handled = True
                res = dlg.result()
                if mode == "multi":
                    if res:
                        cb(list(res))
                elif mode == "single":
                    if res:
                        cb(res[0])
                else:
                    if res:
                        cb(str(res))
            else:
                still.append((dlg, cb, mode))
        self._pending = still
        return handled
