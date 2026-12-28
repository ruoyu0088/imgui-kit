"""Interactive zoom/pan image canvas with top-layer overlays, popout modal, and ImageCompareView."""

from __future__ import annotations

import time
from typing import Any, Callable

from imgui_bundle import ImVec2, imgui

from ..gl_texture import GLTexture
from ..testing import save_rgba_png
from ..theme import ThemePalette, accent_button, u32, with_alpha
from .base import TextOrFn, current_dialogs, current_lang, current_theme, resolve_text
from .helpers import center_next_modal, copy_image_to_clipboard, load_image_rgb, tooltip

_I18N: dict[str, dict[str, str]] = {
    "zh": {
        "placeholder": "暂无图像",
        "title": "图像大图查看",
        "zoom_out": "缩小",
        "zoom_in": "放大",
        "fit": "适应",
        "popout": "大图弹窗",
        "popout_tip": "弹出大尺寸窗口，方便缩放、平移与精确查看",
        "close": "关闭大图",
        "hint": "滚轮缩放 | 右键/中键拖动平移",
        "mode_single": "结果",
        "mode_side": "并排对比",
        "mode_swipe": "卷帘对比",
        "save_png": "保存 PNG",
        "save_title": "保存图像为 PNG",
        "copy_img": "复制图像",
        "copied": "已复制",
        "before": "原图",
        "after": "结果",
    },
    "en": {
        "placeholder": "No image",
        "title": "Image Viewer",
        "zoom_out": "Zoom Out",
        "zoom_in": "Zoom In",
        "fit": "Fit",
        "popout": "Pop Out",
        "popout_tip": "Open a large viewport modal for detailed inspection",
        "close": "Close",
        "hint": "Wheel: Zoom | Right/Middle drag: Pan",
        "mode_single": "Result",
        "mode_side": "Side-by-Side",
        "mode_swipe": "Split Swipe",
        "save_png": "Save PNG",
        "save_title": "Save Image as PNG",
        "copy_img": "Copy Image",
        "copied": "Copied",
        "before": "Before",
        "after": "After",
    },
    "ja": {
        "placeholder": "画像なし",
        "title": "画像拡大ビューア",
        "zoom_out": "縮小",
        "zoom_in": "拡大",
        "fit": "フィット",
        "popout": "拡大ポップアップ",
        "popout_tip": "大きなウィンドウでズーム・パン表示します",
        "close": "閉じる",
        "hint": "ホイール: ズーム | 右/中ドラッグ: 移動",
        "mode_single": "結果",
        "mode_side": "並べて比較",
        "mode_swipe": "スワイプ比較",
        "save_png": "PNG 保存",
        "save_title": "PNG 画像として保存",
        "copy_img": "画像をコピー",
        "copied": "コピー済",
        "before": "元画像",
        "after": "結果",
    },
}


def _tr(lang: str, key: str) -> str:
    return _I18N.get(lang, _I18N["en"]).get(key, _I18N["en"][key])


def _ensure_rgba(arr: Any) -> Any:
    import numpy as np

    a = np.asarray(arr)
    if a.dtype != np.uint8:
        a = np.clip(a, 0, 255).astype(np.uint8)
    if a.ndim == 2:
        a = np.stack([a, a, a, np.full_like(a, 255)], axis=-1)
    elif a.ndim == 3 and a.shape[2] == 3:
        alpha = np.full((a.shape[0], a.shape[1], 1), 255, dtype=np.uint8)
        a = np.concatenate([a, alpha], axis=2)
    return np.ascontiguousarray(a, dtype=np.uint8)


class InteractiveImageCanvas:
    """Zoomable, pannable image canvas backed by :class:`GLTexture` with top-layer overlays and popout modal.

    - Supports cursor-anchored mouse-wheel zoom + ergonomic ``[-]``, ``[+]``, Fit, ``2x`` buttons.
    - Pan: left/middle/right drag in view mode; right/middle drag in annotation modes (``allow_left_pan=False``).
    - ``on_overlay(dl, ix, iy, dw, dh, hovered)`` runs INSIDE the child window AFTER ``add_image``,
      so boxes, keypoints, or crosshairs always appear cleanly on top.
    - Built-in popout modal (~88% viewport) shares the same GPU texture and overlay callback.
    """

    def __init__(
        self,
        id: str,
        *,
        title: TextOrFn = "",
        placeholder: TextOrFn = "",
        nearest: bool = False,
        padding: float = 8.0,
    ) -> None:
        self.id = id
        self.title = title
        self.placeholder = placeholder
        self.nearest = bool(nearest)
        self.padding = float(padding)
        self._tex: GLTexture | None = None
        self.zoom: float = 1.0
        self.pan_x: float = 0.0
        self.pan_y: float = 0.0
        self._norm_pan_x: float = 0.0
        self._norm_pan_y: float = 0.0
        self._sync_from_norm: bool = False
        self._last_fit_w: float = 0.0
        self._last_fit_h: float = 0.0
        self.view_changed: bool = False
        self._source_arr: Any = None
        self._source_rgba: tuple[bytes, int, int] | None = None
        self._source_path: str = ""
        self._copied_until: float = 0.0
        self._popout_open_req: bool = False
        self._panning: bool = False
        self._pan_start_mouse: tuple[float, float] = (0.0, 0.0)
        self._pan_start_offset: tuple[float, float] = (0.0, 0.0)

    def _ensure_tex(self) -> GLTexture:
        if self._tex is None:
            self._tex = GLTexture(nearest=self.nearest)
        return self._tex

    @property
    def has_image(self) -> bool:
        return bool(self._tex is not None and self._tex.tex_id and self._tex.width > 0 and self._tex.height > 0)

    @property
    def image_size(self) -> tuple[int, int]:
        if not self.has_image or self._tex is None:
            return 0, 0
        return int(self._tex.width), int(self._tex.height)

    def set_file(self, path: str) -> bool:
        ok = self._ensure_tex().update_from_file(path)
        if ok:
            self._source_path = str(path)
            self._source_arr = None
            self._source_rgba = None
        return ok

    def set_rgba(self, rgba_bytes: bytes, width: int, height: int) -> None:
        self._ensure_tex().update_from_rgba(rgba_bytes, width, height)
        self._source_rgba = (bytes(rgba_bytes), int(width), int(height))
        self._source_arr = None
        self._source_path = ""

    def set_array(self, rgba_arr: Any) -> bool:
        rgba = _ensure_rgba(rgba_arr)
        self._source_arr = rgba
        self._source_rgba = None
        self._source_path = ""
        return self._ensure_tex().update_from_array(rgba)

    def set_pil(self, pil_image: Any) -> None:
        self._source_arr = pil_image
        self._source_rgba = None
        self._source_path = ""
        self._ensure_tex().update_from_pil(pil_image)

    def clear(self) -> None:
        if self._tex is not None:
            self._tex.destroy()
            self._tex = None
        self._source_arr = None
        self._source_rgba = None
        self._source_path = ""
        self.reset_view()

    def destroy(self) -> None:
        self.clear()

    def reset_view(self) -> None:
        self.zoom = 1.0
        self.pan_x = 0.0
        self.pan_y = 0.0
        self._norm_pan_x = 0.0
        self._norm_pan_y = 0.0
        self._sync_from_norm = False

    def get_view_state(self) -> tuple[float, float, float]:
        """Return resolution-independent ``(zoom, norm_pan_x, norm_pan_y)``.

        ``zoom`` is relative to Fit (``1.0`` = fit image to canvas).
        ``norm_pan_x / norm_pan_y`` are normalized by the displayed image dimensions
        ``(fit_w * zoom, fit_h * zoom)`` so that the canvas center always maps to
        normalized image coordinate ``(0.5 - norm_pan_x, 0.5 - norm_pan_y)`` regardless
        of image pixel resolution or canvas size.
        """
        if self._sync_from_norm or self._last_fit_w <= 0.0 or self._last_fit_h <= 0.0:
            return float(self.zoom), float(self._norm_pan_x), float(self._norm_pan_y)
        dw = max(1e-6, self._last_fit_w * self.zoom)
        dh = max(1e-6, self._last_fit_h * self.zoom)
        return float(self.zoom), float(self.pan_x / dw), float(self.pan_y / dh)

    def set_view_state(self, zoom: float, norm_pan_x: float, norm_pan_y: float) -> None:
        """Apply a resolution-independent ``(zoom, norm_pan_x, norm_pan_y)`` without flagging ``view_changed``."""
        self.zoom = max(0.25, min(16.0, float(zoom)))
        self._norm_pan_x = float(norm_pan_x)
        self._norm_pan_y = float(norm_pan_y)
        if self._last_fit_w > 0.0 and self._last_fit_h > 0.0:
            self.pan_x = self._norm_pan_x * (self._last_fit_w * self.zoom)
            self.pan_y = self._norm_pan_y * (self._last_fit_h * self.zoom)
        self._sync_from_norm = True

    def consume_view_changed(self) -> bool:
        """Return whether user interaction modified the viewport this frame, and clear the flag."""
        changed = self.view_changed
        self.view_changed = False
        return changed

    def copy_to_clipboard(self) -> bool:
        """Copy the currently loaded image to the system clipboard."""
        if self._source_arr is not None:
            ok = copy_image_to_clipboard(self._source_arr)
        elif self._source_rgba is not None:
            try:
                from PIL import Image

                raw, w, h = self._source_rgba
                ok = copy_image_to_clipboard(Image.frombytes("RGBA", (w, h), raw))
            except Exception:
                ok = False
        elif self._source_path:
            ok = copy_image_to_clipboard(load_image_rgb(self._source_path))
        else:
            ok = False
        if ok:
            self._copied_until = time.monotonic() + 1.5
        return ok

    def open_popout(self) -> None:
        self._popout_open_req = True

    def _compute_image_rect(
        self,
        p0: ImVec2,
        avail: ImVec2,
    ) -> tuple[float, float, float, float, float]:
        iw, ih = float(self._tex.width), float(self._tex.height)  # type: ignore[union-attr]
        max_w = max(1.0, avail.x - self.padding * 2.0)
        max_h = max(1.0, avail.y - self.padding * 2.0)
        fit_scale = min(max_w / iw, max_h / ih)
        fit_w, fit_h = iw * fit_scale, ih * fit_scale
        eff_scale = fit_scale * self.zoom
        dw, dh = fit_w * self.zoom, fit_h * self.zoom

        size_changed = self._last_fit_w > 0.0 and (
            abs(fit_w - self._last_fit_w) > 0.5 or abs(fit_h - self._last_fit_h) > 0.5
        )
        if self._sync_from_norm or (size_changed and not self._panning):
            self.pan_x = self._norm_pan_x * dw
            self.pan_y = self._norm_pan_y * dh
            self._sync_from_norm = False
        else:
            self._norm_pan_x = self.pan_x / max(1e-6, dw)
            self._norm_pan_y = self.pan_y / max(1e-6, dh)

        self._last_fit_w = fit_w
        self._last_fit_h = fit_h
        ix = p0.x + (avail.x - dw) * 0.5 + self.pan_x
        iy = p0.y + (avail.y - dh) * 0.5 + self.pan_y
        return ix, iy, dw, dh, eff_scale

    def render_toolbar(
        self,
        *,
        show_popout_btn: bool = True,
        show_copy_btn: bool = False,
        on_copy: Callable[[], None] | None = None,
        hint_text: TextOrFn = "",
        extra_buttons: Callable[[], None] | None = None,
        theme: ThemePalette | None = None,
        lang: str | None = None,
    ) -> None:
        th = current_theme(theme)
        lc = current_lang(lang)
        imgui.push_id(f"tb_{self.id}")
        if self.has_image:
            if imgui.small_button("-##zout"):
                _, nx, ny = self.get_view_state()
                self.zoom = max(0.25, round(self.zoom / 1.25, 3))
                self.set_view_state(self.zoom, nx, ny)
                self.view_changed = True
            tooltip(_tr(lc, "zoom_out"))
            imgui.same_line(0.0, 3.0)
            imgui.text_colored(th.text_muted, f"{int(round(self.zoom * 100))}%")
            imgui.same_line(0.0, 3.0)
            if imgui.small_button("+##zin"):
                _, nx, ny = self.get_view_state()
                self.zoom = min(16.0, round(self.zoom * 1.25, 3))
                self.set_view_state(self.zoom, nx, ny)
                self.view_changed = True
            tooltip(_tr(lc, "zoom_in"))
            imgui.same_line(0.0, 6.0)
            if imgui.small_button(_tr(lc, "fit")):
                self.reset_view()
                self.view_changed = True
            imgui.same_line(0.0, 4.0)
            if imgui.small_button("2x"):
                self.set_view_state(2.0, 0.0, 0.0)
                self.view_changed = True
            if show_popout_btn:
                imgui.same_line(0.0, 8.0)
                with accent_button(th):
                    if imgui.small_button(_tr(lc, "popout")):
                        self.open_popout()
                tooltip(_tr(lc, "popout_tip"))
            if show_copy_btn:
                imgui.same_line(0.0, 6.0)
                lbl = _tr(lc, "copied") if time.monotonic() < self._copied_until else _tr(lc, "copy_img")
                if imgui.small_button(f"{lbl}##copy_img"):
                    if on_copy is not None:
                        on_copy()
                        self._copied_until = time.monotonic() + 1.5
                    else:
                        self.copy_to_clipboard()
            if extra_buttons is not None:
                imgui.same_line(0.0, 8.0)
                extra_buttons()
            hint = resolve_text(hint_text)
            if hint:
                imgui.same_line(0.0, 8.0)
                imgui.text_colored(th.text_muted, hint)
        imgui.pop_id()

    def render_canvas(
        self,
        *,
        width: float = 0.0,
        height: float = 240.0,
        child_suffix: str = "",
        allow_left_pan: bool = True,
        on_overlay: Callable[[Any, float, float, float, float, bool], None] | None = None,
        theme: ThemePalette | None = None,
        lang: str | None = None,
    ) -> None:
        th = current_theme(theme)
        lc = current_lang(lang)
        no_scroll = imgui.WindowFlags_.no_scrollbar | imgui.WindowFlags_.no_scroll_with_mouse
        imgui.push_style_color(imgui.Col_.child_bg, th.stats_bg)
        child_id = f"{self.id}{child_suffix}"
        if imgui.begin_child(child_id, ImVec2(width, height), imgui.ChildFlags_.borders, no_scroll):
            avail = imgui.get_content_region_avail()
            p0 = imgui.get_cursor_screen_pos()
            dl = imgui.get_window_draw_list()

            if self.has_image and self._tex is not None:
                imgui.invisible_button(
                    f"##hit_{child_id}",
                    ImVec2(max(1.0, avail.x), max(1.0, avail.y)),
                    imgui.ButtonFlags_.mouse_button_left
                    | imgui.ButtonFlags_.mouse_button_right
                    | imgui.ButtonFlags_.mouse_button_middle,
                )
                hovered = imgui.is_item_hovered()

                ix, iy, dw, dh, _eff = self._compute_image_rect(p0, avail)

                if hovered:
                    wheel = imgui.get_io().mouse_wheel
                    if abs(wheel) > 1e-4:
                        mp = imgui.get_mouse_pos()
                        nx = (mp.x - ix) / max(1.0, dw)
                        ny = (mp.y - iy) / max(1.0, dh)
                        factor = 1.18 if wheel > 0 else (1.0 / 1.18)
                        new_zoom = max(0.25, min(16.0, self.zoom * factor))
                        if new_zoom != self.zoom:
                            self.zoom = new_zoom
                            ix2, iy2, dw2, dh2, _ = self._compute_image_rect(p0, avail)
                            self.pan_x += mp.x - (ix2 + nx * dw2)
                            self.pan_y += mp.y - (iy2 + ny * dh2)
                            self._norm_pan_x = self.pan_x / max(1e-6, dw2)
                            self._norm_pan_y = self.pan_y / max(1e-6, dh2)
                            self.view_changed = True
                            ix, iy, dw, dh, _ = self._compute_image_rect(p0, avail)

                pan_btn_down = (
                    imgui.is_mouse_down(imgui.MouseButton_.middle)
                    or imgui.is_mouse_down(imgui.MouseButton_.right)
                    or (allow_left_pan and imgui.is_mouse_down(imgui.MouseButton_.left))
                )
                pan_btn_clicked = (
                    imgui.is_mouse_clicked(imgui.MouseButton_.middle)
                    or imgui.is_mouse_clicked(imgui.MouseButton_.right)
                    or (allow_left_pan and imgui.is_mouse_clicked(imgui.MouseButton_.left))
                )
                if hovered and pan_btn_clicked:
                    mp = imgui.get_mouse_pos()
                    self._panning = True
                    self._pan_start_mouse = (mp.x, mp.y)
                    self._pan_start_offset = (self.pan_x, self.pan_y)
                if self._panning:
                    if pan_btn_down:
                        mp = imgui.get_mouse_pos()
                        new_px = self._pan_start_offset[0] + (mp.x - self._pan_start_mouse[0])
                        new_py = self._pan_start_offset[1] + (mp.y - self._pan_start_mouse[1])
                        if new_px != self.pan_x or new_py != self.pan_y:
                            self.pan_x = new_px
                            self.pan_y = new_py
                            self._norm_pan_x = self.pan_x / max(1e-6, dw)
                            self._norm_pan_y = self.pan_y / max(1e-6, dh)
                            self.view_changed = True
                            ix, iy, dw, dh, _ = self._compute_image_rect(p0, avail)
                    else:
                        self._panning = False

                if hovered and imgui.is_mouse_double_clicked(imgui.MouseButton_.right):
                    self.reset_view()
                    self.view_changed = True
                    ix, iy, dw, dh, _ = self._compute_image_rect(p0, avail)

                dl.push_clip_rect(p0, ImVec2(p0.x + avail.x, p0.y + avail.y), True)
                dl.add_image(
                    imgui.ImTextureRef(self._tex.tex_id),
                    ImVec2(ix, iy),
                    ImVec2(ix + dw, iy + dh),
                )
                if on_overlay is not None:
                    on_overlay(dl, ix, iy, dw, dh, hovered)
                dl.pop_clip_rect()
            else:
                msg = resolve_text(self.placeholder) if self.placeholder else _tr(lc, "placeholder")
                tsz = imgui.calc_text_size(msg)
                tx = p0.x + max(0.0, (avail.x - tsz.x) * 0.5)
                ty = p0.y + max(0.0, (avail.y - tsz.y) * 0.5)
                dl.add_text(ImVec2(tx, ty), u32(th.text_muted), msg)
        imgui.end_child()
        imgui.pop_style_color()

    def render_popout_modal(
        self,
        *,
        allow_left_pan: bool = True,
        hint_text: TextOrFn = "",
        on_overlay: Callable[[Any, float, float, float, float, bool], None] | None = None,
        footer_fn: Callable[[], None] | None = None,
        theme: ThemePalette | None = None,
        lang: str | None = None,
    ) -> None:
        th = current_theme(theme)
        lc = current_lang(lang)
        title_str = resolve_text(self.title) if self.title else _tr(lc, "title")
        popup_id = f"{title_str}###pop_{self.id}"
        if self._popout_open_req:
            self._popout_open_req = False
            vp = imgui.get_main_viewport()
            w = max(720.0, vp.work_size.x * 0.88)
            h = max(540.0, vp.work_size.y * 0.88)
            center_next_modal((w, h))
            imgui.open_popup(popup_id)

        flags = imgui.WindowFlags_.no_collapse
        opened, keep = imgui.begin_popup_modal(popup_id, True, flags)
        if opened:
            if not keep:
                imgui.close_current_popup()
            else:
                iw, ih = self.image_size
                hint = resolve_text(hint_text) if hint_text else _tr(lc, "hint")
                self.render_toolbar(
                    show_popout_btn=False,
                    hint_text=f"{iw}x{ih}  |  {hint}",
                    theme=th,
                    lang=lc,
                )
                imgui.same_line()
                if imgui.small_button(_tr(lc, "close")):
                    imgui.close_current_popup()
                imgui.separator()

                footer_h = 56.0 if footer_fn is not None else 6.0
                avail_h = max(240.0, imgui.get_content_region_avail().y - footer_h)
                self.render_canvas(
                    width=0.0,
                    height=avail_h,
                    child_suffix="_popout",
                    allow_left_pan=allow_left_pan,
                    on_overlay=on_overlay,
                    theme=th,
                    lang=lc,
                )
                if footer_fn is not None:
                    imgui.spacing()
                    footer_fn()
            imgui.end_popup()

    def render(
        self,
        *,
        width: float = 0.0,
        height: float = 280.0,
        show_toolbar: bool = True,
        allow_left_pan: bool = True,
        on_overlay: Callable[[Any, float, float, float, float, bool], None] | None = None,
        theme: ThemePalette | None = None,
        lang: str | None = None,
    ) -> None:
        """Convenience one-call render (toolbar + canvas + popout modal)."""
        if show_toolbar:
            self.render_toolbar(theme=theme, lang=lang)
        self.render_canvas(
            width=width,
            height=height,
            allow_left_pan=allow_left_pan,
            on_overlay=on_overlay,
            theme=theme,
            lang=lang,
        )
        self.render_popout_modal(
            allow_left_pan=allow_left_pan,
            on_overlay=on_overlay,
            theme=theme,
            lang=lang,
        )


class ImageCompareView:
    """Before/after interactive image comparison widget supporting Result, Side-by-Side, and Split-Swipe modes.

    In Side-by-Side mode, renders ``before`` and ``after`` in two independent native-resolution
    :class:`InteractiveImageCanvas` viewports with bidirectional normalized viewport synchronization
    (accurate even when the two images differ in resolution, e.g. 2x/4x super-resolution).
    """

    def __init__(
        self,
        id: str,
        *,
        title: TextOrFn = "",
        placeholder: TextOrFn = "",
        height: float = 340.0,
        show_save_btn: bool = True,
        show_copy_btn: bool = True,
    ) -> None:
        self.id = id
        self.title = title
        self.height = float(height)
        self.show_save_btn = bool(show_save_btn)
        self.show_copy_btn = bool(show_copy_btn)
        self._before: Any = None
        self._after: Any = None
        self._mode: int = 2  # 0=result, 1=side-by-side, 2=swipe
        self._swipe_pos: float = 0.5
        self._dragging_swipe: bool = False
        self._popout_open_req: bool = False
        self._copied_until: float = 0.0
        self._canvas = InteractiveImageCanvas(f"{id}_cmp", title=title, placeholder=placeholder)
        self._canvas_before = InteractiveImageCanvas(f"{id}_before", title=title, placeholder=placeholder)
        self._canvas_after = InteractiveImageCanvas(f"{id}_after", title=title, placeholder=placeholder)

    def set_images(self, after_arr: Any, before_arr: Any = None) -> None:
        """Set result image (and optional ``before_arr`` for comparison)."""
        if after_arr is None:
            self.clear()
            return
        self._after = _ensure_rgba(after_arr)
        self._before = _ensure_rgba(before_arr) if before_arr is not None else None
        self._canvas_after.set_array(self._after)
        if self._before is not None:
            self._canvas_before.set_array(self._before)
        else:
            self._canvas_before.clear()
        self._rebuild_texture()
        self._canvas.reset_view()
        self._canvas_before.reset_view()
        self._canvas_after.reset_view()

    def clear(self) -> None:
        self._before = None
        self._after = None
        self._canvas.clear()
        self._canvas_before.clear()
        self._canvas_after.clear()

    def destroy(self) -> None:
        self._canvas.destroy()
        self._canvas_before.destroy()
        self._canvas_after.destroy()

    def open_popout(self) -> None:
        self._popout_open_req = True

    def _active_canvas(self) -> InteractiveImageCanvas:
        if self._before is not None and self._mode == 1:
            return self._canvas_after
        return self._canvas

    def _sync_all_views(self, state: tuple[float, float, float]) -> None:
        self._canvas.set_view_state(*state)
        self._canvas_before.set_view_state(*state)
        self._canvas_after.set_view_state(*state)

    def _rebuild_texture(self) -> None:
        if self._after is None:
            self._canvas.clear()
            return
        if self._before is None or self._mode == 0:
            self._canvas.set_array(self._after)
            return
        if self._mode == 1:
            # Side-by-side uses independent native-resolution _canvas_before / _canvas_after
            return

        import numpy as np
        from PIL import Image

        h, w = self._after.shape[:2]
        bef = self._before
        if bef.shape[:2] != (h, w):
            bef = np.asarray(Image.fromarray(bef, mode="RGBA").resize((w, h), Image.LANCZOS), dtype=np.uint8)

        split_x = max(1, min(w - 1, int(round(w * self._swipe_pos))))
        comp = self._after.copy()
        comp[:, :split_x] = bef[:, :split_x]
        comp[:, max(0, split_x - 1) : min(w, split_x + 2), :3] = (255, 200, 60)
        self._canvas.set_array(comp)

    def _draw_swipe_overlay(self, dl: Any, ox: float, oy: float, dw: float, dh: float, hovered: bool) -> None:
        if self._before is None or self._mode != 2:
            return
        th = current_theme()
        if hovered and imgui.is_mouse_clicked(imgui.MouseButton_.left):
            self._dragging_swipe = True
        if self._dragging_swipe:
            if imgui.is_mouse_down(imgui.MouseButton_.left):
                mp = imgui.get_mouse_pos()
                new_pos = max(0.02, min(0.98, (mp.x - ox) / max(1.0, dw)))
                if abs(new_pos - self._swipe_pos) > 0.002:
                    self._swipe_pos = new_pos
                    self._rebuild_texture()
            else:
                self._dragging_swipe = False
        sx = ox + dw * self._swipe_pos
        dl.add_line(ImVec2(sx, oy), ImVec2(sx, oy + dh), u32(th.amber), 2.0)
        dl.add_circle_filled(ImVec2(sx, oy + dh * 0.5), 6.0, u32(th.amber))

    @staticmethod
    def _draw_corner_badge(dl: Any, label: str, th: ThemePalette) -> None:
        if not label:
            return
        wp = imgui.get_window_pos()
        tsz = imgui.calc_text_size(label)
        bx0, by0 = wp.x + 8.0, wp.y + 8.0
        bx1, by1 = bx0 + tsz.x + 12.0, by0 + tsz.y + 6.0
        dl.add_rect_filled(ImVec2(bx0, by0), ImVec2(bx1, by1), u32(with_alpha(th.popup_bg, 0.82)), 4.0)
        dl.add_rect(ImVec2(bx0, by0), ImVec2(bx1, by1), u32(with_alpha(th.border, 0.7)), 4.0, 1.0)
        dl.add_text(ImVec2(bx0 + 6.0, by0 + 3.0), u32(th.text), label)

    def _render_shared_toolbar(
        self,
        *,
        in_popout: bool,
        th: ThemePalette,
        lc: str,
    ) -> None:
        active = self._active_canvas()
        if not active.has_image:
            return

        imgui.push_id("pop_tb" if in_popout else "main_tb")
        cur_z, cur_nx, cur_ny = active.get_view_state()
        if imgui.small_button("-##zout"):
            self._sync_all_views((max(0.25, round(cur_z / 1.25, 3)), cur_nx, cur_ny))
        tooltip(_tr(lc, "zoom_out"))
        imgui.same_line(0.0, 3.0)
        imgui.text_colored(th.text_muted, f"{int(round(cur_z * 100))}%")
        imgui.same_line(0.0, 3.0)
        if imgui.small_button("+##zin"):
            self._sync_all_views((min(16.0, round(cur_z * 1.25, 3)), cur_nx, cur_ny))
        tooltip(_tr(lc, "zoom_in"))
        imgui.same_line(0.0, 6.0)
        if imgui.small_button(_tr(lc, "fit")):
            self._sync_all_views((1.0, 0.0, 0.0))
        imgui.same_line(0.0, 4.0)
        if imgui.small_button("2x"):
            self._sync_all_views((2.0, 0.0, 0.0))

        if not in_popout:
            imgui.same_line(0.0, 8.0)
            with accent_button(th):
                if imgui.small_button(_tr(lc, "popout")):
                    self.open_popout()
            tooltip(_tr(lc, "popout_tip"))

        if self._before is not None:
            imgui.same_line(0.0, 8.0)
            for idx, k in enumerate(("mode_single", "mode_side", "mode_swipe")):
                if idx > 0:
                    imgui.same_line(0.0, 3.0)
                if imgui.radio_button(f"{_tr(lc, k)}##m{idx}", self._mode == idx):
                    if self._mode != idx:
                        saved_state = self._active_canvas().get_view_state()
                        self._mode = idx
                        self._rebuild_texture()
                        self._sync_all_views(saved_state)

        if self.show_copy_btn and self._after is not None:
            imgui.same_line(0.0, 8.0)
            copy_lbl = _tr(lc, "copied") if time.monotonic() < self._copied_until else _tr(lc, "copy_img")
            if imgui.small_button(f"{copy_lbl}##cmp_copy"):
                if copy_image_to_clipboard(self._after):
                    self._copied_until = time.monotonic() + 1.5

        if self.show_save_btn and self._after is not None:
            imgui.same_line(0.0, 6.0)
            if imgui.small_button(_tr(lc, "save_png")):
                dialogs = current_dialogs()
                if dialogs is not None:
                    dialogs.save_file(
                        _tr(lc, "save_title"),
                        filters=["PNG", "*.png"],
                        callback=lambda p: save_rgba_png(p if p.lower().endswith(".png") else p + ".png", self._after) if (p and self._after is not None) else None,
                    )

        if in_popout:
            imgui.same_line(0.0, 8.0)
            if imgui.small_button(_tr(lc, "close")):
                imgui.close_current_popup()

        imgui.pop_id()

    def _render_view_area(
        self,
        height: float,
        *,
        suffix: str,
        th: ThemePalette,
        lc: str,
    ) -> None:
        if self._before is not None and self._mode == 1:
            gap = 6.0
            avail_w = max(160.0, imgui.get_content_region_avail().x)
            half_w = max(80.0, (avail_w - gap) * 0.5)
            bw, bh = self._canvas_before.image_size
            aw, ah = self._canvas_after.image_size
            before_lbl = f"{_tr(lc, 'before')} ({bw}×{bh})"
            after_lbl = f"{_tr(lc, 'after')} ({aw}×{ah})"

            self._canvas_before.render_canvas(
                width=half_w,
                height=height,
                child_suffix=suffix,
                allow_left_pan=True,
                on_overlay=lambda dl, _ix, _iy, _dw, _dh, _hov: self._draw_corner_badge(dl, before_lbl, th),
                theme=th,
                lang=lc,
            )
            imgui.same_line(0.0, gap)
            self._canvas_after.render_canvas(
                width=half_w,
                height=height,
                child_suffix=suffix,
                allow_left_pan=True,
                on_overlay=lambda dl, _ix, _iy, _dw, _dh, _hov: self._draw_corner_badge(dl, after_lbl, th),
                theme=th,
                lang=lc,
            )

            before_changed = self._canvas_before.consume_view_changed()
            after_changed = self._canvas_after.consume_view_changed()
            if before_changed:
                st = self._canvas_before.get_view_state()
                self._canvas_after.set_view_state(*st)
                self._canvas.set_view_state(*st)
            elif after_changed:
                st = self._canvas_after.get_view_state()
                self._canvas_before.set_view_state(*st)
                self._canvas.set_view_state(*st)
        else:
            is_swipe = self._before is not None and self._mode == 2
            self._canvas.render_canvas(
                width=0.0,
                height=height,
                child_suffix=suffix,
                allow_left_pan=not is_swipe,
                on_overlay=self._draw_swipe_overlay if is_swipe else None,
                theme=th,
                lang=lc,
            )
            if self._canvas.consume_view_changed():
                st = self._canvas.get_view_state()
                self._canvas_before.set_view_state(*st)
                self._canvas_after.set_view_state(*st)

    def _render_popout_modal(self, *, th: ThemePalette, lc: str) -> None:
        title_str = resolve_text(self.title) if self.title else _tr(lc, "title")
        popup_id = f"{title_str}###pop_{self.id}"
        if self._popout_open_req:
            self._popout_open_req = False
            vp = imgui.get_main_viewport()
            w = max(760.0, vp.work_size.x * 0.88)
            h = max(560.0, vp.work_size.y * 0.88)
            center_next_modal((w, h))
            imgui.open_popup(popup_id)

        flags = imgui.WindowFlags_.no_collapse
        opened, keep = imgui.begin_popup_modal(popup_id, True, flags)
        if opened:
            if not keep:
                imgui.close_current_popup()
            else:
                self._render_shared_toolbar(in_popout=True, th=th, lc=lc)
                imgui.separator()
                avail_h = max(240.0, imgui.get_content_region_avail().y - 6.0)
                self._render_view_area(avail_h, suffix="_popout", th=th, lc=lc)
            imgui.end_popup()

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

        imgui.push_id(self.id)
        try:
            self._render_shared_toolbar(in_popout=False, th=th, lc=lc)
            self._render_view_area(h, suffix="", th=th, lc=lc)
            self._render_popout_modal(th=th, lc=lc)
        finally:
            imgui.pop_id()


def draw_pixel_magnifier(
    dl: imgui.ImDrawList,
    tex_id: int,
    image_rgb: Any,
    px: int,
    py: int,
    mouse_pos: ImVec2,
    *,
    zoom: int = 4,
    box_size: float = 128.0,
    selection_rect: tuple[int, int, int, int] | None = None,
    hint: str = "",
    theme: ThemePalette | None = None,
) -> str:
    """Draw a zoomed pixel magnifier + live ``#RRGGBB`` color picker overlay near ``mouse_pos``.

    Supports ``image_rgb`` as either a ``PIL.Image.Image`` or a ``(H, W, 3|4)`` uint8 array.
    Returns the sampled ``#RRGGBB`` hex color string (empty string if ``tex_id <= 0``).
    """
    if tex_id <= 0 or image_rgb is None:
        return ""
    th = current_theme(theme)

    if hasattr(image_rgb, "size") and hasattr(image_rgb, "getpixel"):
        w, h = int(image_rgb.size[0]), int(image_rgb.size[1])
        cx_i = max(0, min(w - 1, int(px)))
        cy_i = max(0, min(h - 1, int(py)))
        pix = image_rgb.getpixel((cx_i, cy_i))
        r_c, g_c, b_c = int(pix[0]), int(pix[1]), int(pix[2])
    else:
        h, w = int(image_rgb.shape[0]), int(image_rgb.shape[1])
        cx_i = max(0, min(w - 1, int(px)))
        cy_i = max(0, min(h - 1, int(py)))
        pix = image_rgb[cy_i, cx_i]
        r_c, g_c, b_c = int(pix[0]), int(pix[1]), int(pix[2])

    z = max(2, min(8, int(zoom)))
    bsz = max(64.0, float(box_size))
    half_src = (bsz / z) * 0.5

    u0 = max(0.0, (px - half_src) / max(1, w))
    v0 = max(0.0, (py - half_src) / max(1, h))
    u1 = min(1.0, (px + half_src) / max(1, w))
    v1 = min(1.0, (py + half_src) / max(1, h))

    vp = imgui.get_main_viewport()
    mx = mouse_pos.x + 22.0
    my = mouse_pos.y + 22.0
    info_h = 44.0
    if mx + bsz + 10.0 > vp.work_pos.x + vp.work_size.x:
        mx = mouse_pos.x - bsz - 22.0
    if my + bsz + info_h + 10.0 > vp.work_pos.y + vp.work_size.y:
        my = mouse_pos.y - bsz - info_h - 22.0

    p0 = ImVec2(mx, my)
    p1 = ImVec2(mx + bsz, my + bsz)
    p_bot = ImVec2(mx + bsz, my + bsz + info_h)

    dl.add_rect_filled(p0, p_bot, u32(th.popup_bg), 6.0)
    dl.add_image(imgui.ImTextureRef(tex_id), p0, p1, ImVec2(u0, v0), ImVec2(u1, v1))

    cx = mx + bsz * 0.5
    cy = my + bsz * 0.5
    dl.add_line(ImVec2(mx, cy), ImVec2(mx + bsz, cy), u32(with_alpha(th.accent, 0.8)), 1.0)
    dl.add_line(ImVec2(cx, my), ImVec2(cx, my + bsz), u32(with_alpha(th.accent, 0.8)), 1.0)
    dl.add_rect(p0, p_bot, u32(th.accent), 6.0, 1.5)

    hex_col = f"#{r_c:02X}{g_c:02X}{b_c:02X}"
    if selection_rect is not None:
        rw = abs(selection_rect[2] - selection_rect[0])
        rh = abs(selection_rect[3] - selection_rect[1])
        ln1 = f"{rw}×{rh} px  ({cx_i},{cy_i})"
    else:
        ln1 = f"({cx_i}, {cy_i})"
    ln2 = f"{hex_col}  {hint}" if hint else hex_col

    dl.add_text(ImVec2(mx + 6.0, my + bsz + 4.0), u32(th.text), ln1)
    sw_p0 = ImVec2(mx + 6.0, my + bsz + 24.0)
    sw_p1 = ImVec2(mx + 18.0, my + bsz + 36.0)
    dl.add_rect_filled(sw_p0, sw_p1, u32(imgui.ImVec4(r_c / 255.0, g_c / 255.0, b_c / 255.0, 1.0)), 2.5)
    dl.add_rect(sw_p0, sw_p1, u32(with_alpha(th.text, 0.4)), 2.5, 1.0)
    dl.add_text(ImVec2(mx + 23.0, my + bsz + 22.0), u32(th.teal), ln2)
    return hex_col
