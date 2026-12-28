"""Windows Font Discovery, Multi-Font CJK/Symbol Fallback Chain, and Live Font Settings UI.

Supports:
- Enumerating installed Windows fonts (Registry HKLM/HKCU + C:\\Windows\\Fonts + LocalAppData)
- Merging Primary -> CJK fallback (msyh.ttc / YuGothM.ttc) -> Symbol fallback (seguisym.ttf)
- Independent UI Font & Monospace Font pickers + size sliders (11-32 px)
- Non-blocking native font file picker via portable_file_dialogs
- Zero-restart live font reload executed safely in callbacks.pre_new_frame
- ``use_mono()`` context manager for ImGui 1.93 two-arg ``push_font(font, size)``
"""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
import os
import subprocess
import sys
from typing import Callable

from imgui_bundle import imgui

from .theme import u32, with_alpha
from .widgets import int_stepper
from .widgets.base import current_dialogs, current_lang, current_theme
from .widgets.helpers import tooltip, trim_label

_FONT_I18N: dict[str, dict[str, str]] = {
    "zh": {
        "title": "字体设置",
        "desc": "可独立设置界面字体与等宽数据字体（支持系统已安装字体，自动合并中文与符号回退层，无需重启即时生效）。",
        "sys_default": "系统默认",
        "current": "当前:",
        "ui_hdr": "界面字体 (UI Font)",
        "mono_hdr": "等宽字体 (Monospace)",
        "size": "字号:",
        "search_ui": "搜索字体...",
        "search_mono": "搜索等宽...",
        "mono_only": "仅等宽",
        "browse": "浏览...",
        "pick_ui": "选择界面字体",
        "pick_mono": "选择等宽字体",
        "filter_fonts": "字体文件 (*.ttf *.ttc *.otf)",
        "preview_ui": "UI 预览: 中文字体与英文混排 12345  ● ▶ ■",
        "preview_mono": "Mono 预览: 0123456789 ABCDEF | 16.0 FPS | 12.4 KB",
        "apply": "立即应用",
        "reset": "恢复默认",
        "close": "关闭",
    },
    "en": {
        "title": "Font Settings",
        "desc": "Configure UI and monospace fonts independently (installed system fonts supported with automatic CJK & symbol fallback; applies live without restart).",
        "sys_default": "System Default",
        "current": "Current:",
        "ui_hdr": "UI Font",
        "mono_hdr": "Monospace Font",
        "size": "Size:",
        "search_ui": "Search fonts...",
        "search_mono": "Search mono...",
        "mono_only": "Mono only",
        "browse": "Browse...",
        "pick_ui": "Select UI Font",
        "pick_mono": "Select Monospace Font",
        "filter_fonts": "Font Files (*.ttf *.ttc *.otf)",
        "preview_ui": "UI Preview: Hello World 中文 12345  ● ▶ ■",
        "preview_mono": "Mono Preview: 0123456789 ABCDEF | 16.0 FPS | 12.4 KB",
        "apply": "Apply Now",
        "reset": "Reset",
        "close": "Close",
    },
    "ja": {
        "title": "フォント設定",
        "desc": "UI フォントと等幅フォントを個別に設定できます（システムのインストール済みフォントに対応、CJK・記号フォールバック自動合成、再起動不要で即時反映）。",
        "sys_default": "システム既定",
        "current": "現在:",
        "ui_hdr": "UI フォント",
        "mono_hdr": "等幅フォント (Monospace)",
        "size": "サイズ:",
        "search_ui": "フォントを検索...",
        "search_mono": "等幅を検索...",
        "mono_only": "等幅のみ",
        "browse": "参照...",
        "pick_ui": "UI フォントを選択",
        "pick_mono": "等幅フォントを選択",
        "filter_fonts": "フォントファイル (*.ttf *.ttc *.otf)",
        "preview_ui": "UI プレビュー: 日本語と English 12345  ● ▶ ■",
        "preview_mono": "Mono プレビュー: 0123456789 ABCDEF | 16.0 FPS | 12.4 KB",
        "apply": "今すぐ適用",
        "reset": "既定に戻す",
        "close": "閉じる",
    },
}

try:
    import winreg
except Exception:
    winreg = None


@dataclass
class FontEntry:
    """Metadata describing an installed Windows font file."""
    name: str
    path: str
    is_mono: bool


_MONO_HINTS = (
    "mono", "consolas", "courier", "code", "jetbrains", "cascadia",
    "fira", "hack", "sarasa", "maple", "iosevka", "menlo", "meslo",
    "dejavu sans mono", "ubuntu mono", "source code", "inconsolata",
    "victor", "hermit", "fantasque", "lxgw", "wenkai mono", "fangsong",
)

_CJK_FALLBACK_CANDIDATES = (
    # Windows
    r"C:\Windows\Fonts\msyh.ttc",
    r"C:\Windows\Fonts\msyhbd.ttc",
    r"C:\Windows\Fonts\YuGothM.ttc",
    r"C:\Windows\Fonts\meiryo.ttc",
    r"C:\Windows\Fonts\simhei.ttf",
    r"C:\Windows\Fonts\simsun.ttc",
    # Linux (Ubuntu / Debian / Arch / Fedora)
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/google-noto-cjk/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
    "/usr/share/fonts/wenquanyi/wqy-microhei/wqy-microhei.ttc",
    "/usr/share/fonts/truetype/droid/DroidSansFallbackFull.ttf",
)

_SYMBOL_FALLBACK_CANDIDATES = (
    r"C:\Windows\Fonts\seguisym.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
)

_DEFAULT_UI_CANDIDATES = (
    # Windows
    r"C:\Windows\Fonts\msyh.ttc",
    r"C:\Windows\Fonts\YuGothM.ttc",
    r"C:\Windows\Fonts\segoeui.ttf",
    # Linux
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
    "/usr/share/fonts/truetype/ubuntu/Ubuntu-R.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/TTF/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
)

_DEFAULT_MONO_CANDIDATES = (
    # Windows
    r"C:\Windows\Fonts\CascadiaMono.ttf",
    r"C:\Windows\Fonts\consola.ttf",
    r"C:\Windows\Fonts\lucon.ttf",
    # Linux
    "/usr/share/fonts/truetype/jetbrains-mono/JetBrainsMono-Regular.ttf",
    "/usr/share/fonts/truetype/ubuntu/UbuntuMono-R.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
    "/usr/share/fonts/TTF/DejaVuSansMono.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationMono-Regular.ttf",
)


def _first_existing(paths: tuple[str, ...]) -> str:
    for p in paths:
        if os.path.isfile(p):
            return p
    return ""


def discover_system_fonts() -> list[FontEntry]:
    """Enumerate installed .ttf/.ttc/.otf fonts on Windows or Linux."""
    found: dict[str, FontEntry] = {}
    win_fonts_dir = r"C:\Windows\Fonts"
    local_fonts_dir = os.path.join(os.environ.get("LOCALAPPDATA", ""), "Microsoft", "Windows", "Fonts")

    def _add(display_name: str, file_path: str):
        if not file_path:
            return
        if sys.platform == "win32" and not os.path.isabs(file_path):
            p1 = os.path.join(win_fonts_dir, file_path)
            p2 = os.path.join(local_fonts_dir, file_path)
            file_path = p1 if os.path.isfile(p1) else (p2 if os.path.isfile(p2) else "")
        if not file_path or not os.path.isfile(file_path):
            return
        ext = os.path.splitext(file_path)[1].lower()
        if ext not in (".ttf", ".ttc", ".otf"):
            return
        key = os.path.normcase(os.path.abspath(file_path))
        if key in found:
            return
        clean_name = display_name.replace(" (TrueType)", "").replace(" (OpenType)", "").strip()
        if not clean_name:
            clean_name = os.path.splitext(os.path.basename(file_path))[0]
        low = (clean_name + " " + os.path.basename(file_path)).lower()
        is_mono = any(h in low for h in _MONO_HINTS)
        found[key] = FontEntry(name=clean_name, path=file_path, is_mono=is_mono)

    if sys.platform == "win32":
        if winreg is not None:
            reg_paths = [
                (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Fonts"),
                (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Fonts"),
            ]
            for root_key, subkey in reg_paths:
                try:
                    with winreg.OpenKey(root_key, subkey) as k:
                        i = 0
                        while True:
                            try:
                                val_name, val_data, _ = winreg.EnumValue(k, i)
                                if isinstance(val_data, str):
                                    _add(val_name, val_data)
                                i += 1
                            except OSError:
                                break
                except OSError:
                    pass

        for d in (win_fonts_dir, local_fonts_dir):
            if d and os.path.isdir(d):
                try:
                    for fn in os.listdir(d):
                        if os.path.splitext(fn)[1].lower() in (".ttf", ".ttc", ".otf"):
                            _add(os.path.splitext(fn)[0], os.path.join(d, fn))
                except OSError:
                    pass
    else:
        # Prefer fontconfig (fc-list) on Linux/POSIX for accurate family names
        try:
            res = subprocess.run(
                ["fc-list", "--format=%{family}\t%{file}\n"],
                capture_output=True,
                text=True,
                timeout=3.0,
                check=False,
            )
            if res.returncode == 0 and res.stdout:
                for line in res.stdout.splitlines():
                    if "\t" not in line:
                        continue
                    fam, fpath = line.split("\t", 1)
                    primary_fam = fam.split(",", 1)[0].strip()
                    _add(primary_fam, fpath.strip())
        except Exception:
            pass

        # Fallback directory walk if fc-list is unavailable or returned nothing
        if not found:
            home = os.path.expanduser("~")
            linux_dirs = (
                "/usr/share/fonts",
                "/usr/local/share/fonts",
                os.path.join(home, ".local", "share", "fonts"),
                os.path.join(home, ".fonts"),
            )
            for root_dir in linux_dirs:
                if not os.path.isdir(root_dir):
                    continue
                for dirpath, _dirnames, filenames in os.walk(root_dir):
                    for fn in filenames:
                        if os.path.splitext(fn)[1].lower() in (".ttf", ".ttc", ".otf"):
                            _add(os.path.splitext(fn)[0], os.path.join(dirpath, fn))

    return sorted(found.values(), key=lambda e: e.name.lower())


def discover_windows_fonts() -> list[FontEntry]:
    """Enumerate installed .ttf/.ttc/.otf fonts (cross-platform alias for ``discover_system_fonts``)."""
    return discover_system_fonts()


class FontManager:
    """Manages ImGui 1.93 UI + Monospace fonts with live reload and Settings modal."""

    def __init__(
        self,
        ui_path: str = "",
        ui_size: float = 16.0,
        mono_path: str = "",
        mono_size: float = 15.0,
    ):
        self.ui_path = ui_path if (ui_path and os.path.isfile(ui_path)) else _first_existing(_DEFAULT_UI_CANDIDATES)
        self.ui_size = max(11.0, min(32.0, float(ui_size)))
        self.mono_path = mono_path if (mono_path and os.path.isfile(mono_path)) else _first_existing(_DEFAULT_MONO_CANDIDATES)
        self.mono_size = max(11.0, min(32.0, float(mono_size)))

        self.ui_font = None
        self.mono_font = None
        self._ui_variants: dict[str, tuple[float, float | None]] = {}
        self._ui_variant_fonts: dict[str, tuple[object, float]] = {}
        self._pending_reload = False

        # Modal state
        self.modal_open = False
        self._catalog: list[FontEntry] = []
        self._search_ui = ""
        self._search_mono = ""
        self._mono_only = True
        self._draft_ui_path = self.ui_path
        self._draft_ui_size = self.ui_size
        self._draft_mono_path = self.mono_path
        self._draft_mono_size = self.mono_size
        self._file_dialog = None
        self._file_dialog_target = ""
        self._scroll_ui_to_selected = False
        self._scroll_mono_to_selected = False

    def _build_font_chain(self, primary_path: str, size_px: float):
        io = imgui.get_io()
        cjk_fb = _first_existing(_CJK_FALLBACK_CANDIDATES)
        sym_fb = _first_existing(_SYMBOL_FALLBACK_CANDIDATES)

        base_path = primary_path if (primary_path and os.path.isfile(primary_path)) else cjk_fb
        if not base_path:
            return io.fonts.add_font_default()

        cfg_main = imgui.ImFontConfig()
        cfg_main.merge_mode = False
        font = io.fonts.add_font_from_file_ttf(base_path, size_px, cfg_main)

        norm_base = os.path.normcase(os.path.abspath(base_path))
        if cjk_fb and os.path.normcase(os.path.abspath(cjk_fb)) != norm_base:
            cfg_cjk = imgui.ImFontConfig()
            cfg_cjk.merge_mode = True
            io.fonts.add_font_from_file_ttf(cjk_fb, size_px, cfg_cjk)

        if sym_fb and os.path.normcase(os.path.abspath(sym_fb)) != norm_base:
            cfg_sym = imgui.ImFontConfig()
            cfg_sym.merge_mode = True
            io.fonts.add_font_from_file_ttf(sym_fb, size_px, cfg_sym)

        return font

    def register_ui_variant(
        self,
        name: str,
        delta_px: float = 0.0,
        size_px: float | None = None,
    ) -> None:
        """Register a natively-baked UI font variant (e.g. for large inputs or headers).

        Avoids ImGui 1.93 dynamic ``ImFontBaked`` glyph-size mismatches on merged CJK/Nerd
        fonts when scaling ``ui_font`` at runtime. All registered variants are automatically
        rebuilt whenever ``load_fonts()`` runs (including live font reloads).
        """
        key = str(name).strip()
        if not key:
            raise ValueError("Font variant name must be non-empty.")
        self._ui_variants[key] = (float(delta_px), float(size_px) if size_px is not None else None)
        if self.ui_font is not None:
            self.request_reload()

    def _resolve_variant_size(self, name: str) -> float:
        spec = self._ui_variants.get(name)
        if spec is None:
            return float(self.ui_size)
        delta_px, fixed_sz = spec
        raw = fixed_sz if fixed_sz is not None else (self.ui_size + delta_px)
        return max(11.0, min(64.0, float(raw)))

    def get_ui_variant(self, name: str) -> tuple[object | None, float]:
        """Return ``(font, size_px)`` for a registered UI variant (falls back to ``ui_font``)."""
        cached = self._ui_variant_fonts.get(name)
        if cached is not None:
            return cached
        return self.ui_font, self._resolve_variant_size(name)

    @contextmanager
    def use_ui_variant(self, name: str):
        """Context manager pushing a natively-baked UI font variant registered via ``register_ui_variant``."""
        font, size = self.get_ui_variant(name)
        if font is not None:
            imgui.push_font(font, float(size))
        try:
            yield
        finally:
            if font is not None:
                imgui.pop_font()

    def load_fonts(self) -> None:
        """Load or reload UI + Monospace + registered UI variant fonts."""
        io = imgui.get_io()
        self.ui_font = self._build_font_chain(self.ui_path, self.ui_size)
        self.mono_font = self._build_font_chain(self.mono_path or self.ui_path, self.mono_size)
        self._ui_variant_fonts.clear()
        for v_name in self._ui_variants:
            v_sz = self._resolve_variant_size(v_name)
            v_font = self._build_font_chain(self.ui_path, v_sz)
            self._ui_variant_fonts[v_name] = (v_font, v_sz)
        if self.ui_font is not None:
            io.font_default = self.ui_font
        style = imgui.get_style()
        if hasattr(style, "font_size_base"):
            style.font_size_base = float(self.ui_size)

    @contextmanager
    def use_mono(self, size: float | None = None):
        """Context manager pushing the monospace font (ImGui 1.93 two-arg push_font)."""
        if self.mono_font is not None:
            imgui.push_font(self.mono_font, float(size if size is not None else self.mono_size))
        try:
            yield
        finally:
            if self.mono_font is not None:
                imgui.pop_font()

    @contextmanager
    def use_ui(self, size: float | None = None):
        """Context manager pushing the UI font at an optional override size."""
        if self.ui_font is not None:
            imgui.push_font(self.ui_font, float(size if size is not None else self.ui_size))
        try:
            yield
        finally:
            if self.ui_font is not None:
                imgui.pop_font()

    def push_mono(self, size: float | None = None) -> bool:
        """Push monospace font directly (pair with ``pop_mono()``)."""
        if self.mono_font is not None:
            imgui.push_font(self.mono_font, float(size if size is not None else self.mono_size))
            return True
        return False

    def pop_mono(self) -> None:
        """Pop the monospace font previously pushed via ``push_mono()``."""
        if self.mono_font is not None:
            imgui.pop_font()

    @property
    def ui_font_size(self) -> float:
        """Current UI font size in pixels."""
        return self.ui_size

    @property
    def mono_font_size(self) -> float:
        """Current monospace font size in pixels."""
        return self.mono_size

    def system_fonts(self) -> list[FontEntry]:
        """Return the cached list of discovered Windows system fonts."""
        if not self._catalog:
            self._catalog = discover_windows_fonts()
        return self._catalog

    def refresh_system_fonts(self) -> list[FontEntry]:
        """Re-scan Windows font directories and refresh the font catalog."""
        self._catalog = discover_windows_fonts()
        return self._catalog

    def request_update(self, ui_path: str, ui_size: float, mono_path: str, mono_size: float) -> None:
        """Update UI/monospace font paths and sizes and schedule a live reload on the next frame."""
        self.ui_path = ui_path if (ui_path and os.path.isfile(ui_path)) else _first_existing(_DEFAULT_UI_CANDIDATES)
        self.ui_size = max(11.0, min(32.0, float(ui_size)))
        self.mono_path = mono_path if (mono_path and os.path.isfile(mono_path)) else _first_existing(_DEFAULT_MONO_CANDIDATES)
        self.mono_size = max(11.0, min(32.0, float(mono_size)))
        self.request_reload()

    def request_reload(self) -> None:
        """Schedule a deferred font atlas reload to run in ``pre_new_frame``."""
        self._pending_reload = True

    def process_pending_reload(self) -> bool:
        """Execute deferred font reload in pre_new_frame before NewFrame()."""
        if not self._pending_reload:
            return False
        self._pending_reload = False
        self.load_fonts()
        return True

    def open_modal(self) -> None:
        """Open the built-in Font Settings modal dialog."""
        if not self._catalog:
            self._catalog = discover_windows_fonts()
        self._draft_ui_path = self.ui_path
        self._draft_ui_size = self.ui_size
        self._draft_mono_path = self.mono_path
        self._draft_mono_size = self.mono_size
        self._scroll_ui_to_selected = True
        self._scroll_mono_to_selected = True
        self.modal_open = True

    def _font_display_name(self, path: str, *, lang: str | None = None) -> str:
        if not path:
            tr = _FONT_I18N.get(current_lang(lang), _FONT_I18N["zh"])
            return tr["sys_default"]
        norm = os.path.normcase(os.path.abspath(path))
        for fe in self._catalog:
            if os.path.normcase(os.path.abspath(fe.path)) == norm:
                return fe.name
        return os.path.basename(path) or path

    def is_dialog_active(self) -> bool:
        """Return ``True`` while a font file browser dialog is open (kept for compatibility)."""
        return False

    def poll_dialog(self) -> None:
        """No-op kept for backward compatibility (font browsing now uses ``current_dialogs()``)."""
        return None

    def _open_font_file_dialog(self, target: str, title: str, *, lang: str | None = None) -> None:
        dlg = current_dialogs()
        if dlg is None:
            return
        tr = _FONT_I18N.get(current_lang(lang), _FONT_I18N["zh"])
        start_dir = r"C:\Windows\Fonts" if sys.platform == "win32" else "/usr/share/fonts"
        if not os.path.isdir(start_dir):
            start_dir = ""

        def _on_picked(chosen: str) -> None:
            if chosen and os.path.isfile(chosen):
                if target == "ui":
                    self._draft_ui_path = chosen
                    self._scroll_ui_to_selected = True
                elif target == "mono":
                    self._draft_mono_path = chosen
                    self._scroll_mono_to_selected = True

        dlg.open_file(title, start_dir, [tr["filter_fonts"], "*.ttf *.ttc *.otf"], _on_picked)

    def render_modal(self, on_applied: Callable[[], None] | None = None, *, lang: str | None = None) -> None:
        """Render the built-in Font Settings modal dialog when open."""
        lc = current_lang(lang)
        tr = _FONT_I18N.get(lc, _FONT_I18N["zh"])
        popup_id = f"{tr['title']}###imgui_kit_font_modal"
        if self.modal_open:
            imgui.open_popup(popup_id)
            self.modal_open = False

        vp = imgui.get_main_viewport()
        imgui.set_next_window_pos(
            imgui.ImVec2(vp.work_pos.x + vp.work_size.x * 0.5, vp.work_pos.y + vp.work_size.y * 0.5),
            imgui.Cond_.appearing,
            imgui.ImVec2(0.5, 0.5),
        )
        imgui.set_next_window_size(imgui.ImVec2(700, 520), imgui.Cond_.appearing)
        opened, _ = imgui.begin_popup_modal(
            popup_id,
            True,
            imgui.WindowFlags_.no_scrollbar | imgui.WindowFlags_.no_scroll_with_mouse,
        )
        if not opened:
            return

        imgui.text_wrapped(tr["desc"])
        imgui.spacing()

        th = current_theme()
        avail = imgui.get_content_region_avail()
        col_w = (avail.x - 10.0) * 0.5
        col_h = max(210.0, avail.y - 106.0)

        def _render_selected_badge(path: str) -> None:
            name = self._font_display_name(path, lang=lc)
            imgui.text_colored(th.text_muted, tr["current"])
            imgui.same_line(0.0, 6.0)
            max_w = max(80.0, imgui.get_content_region_avail().x - 4.0)
            imgui.text_colored(th.accent, trim_label(name, max_w))
            if path:
                tooltip(f"{name}\n{path}")

        def _render_font_row(fe: FontEntry, selected: bool, uid: str) -> bool:
            dl = imgui.get_window_draw_list()
            p0 = imgui.get_cursor_screen_pos()
            row_h = max(22.0, imgui.get_text_line_height() + 6.0)
            row_w = max(60.0, imgui.get_content_region_avail().x)
            if selected:
                p1 = imgui.ImVec2(p0.x + row_w, p0.y + row_h)
                dl.add_rect_filled(p0, p1, u32(with_alpha(th.accent, 0.22 if th.is_dark else 0.14)), 4.0)
                dl.add_rect_filled(
                    imgui.ImVec2(p0.x, p0.y + 3.0),
                    imgui.ImVec2(p0.x + 3.0, p1.y - 3.0),
                    u32(th.accent),
                    1.5,
                )
            label = f"  ✓ {fe.name}##{uid}" if selected else f"  {fe.name}##{uid}"
            clicked = bool(imgui.selectable(label, selected, 0, imgui.ImVec2(0.0, row_h))[0])
            return clicked

        # Left: UI Font
        imgui.begin_child("##ui_font_col", imgui.ImVec2(col_w, col_h), imgui.ChildFlags_.borders,
                          imgui.WindowFlags_.no_scrollbar | imgui.WindowFlags_.no_scroll_with_mouse)
        imgui.text(tr["ui_hdr"])
        _render_selected_badge(self._draft_ui_path)
        imgui.align_text_to_frame_padding()
        imgui.text(tr["size"])
        imgui.same_line()
        _, new_ui_sz = int_stepper("##ui_sz", int(round(self._draft_ui_size)), 11, 32, step=1, fast_step=2, width=130.0)
        self._draft_ui_size = float(new_ui_sz)
        imgui.same_line()
        imgui.text_disabled("px (11-32)")
        imgui.set_next_item_width(-78)
        _, self._search_ui = imgui.input_text_with_hint("##search_ui", tr["search_ui"], self._search_ui)
        imgui.same_line()
        if imgui.button(f"{tr['browse']}##ui_br", imgui.ImVec2(70, 0)):
            self._open_font_file_dialog("ui", tr["pick_ui"], lang=lc)
        imgui.begin_child("##ui_list", imgui.ImVec2(0, 0), imgui.ChildFlags_.none)
        q_ui = self._search_ui.strip().lower()
        for fe in self._catalog:
            if q_ui and q_ui not in fe.name.lower():
                continue
            selected = bool(self._draft_ui_path) and os.path.normcase(fe.path) == os.path.normcase(self._draft_ui_path)
            if _render_font_row(fe, selected, f"u_{fe.path}"):
                self._draft_ui_path = fe.path
            if selected and self._scroll_ui_to_selected:
                imgui.set_scroll_here_y(0.5)
                self._scroll_ui_to_selected = False
        imgui.end_child()
        imgui.end_child()

        imgui.same_line()

        # Right: Monospace Font
        imgui.begin_child("##mono_font_col", imgui.ImVec2(col_w, col_h), imgui.ChildFlags_.borders,
                          imgui.WindowFlags_.no_scrollbar | imgui.WindowFlags_.no_scroll_with_mouse)
        imgui.text(tr["mono_hdr"])
        _render_selected_badge(self._draft_mono_path)
        imgui.align_text_to_frame_padding()
        imgui.text(tr["size"])
        imgui.same_line()
        _, new_mono_sz = int_stepper("##mono_sz", int(round(self._draft_mono_size)), 11, 32, step=1, fast_step=2, width=130.0)
        self._draft_mono_size = float(new_mono_sz)
        imgui.same_line()
        imgui.text_disabled("px (11-32)")
        imgui.set_next_item_width(-164)
        _, self._search_mono = imgui.input_text_with_hint("##search_mono", tr["search_mono"], self._search_mono)
        imgui.same_line()
        _, self._mono_only = imgui.checkbox(tr["mono_only"], self._mono_only)
        imgui.same_line()
        if imgui.button(f"{tr['browse']}##mono_br", imgui.ImVec2(70, 0)):
            self._open_font_file_dialog("mono", tr["pick_mono"], lang=lc)
        imgui.begin_child("##mono_list", imgui.ImVec2(0, 0), imgui.ChildFlags_.none)
        q_m = self._search_mono.strip().lower()
        for fe in self._catalog:
            if self._mono_only and not fe.is_mono:
                continue
            if q_m and q_m not in fe.name.lower():
                continue
            selected = bool(self._draft_mono_path) and os.path.normcase(fe.path) == os.path.normcase(self._draft_mono_path)
            if _render_font_row(fe, selected, f"m_{fe.path}"):
                self._draft_mono_path = fe.path
            if selected and self._scroll_mono_to_selected:
                imgui.set_scroll_here_y(0.5)
                self._scroll_mono_to_selected = False
        imgui.end_child()
        imgui.end_child()

        # Live CJK + ASCII alignment preview strip
        imgui.spacing()
        prev_h = max(50.0, imgui.get_text_line_height() * 2.0 + 18.0)
        imgui.begin_child("##font_prev", imgui.ImVec2(0, prev_h), imgui.ChildFlags_.borders,
                          imgui.WindowFlags_.no_scrollbar | imgui.WindowFlags_.no_scroll_with_mouse)
        imgui.text(tr["preview_ui"])
        with self.use_mono():
            imgui.text(tr["preview_mono"])
        imgui.end_child()

        imgui.spacing()
        if imgui.button(f"{tr['apply']}##font_apply", imgui.ImVec2(150, 0)):
            self.ui_path = self._draft_ui_path
            self.ui_size = max(11.0, min(32.0, float(self._draft_ui_size)))
            self.mono_path = self._draft_mono_path
            self.mono_size = max(11.0, min(32.0, float(self._draft_mono_size)))
            self.request_reload()
            if on_applied:
                on_applied()
            imgui.close_current_popup()
        imgui.same_line()
        if imgui.button(f"{tr['reset']}##font_reset", imgui.ImVec2(108, 0)):
            self._draft_ui_path = _first_existing(_DEFAULT_UI_CANDIDATES)
            self._draft_ui_size = 16.0
            self._draft_mono_path = _first_existing(_DEFAULT_MONO_CANDIDATES)
            self._draft_mono_size = 15.0
            self._scroll_ui_to_selected = True
            self._scroll_mono_to_selected = True
        imgui.same_line()
        if imgui.button(f"{tr['close']}##font_close", imgui.ImVec2(84, 0)):
            imgui.close_current_popup()

        dlg = current_dialogs()
        if dlg is not None and dlg.is_active():
            dlg.render()

        imgui.end_popup()
