"""Real-time vector image annotation model, geometry helpers, PIL rasterizer, and ImGui canvas widget."""

from __future__ import annotations

import copy
from dataclasses import dataclass, field
import math
from pathlib import Path
from typing import Any, Callable, Literal

from imgui_bundle import ImVec2, ImVec4, imgui

from ..gl_texture import GLTexture
from ..signals import Signal
from ..theme import ThemePalette, u32, with_alpha
from .base import current_lang, current_theme
from .helpers import int_stepper
from .toolbar import icon_tool_button, toolbar_separator

AnnotationKind = Literal["rect", "ellipse", "arrow", "pen", "mosaic", "text"]
RGBA = tuple[int, int, int, int]

ANNOTATION_COLORS: tuple[tuple[str, RGBA], ...] = (
    ("红", (239, 68, 68, 255)),
    ("橙", (245, 158, 11, 255)),
    ("绿", (34, 197, 94, 255)),
    ("蓝", (59, 130, 246, 255)),
    ("白", (255, 255, 255, 255)),
    ("黑", (24, 24, 27, 255)),
)

_FONT_CANDIDATES: tuple[str, ...] = (
    "C:/Windows/Fonts/msyhbd.ttc",
    "C:/Windows/Fonts/msyh.ttc",
    "C:/Windows/Fonts/simhei.ttf",
    "C:/Windows/Fonts/segoeui.ttf",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
)
_FONT_CACHE: dict[int, Any] = {}


def _load_cjk_font(size: int) -> Any:
    from PIL import ImageFont

    sz = max(10, min(96, int(size)))
    cached = _FONT_CACHE.get(sz)
    if cached is not None:
        return cached
    for p in _FONT_CANDIDATES:
        if Path(p).exists():
            try:
                fnt = ImageFont.truetype(p, sz)
                _FONT_CACHE[sz] = fnt
                return fnt
            except Exception:
                continue
    fnt = ImageFont.load_default()
    _FONT_CACHE[sz] = fnt
    return fnt


@dataclass
class Annotation:
    """Single vector annotation stored in source-image pixel coordinates."""

    kind: AnnotationKind
    color: RGBA = (239, 68, 68, 255)
    thickness: int = 3
    rect: tuple[int, int, int, int] = (0, 0, 0, 0)
    points: list[tuple[int, int]] = field(default_factory=list)
    text: str = ""
    font_size: int = 24
    mosaic_size: int = 12


class AnnotationHistory:
    """Full state-snapshot Undo/Redo stack supporting add, move, resize, restyle, edit, delete, clear."""

    def __init__(self, max_snapshots: int = 80) -> None:
        self.items: list[Annotation] = []
        self._undo_stack: list[list[Annotation]] = []
        self._redo_stack: list[list[Annotation]] = []
        self._max_snapshots = max(10, int(max_snapshots))

    def snapshot(self) -> None:
        """Record current state onto the undo stack before mutating ``items``."""
        self._undo_stack.append(copy.deepcopy(self.items))
        if len(self._undo_stack) > self._max_snapshots:
            del self._undo_stack[0]
        self._redo_stack.clear()

    def push(self, item: Annotation) -> int:
        """Append a new annotation with an automatic undo snapshot; returns its index."""
        self.snapshot()
        self.items.append(item)
        return len(self.items) - 1

    def delete(self, idx: int) -> bool:
        """Delete annotation at ``idx`` with an undo snapshot."""
        if 0 <= idx < len(self.items):
            self.snapshot()
            del self.items[idx]
            return True
        return False

    def can_undo(self) -> bool:
        return bool(self._undo_stack)

    def can_redo(self) -> bool:
        return bool(self._redo_stack)

    def undo(self) -> bool:
        if not self._undo_stack:
            return False
        self._redo_stack.append(copy.deepcopy(self.items))
        self.items = self._undo_stack.pop()
        return True

    def redo(self) -> bool:
        if not self._redo_stack:
            return False
        self._undo_stack.append(copy.deepcopy(self.items))
        self.items = self._redo_stack.pop()
        return True

    def clear(self, *, record_undo: bool = True) -> None:
        if record_undo and self.items:
            self.snapshot()
        elif not record_undo:
            self._undo_stack.clear()
            self._redo_stack.clear()
        self.items = []


# ---------------------------------------------------------------------------
# Pure geometry, hit-testing, and transform helpers
# ---------------------------------------------------------------------------
def _norm_rect(r: tuple[int, int, int, int], w: int, h: int) -> tuple[int, int, int, int]:
    x1 = max(0, min(w, min(r[0], r[2])))
    y1 = max(0, min(h, min(r[1], r[3])))
    x2 = max(0, min(w, max(r[0], r[2])))
    y2 = max(0, min(h, max(r[1], r[3])))
    return (x1, y1, x2, y2)


def _point_to_seg_dist(px: float, py: float, x1: float, y1: float, x2: float, y2: float) -> float:
    dx = x2 - x1
    dy = y2 - y1
    l2 = dx * dx + dy * dy
    if l2 < 1e-6:
        return math.hypot(px - x1, py - y1)
    t = max(0.0, min(1.0, ((px - x1) * dx + (py - y1) * dy) / l2))
    return math.hypot(px - (x1 + t * dx), py - (y1 + t * dy))


def annotation_bbox(a: Annotation) -> tuple[int, int, int, int]:
    """Return axis-aligned bounding box ``(x1, y1, x2, y2)`` in image pixels."""
    if a.kind == "pen":
        if not a.points:
            return (0, 0, 0, 0)
        xs = [p[0] for p in a.points]
        ys = [p[1] for p in a.points]
        return (min(xs), min(ys), max(xs), max(ys))
    if a.kind == "text":
        tx, ty = a.rect[0], a.rect[1]
        lines = (a.text or "A").splitlines() or ["A"]
        max_w = 0.0
        for ln in lines:
            lw = sum(a.font_size * (1.02 if ord(ch) > 127 else 0.58) for ch in ln)
            if lw > max_w:
                max_w = lw
        tw = max(24, int(round(max_w + 8)))
        th = max(a.font_size + 4, int(round(len(lines) * (a.font_size * 1.25))))
        return (tx, ty, tx + tw, ty + th)
    x1, y1, x2, y2 = a.rect
    return (min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2))


def get_annotation_handles(a: Annotation) -> list[tuple[str, int, int]]:
    """Return interactive control handles ``[(handle_id, px, py), ...]`` for ``a``."""
    if a.kind == "arrow":
        x1, y1, x2, y2 = a.rect
        return [("start", x1, y1), ("end", x2, y2)]
    if a.kind in ("rect", "ellipse", "mosaic"):
        x1, y1, x2, y2 = annotation_bbox(a)
        mx = (x1 + x2) // 2
        my = (y1 + y2) // 2
        return [
            ("nw", x1, y1),
            ("n", mx, y1),
            ("ne", x2, y1),
            ("e", x2, my),
            ("se", x2, y2),
            ("s", mx, y2),
            ("sw", x1, y2),
            ("w", x1, my),
        ]
    return []


def hit_test_handle(a: Annotation, px: float, py: float, tol_px: float = 8.0) -> str | None:
    """Return ``handle_id`` if ``(px, py)`` is within ``tol_px`` of a control handle."""
    best_id: str | None = None
    best_d = tol_px
    for hid, hx, hy in get_annotation_handles(a):
        d = math.hypot(px - hx, py - hy)
        if d <= best_d:
            best_d = d
            best_id = hid
    return best_id


def hit_test_annotation(
    items: list[Annotation],
    px: float,
    py: float,
    *,
    tol_px: float = 8.0,
) -> int | None:
    """Return topmost annotation index hit by ``(px, py)`` (rect & ellipse use solid interior hit)."""
    for idx in range(len(items) - 1, -1, -1):
        a = items[idx]
        pad = max(tol_px, a.thickness * 0.6 + 4.0)
        if a.kind in ("rect", "mosaic", "text"):
            x1, y1, x2, y2 = annotation_bbox(a)
            if (x1 - pad) <= px <= (x2 + pad) and (y1 - pad) <= py <= (y2 + pad):
                return idx
        elif a.kind == "ellipse":
            x1, y1, x2, y2 = annotation_bbox(a)
            rx = max(1.0, (x2 - x1) * 0.5)
            ry = max(1.0, (y2 - y1) * 0.5)
            cx = (x1 + x2) * 0.5
            cy = (y1 + y2) * 0.5
            nx = (px - cx) / rx
            ny = (py - cy) / ry
            rad = math.hypot(nx, ny)
            tol_r = pad / max(1.0, min(rx, ry))
            if rad <= 1.0 + tol_r:
                return idx
        elif a.kind == "arrow":
            x1, y1, x2, y2 = a.rect
            if _point_to_seg_dist(px, py, x1, y1, x2, y2) <= pad + 3.0:
                return idx
        elif a.kind == "pen":
            pts = a.points
            if len(pts) == 1:
                if math.hypot(px - pts[0][0], py - pts[0][1]) <= pad:
                    return idx
            else:
                for p1, p2 in zip(pts, pts[1:]):
                    if _point_to_seg_dist(px, py, p1[0], p1[1], p2[0], p2[1]) <= pad:
                        return idx
    return None


def move_annotation(a: Annotation, dx: int, dy: int, img_w: int, img_h: int) -> None:
    """Translate ``a`` in-place by ``(dx, dy)`` pixels (clamped to image bounds)."""
    if a.kind == "pen":
        a.points = [
            (max(0, min(img_w - 1, p[0] + dx)), max(0, min(img_h - 1, p[1] + dy)))
            for p in a.points
        ]
    else:
        x1, y1, x2, y2 = a.rect
        a.rect = (
            max(0, min(img_w, x1 + dx)),
            max(0, min(img_h, y1 + dy)),
            max(0, min(img_w, x2 + dx)),
            max(0, min(img_h, y2 + dy)),
        )


def resize_annotation(
    a: Annotation,
    handle: str,
    px: int,
    py: int,
    img_w: int,
    img_h: int,
) -> None:
    """Update ``a``'s geometry in-place when dragging ``handle`` to ``(px, py)``."""
    cx = max(0, min(img_w, int(px)))
    cy = max(0, min(img_h, int(py)))
    if a.kind == "arrow":
        x1, y1, x2, y2 = a.rect
        if handle == "start":
            a.rect = (cx, cy, x2, y2)
        elif handle == "end":
            a.rect = (x1, y1, cx, cy)
        return
    if a.kind in ("rect", "ellipse", "mosaic"):
        x1, y1, x2, y2 = annotation_bbox(a)
        if "w" in handle:
            x1 = cx
        if "e" in handle:
            x2 = cx
        if "n" in handle:
            y1 = cy
        if "s" in handle:
            y2 = cy
        a.rect = (min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2))


def sample_mosaic_grid(
    base_img: Any,
    rect: tuple[int, int, int, int],
    block_size: int,
) -> list[tuple[int, int, int, int, tuple[int, int, int]]]:
    """Return pixelated mosaic cells ``[(x1, y1, x2, y2, (r, g, b)), ...]`` for live vector rendering."""
    from PIL import Image

    w, h = base_img.size
    x1, y1, x2, y2 = _norm_rect(rect, w, h)
    rw = x2 - x1
    rh = y2 - y1
    if rw < 2 or rh < 2:
        return []
    bs = max(4, min(48, int(block_size)))
    sw = max(1, rw // bs)
    sh = max(1, rh // bs)
    crop = base_img.crop((x1, y1, x2, y2)).convert("RGB")
    small = crop.resize((sw, sh), Image.Resampling.BOX)
    cells: list[tuple[int, int, int, int, tuple[int, int, int]]] = []
    cell_w = rw / sw
    cell_h = rh / sh
    px_data = small.load()
    if px_data is None:
        return cells
    for gy in range(sh):
        cy1 = int(round(y1 + gy * cell_h))
        cy2 = int(round(y1 + (gy + 1) * cell_h))
        for gx in range(sw):
            cx1 = int(round(x1 + gx * cell_w))
            cx2 = int(round(x1 + (gx + 1) * cell_w))
            r, g, b = px_data[gx, gy]
            cells.append((cx1, cy1, cx2, cy2, (int(r), int(g), int(b))))
    return cells


# ---------------------------------------------------------------------------
# Final PIL Compositing (called ONLY at export time)
# ---------------------------------------------------------------------------
def _draw_arrow_pil(
    draw: Any,
    x1: int,
    y1: int,
    x2: int,
    y2: int,
    color: RGBA,
    thickness: int,
) -> None:
    dx = x2 - x1
    dy = y2 - y1
    dist = math.hypot(dx, dy)
    if dist < 2.0:
        return
    head_len = max(12.0, min(dist * 0.45, thickness * 4.5 + 8.0))
    head_half_w = head_len * 0.48
    ang = math.atan2(dy, dx)
    ux = math.cos(ang)
    uy = math.sin(ang)
    sx2 = x2 - ux * (head_len * 0.72)
    sy2 = y2 - uy * (head_len * 0.72)
    draw.line([(x1, y1), (sx2, sy2)], fill=color, width=max(1, thickness))

    bx = x2 - ux * head_len
    by = y2 - uy * head_len
    px = -uy * head_half_w
    py = ux * head_half_w
    draw.polygon([(float(x2), float(y2)), (bx + px, by + py), (bx - px, by - py)], fill=color)


def _apply_mosaic_pil(canvas: Any, rect: tuple[int, int, int, int], block_size: int) -> None:
    from PIL import Image

    w, h = canvas.size
    x1, y1, x2, y2 = _norm_rect(rect, w, h)
    rw = x2 - x1
    rh = y2 - y1
    if rw < 2 or rh < 2:
        return
    bs = max(4, min(48, int(block_size)))
    crop = canvas.crop((x1, y1, x2, y2))
    sw = max(1, rw // bs)
    sh = max(1, rh // bs)
    small = crop.resize((sw, sh), Image.Resampling.BOX)
    pixelated = small.resize((rw, rh), Image.Resampling.NEAREST)
    canvas.paste(pixelated, (x1, y1))


def render_annotations_pil(base_img: Any, annotations: list[Annotation]) -> Any:
    """Burn all vector annotations onto a copy of ``base_img`` at export time (high-DPI PIL)."""
    from PIL import ImageDraw

    canvas = base_img.convert("RGBA")
    if not annotations:
        return canvas.convert("RGB")

    w, h = canvas.size
    draw = ImageDraw.Draw(canvas, "RGBA")

    for a in annotations:
        col = a.color
        th = max(1, int(a.thickness))
        if a.kind == "mosaic":
            _apply_mosaic_pil(canvas, a.rect, a.mosaic_size)
            draw = ImageDraw.Draw(canvas, "RGBA")
        elif a.kind == "rect":
            x1, y1, x2, y2 = _norm_rect(a.rect, w, h)
            if x2 > x1 and y2 > y1:
                draw.rectangle([x1, y1, x2, y2], outline=col, width=th)
        elif a.kind == "ellipse":
            x1, y1, x2, y2 = _norm_rect(a.rect, w, h)
            if x2 > x1 and y2 > y1:
                draw.ellipse([x1, y1, x2, y2], outline=col, width=th)
        elif a.kind == "arrow":
            x1, y1, x2, y2 = a.rect
            _draw_arrow_pil(draw, x1, y1, x2, y2, col, th)
        elif a.kind == "pen":
            pts = a.points
            if len(pts) == 1:
                r = max(1, th // 2)
                px, py = pts[0]
                draw.ellipse([px - r, py - r, px + r, py + r], fill=col)
            elif len(pts) >= 2:
                draw.line(pts, fill=col, width=th, joint="curve")
                if th >= 3:
                    r = th // 2
                    for px, py in (pts[0], pts[-1]):
                        draw.ellipse([px - r, py - r, px + r, py + r], fill=col)
        elif a.kind == "text":
            txt = a.text.strip()
            if txt:
                fnt = _load_cjk_font(a.font_size)
                tx, ty = a.rect[0], a.rect[1]
                lum = 0.299 * col[0] + 0.587 * col[1] + 0.114 * col[2]
                shadow = (255, 255, 255, 220) if lum < 90 else (0, 0, 0, 210)
                for ox, oy in ((-1, -1), (1, -1), (-1, 1), (1, 1), (0, 2)):
                    draw.multiline_text((tx + ox, ty + oy), txt, font=fnt, fill=shadow, spacing=4)
                draw.multiline_text((tx, ty), txt, font=fnt, fill=col, spacing=4)

    return canvas.convert("RGB")


# ---------------------------------------------------------------------------
# Real-time 60fps ImDrawList Vector Annotation Canvas Widget
# ---------------------------------------------------------------------------
_ANNO_I18N: dict[str, dict[str, str]] = {
    "zh": {
        "select": "选择 / 移动 (0 / V)",
        "rect": "矩形框 (1)",
        "ellipse": "椭圆框 (2)",
        "arrow": "箭头 (3)",
        "pen": "自由画笔 (4)",
        "mosaic": "马赛克 (5)",
        "text": "文字标注 (6)",
        "undo": "撤销 (Ctrl+Z)",
        "redo": "重做 (Ctrl+Y)",
        "delete": "删除 (Del)",
        "clear": "清空 (Ctrl+Shift+X)",
        "edit_text": "编辑文字 (F2)",
        "empty": "未加载图像",
        "c_0": "红",
        "c_1": "橙",
        "c_2": "绿",
        "c_3": "蓝",
        "c_4": "白",
        "c_5": "黑",
    },
    "en": {
        "select": "Select / Move (0 / V)",
        "rect": "Rectangle (1)",
        "ellipse": "Ellipse (2)",
        "arrow": "Arrow (3)",
        "pen": "Freehand Pen (4)",
        "mosaic": "Mosaic (5)",
        "text": "Text (6)",
        "undo": "Undo (Ctrl+Z)",
        "redo": "Redo (Ctrl+Y)",
        "delete": "Delete (Del)",
        "clear": "Clear (Ctrl+Shift+X)",
        "edit_text": "Edit Text (F2)",
        "empty": "No image loaded.",
        "c_0": "Red",
        "c_1": "Orange",
        "c_2": "Green",
        "c_3": "Blue",
        "c_4": "White",
        "c_5": "Black",
    },
    "ja": {
        "select": "選択 / 移動 (0 / V)",
        "rect": "矩形 (1)",
        "ellipse": "楕円 (2)",
        "arrow": "矢印 (3)",
        "pen": "ペン (4)",
        "mosaic": "モザイク (5)",
        "text": "テキスト (6)",
        "undo": "元に戻す (Ctrl+Z)",
        "redo": "やり直し (Ctrl+Y)",
        "delete": "削除 (Del)",
        "clear": "すべてクリア (Ctrl+Shift+X)",
        "edit_text": "テキスト編集 (F2)",
        "empty": "画像が読み込まれていません",
        "c_0": "赤",
        "c_1": "オレンジ",
        "c_2": "緑",
        "c_3": "青",
        "c_4": "白",
        "c_5": "黒",
    },
}

_EDIT_TOOLS: tuple[tuple[str, str], ...] = (
    ("select", "0"),
    ("rect", "1"),
    ("ellipse", "2"),
    ("arrow", "3"),
    ("pen", "4"),
    ("mosaic", "5"),
    ("text", "6"),
)

_HANDLE_CURSORS: dict[str, imgui.MouseCursor_] = {
    "n": imgui.MouseCursor_.resize_ns,
    "s": imgui.MouseCursor_.resize_ns,
    "e": imgui.MouseCursor_.resize_ew,
    "w": imgui.MouseCursor_.resize_ew,
    "nw": imgui.MouseCursor_.resize_nwse,
    "se": imgui.MouseCursor_.resize_nwse,
    "ne": imgui.MouseCursor_.resize_nesw,
    "sw": imgui.MouseCursor_.resize_nesw,
    "start": imgui.MouseCursor_.hand,
    "end": imgui.MouseCursor_.hand,
}


class ImageAnnotationCanvas:
    """Real-time 60fps vector image annotation canvas with single-upload base texture and PIL export."""

    def __init__(
        self,
        id: str = "##imgui_kit_annotation_canvas",
        *,
        show_toolbar: bool = True,
        on_change: Callable[[], None] | None = None,
    ) -> None:
        self.id = id
        self.show_toolbar = bool(show_toolbar)
        self.history = AnnotationHistory()
        self.changed: Signal[[]] = Signal()
        if on_change is not None:
            self.changed.connect(on_change)

        self._base_img: Any = None
        self._tex: GLTexture | None = None
        self._tex_dirty: bool = False

        self.tool: str = "rect"  # "select" | "rect" | "ellipse" | "arrow" | "pen" | "mosaic" | "text"
        self.color_idx: int = 0
        self.thickness: int = 3
        self.font_size: int = 24
        self.mosaic_size: int = 12
        self.selected_idx: int | None = None

        self._drag_mode: str = "none"  # "none" | "draw" | "move" | "resize"
        self._drag_btn: int = 0
        self._drag_handle: str = ""
        self._drag_snapshot_done: bool = False
        self._start_px: tuple[int, int] = (0, 0)
        self._cur_px: tuple[int, int] = (0, 0)
        self._last_px: tuple[int, int] = (0, 0)
        self._pen_pts: list[tuple[int, int]] = []
        self._mosaic_cache: dict[
            tuple[tuple[int, int, int, int], int],
            list[tuple[int, int, int, int, tuple[int, int, int]]],
        ] = {}
        self._text_pos_px: tuple[int, int] | None = None
        self._text_edit_idx: int | None = None
        self._text_buf: str = ""
        self._text_focus_next: bool = False

    @property
    def has_image(self) -> bool:
        return self._base_img is not None

    @property
    def image_size(self) -> tuple[int, int]:
        if self._base_img is None:
            return (0, 0)
        return (int(self._base_img.width), int(self._base_img.height))

    @property
    def annotations(self) -> list[Annotation]:
        return self.history.items

    def set_image(self, image: Any) -> None:
        """Set the base image (``PIL.Image.Image`` or ``(H, W, 3|4)`` uint8 array) and reset annotations."""
        if not hasattr(image, "size") or not hasattr(image, "convert"):
            from PIL import Image

            image = Image.fromarray(image)
        self._base_img = image.convert("RGB")
        self._tex_dirty = True
        self.history.clear(record_undo=False)
        self.selected_idx = None
        self._drag_mode = "none"
        self._pen_pts = []
        self._mosaic_cache.clear()
        self._text_pos_px = None
        self._text_edit_idx = None
        self._text_buf = ""

    def export_image(self) -> Any:
        """Composite all vector annotations onto the base image once via PIL."""
        if self._base_img is None:
            return None
        return render_annotations_pil(self._base_img, self.history.items)

    def destroy(self) -> None:
        """Release the base OpenGL texture."""
        if self._tex is not None:
            try:
                self._tex.destroy()
            except Exception:
                pass
            self._tex = None

    def _ensure_texture(self) -> int:
        if self._base_img is None:
            return 0
        if self._tex is None:
            self._tex = GLTexture(nearest=False)
            self._tex_dirty = True
        if self._tex_dirty:
            self._tex.update_from_pil(self._base_img)
            self._tex_dirty = False
        return self._tex.tex_id

    def selected_annotation(self) -> Annotation | None:
        if self.selected_idx is not None and 0 <= self.selected_idx < len(self.history.items):
            return self.history.items[self.selected_idx]
        self.selected_idx = None
        return None

    def _sync_toolbar_from_selected(self) -> None:
        sel = self.selected_annotation()
        if sel is None:
            return
        for idx, (_name, rgba) in enumerate(ANNOTATION_COLORS):
            if sel.color == rgba:
                self.color_idx = idx
                break
        if sel.kind == "text":
            self.font_size = sel.font_size
        elif sel.kind == "mosaic":
            self.mosaic_size = sel.mosaic_size
        else:
            self.thickness = sel.thickness

    def _commit_text_annotation(self) -> None:
        if self._text_pos_px is None:
            return
        txt = self._text_buf.strip()
        if self._text_edit_idx is not None and 0 <= self._text_edit_idx < len(self.history.items):
            if txt:
                self.history.snapshot()
                self.history.items[self._text_edit_idx].text = txt
                self.selected_idx = self._text_edit_idx
                self.changed.emit()
            else:
                self.history.delete(self._text_edit_idx)
                self.selected_idx = None
                self.changed.emit()
        elif txt:
            _, rgba = ANNOTATION_COLORS[self.color_idx]
            tx, ty = self._text_pos_px
            self.selected_idx = self.history.push(
                Annotation(
                    kind="text",
                    color=rgba,
                    rect=(tx, ty, tx, ty),
                    text=txt,
                    font_size=self.font_size,
                )
            )
            self.changed.emit()
        self._text_pos_px = None
        self._text_edit_idx = None
        self._text_buf = ""

    def _draw_vector_annotation(
        self,
        dl: imgui.ImDrawList,
        a: Annotation,
        img_p0: ImVec2,
        scale: float,
    ) -> None:
        assert self._base_img is not None

        def _s(px: float, py: float) -> ImVec2:
            return ImVec2(img_p0.x + px * scale, img_p0.y + py * scale)

        rgba = a.color
        col_u = u32(ImVec4(rgba[0] / 255.0, rgba[1] / 255.0, rgba[2] / 255.0, rgba[3] / 255.0))
        th_scr = max(1.5, a.thickness * scale)

        if a.kind == "mosaic":
            key = (a.rect, a.mosaic_size)
            cells = self._mosaic_cache.get(key)
            if cells is None:
                if len(self._mosaic_cache) > 64:
                    self._mosaic_cache.clear()
                cells = sample_mosaic_grid(self._base_img, a.rect, a.mosaic_size)
                self._mosaic_cache[key] = cells
            for cx1, cy1, cx2, cy2, (r_c, g_c, b_c) in cells:
                dl.add_rect_filled(
                    _s(cx1, cy1),
                    _s(cx2, cy2),
                    u32(ImVec4(r_c / 255.0, g_c / 255.0, b_c / 255.0, 1.0)),
                )
        elif a.kind == "rect":
            x1, y1, x2, y2 = annotation_bbox(a)
            if x2 > x1 and y2 > y1:
                dl.add_rect(_s(x1, y1), _s(x2, y2), col_u, 0.0, th_scr)
        elif a.kind == "ellipse":
            x1, y1, x2, y2 = annotation_bbox(a)
            cx = (x1 + x2) * 0.5
            cy = (y1 + y2) * 0.5
            rx = (x2 - x1) * 0.5
            ry = (y2 - y1) * 0.5
            if rx >= 1.0 and ry >= 1.0:
                segs = 40
                pts = [
                    _s(cx + rx * math.cos(2.0 * math.pi * i / segs), cy + ry * math.sin(2.0 * math.pi * i / segs))
                    for i in range(segs + 1)
                ]
                for p_a, p_b in zip(pts, pts[1:]):
                    dl.add_line(p_a, p_b, col_u, th_scr)
        elif a.kind == "arrow":
            x1, y1, x2, y2 = a.rect
            p_a = _s(x1, y1)
            p_b = _s(x2, y2)
            dx = p_b.x - p_a.x
            dy = p_b.y - p_a.y
            dist = math.hypot(dx, dy)
            if dist >= 2.0:
                ang = math.atan2(dy, dx)
                hl = max(10.0, min(dist * 0.45, th_scr * 4.2 + 6.0))
                hw = hl * 0.48
                ux, uy = math.cos(ang), math.sin(ang)
                sx2 = p_b.x - ux * (hl * 0.72)
                sy2 = p_b.y - uy * (hl * 0.72)
                dl.add_line(p_a, ImVec2(sx2, sy2), col_u, th_scr)
                bx_a = p_b.x - ux * hl
                by_a = p_b.y - uy * hl
                dl.add_triangle_filled(
                    p_b,
                    ImVec2(bx_a - uy * hw, by_a + ux * hw),
                    ImVec2(bx_a + uy * hw, by_a - ux * hw),
                    col_u,
                )
        elif a.kind == "pen":
            if len(a.points) == 1:
                dl.add_circle_filled(_s(a.points[0][0], a.points[0][1]), max(1.5, th_scr * 0.5), col_u, 10)
            elif len(a.points) >= 2:
                scr_pts = [_s(px, py) for px, py in a.points]
                for p_a, p_b in zip(scr_pts, scr_pts[1:]):
                    dl.add_line(p_a, p_b, col_u, th_scr)
        elif a.kind == "text" and a.text.strip():
            pos = _s(a.rect[0], a.rect[1])
            f_sz = max(10.0, a.font_size * scale)
            fnt = imgui.get_font()
            lum = 0.299 * rgba[0] + 0.587 * rgba[1] + 0.114 * rgba[2]
            sh_u = u32(ImVec4(1.0, 1.0, 1.0, 0.85) if lum < 90 else ImVec4(0.0, 0.0, 0.0, 0.82))
            for ox, oy in ((-1.0, -1.0), (1.0, -1.0), (-1.0, 1.0), (1.0, 1.0)):
                dl.add_text(fnt, f_sz, ImVec2(pos.x + ox, pos.y + oy), sh_u, a.text)
            dl.add_text(fnt, f_sz, pos, col_u, a.text)

    def _handle_shortcuts(self, bw: int, bh: int) -> None:
        io = imgui.get_io()
        if imgui.is_popup_open("", imgui.PopupFlags_.any_popup_id) or self._text_pos_px is not None or io.want_text_input:
            return
        if io.key_ctrl and imgui.is_key_pressed(imgui.Key.z, False):
            ok = self.history.redo() if io.key_shift else self.history.undo()
            if ok:
                self.selected_idx = None
                self.changed.emit()
            return
        if io.key_ctrl and imgui.is_key_pressed(imgui.Key.y, False):
            if self.history.redo():
                self.selected_idx = None
                self.changed.emit()
            return
        if io.key_ctrl and io.key_shift and imgui.is_key_pressed(imgui.Key.x, False):
            if self.history.items:
                self.history.clear(record_undo=True)
                self.selected_idx = None
                self.changed.emit()
            return
        if self.selected_idx is not None and (
            imgui.is_key_pressed(imgui.Key.delete, False) or imgui.is_key_pressed(imgui.Key.backspace, False)
        ):
            if self.history.delete(self.selected_idx):
                self.selected_idx = None
                self.changed.emit()
            return
        if io.key_ctrl or io.key_alt:
            return

        sel_now = self.selected_annotation()
        if sel_now is not None and sel_now.kind == "text" and imgui.is_key_pressed(imgui.Key.f2, False):
            self._text_pos_px = (sel_now.rect[0], sel_now.rect[1])
            self._text_edit_idx = self.selected_idx
            self._text_buf = sel_now.text
            self._text_focus_next = True
            return

        if imgui.is_key_pressed(imgui.Key.left_bracket, True) or imgui.is_key_pressed(imgui.Key.right_bracket, True):
            inc = 1 if imgui.is_key_pressed(imgui.Key.right_bracket, True) else -1
            ak = sel_now.kind if sel_now is not None else self.tool
            if ak == "text":
                nv = max(12, min(72, (sel_now.font_size if sel_now else self.font_size) + inc * 2))
                self.font_size = nv
                if sel_now is not None and sel_now.font_size != nv:
                    self.history.snapshot()
                    sel_now.font_size = nv
                    self.changed.emit()
            elif ak == "mosaic":
                nv = max(6, min(36, (sel_now.mosaic_size if sel_now else self.mosaic_size) + inc * 2))
                self.mosaic_size = nv
                if sel_now is not None and sel_now.mosaic_size != nv:
                    self.history.snapshot()
                    sel_now.mosaic_size = nv
                    self.changed.emit()
            else:
                nv = max(1, min(16, (sel_now.thickness if sel_now else self.thickness) + inc))
                self.thickness = nv
                if sel_now is not None and sel_now.thickness != nv:
                    self.history.snapshot()
                    sel_now.thickness = nv
                    self.changed.emit()
            return

        if imgui.is_key_pressed(imgui.Key.c, False):
            delta = -1 if io.key_shift else 1
            self.color_idx = (self.color_idx + delta) % len(ANNOTATION_COLORS)
            if sel_now is not None:
                _, rgba_new = ANNOTATION_COLORS[self.color_idx]
                if sel_now.color != rgba_new:
                    self.history.snapshot()
                    sel_now.color = rgba_new
                    self.changed.emit()
            return

        if sel_now is not None and (
            imgui.is_key_pressed(imgui.Key.left_arrow, True)
            or imgui.is_key_pressed(imgui.Key.right_arrow, True)
            or imgui.is_key_pressed(imgui.Key.up_arrow, True)
            or imgui.is_key_pressed(imgui.Key.down_arrow, True)
        ):
            step = 10 if io.key_shift else 1
            ndx = (-step if imgui.is_key_pressed(imgui.Key.left_arrow, True) else 0) + (
                step if imgui.is_key_pressed(imgui.Key.right_arrow, True) else 0
            )
            ndy = (-step if imgui.is_key_pressed(imgui.Key.up_arrow, True) else 0) + (
                step if imgui.is_key_pressed(imgui.Key.down_arrow, True) else 0
            )
            if ndx != 0 or ndy != 0:
                self.history.snapshot()
                move_annotation(sel_now, ndx, ndy, bw, bh)
                self.changed.emit()
            return

        if not io.key_shift:
            for key_enum, tool_id in (
                (imgui.Key._0, "select"),
                (imgui.Key.v, "select"),
                (imgui.Key._1, "rect"),
                (imgui.Key._2, "ellipse"),
                (imgui.Key._3, "arrow"),
                (imgui.Key._4, "pen"),
                (imgui.Key._5, "mosaic"),
                (imgui.Key._6, "text"),
            ):
                if imgui.is_key_pressed(key_enum, False):
                    self.tool = tool_id
                    self._drag_mode = "none"
                    break

    def render_toolbar(self, *, theme: ThemePalette | None = None, lang: str | None = None) -> None:
        """Render the vector-icon annotation toolbar (tools, colors, size stepper, undo/redo/delete/clear)."""
        th = current_theme(theme)
        tr = _ANNO_I18N.get(current_lang(lang), _ANNO_I18N["en"])
        for idx_t, (t_id, t_badge) in enumerate(_EDIT_TOOLS):
            if idx_t > 0:
                imgui.same_line(0.0, 4.0)
            if icon_tool_button(
                f"{self.id}_t_{t_id}",
                t_id,
                th,
                active=self.tool == t_id,
                badge=t_badge,
                tooltip=tr[t_id],
            ):
                self.tool = t_id
                self._drag_mode = "none"
                if t_id != "text":
                    self._text_pos_px = None
                    self._text_edit_idx = None

        toolbar_separator(th)

        sel_anno = self.selected_annotation()
        dl_top = imgui.get_window_draw_list()
        sw_sz = 18.0
        cur_y_base = imgui.get_cursor_pos_y()
        for c_idx, (c_name, rgba) in enumerate(ANNOTATION_COLORS):
            if c_idx > 0:
                imgui.same_line(0.0, 4.0)
            imgui.set_cursor_pos_y(cur_y_base + 4.0)
            p0 = imgui.get_cursor_screen_pos()
            p1 = ImVec2(p0.x + sw_sz, p0.y + sw_sz)
            if imgui.invisible_button(f"{self.id}_col_{c_idx}", ImVec2(sw_sz, sw_sz)):
                self.color_idx = c_idx
                if sel_anno is not None and sel_anno.color != rgba:
                    self.history.snapshot()
                    sel_anno.color = rgba
                    self.changed.emit()
            col_v = ImVec4(rgba[0] / 255.0, rgba[1] / 255.0, rgba[2] / 255.0, 1.0)
            dl_top.add_rect_filled(p0, p1, u32(col_v), 4.0)
            is_cur = (sel_anno.color == rgba) if sel_anno is not None else (c_idx == self.color_idx)
            if is_cur:
                dl_top.add_rect(ImVec2(p0.x - 1.5, p0.y - 1.5), ImVec2(p1.x + 1.5, p1.y + 1.5), u32(th.accent), 4.5, 2.0)
            else:
                dl_top.add_rect(p0, p1, u32(with_alpha(th.text, 0.35)), 4.0, 1.0)
            if imgui.is_item_hovered():
                imgui.set_tooltip(f"{tr.get(f'c_{c_idx}', c_name)} (C / Shift+C)")

        active_kind = sel_anno.kind if sel_anno is not None else self.tool
        imgui.same_line(0.0, 10.0)
        imgui.set_cursor_pos_y(cur_y_base + 1.0)
        if active_kind == "text":
            cur_sz = sel_anno.font_size if sel_anno is not None else self.font_size
            ch_sz, nv_sz = int_stepper(f"{self.id}_fsz", cur_sz, 12, 72, step=2, width=108.0)
            if ch_sz:
                self.font_size = nv_sz
                if sel_anno is not None and sel_anno.font_size != nv_sz:
                    self.history.snapshot()
                    sel_anno.font_size = nv_sz
                    self.changed.emit()
        elif active_kind == "mosaic":
            cur_ms = sel_anno.mosaic_size if sel_anno is not None else self.mosaic_size
            ch_ms, nv_ms = int_stepper(f"{self.id}_msz", cur_ms, 6, 36, step=2, width=108.0)
            if ch_ms:
                self.mosaic_size = nv_ms
                if sel_anno is not None and sel_anno.mosaic_size != nv_ms:
                    self.history.snapshot()
                    sel_anno.mosaic_size = nv_ms
                    self.changed.emit()
        else:
            cur_th = sel_anno.thickness if sel_anno is not None else self.thickness
            ch_th, nv_th = int_stepper(f"{self.id}_thk", cur_th, 1, 16, step=1, width=108.0)
            if ch_th:
                self.thickness = nv_th
                if sel_anno is not None and sel_anno.thickness != nv_th:
                    self.history.snapshot()
                    sel_anno.thickness = nv_th
                    self.changed.emit()

        toolbar_separator(th)
        imgui.set_cursor_pos_y(cur_y_base)
        if icon_tool_button(f"{self.id}_undo", "undo", th, disabled=not self.history.can_undo(), tooltip=tr["undo"]):
            if self.history.undo():
                self.selected_idx = None
                self.changed.emit()
        imgui.same_line(0.0, 4.0)
        if icon_tool_button(f"{self.id}_redo", "redo", th, disabled=not self.history.can_redo(), tooltip=tr["redo"]):
            if self.history.redo():
                self.selected_idx = None
                self.changed.emit()
        imgui.same_line(0.0, 4.0)
        if icon_tool_button(f"{self.id}_del", "trash", th, disabled=sel_anno is None, tooltip=tr["delete"]):
            if self.selected_idx is not None and self.history.delete(self.selected_idx):
                self.selected_idx = None
                self.changed.emit()
        imgui.same_line(0.0, 4.0)
        if icon_tool_button(f"{self.id}_clr", "clear", th, disabled=not self.history.items, tooltip=tr["clear"]):
            self.history.clear(record_undo=True)
            self.selected_idx = None
            self.changed.emit()
        if sel_anno is not None and sel_anno.kind == "text":
            imgui.same_line(0.0, 4.0)
            if icon_tool_button(f"{self.id}_etxt", "edit_text", th, active=True, tone="teal", tooltip=tr["edit_text"]):
                self._text_pos_px = (sel_anno.rect[0], sel_anno.rect[1])
                self._text_edit_idx = self.selected_idx
                self._text_buf = sel_anno.text
                self._text_focus_next = True

    def render(
        self,
        *,
        width: float = 0.0,
        height: float = 0.0,
        theme: ThemePalette | None = None,
        lang: str | None = None,
    ) -> None:
        """Render the optional toolbar and interactive 60fps vector annotation canvas."""
        lc = current_lang(lang)
        tr = _ANNO_I18N.get(lc, _ANNO_I18N["en"])
        th = current_theme(theme)
        if self._base_img is None:
            imgui.text_colored(th.text_muted, tr["empty"])
            return

        bw, bh = int(self._base_img.width), int(self._base_img.height)
        tex_id = self._ensure_texture()
        self._handle_shortcuts(bw, bh)

        start_y = imgui.get_cursor_pos_y()
        if self.show_toolbar:
            self.render_toolbar(theme=th, lang=lc)
            imgui.separator()
        used_h = max(0.0, imgui.get_cursor_pos_y() - start_y)

        avail = imgui.get_content_region_avail()
        cw = width if width > 0.0 else max(120.0, avail.x)
        ch = max(120.0, (height - used_h) if height > 0.0 else avail.y)

        imgui.begin_child(
            f"{self.id}_surface",
            ImVec2(cw, ch),
            imgui.ChildFlags_.borders,
            imgui.WindowFlags_.no_scrollbar | imgui.WindowFlags_.no_scroll_with_mouse,
        )
        try:
            ca = imgui.get_content_region_avail()
            scale = min(3.0, min(max(0.05, ca.x / max(1.0, float(bw))), max(0.05, ca.y / max(1.0, float(bh)))))
            disp_w = bw * scale
            disp_h = bh * scale
            ox = max(0.0, (ca.x - disp_w) * 0.5)
            oy = max(0.0, (ca.y - disp_h) * 0.5)

            imgui.set_cursor_pos(ImVec2(ox, oy))
            img_p0 = imgui.get_cursor_screen_pos()
            img_p1 = ImVec2(img_p0.x + disp_w, img_p0.y + disp_h)

            dl = imgui.get_window_draw_list()
            dl.add_rect_filled(img_p0, img_p1, u32(ImVec4(0.08, 0.09, 0.11, 1.0)))
            if tex_id > 0:
                dl.add_image(imgui.ImTextureRef(tex_id), img_p0, img_p1)
            dl.add_rect(img_p0, img_p1, u32(with_alpha(th.text, 0.22)), 0.0, 1.0)

            imgui.invisible_button(f"{self.id}_hit", ImVec2(disp_w, disp_h))
            hovered = imgui.is_item_hovered()

            def _to_scr(px: float, py: float) -> ImVec2:
                return ImVec2(img_p0.x + px * scale, img_p0.y + py * scale)

            def _to_px(pos: ImVec2) -> tuple[int, int]:
                px = int(round((pos.x - img_p0.x) / scale))
                py = int(round((pos.y - img_p0.y) / scale))
                return (max(0, min(bw - 1, px)), max(0, min(bh - 1, py)))

            cur_px = _to_px(imgui.get_mouse_pos())
            tol_px = max(6.0, 9.0 / max(0.25, scale))

            if hovered and self._text_pos_px is None:
                if imgui.is_mouse_double_clicked(0):
                    hit_i = hit_test_annotation(self.history.items, cur_px[0], cur_px[1], tol_px=tol_px)
                    if hit_i is not None and self.history.items[hit_i].kind == "text":
                        a_txt = self.history.items[hit_i]
                        self.selected_idx = hit_i
                        self._text_pos_px = (a_txt.rect[0], a_txt.rect[1])
                        self._text_edit_idx = hit_i
                        self._text_buf = a_txt.text
                        self._text_focus_next = True
                        self._drag_mode = "none"
                elif imgui.is_mouse_clicked(1):
                    sel_a = self.selected_annotation()
                    grabbed = hit_test_handle(sel_a, cur_px[0], cur_px[1], tol_px=tol_px) if sel_a is not None else None
                    if grabbed is not None:
                        self._drag_mode = "resize"
                        self._drag_btn = 1
                        self._drag_handle = grabbed
                        self._drag_snapshot_done = False
                        self._last_px = cur_px
                    else:
                        hit_i = hit_test_annotation(self.history.items, cur_px[0], cur_px[1], tol_px=tol_px)
                        self.selected_idx = hit_i
                        if hit_i is not None:
                            self._sync_toolbar_from_selected()
                            self._drag_mode = "move"
                            self._drag_btn = 1
                            self._drag_snapshot_done = False
                            self._last_px = cur_px
                        else:
                            self._drag_mode = "none"
                elif imgui.is_mouse_clicked(0):
                    sel_a = self.selected_annotation()
                    grabbed = hit_test_handle(sel_a, cur_px[0], cur_px[1], tol_px=tol_px) if sel_a is not None else None
                    if grabbed is not None:
                        self._drag_mode = "resize"
                        self._drag_btn = 0
                        self._drag_handle = grabbed
                        self._drag_snapshot_done = False
                        self._last_px = cur_px
                    elif self.tool == "select":
                        hit_i = hit_test_annotation(self.history.items, cur_px[0], cur_px[1], tol_px=tol_px)
                        self.selected_idx = hit_i
                        if hit_i is not None:
                            self._sync_toolbar_from_selected()
                            self._drag_mode = "move"
                            self._drag_btn = 0
                            self._drag_snapshot_done = False
                            self._last_px = cur_px
                        else:
                            self._drag_mode = "none"
                    elif self.tool == "text":
                        self._text_pos_px = cur_px
                        self._text_edit_idx = None
                        self._text_buf = ""
                        self._text_focus_next = True
                    else:
                        self.selected_idx = None
                        self._drag_mode = "draw"
                        self._drag_btn = 0
                        self._start_px = cur_px
                        self._cur_px = cur_px
                        self._pen_pts = [cur_px]

            if self._drag_mode == "move":
                sel_a = self.selected_annotation()
                if sel_a is None or imgui.is_mouse_released(self._drag_btn):
                    self._drag_mode = "none"
                else:
                    dx = cur_px[0] - self._last_px[0]
                    dy = cur_px[1] - self._last_px[1]
                    if dx != 0 or dy != 0:
                        if not self._drag_snapshot_done:
                            self.history.snapshot()
                            self._drag_snapshot_done = True
                        move_annotation(sel_a, dx, dy, bw, bh)
                        self._last_px = cur_px
                        self.changed.emit()
            elif self._drag_mode == "resize":
                sel_a = self.selected_annotation()
                if sel_a is None or imgui.is_mouse_released(self._drag_btn):
                    self._drag_mode = "none"
                elif cur_px != self._last_px:
                    if not self._drag_snapshot_done:
                        self.history.snapshot()
                        self._drag_snapshot_done = True
                    resize_annotation(sel_a, self._drag_handle, cur_px[0], cur_px[1], bw, bh)
                    self._last_px = cur_px
                    self.changed.emit()
            elif self._drag_mode == "draw":
                self._cur_px = cur_px
                if self.tool == "pen":
                    if not self._pen_pts or math.hypot(cur_px[0] - self._pen_pts[-1][0], cur_px[1] - self._pen_pts[-1][1]) >= 2.0:
                        self._pen_pts.append(cur_px)
                if imgui.is_mouse_released(0):
                    self._drag_mode = "none"
                    _, rgba = ANNOTATION_COLORS[self.color_idx]
                    sx, sy = self._start_px
                    ex, ey = self._cur_px
                    if self.tool == "pen" and self._pen_pts:
                        self.selected_idx = self.history.push(
                            Annotation(kind="pen", color=rgba, thickness=self.thickness, points=list(self._pen_pts))
                        )
                        self.changed.emit()
                    elif abs(ex - sx) >= 3 or abs(ey - sy) >= 3:
                        self.selected_idx = self.history.push(
                            Annotation(
                                kind=self.tool,  # type: ignore[arg-type]
                                color=rgba,
                                thickness=self.thickness,
                                rect=(sx, sy, ex, ey),
                                mosaic_size=self.mosaic_size,
                            )
                        )
                        self.changed.emit()
                    self._pen_pts = []

            # Dynamic cursor feedback
            if self._drag_mode == "move":
                imgui.set_mouse_cursor(imgui.MouseCursor_.resize_all)
            elif self._drag_mode == "resize":
                imgui.set_mouse_cursor(_HANDLE_CURSORS.get(self._drag_handle, imgui.MouseCursor_.resize_all))
            elif hovered and self._text_pos_px is None:
                sel_a = self.selected_annotation()
                hov_h = hit_test_handle(sel_a, cur_px[0], cur_px[1], tol_px=tol_px) if sel_a is not None else None
                if hov_h is not None:
                    imgui.set_mouse_cursor(_HANDLE_CURSORS.get(hov_h, imgui.MouseCursor_.resize_all))
                elif self.tool == "select" and hit_test_annotation(self.history.items, cur_px[0], cur_px[1], tol_px=tol_px) is not None:
                    imgui.set_mouse_cursor(imgui.MouseCursor_.resize_all)
                elif self.tool == "text":
                    imgui.set_mouse_cursor(imgui.MouseCursor_.text_input)

            for anno in self.history.items:
                self._draw_vector_annotation(dl, anno, img_p0, scale)

            sel_a = self.selected_annotation()
            if sel_a is not None:
                bx1, by1, bx2, by2 = annotation_bbox(sel_a)
                sp0 = _to_scr(bx1, by1)
                sp1 = _to_scr(bx2, by2)
                dl.add_rect(ImVec2(sp0.x - 3.0, sp0.y - 3.0), ImVec2(sp1.x + 3.0, sp1.y + 3.0), u32(with_alpha(th.accent, 0.85)), 2.0, 1.2)
                hr = 4.5
                for _hid, hx, hy in get_annotation_handles(sel_a):
                    hp = _to_scr(hx, hy)
                    dl.add_rect_filled(ImVec2(hp.x - hr, hp.y - hr), ImVec2(hp.x + hr, hp.y + hr), u32(ImVec4(1.0, 1.0, 1.0, 1.0)), 1.5)
                    dl.add_rect(ImVec2(hp.x - hr, hp.y - hr), ImVec2(hp.x + hr, hp.y + hr), u32(th.accent), 1.5, 1.6)

            if self._drag_mode == "draw":
                _, rgba = ANNOTATION_COLORS[self.color_idx]
                if self.tool == "mosaic":
                    p_a = _to_scr(min(self._start_px[0], self._cur_px[0]), min(self._start_px[1], self._cur_px[1]))
                    p_b = _to_scr(max(self._start_px[0], self._cur_px[0]), max(self._start_px[1], self._cur_px[1]))
                    dl.add_rect_filled(p_a, p_b, u32(with_alpha(th.teal, 0.25)))
                    dl.add_rect(p_a, p_b, u32(th.teal), 0.0, 1.8)
                else:
                    preview_anno = Annotation(
                        kind=self.tool,  # type: ignore[arg-type]
                        color=rgba,
                        thickness=self.thickness,
                        rect=(self._start_px[0], self._start_px[1], self._cur_px[0], self._cur_px[1]),
                        points=self._pen_pts,
                        mosaic_size=self.mosaic_size,
                    )
                    self._draw_vector_annotation(dl, preview_anno, img_p0, scale)

            if self._text_pos_px is not None:
                tx, ty = self._text_pos_px
                t_scr = _to_scr(tx, ty)
                dl.add_circle_filled(t_scr, 4.0, u32(th.accent), 12)
                win_pos = imgui.get_window_pos()
                box_w = 260.0
                loc_x = max(8.0, min(ca.x - box_w - 8.0, t_scr.x - win_pos.x))
                loc_y = max(8.0, min(ca.y - 40.0, t_scr.y - win_pos.y + 8.0))
                imgui.set_cursor_pos(ImVec2(loc_x, loc_y))
                if self._text_focus_next:
                    imgui.set_keyboard_focus_here()
                    self._text_focus_next = False
                imgui.set_next_item_width(180.0)
                entered, self._text_buf = imgui.input_text_with_hint(
                    f"{self.id}_txt",
                    "Enter text...",
                    self._text_buf,
                    imgui.InputTextFlags_.enter_returns_true,
                )
                imgui.same_line(0.0, 4.0)
                ok_btn = imgui.small_button(f"OK##{self.id}_tok")
                imgui.same_line(0.0, 4.0)
                cancel_btn = imgui.small_button(f"×##{self.id}_tcx")
                if entered or ok_btn:
                    self._commit_text_annotation()
                elif cancel_btn or imgui.is_key_pressed(imgui.Key.escape, False):
                    self._text_pos_px = None
                    self._text_edit_idx = None
                    self._text_buf = ""
        finally:
            imgui.end_child()
