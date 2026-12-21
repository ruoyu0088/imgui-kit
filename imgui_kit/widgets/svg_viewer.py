"""Interactive 2K SvgViewer widget backed by InteractiveImageCanvas and lazy resvg_py."""

from __future__ import annotations

import io
import os
import re
from typing import Any

from imgui_bundle import ImVec2, imgui

from ..theme import ThemePalette, success_button
from .base import TextOrFn, current_dialogs, current_lang, current_theme, resolve_text
from .helpers import copy_text
from .image_canvas import InteractiveImageCanvas

_SVG_I18N: dict[str, dict[str, str]] = {
    "zh": {
        "placeholder": "暂无有效 SVG 矢量预览",
        "title": "大图查看 SVG",
        "save_svg": "保存 SVG",
        "save_png": "导出高清 PNG",
        "copy_src": "复制源码",
        "bg_white": "底色: 白底",
        "bg_check": "底色: 透明格",
        "view_src": "查看 SVG 矢量源码",
        "hint": "滚轮缩放 | 左键平移 | 大图查看",
        "dlg_svg": "保存 SVG 矢量图",
        "dlg_png": "导出 2048px 高清 PNG",
        "blank_warn": "SVG 画布为空白（未检测到可见图形）",
        "no_resvg": "缺少 resvg-py，请安装: pip install resvg-py",
    },
    "en": {
        "placeholder": "No SVG preview",
        "title": "SVG Viewer",
        "save_svg": "Save SVG",
        "save_png": "Export HD PNG",
        "copy_src": "Copy Source",
        "bg_white": "BG: White",
        "bg_check": "BG: Checker",
        "view_src": "View SVG Source",
        "hint": "Wheel: Zoom | Left drag: Pan | Pop Out",
        "dlg_svg": "Save SVG Vector",
        "dlg_png": "Export 2048px HD PNG",
        "blank_warn": "SVG canvas is blank (no visible shapes)",
        "no_resvg": "resvg-py not installed (pip install resvg-py)",
    },
    "ja": {
        "placeholder": "SVG プレビューなし",
        "title": "SVG ビューア",
        "save_svg": "SVG 保存",
        "save_png": "高解像度 PNG 出力",
        "copy_src": "ソースコピー",
        "bg_white": "背景: 白",
        "bg_check": "背景: 市松",
        "view_src": "SVG ソースを表示",
        "hint": "ホイール: ズーム | 左ドラッグ: 移動",
        "dlg_svg": "SVG を保存",
        "dlg_png": "2048px PNG を出力",
        "blank_warn": "SVG キャンバスが空白です",
        "no_resvg": "resvg-py が未インストールです (pip install resvg-py)",
    },
}


def _tr(lang: str, key: str) -> str:
    return _SVG_I18N.get(lang, _SVG_I18N["en"]).get(key, _SVG_I18N["en"][key])


def repair_svg_xml(svg_str: str) -> str:
    """Best-effort repair for truncated SVG markup so valid prefix paths can still render."""
    s = (svg_str or "").strip()
    if "<svg" not in s:
        return s
    s = s[s.index("<svg"):]
    if s.endswith("</svg>"):
        before = s[:-6].rstrip()
        if before.count('"') % 2 == 1 or before.rfind("<") > before.rfind(">"):
            s = before
        else:
            s = s[: s.rindex("</svg>") + 6]

    last_lt = s.rfind("<")
    last_gt = s.rfind(">")
    if last_lt > last_gt:
        tail_tag = s[last_lt:]
        if tail_tag.startswith("<path") and 'd="' in tail_tag:
            cleaned_tail = re.sub(r"[a-zA-Z][^a-zA-Z]*$", "", tail_tag).rstrip(" ,-")
            if cleaned_tail.count('"') % 2 == 1:
                cleaned_tail += '"'
            s = s[:last_lt] + cleaned_tail + "/>"
        else:
            s = s[:last_lt]

    stack: list[str] = []
    for m in re.finditer(r"<(/?)([a-zA-Z][\w:-]*)([^>]*?)(/?)>", s):
        is_close, tag, _attrs, is_self = m.group(1) == "/", m.group(2), m.group(3), m.group(4) == "/"
        if is_self:
            continue
        if is_close:
            if tag in stack:
                while stack:
                    if stack.pop() == tag:
                        break
        else:
            stack.append(tag)
    while stack:
        s += f"</{stack.pop()}>"
    return s


def _checkerboard_rgb(w: int, h: int, cell: int = 24) -> Any:
    import numpy as np

    yy, xx = np.indices((h, w))
    pat = (((yy // cell) + (xx // cell)) & 1).astype(np.uint8)
    gray = np.where(pat == 0, 228, 198).astype(np.uint8)
    return np.stack([gray, gray, gray], axis=-1)


class SvgViewer:
    """Interactive 2K SVG viewer with zoom/pan/popout, white/checkerboard BG toggle, and SVG/PNG export.

    Uses ``resvg_py`` lazily for high-DPI rasterization (falls back gracefully with a clear notice if absent).
    """

    def __init__(
        self,
        id: str,
        *,
        label: TextOrFn = "",
        height: float = 340.0,
        render_size: int = 2048,
        show_source_toggle: bool = True,
    ) -> None:
        self.id = id
        self.label = label
        self.height = float(height)
        self.render_size = max(128, int(render_size))
        self.show_source_toggle = bool(show_source_toggle)

        self._svg: str = ""
        self._status: str = ""
        self._render_err: str = ""
        self._white_bg: bool = True
        self._rgba_raw: Any = None
        self._canvas = InteractiveImageCanvas(f"{id}_svg_canvas")

    @property
    def svg(self) -> str:
        return self._svg

    @property
    def has_svg(self) -> bool:
        return bool(self._svg.strip())

    def set_svg(self, svg_text: str) -> None:
        """Load SVG markup and rasterize a crisp preview."""
        self._svg = "" if svg_text is None else str(svg_text)
        self._status = f"{len(self._svg):,} chars" if self.has_svg else ""
        self._rerender(size=self.render_size)
        self._canvas.reset_view()

    def set_file(self, path: str) -> None:
        """Load an ``.svg`` file from disk."""
        with open(path, "r", encoding="utf-8") as f:
            self.set_svg(f.read())

    def clear(self) -> None:
        self._svg = ""
        self._status = ""
        self._render_err = ""
        self._rgba_raw = None
        self._canvas.clear()

    def destroy(self) -> None:
        self._canvas.destroy()

    def _rerender(self, size: int) -> None:
        self._render_err = ""
        self._rgba_raw = None
        if not self.has_svg:
            self._canvas.clear()
            return
        try:
            import numpy as np
            import resvg_py
            from PIL import Image
        except ImportError:
            self._render_err = _tr(current_lang(), "no_resvg")
            self._canvas.clear()
            return

        try:
            try:
                png = resvg_py.svg_to_bytes(svg_string=self._svg, width=size, height=size, dpi=96.0)
            except Exception as first_err:
                repaired = repair_svg_xml(self._svg)
                try:
                    png = resvg_py.svg_to_bytes(svg_string=repaired, width=size, height=size, dpi=96.0)
                    self._render_err = f"Auto-repaired truncated SVG ({str(first_err)[:60]})"
                except Exception as second_err:
                    self._render_err = f"SVG render failed: {second_err}"
                    self._canvas.clear()
                    return
            im = Image.open(io.BytesIO(bytes(png))).convert("RGBA")
            self._rgba_raw = np.asarray(im, dtype=np.uint8)
            if not np.any(self._rgba_raw[:, :, 3] > 0) and not self._render_err:
                self._render_err = _tr(current_lang(), "blank_warn")
            self._update_canvas_bg()
        except Exception as exc:
            self._render_err = f"SVG render error: {exc}"
            self._canvas.clear()

    def _update_canvas_bg(self) -> None:
        if self._rgba_raw is None:
            self._canvas.clear()
            return
        import numpy as np

        h, w = self._rgba_raw.shape[:2]
        alpha = self._rgba_raw[:, :, 3:4].astype(np.float32) / 255.0
        fg = self._rgba_raw[:, :, :3].astype(np.float32)
        if self._white_bg:
            bg = np.full((h, w, 3), 255.0, dtype=np.float32)
        else:
            cell = max(16, min(48, max(h, w) // 40))
            bg = _checkerboard_rgb(w, h, cell=cell).astype(np.float32)
        comp = np.clip(fg * alpha + bg * (1.0 - alpha), 0, 255).astype(np.uint8)
        out = np.concatenate([comp, np.full((h, w, 1), 255, dtype=np.uint8)], axis=2)
        self._canvas.set_array(out)

    def save_svg(self, path: str) -> None:
        if not path or not self._svg:
            return
        if not path.lower().endswith(".svg"):
            path += ".svg"
        try:
            with open(path, "w", encoding="utf-8") as f:
                f.write(self._svg)
            self._status = f"Saved {os.path.basename(path)}"
        except Exception as exc:
            self._status = f"Save error: {exc}"

    def save_png(self, path: str, *, size: int = 2048) -> None:
        if not path or not self._svg:
            return
        if not path.lower().endswith(".png"):
            path += ".png"
        try:
            import resvg_py
            png = resvg_py.svg_to_bytes(svg_string=repair_svg_xml(self._svg), width=size, height=size, dpi=96.0)
            with open(path, "wb") as f:
                f.write(bytes(png))
            self._status = f"Saved {os.path.basename(path)}"
        except Exception as exc:
            self._status = f"PNG error: {exc}"

    def render(
        self,
        *,
        height: float | None = None,
        theme: ThemePalette | None = None,
        lang: str | None = None,
    ) -> None:
        th = current_theme(theme)
        lc = current_lang(lang)
        h = self.height if height is None else float(height)
        self._canvas.title = _tr(lc, "title")
        self._canvas.placeholder = _tr(lc, "placeholder")

        imgui.push_id(self.id)
        try:
            lbl = resolve_text(self.label)
            if lbl:
                imgui.text(lbl)
                if self._status:
                    imgui.same_line()
                    imgui.text_colored(th.text_muted, self._status)
            elif self._status:
                imgui.text_colored(th.text_muted, self._status)

            if self.has_svg:
                if lbl or self._status:
                    imgui.same_line()
                with success_button(th):
                    if imgui.small_button(_tr(lc, "save_svg")):
                        dialogs = current_dialogs()
                        if dialogs is not None:
                            dialogs.save_file(_tr(lc, "dlg_svg"), filters=["SVG", "*.svg"], callback=self.save_svg)
                imgui.same_line()
                if imgui.small_button(_tr(lc, "save_png")):
                    dialogs = current_dialogs()
                    if dialogs is not None:
                        dialogs.save_file(_tr(lc, "dlg_png"), filters=["PNG", "*.png"], callback=self.save_png)
                imgui.same_line()
                if imgui.small_button(_tr(lc, "copy_src")):
                    copy_text(self._svg)
                    self._status = "Copied"
                imgui.same_line()
                bg_lbl = _tr(lc, "bg_white") if self._white_bg else _tr(lc, "bg_check")
                if imgui.small_button(bg_lbl):
                    self._white_bg = not self._white_bg
                    self._update_canvas_bg()

            if self._render_err:
                imgui.text_colored(th.amber, f"! {self._render_err}")

            if self._rgba_raw is not None:
                self._canvas.render_toolbar(hint_text=_tr(lc, "hint"), theme=th, lang=lc)
                self._canvas.render_canvas(width=0.0, height=h, allow_left_pan=True, theme=th, lang=lc)
                self._canvas.render_popout_modal(allow_left_pan=True, theme=th, lang=lc)
            elif not self.has_svg:
                imgui.text_colored(th.text_muted, _tr(lc, "placeholder"))

            if self.show_source_toggle and self.has_svg and imgui.tree_node(_tr(lc, "view_src")):
                imgui.input_text_multiline(
                    "##svg_src",
                    self._svg,
                    ImVec2(-1.0, 160.0),
                    imgui.InputTextFlags_.read_only,
                )
                imgui.tree_pop()
        finally:
            imgui.pop_id()
