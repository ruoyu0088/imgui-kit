"""Aspect-preserving ImagePreview canvas backed by zero-dependency GLTexture."""

from __future__ import annotations

from imgui_bundle import ImVec2, imgui

from ..gl_texture import GLTexture
from ..theme import ThemePalette, u32
from .base import TextOrFn, current_lang, current_theme, resolve_text

_IMG_I18N: dict[str, str] = {
    "zh": "暂无预览图像",
    "en": "No preview image",
    "ja": "プレビュー画像なし",
}


class ImagePreview:
    """Self-contained aspect-preserving image preview canvas with zero Pillow/PyOpenGL deps."""

    def __init__(
        self,
        id: str = "##img_preview",
        *,
        nearest: bool = False,
        placeholder: TextOrFn = "",
        padding: float = 8.0,
        bordered: bool = True,
    ) -> None:
        self.id = id
        self.nearest = bool(nearest)
        self.placeholder = placeholder
        self.padding = float(padding)
        self.bordered = bool(bordered)
        self._tex: GLTexture | None = None

    def _ensure_tex(self) -> GLTexture:
        if self._tex is None:
            self._tex = GLTexture(nearest=self.nearest)
        return self._tex

    @property
    def has_image(self) -> bool:
        """Return ``True`` if a valid texture is currently loaded."""
        return bool(self._tex is not None and self._tex.tex_id and self._tex.width > 0 and self._tex.height > 0)

    @property
    def image_size(self) -> tuple[int, int]:
        """Return ``(width, height)`` in pixels of the loaded image, or ``(0, 0)``."""
        if not self.has_image or self._tex is None:
            return 0, 0
        return int(self._tex.width), int(self._tex.height)

    def set_file(self, path: str) -> bool:
        """Load an image file (PNG/JPG/BMP) into the preview texture."""
        return self._ensure_tex().update_from_file(path)

    def set_rgba(self, rgba_bytes: bytes, width: int, height: int) -> None:
        """Upload raw 8-bit RGBA bytes into the preview texture."""
        self._ensure_tex().update_from_rgba(rgba_bytes, width, height)

    def set_array(self, rgba_arr) -> bool:
        """Upload a ``(H, W, 4)`` uint8 numpy RGBA array into the preview texture."""
        return self._ensure_tex().update_from_array(rgba_arr)

    def set_pil(self, pil_image) -> None:
        """Upload a PIL ``Image`` into the preview texture."""
        self._ensure_tex().update_from_pil(pil_image)

    def clear(self) -> None:
        """Clear the current preview image and release its GPU texture."""
        if self._tex is not None:
            self._tex.destroy()
            self._tex = None

    def destroy(self) -> None:
        """Release the underlying ``GLTexture`` (call in ``on_before_exit``)."""
        self.clear()

    def render(
        self,
        *,
        width: float = 0.0,
        height: float = 0.0,
        theme: ThemePalette | None = None,
        lang: str | None = None,
    ) -> None:
        """Render the aspect-preserving image canvas or empty-state placeholder."""
        th = current_theme(theme)
        lc = current_lang(lang)
        no_scroll = imgui.WindowFlags_.no_scrollbar | imgui.WindowFlags_.no_scroll_with_mouse
        cflags = imgui.ChildFlags_.borders if self.bordered else imgui.ChildFlags_.none

        imgui.push_style_color(imgui.Col_.child_bg, th.stats_bg)
        if imgui.begin_child(self.id, ImVec2(width, height), cflags, no_scroll):
            avail = imgui.get_content_region_avail()
            p0 = imgui.get_cursor_screen_pos()
            dl = imgui.get_window_draw_list()

            if self.has_image and self._tex is not None:
                iw, ih = float(self._tex.width), float(self._tex.height)
                max_w = max(1.0, avail.x - self.padding * 2.0)
                max_h = max(1.0, avail.y - self.padding * 2.0)
                scale = min(max_w / iw, max_h / ih)
                dw, dh = iw * scale, ih * scale
                ix = p0.x + (avail.x - dw) * 0.5
                iy = p0.y + (avail.y - dh) * 0.5
                dl.add_image(
                    imgui.ImTextureRef(self._tex.tex_id),
                    ImVec2(ix, iy),
                    ImVec2(ix + dw, iy + dh),
                )
            else:
                msg = resolve_text(self.placeholder) if self.placeholder else _IMG_I18N.get(lc, _IMG_I18N["zh"])
                tsz = imgui.calc_text_size(msg)
                tx = p0.x + max(0.0, (avail.x - tsz.x) * 0.5)
                ty = p0.y + max(0.0, (avail.y - tsz.y) * 0.5)
                dl.add_text(ImVec2(tx, ty), u32(th.text_muted), msg)
        imgui.end_child()
        imgui.pop_style_color()
