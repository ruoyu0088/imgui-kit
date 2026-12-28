"""Unified zero-font-dependency vector icon registry and live-preview icon/color picker combos.

All built-in ImDrawList vector icons live here as scalable glyphs ``(dl, cx, cy, r, col)``
and are exposed both as:
- ``BUILTIN_ICONS`` / ``draw_builtin_icon(dl, icon, cx, cy, col, *, size=14.0)`` for toolbar/tab buttons
- ``ICON_KEYS`` / ``draw_vector_icon(dl, x, y, size, icon_key, color_key, theme)`` for semantic-colored
  squircle badges and ``icon_picker_combo()``
"""

from __future__ import annotations

import math
from typing import Callable

from imgui_bundle import ImVec2, ImVec4, imgui

from ..theme import ThemePalette, u32, with_alpha
from .base import current_lang

IconDrawFn = Callable[[imgui.ImDrawList, float, float, int], None]
GlyphDrawFn = Callable[[imgui.ImDrawList, float, float, float, int], None]

ICON_KEYS: tuple[tuple[str, str], ...] = (
    # Core 20 launcher/category icons (order preserved for backwards compatibility)
    ("folder", "文件夹"),
    ("config", "配置 / 滑块"),
    ("dev", "开发 / 终端"),
    ("code", "代码 / 括号"),
    ("tools", "工具 / 闪电"),
    ("device", "硬件 / 屏幕"),
    ("win_settings", "系统设置"),
    ("commander", "窗口命令"),
    ("calc", "计算器"),
    ("app", "应用程序"),
    ("note", "笔记 / 文档"),
    ("star", "收藏 / 星标"),
    ("link", "链接 / 网址"),
    ("mail", "邮箱 / 消息"),
    ("key", "密钥 / 账号"),
    ("cloud", "云端 / 网络"),
    ("server", "服务器 / SSH"),
    ("chat", "对话 / 模板"),
    ("gear", "齿轮 / 设置"),
    ("pin", "图钉 / 置顶"),
    # Unified toolbar & editor vector icons
    ("clock", "时钟 / 历史"),
    ("layers", "图层 / 堆叠"),
    ("refresh", "刷新 / 重载"),
    ("sidebar", "侧边栏"),
    ("console", "控制台"),
    ("play", "播放 / 运行"),
    ("stop", "停止"),
    ("plus", "新增 / 加号"),
    ("trash", "删除 / 回收站"),
    ("copy", "复制"),
    ("search", "搜索 / 放大镜"),
    ("download", "下载 / 导出"),
    ("back", "返回"),
    ("undo", "撤销"),
    ("redo", "重做"),
    ("clear", "清空 / 关闭"),
    ("cursor", "选择指针"),
    ("rect", "矩形"),
    ("ellipse", "椭圆"),
    ("arrow", "箭头"),
    ("pen", "画笔"),
    ("mosaic", "马赛克"),
    ("text", "文字"),
    ("fullscreen", "全屏"),
    ("multi", "多窗口"),
    ("magic", "智能 / 魔棒"),
    ("crosshair", "准星 / 截图"),
    ("uia", "界面元素"),
    ("edit_text", "编辑文本"),
    ("merge_bbox", "框选合并"),
    ("merge_v", "纵向拼接"),
    ("merge_h", "横向拼接"),
    ("merge_pack", "网格拼图"),
)

COLOR_KEYS: tuple[tuple[str, str], ...] = (
    ("accent", "主题蓝"),
    ("cyan", "青色"),
    ("teal", "蓝绿"),
    ("green", "绿色"),
    ("lime", "青柠"),
    ("amber", "琥珀黄"),
    ("orange", "橙色"),
    ("red", "红色"),
    ("rose", "玫红"),
    ("purple", "紫色"),
    ("indigo", "靛蓝"),
    ("slate", "灰蓝"),
)

_ICON_LABELS_I18N: dict[str, dict[str, str]] = {
    "zh": dict(ICON_KEYS),
    "en": {
        "folder": "Folder",
        "config": "Config / Sliders",
        "dev": "Dev / Terminal",
        "code": "Code / Brackets",
        "tools": "Tools / Bolt",
        "device": "Device / Monitor",
        "win_settings": "System Settings",
        "commander": "Window Command",
        "calc": "Calculator",
        "app": "Application",
        "note": "Note / Document",
        "star": "Favorite / Star",
        "link": "Link / URL",
        "mail": "Mail / Message",
        "key": "Key / Account",
        "cloud": "Cloud / Network",
        "server": "Server / SSH",
        "chat": "Chat / Template",
        "gear": "Gear / Settings",
        "pin": "Pin / Always on Top",
        "clock": "Clock / History",
        "layers": "Layers / Stack",
        "refresh": "Refresh / Reload",
        "sidebar": "Sidebar",
        "console": "Console",
        "play": "Play / Run",
        "stop": "Stop",
        "plus": "Add / Plus",
        "trash": "Delete / Trash",
        "copy": "Copy",
        "search": "Search",
        "download": "Download / Export",
        "back": "Back",
        "undo": "Undo",
        "redo": "Redo",
        "clear": "Clear / Close",
        "cursor": "Select Cursor",
        "rect": "Rectangle",
        "ellipse": "Ellipse",
        "arrow": "Arrow",
        "pen": "Pen",
        "mosaic": "Mosaic",
        "text": "Text",
        "fullscreen": "Fullscreen",
        "multi": "Multi-Window",
        "magic": "Magic / Auto",
        "crosshair": "Crosshair / Capture",
        "uia": "UI Element",
        "edit_text": "Edit Text",
        "merge_bbox": "Merge Bounds",
        "merge_v": "Merge Vertical",
        "merge_h": "Merge Horizontal",
        "merge_pack": "Pack Grid",
    },
    "ja": {
        "folder": "フォルダ",
        "config": "設定 / スライダー",
        "dev": "開発 / ターミナル",
        "code": "コード",
        "tools": "ツール / クイック",
        "device": "デバイス / 画面",
        "win_settings": "システム設定",
        "commander": "ウィンドウ操作",
        "calc": "電卓",
        "app": "アプリ",
        "note": "メモ / 文書",
        "star": "お気に入り",
        "link": "リンク / URL",
        "mail": "メール",
        "key": "鍵 / アカウント",
        "cloud": "クラウド",
        "server": "サーバー / SSH",
        "chat": "チャット / テンプレート",
        "gear": "歯車 / 設定",
        "pin": "ピン留め",
        "clock": "時計 / 履歴",
        "layers": "レイヤー",
        "refresh": "更新 / 再読込",
        "sidebar": "サイドバー",
        "console": "コンソール",
        "play": "再生 / 実行",
        "stop": "停止",
        "plus": "追加",
        "trash": "削除 / ゴミ箱",
        "copy": "コピー",
        "search": "検索",
        "download": "ダウンロード",
        "back": "戻る",
        "undo": "元に戻す",
        "redo": "やり直し",
        "clear": "クリア / 閉じる",
        "cursor": "選択カーソル",
        "rect": "矩形",
        "ellipse": "楕円",
        "arrow": "矢印",
        "pen": "ペン",
        "mosaic": "モザイク",
        "text": "テキスト",
        "fullscreen": "全画面",
        "multi": "複数ウィンドウ",
        "magic": "自動 / マジック",
        "crosshair": "照準 / キャプチャ",
        "uia": "UI 要素",
        "edit_text": "テキスト編集",
        "merge_bbox": "範囲結合",
        "merge_v": "縦に結合",
        "merge_h": "横に結合",
        "merge_pack": "グリッド配置",
    },
}

_COLOR_LABELS_I18N: dict[str, dict[str, str]] = {
    "zh": dict(COLOR_KEYS),
    "en": {
        "accent": "Accent Blue",
        "cyan": "Cyan",
        "teal": "Teal",
        "green": "Green",
        "lime": "Lime",
        "amber": "Amber",
        "orange": "Orange",
        "red": "Red",
        "rose": "Rose",
        "purple": "Purple",
        "indigo": "Indigo",
        "slate": "Slate",
    },
    "ja": {
        "accent": "アクセント青",
        "cyan": "シアン",
        "teal": "ティール",
        "green": "グリーン",
        "lime": "ライム",
        "amber": "アンバー",
        "orange": "オレンジ",
        "red": "レッド",
        "rose": "ローズ",
        "purple": "パープル",
        "indigo": "インディゴ",
        "slate": "スレート",
    },
}


def icon_display_name(icon_key: str, lang: str | None = None) -> str:
    """Return the localized display label for ``icon_key`` in ``zh``, ``en``, or ``ja``."""
    lc = current_lang(lang)
    table = _ICON_LABELS_I18N.get(lc, _ICON_LABELS_I18N["en"])
    return table.get(icon_key, _ICON_LABELS_I18N["zh"].get(icon_key, icon_key))


def color_display_name(color_key: str, lang: str | None = None) -> str:
    """Return the localized display label for ``color_key`` in ``zh``, ``en``, or ``ja``."""
    lc = current_lang(lang)
    table = _COLOR_LABELS_I18N.get(lc, _COLOR_LABELS_I18N["en"])
    return table.get(color_key, _COLOR_LABELS_I18N["zh"].get(color_key, color_key))


def resolve_semantic_color(theme: ThemePalette, color_key: str) -> imgui.ImVec4:
    """Resolve one of the 12 semantic ``COLOR_KEYS`` adapted for dark/light themes."""
    dark = bool(theme.is_dark)
    return {
        "accent": theme.accent,
        "cyan": theme.cyan,
        "teal": theme.teal,
        "purple": theme.purple,
        "amber": theme.amber,
        "green": theme.green,
        "red": theme.red,
        "orange": ImVec4(0.98, 0.57, 0.24, 1.0) if dark else ImVec4(0.85, 0.39, 0.08, 1.0),
        "rose": ImVec4(0.96, 0.45, 0.65, 1.0) if dark else ImVec4(0.82, 0.18, 0.46, 1.0),
        "indigo": ImVec4(0.51, 0.55, 0.98, 1.0) if dark else ImVec4(0.31, 0.27, 0.85, 1.0),
        "lime": ImVec4(0.64, 0.89, 0.28, 1.0) if dark else ImVec4(0.36, 0.62, 0.09, 1.0),
        "slate": ImVec4(0.62, 0.70, 0.80, 1.0) if dark else ImVec4(0.36, 0.44, 0.54, 1.0),
    }.get(color_key, theme.accent)


# ---------------------------------------------------------------------------
# Standalone specialized vector icons (public API)
# ---------------------------------------------------------------------------
def draw_gear_icon(
    dl: imgui.ImDrawList,
    cx: float,
    cy: float,
    size: float,
    col: int,
) -> None:
    """Draw a crisp 8-tooth vector settings gear icon centered at ``(cx, cy)``."""
    r_inner = size * 0.21
    r_ring = size * 0.36
    r_tip = size * 0.50
    t = max(1.4, size * 0.11)
    dl.add_circle(ImVec2(cx, cy), r_ring, col, 20, t)
    dl.add_circle(ImVec2(cx, cy), r_inner, col, 16, max(1.2, t * 0.78))
    for k in range(8):
        ang = k * (math.pi / 4.0)
        ca, sa = math.cos(ang), math.sin(ang)
        dl.add_line(
            ImVec2(cx + ca * (r_ring + t * 0.2), cy + sa * (r_ring + t * 0.2)),
            ImVec2(cx + ca * r_tip, cy + sa * r_tip),
            col,
            max(1.8, t * 1.15),
        )


def draw_pin_icon(
    dl: imgui.ImDrawList,
    cx: float,
    cy: float,
    size: float,
    col: int,
    pinned: bool = True,
) -> None:
    """Draw a crisp vector pushpin icon (upright filled when pinned, tilted 45 deg when unpinned)."""
    r = size * 0.44
    t = max(1.4, size * 0.09)
    if pinned:
        dl.add_rect_filled(ImVec2(cx - r * 0.55, cy - r * 0.92), ImVec2(cx + r * 0.55, cy - r * 0.52), col, 1.5)
        dl.add_quad_filled(
            ImVec2(cx - r * 0.36, cy - r * 0.52),
            ImVec2(cx + r * 0.36, cy - r * 0.52),
            ImVec2(cx + r * 0.72, cy + r * 0.14),
            ImVec2(cx - r * 0.72, cy + r * 0.14),
            col,
        )
        dl.add_line(ImVec2(cx, cy + r * 0.12), ImVec2(cx, cy + r * 0.96), col, t * 1.15)
    else:
        c, s = math.cos(math.pi / 4.0), math.sin(math.pi / 4.0)

        def rot(dx: float, dy: float) -> ImVec2:
            return ImVec2(cx + dx * c - dy * s, cy + dx * s + dy * c)

        dl.add_line(rot(-r * 0.52, -r * 0.85), rot(r * 0.52, -r * 0.85), col, t * 1.15)
        dl.add_line(rot(-r * 0.34, -r * 0.85), rot(-r * 0.56, r * 0.12), col, t)
        dl.add_line(rot(r * 0.34, -r * 0.85), rot(r * 0.56, r * 0.12), col, t)
        dl.add_line(rot(-r * 0.74, r * 0.14), rot(r * 0.74, r * 0.14), col, t * 1.15)
        dl.add_line(rot(0.0, r * 0.14), rot(0.0, r * 0.96), col, t * 1.15)


# ---------------------------------------------------------------------------
# Unified scalable ImDrawList glyphs: (dl, cx, cy, r, col)
#   - r = 7.0 corresponds to the canonical 14x14 toolbar icon size (s = r / 7.0)
#   - r = size * 0.27 corresponds to the inner glyph inside draw_vector_icon()
# ---------------------------------------------------------------------------
def _stroke(r: float, mult: float = 0.215) -> float:
    return max(1.2, r * mult)


def _draw_folder(dl: imgui.ImDrawList, cx: float, cy: float, r: float, col: int) -> None:
    t = _stroke(r)
    dl.add_polyline(
        [
            ImVec2(cx - r * 0.93, cy - r * 0.65),
            ImVec2(cx - r * 0.26, cy - r * 0.65),
            ImVec2(cx - r * 0.06, cy - r * 0.40),
            ImVec2(cx + r * 0.93, cy - r * 0.40),
            ImVec2(cx + r * 0.93, cy + r * 0.72),
            ImVec2(cx - r * 0.93, cy + r * 0.72),
        ],
        col,
        t,
        imgui.ImDrawFlags_.closed,
    )


def _draw_config(dl: imgui.ImDrawList, cx: float, cy: float, r: float, col: int) -> None:
    t = _stroke(r, 0.20)
    for dy, kx in ((-0.60, -0.36), (0.0, 0.36), (0.60, -0.14)):
        ly = cy + r * dy
        dl.add_line(ImVec2(cx - r * 0.89, ly), ImVec2(cx + r * 0.89, ly), col, t)
        dl.add_circle_filled(ImVec2(cx + r * kx, ly), max(1.6, r * 0.28), col, 10)


def _draw_dev(dl: imgui.ImDrawList, cx: float, cy: float, r: float, col: int) -> None:
    t = _stroke(r)
    dl.add_polyline(
        [
            ImVec2(cx - r * 0.85, cy - r * 0.52),
            ImVec2(cx - r * 0.18, cy),
            ImVec2(cx - r * 0.85, cy + r * 0.52),
        ],
        col,
        t,
        0,
    )
    dl.add_line(ImVec2(cx + r * 0.08, cy + r * 0.52), ImVec2(cx + r * 0.88, cy + r * 0.52), col, t)


def _draw_tools(dl: imgui.ImDrawList, cx: float, cy: float, r: float, col: int) -> None:
    t = _stroke(r)
    pts = [
        ImVec2(cx + r * 0.15, cy - r * 0.92),
        ImVec2(cx - r * 0.68, cy + r * 0.08),
        ImVec2(cx + r * 0.02, cy + r * 0.08),
        ImVec2(cx - r * 0.18, cy + r * 0.92),
        ImVec2(cx + r * 0.68, cy - r * 0.12),
        ImVec2(cx - r * 0.02, cy - r * 0.12),
    ]
    dl.add_polyline(pts, col, t, imgui.ImDrawFlags_.closed)


def _draw_device(dl: imgui.ImDrawList, cx: float, cy: float, r: float, col: int) -> None:
    t = _stroke(r)
    dl.add_rect(ImVec2(cx - r, cy - r * 0.78), ImVec2(cx + r, cy + r * 0.35), col, 2.0, t)
    dl.add_line(ImVec2(cx, cy + r * 0.35), ImVec2(cx, cy + r * 0.80), col, t)
    dl.add_line(ImVec2(cx - r * 0.5, cy + r * 0.80), ImVec2(cx + r * 0.5, cy + r * 0.80), col, t)


def _draw_calc(dl: imgui.ImDrawList, cx: float, cy: float, r: float, col: int) -> None:
    t = _stroke(r)
    dl.add_line(ImVec2(cx - r * 0.85, cy - r * 0.38), ImVec2(cx - r * 0.1, cy - r * 0.38), col, t)
    dl.add_line(ImVec2(cx - r * 0.48, cy - r * 0.75), ImVec2(cx - r * 0.48, cy), col, t)
    dl.add_line(ImVec2(cx + r * 0.08, cy + r * 0.22), ImVec2(cx + r * 0.85, cy + r * 0.22), col, t)
    dl.add_line(ImVec2(cx + r * 0.08, cy + r * 0.62), ImVec2(cx + r * 0.85, cy + r * 0.62), col, t)


def _draw_commander(dl: imgui.ImDrawList, cx: float, cy: float, r: float, col: int) -> None:
    t = _stroke(r)
    for dx in (-r * 0.38, r * 0.22):
        dl.add_polyline(
            [
                ImVec2(cx + dx - r * 0.35, cy - r * 0.55),
                ImVec2(cx + dx + r * 0.25, cy),
                ImVec2(cx + dx - r * 0.35, cy + r * 0.55),
            ],
            col,
            t,
            0,
        )


def _draw_win_settings(dl: imgui.ImDrawList, cx: float, cy: float, r: float, col: int) -> None:
    g = r * 0.16
    dl.add_rect_filled(ImVec2(cx - r * 0.82, cy - r * 0.82), ImVec2(cx - g, cy - g), col, 1.2)
    dl.add_rect_filled(ImVec2(cx + g, cy - r * 0.82), ImVec2(cx + r * 0.82, cy - g), col, 1.2)
    dl.add_rect_filled(ImVec2(cx - r * 0.82, cy + g), ImVec2(cx - g, cy + r * 0.82), col, 1.2)
    dl.add_rect_filled(ImVec2(cx + g, cy + g), ImVec2(cx + r * 0.82, cy + r * 0.82), col, 1.2)


def _draw_code(dl: imgui.ImDrawList, cx: float, cy: float, r: float, col: int) -> None:
    t = _stroke(r)
    dl.add_line(ImVec2(cx - r * 0.42, cy - r * 0.45), ImVec2(cx - r * 0.85, cy), col, t)
    dl.add_line(ImVec2(cx - r * 0.85, cy), ImVec2(cx - r * 0.42, cy + r * 0.45), col, t)
    dl.add_line(ImVec2(cx + r * 0.42, cy - r * 0.45), ImVec2(cx + r * 0.85, cy), col, t)
    dl.add_line(ImVec2(cx + r * 0.85, cy), ImVec2(cx + r * 0.42, cy + r * 0.45), col, t)
    dl.add_line(ImVec2(cx + r * 0.14, cy - r * 0.62), ImVec2(cx - r * 0.14, cy + r * 0.62), col, t)


def _draw_note(dl: imgui.ImDrawList, cx: float, cy: float, r: float, col: int) -> None:
    t = _stroke(r)
    dl.add_rect(ImVec2(cx - r * 0.68, cy - r * 0.86), ImVec2(cx + r * 0.68, cy + r * 0.86), col, 2.0, t)
    dl.add_line(ImVec2(cx - r * 0.36, cy - r * 0.34), ImVec2(cx + r * 0.36, cy - r * 0.34), col, t * 0.9)
    dl.add_line(ImVec2(cx - r * 0.36, cy + r * 0.04), ImVec2(cx + r * 0.36, cy + r * 0.04), col, t * 0.9)
    dl.add_line(ImVec2(cx - r * 0.36, cy + r * 0.42), ImVec2(cx + r * 0.14, cy + r * 0.42), col, t * 0.9)


def _draw_star(dl: imgui.ImDrawList, cx: float, cy: float, r: float, col: int) -> None:
    t = _stroke(r)
    pts = []
    for k in range(10):
        ang = -math.pi * 0.5 + k * math.pi / 5.0
        rad = r * 0.90 if k % 2 == 0 else r * 0.40
        pts.append(ImVec2(cx + math.cos(ang) * rad, cy + math.sin(ang) * rad))
    for k in range(10):
        dl.add_line(pts[k], pts[(k + 1) % 10], col, t)


def _draw_link(dl: imgui.ImDrawList, cx: float, cy: float, r: float, col: int) -> None:
    t = _stroke(r)
    dl.add_rect(ImVec2(cx - r * 0.92, cy - r * 0.36), ImVec2(cx + r * 0.12, cy + r * 0.36), col, r * 0.36, t)
    dl.add_rect(ImVec2(cx - r * 0.12, cy - r * 0.36), ImVec2(cx + r * 0.92, cy + r * 0.36), col, r * 0.36, t)


def _draw_mail(dl: imgui.ImDrawList, cx: float, cy: float, r: float, col: int) -> None:
    t = _stroke(r)
    dl.add_rect(ImVec2(cx - r * 0.88, cy - r * 0.62), ImVec2(cx + r * 0.88, cy + r * 0.62), col, 2.0, t)
    dl.add_line(ImVec2(cx - r * 0.82, cy - r * 0.52), ImVec2(cx, cy + r * 0.08), col, t)
    dl.add_line(ImVec2(cx + r * 0.82, cy - r * 0.52), ImVec2(cx, cy + r * 0.08), col, t)


def _draw_key(dl: imgui.ImDrawList, cx: float, cy: float, r: float, col: int) -> None:
    t = _stroke(r)
    dl.add_circle(ImVec2(cx - r * 0.44, cy), r * 0.38, col, 16, t)
    dl.add_line(ImVec2(cx - r * 0.06, cy), ImVec2(cx + r * 0.86, cy), col, t)
    dl.add_line(ImVec2(cx + r * 0.44, cy), ImVec2(cx + r * 0.44, cy + r * 0.36), col, t)
    dl.add_line(ImVec2(cx + r * 0.78, cy), ImVec2(cx + r * 0.78, cy + r * 0.28), col, t)


def _draw_cloud(dl: imgui.ImDrawList, cx: float, cy: float, r: float, col: int) -> None:
    t = _stroke(r)
    dl.add_circle(ImVec2(cx - r * 0.42, cy + r * 0.12), r * 0.36, col, 16, t)
    dl.add_circle(ImVec2(cx + r * 0.06, cy - r * 0.14), r * 0.46, col, 18, t)
    dl.add_circle(ImVec2(cx + r * 0.52, cy + r * 0.16), r * 0.32, col, 16, t)
    dl.add_line(ImVec2(cx - r * 0.46, cy + r * 0.48), ImVec2(cx + r * 0.56, cy + r * 0.48), col, t)


def _draw_server(dl: imgui.ImDrawList, cx: float, cy: float, r: float, col: int) -> None:
    t = _stroke(r)
    dl.add_rect(ImVec2(cx - r * 0.86, cy - r * 0.76), ImVec2(cx + r * 0.86, cy - r * 0.10), col, 2.0, t)
    dl.add_rect(ImVec2(cx - r * 0.86, cy + r * 0.10), ImVec2(cx + r * 0.86, cy + r * 0.76), col, 2.0, t)
    dl.add_circle_filled(ImVec2(cx - r * 0.50, cy - r * 0.43), t * 0.75, col, 8)
    dl.add_circle_filled(ImVec2(cx - r * 0.50, cy + r * 0.43), t * 0.75, col, 8)
    dl.add_line(ImVec2(cx + r * 0.08, cy - r * 0.43), ImVec2(cx + r * 0.56, cy - r * 0.43), col, t * 0.9)
    dl.add_line(ImVec2(cx + r * 0.08, cy + r * 0.43), ImVec2(cx + r * 0.56, cy + r * 0.43), col, t * 0.9)


def _draw_chat(dl: imgui.ImDrawList, cx: float, cy: float, r: float, col: int) -> None:
    t = _stroke(r)
    dl.add_rect(ImVec2(cx - r * 0.84, cy - r * 0.72), ImVec2(cx + r * 0.84, cy + r * 0.38), col, 3.0, t)
    dl.add_line(ImVec2(cx - r * 0.34, cy + r * 0.38), ImVec2(cx - r * 0.56, cy + r * 0.82), col, t)
    dl.add_line(ImVec2(cx - r * 0.56, cy + r * 0.82), ImVec2(cx + r * 0.06, cy + r * 0.38), col, t)
    dl.add_line(ImVec2(cx - r * 0.44, cy - r * 0.24), ImVec2(cx + r * 0.44, cy - r * 0.24), col, t * 0.85)
    dl.add_line(ImVec2(cx - r * 0.44, cy + r * 0.06), ImVec2(cx + r * 0.18, cy + r * 0.06), col, t * 0.85)


def _draw_gear(dl: imgui.ImDrawList, cx: float, cy: float, r: float, col: int) -> None:
    draw_gear_icon(dl, cx, cy, r * 2.0, col)


def _draw_pin(dl: imgui.ImDrawList, cx: float, cy: float, r: float, col: int) -> None:
    draw_pin_icon(dl, cx, cy, r * 2.1, col, pinned=True)


def _draw_app(dl: imgui.ImDrawList, cx: float, cy: float, r: float, col: int) -> None:
    t = _stroke(r)
    dl.add_rect(ImVec2(cx - r * 0.9, cy - r * 0.78), ImVec2(cx + r * 0.9, cy + r * 0.78), col, 2.5, t)
    dl.add_line(ImVec2(cx - r * 0.9, cy - r * 0.28), ImVec2(cx + r * 0.9, cy - r * 0.28), col, t * 0.85)
    dl.add_circle_filled(ImVec2(cx - r * 0.52, cy - r * 0.53), t * 0.7, col, 8)


def _draw_clock(dl: imgui.ImDrawList, cx: float, cy: float, r: float, col: int) -> None:
    s = r / 7.0
    t = max(1.2, 1.5 * s)
    dl.add_circle(ImVec2(cx, cy), 6.2 * s, col, 20, t)
    dl.add_line(ImVec2(cx, cy), ImVec2(cx, cy - 3.6 * s), col, t)
    dl.add_line(ImVec2(cx, cy), ImVec2(cx + 2.8 * s, cy + 1.6 * s), col, t)


def _draw_layers(dl: imgui.ImDrawList, cx: float, cy: float, r: float, col: int) -> None:
    s = r / 7.0
    t = max(1.2, 1.4 * s)
    dl.add_polyline(
        [
            ImVec2(cx, cy - 6.0 * s),
            ImVec2(cx + 6.5 * s, cy - 2.3 * s),
            ImVec2(cx, cy + 1.2 * s),
            ImVec2(cx - 6.5 * s, cy - 2.3 * s),
        ],
        col,
        t,
        imgui.ImDrawFlags_.closed,
    )
    dl.add_polyline([ImVec2(cx - 6.2 * s, cy + 1.0 * s), ImVec2(cx, cy + 4.2 * s), ImVec2(cx + 6.2 * s, cy + 1.0 * s)], col, t, 0)
    dl.add_polyline([ImVec2(cx - 6.2 * s, cy + 3.8 * s), ImVec2(cx, cy + 7.0 * s), ImVec2(cx + 6.2 * s, cy + 3.8 * s)], col, t, 0)


def _draw_refresh(dl: imgui.ImDrawList, cx: float, cy: float, r: float, col: int) -> None:
    s = r / 7.0
    rad = 5.6 * s
    dl.path_clear()
    dl.path_arc_to(ImVec2(cx, cy), rad, -math.pi * 0.25, math.pi * 1.35, 18)
    dl.path_stroke(col, max(1.2, 1.55 * s), 0)
    ax = cx + rad * math.cos(-math.pi * 0.25)
    ay = cy + rad * math.sin(-math.pi * 0.25)
    dl.add_polyline(
        [ImVec2(ax - 3.6 * s, ay - 0.6 * s), ImVec2(ax + 0.5 * s, ay + 0.2 * s), ImVec2(ax - 0.5 * s, ay - 3.8 * s)],
        col,
        max(1.2, 1.5 * s),
        0,
    )


def _draw_sidebar(dl: imgui.ImDrawList, cx: float, cy: float, r: float, col: int) -> None:
    s = r / 7.0
    rx0, ry0, rx1, ry1 = cx - 6.8 * s, cy - 5.2 * s, cx + 6.8 * s, cy + 5.2 * s
    sx = rx0 + 4.4 * s
    dl.add_rect(ImVec2(rx0, ry0), ImVec2(rx1, ry1), col, 2.0 * s, max(1.2, 1.4 * s))
    dl.add_line(ImVec2(sx, ry0), ImVec2(sx, ry1), col, max(1.1, 1.3 * s))


def _draw_console(dl: imgui.ImDrawList, cx: float, cy: float, r: float, col: int) -> None:
    s = r / 7.0
    rx0, ry0, rx1, ry1 = cx - 6.8 * s, cy - 5.2 * s, cx + 6.8 * s, cy + 5.2 * s
    sy = ry1 - 3.8 * s
    dl.add_rect(ImVec2(rx0, ry0), ImVec2(rx1, ry1), col, 2.0 * s, max(1.2, 1.4 * s))
    dl.add_line(ImVec2(rx0, sy), ImVec2(rx1, sy), col, max(1.1, 1.3 * s))


def _draw_play(dl: imgui.ImDrawList, cx: float, cy: float, r: float, col: int) -> None:
    s = r / 7.0
    dl.add_triangle_filled(
        ImVec2(cx - 4.0 * s, cy - 5.5 * s),
        ImVec2(cx + 5.5 * s, cy),
        ImVec2(cx - 4.0 * s, cy + 5.5 * s),
        col,
    )


def _draw_stop(dl: imgui.ImDrawList, cx: float, cy: float, r: float, col: int) -> None:
    s = r / 7.0
    dl.add_rect_filled(ImVec2(cx - 4.5 * s, cy - 4.5 * s), ImVec2(cx + 4.5 * s, cy + 4.5 * s), col, 1.5 * s)


def _draw_plus(dl: imgui.ImDrawList, cx: float, cy: float, r: float, col: int) -> None:
    s = r / 7.0
    t = max(1.3, 1.7 * s)
    dl.add_line(ImVec2(cx - 5.5 * s, cy), ImVec2(cx + 5.5 * s, cy), col, t)
    dl.add_line(ImVec2(cx, cy - 5.5 * s), ImVec2(cx, cy + 5.5 * s), col, t)


def _draw_trash(dl: imgui.ImDrawList, cx: float, cy: float, r: float, col: int) -> None:
    s = r / 7.0
    t = max(1.2, 1.4 * s)
    dl.add_line(ImVec2(cx - 5.5 * s, cy - 3.5 * s), ImVec2(cx + 5.5 * s, cy - 3.5 * s), col, t)
    dl.add_line(ImVec2(cx - 2.0 * s, cy - 5.5 * s), ImVec2(cx + 2.0 * s, cy - 5.5 * s), col, t)
    dl.add_rect(ImVec2(cx - 4.2 * s, cy - 3.5 * s), ImVec2(cx + 4.2 * s, cy + 5.5 * s), col, 1.2 * s, t)
    dl.add_line(ImVec2(cx - 1.5 * s, cy - 1.2 * s), ImVec2(cx - 1.5 * s, cy + 3.2 * s), col, max(1.0, 1.2 * s))
    dl.add_line(ImVec2(cx + 1.5 * s, cy - 1.2 * s), ImVec2(cx + 1.5 * s, cy + 3.2 * s), col, max(1.0, 1.2 * s))


def _draw_copy(dl: imgui.ImDrawList, cx: float, cy: float, r: float, col: int) -> None:
    s = r / 7.0
    t = max(1.2, 1.4 * s)
    dl.add_rect(ImVec2(cx - 2.2 * s, cy - 5.2 * s), ImVec2(cx + 5.2 * s, cy + 2.8 * s), col, 1.5 * s, t)
    dl.add_polyline(
        [
            ImVec2(cx - 2.5 * s, cy - 2.0 * s),
            ImVec2(cx - 5.2 * s, cy - 2.0 * s),
            ImVec2(cx - 5.2 * s, cy + 5.5 * s),
            ImVec2(cx + 2.2 * s, cy + 5.5 * s),
            ImVec2(cx + 2.2 * s, cy + 3.0 * s),
        ],
        col,
        t,
        0,
    )


def _draw_search(dl: imgui.ImDrawList, cx: float, cy: float, r: float, col: int) -> None:
    s = r / 7.0
    dl.add_circle(ImVec2(cx - 1.4 * s, cy - 1.4 * s), 4.4 * s, col, 18, max(1.2, 1.5 * s))
    dl.add_line(ImVec2(cx + 1.8 * s, cy + 1.8 * s), ImVec2(cx + 5.8 * s, cy + 5.8 * s), col, max(1.3, 1.6 * s))


def _draw_download(dl: imgui.ImDrawList, cx: float, cy: float, r: float, col: int) -> None:
    s = r / 7.0
    t = max(1.2, 1.6 * s)
    dl.add_line(ImVec2(cx, cy - 5.5 * s), ImVec2(cx, cy + 2.2 * s), col, t)
    dl.add_polyline(
        [ImVec2(cx - 3.5 * s, cy - 1.0 * s), ImVec2(cx, cy + 2.6 * s), ImVec2(cx + 3.5 * s, cy - 1.0 * s)],
        col,
        t,
        0,
    )
    dl.add_line(ImVec2(cx - 5.5 * s, cy + 5.2 * s), ImVec2(cx + 5.5 * s, cy + 5.2 * s), col, t)


def _draw_back(dl: imgui.ImDrawList, cx: float, cy: float, r: float, col: int) -> None:
    s = r / 7.0
    t = max(1.3, 1.7 * s)
    dl.add_line(ImVec2(cx + 5.5 * s, cy), ImVec2(cx - 5.0 * s, cy), col, t)
    dl.add_line(ImVec2(cx - 5.0 * s, cy), ImVec2(cx - 0.5 * s, cy - 4.5 * s), col, t)
    dl.add_line(ImVec2(cx - 5.0 * s, cy), ImVec2(cx - 0.5 * s, cy + 4.5 * s), col, t)


def _draw_undo(dl: imgui.ImDrawList, cx: float, cy: float, r: float, col: int) -> None:
    s = r / 7.0
    t = max(1.2, 1.6 * s)
    dl.add_line(ImVec2(cx - 5.0 * s, cy - 1.5 * s), ImVec2(cx + 2.2 * s, cy - 1.5 * s), col, t)
    dl.add_line(ImVec2(cx + 2.2 * s, cy - 1.5 * s), ImVec2(cx + 5.2 * s, cy + 1.5 * s), col, t)
    dl.add_line(ImVec2(cx + 5.2 * s, cy + 1.5 * s), ImVec2(cx + 2.2 * s, cy + 4.8 * s), col, t)
    dl.add_line(ImVec2(cx + 2.2 * s, cy + 4.8 * s), ImVec2(cx - 2.5 * s, cy + 4.8 * s), col, t)
    dl.add_line(ImVec2(cx - 5.0 * s, cy - 1.5 * s), ImVec2(cx - 1.8 * s, cy - 4.8 * s), col, t)
    dl.add_line(ImVec2(cx - 5.0 * s, cy - 1.5 * s), ImVec2(cx - 1.8 * s, cy + 1.8 * s), col, t)


def _draw_redo(dl: imgui.ImDrawList, cx: float, cy: float, r: float, col: int) -> None:
    s = r / 7.0
    t = max(1.2, 1.6 * s)
    dl.add_line(ImVec2(cx + 5.0 * s, cy - 1.5 * s), ImVec2(cx - 2.2 * s, cy - 1.5 * s), col, t)
    dl.add_line(ImVec2(cx - 2.2 * s, cy - 1.5 * s), ImVec2(cx - 5.2 * s, cy + 1.5 * s), col, t)
    dl.add_line(ImVec2(cx - 5.2 * s, cy + 1.5 * s), ImVec2(cx - 2.2 * s, cy + 4.8 * s), col, t)
    dl.add_line(ImVec2(cx - 2.2 * s, cy + 4.8 * s), ImVec2(cx + 2.5 * s, cy + 4.8 * s), col, t)
    dl.add_line(ImVec2(cx + 5.0 * s, cy - 1.5 * s), ImVec2(cx + 1.8 * s, cy - 4.8 * s), col, t)
    dl.add_line(ImVec2(cx + 5.0 * s, cy - 1.5 * s), ImVec2(cx + 1.8 * s, cy + 1.8 * s), col, t)


def _draw_clear(dl: imgui.ImDrawList, cx: float, cy: float, r: float, col: int) -> None:
    s = r / 7.0
    t = max(1.3, 1.7 * s)
    dl.add_line(ImVec2(cx - 4.5 * s, cy - 4.5 * s), ImVec2(cx + 4.5 * s, cy + 4.5 * s), col, t)
    dl.add_line(ImVec2(cx + 4.5 * s, cy - 4.5 * s), ImVec2(cx - 4.5 * s, cy + 4.5 * s), col, t)


def _draw_cursor(dl: imgui.ImDrawList, cx: float, cy: float, r: float, col: int) -> None:
    s = r / 7.0
    t = max(1.2, 1.4 * s)
    pts = [
        ImVec2(cx - 3.5 * s, cy - 6.2 * s),
        ImVec2(cx - 3.5 * s, cy + 4.8 * s),
        ImVec2(cx - 0.6 * s, cy + 2.2 * s),
        ImVec2(cx + 2.2 * s, cy + 6.0 * s),
        ImVec2(cx + 3.8 * s, cy + 5.0 * s),
        ImVec2(cx + 1.0 * s, cy + 1.2 * s),
        ImVec2(cx + 4.8 * s, cy + 1.0 * s),
    ]
    for a, b in zip(pts, pts[1:] + [pts[0]]):
        dl.add_line(a, b, col, t)


def _draw_rect(dl: imgui.ImDrawList, cx: float, cy: float, r: float, col: int) -> None:
    s = r / 7.0
    dl.add_rect(ImVec2(cx - 6.0 * s, cy - 4.6 * s), ImVec2(cx + 6.0 * s, cy + 4.6 * s), col, 1.2 * s, max(1.3, 1.7 * s))


def _draw_ellipse(dl: imgui.ImDrawList, cx: float, cy: float, r: float, col: int) -> None:
    s = r / 7.0
    t = max(1.2, 1.6 * s)
    segs = 24
    pts = [
        ImVec2(cx + 6.2 * s * math.cos(2.0 * math.pi * i / segs), cy + 4.6 * s * math.sin(2.0 * math.pi * i / segs))
        for i in range(segs + 1)
    ]
    for a, b in zip(pts, pts[1:]):
        dl.add_line(a, b, col, t)


def _draw_arrow(dl: imgui.ImDrawList, cx: float, cy: float, r: float, col: int) -> None:
    s = r / 7.0
    dl.add_line(ImVec2(cx - 5.5 * s, cy + 5.5 * s), ImVec2(cx + 5.2 * s, cy - 5.2 * s), col, max(1.3, 1.7 * s))
    dl.add_triangle_filled(
        ImVec2(cx + 6.0 * s, cy - 6.0 * s),
        ImVec2(cx + 0.4 * s, cy - 5.6 * s),
        ImVec2(cx + 5.6 * s, cy - 0.4 * s),
        col,
    )


def _draw_pen(dl: imgui.ImDrawList, cx: float, cy: float, r: float, col: int) -> None:
    s = r / 7.0
    t = max(1.3, 1.8 * s)
    pts = [
        ImVec2(cx - 6.0 * s, cy + 3.5 * s),
        ImVec2(cx - 2.5 * s, cy - 3.5 * s),
        ImVec2(cx + 1.5 * s, cy + 3.0 * s),
        ImVec2(cx + 6.0 * s, cy - 3.5 * s),
    ]
    for a, b in zip(pts, pts[1:]):
        dl.add_line(a, b, col, t)


def _draw_mosaic(dl: imgui.ImDrawList, cx: float, cy: float, r: float, col: int) -> None:
    s = r / 7.0
    sz = 3.8 * s
    ox, oy = cx - sz * 1.5, cy - sz * 1.5
    for gy in range(3):
        for gx in range(3):
            if (gx + gy) % 2 == 0:
                dl.add_rect_filled(
                    ImVec2(ox + gx * sz, oy + gy * sz),
                    ImVec2(ox + (gx + 1) * sz, oy + (gy + 1) * sz),
                    col,
                )
    dl.add_rect(ImVec2(ox, oy), ImVec2(ox + sz * 3, oy + sz * 3), col, 0.8 * s, max(0.9, 1.0 * s))


def _draw_text(dl: imgui.ImDrawList, cx: float, cy: float, r: float, col: int) -> None:
    s = r / 7.0
    t = max(1.4, 1.9 * s)
    dl.add_line(ImVec2(cx - 5.2 * s, cy - 5.2 * s), ImVec2(cx + 5.2 * s, cy - 5.2 * s), col, t)
    dl.add_line(ImVec2(cx, cy - 5.2 * s), ImVec2(cx, cy + 5.6 * s), col, t)
    dl.add_line(ImVec2(cx - 2.5 * s, cy + 5.6 * s), ImVec2(cx + 2.5 * s, cy + 5.6 * s), col, max(1.2, 1.5 * s))


def _draw_fullscreen(dl: imgui.ImDrawList, cx: float, cy: float, r: float, col: int) -> None:
    s = r / 7.0
    dl.add_rect(ImVec2(cx - 6.2 * s, cy - 5.0 * s), ImVec2(cx + 6.2 * s, cy + 5.0 * s), col, 1.5 * s, max(1.2, 1.4 * s))
    dl.add_rect_filled(ImVec2(cx - 3.6 * s, cy - 2.6 * s), ImVec2(cx + 3.6 * s, cy + 2.6 * s), col, 0.8 * s)


def _draw_multi(dl: imgui.ImDrawList, cx: float, cy: float, r: float, col: int) -> None:
    s = r / 7.0
    t = max(1.2, 1.4 * s)
    dl.add_rect(ImVec2(cx - 6.0 * s, cy - 5.5 * s), ImVec2(cx + 1.5 * s, cy + 1.5 * s), col, 1.2 * s, t)
    dl.add_rect(ImVec2(cx - 1.5 * s, cy - 1.5 * s), ImVec2(cx + 6.0 * s, cy + 5.5 * s), col, 1.2 * s, t)


def _draw_magic(dl: imgui.ImDrawList, cx: float, cy: float, r: float, col: int) -> None:
    s = r / 7.0
    dl.add_line(ImVec2(cx - 5.5 * s, cy + 5.5 * s), ImVec2(cx + 1.8 * s, cy - 1.8 * s), col, max(1.3, 1.7 * s))
    sx, sy = cx + 3.2 * s, cy - 3.2 * s
    dl.add_line(ImVec2(sx, sy - 3.6 * s), ImVec2(sx, sy + 3.6 * s), col, max(1.2, 1.4 * s))
    dl.add_line(ImVec2(sx - 3.6 * s, sy), ImVec2(sx + 3.6 * s, sy), col, max(1.2, 1.4 * s))
    dl.add_circle_filled(ImVec2(cx - 3.2 * s, cy - 3.2 * s), max(0.9, 1.1 * s), col, 8)


def _draw_crosshair(dl: imgui.ImDrawList, cx: float, cy: float, r: float, col: int) -> None:
    s = r / 7.0
    rad = 6.0 * s
    seg = 3.2 * s
    t = max(1.2, 1.5 * s)
    dl.add_line(ImVec2(cx - rad, cy - rad), ImVec2(cx - rad + seg, cy - rad), col, t)
    dl.add_line(ImVec2(cx - rad, cy - rad), ImVec2(cx - rad, cy - rad + seg), col, t)
    dl.add_line(ImVec2(cx + rad, cy - rad), ImVec2(cx + rad - seg, cy - rad), col, t)
    dl.add_line(ImVec2(cx + rad, cy - rad), ImVec2(cx + rad, cy - rad + seg), col, t)
    dl.add_line(ImVec2(cx - rad, cy + rad), ImVec2(cx - rad + seg, cy + rad), col, t)
    dl.add_line(ImVec2(cx - rad, cy + rad), ImVec2(cx - rad, cy + rad - seg), col, t)
    dl.add_line(ImVec2(cx + rad, cy + rad), ImVec2(cx + rad - seg, cy + rad), col, t)
    dl.add_line(ImVec2(cx + rad, cy + rad), ImVec2(cx + rad, cy + rad - seg), col, t)
    dl.add_line(ImVec2(cx - 2.4 * s, cy), ImVec2(cx + 2.4 * s, cy), col, max(1.0, 1.2 * s))
    dl.add_line(ImVec2(cx, cy - 2.4 * s), ImVec2(cx, cy + 2.4 * s), col, max(1.0, 1.2 * s))


def _draw_uia(dl: imgui.ImDrawList, cx: float, cy: float, r: float, col: int) -> None:
    s = r / 7.0
    dl.add_rect(ImVec2(cx - 6.5 * s, cy - 5.5 * s), ImVec2(cx + 6.5 * s, cy + 5.5 * s), col, 1.8 * s, max(1.2, 1.4 * s))
    dl.add_line(ImVec2(cx - 6.5 * s, cy - 2.2 * s), ImVec2(cx + 6.5 * s, cy - 2.2 * s), col, max(1.0, 1.2 * s))
    dl.add_rect(ImVec2(cx - 4.2 * s, cy - 0.3 * s), ImVec2(cx - 0.5 * s, cy + 3.4 * s), col, 0.8 * s, max(1.0, 1.2 * s))
    dl.add_rect(ImVec2(cx + 1.0 * s, cy - 0.3 * s), ImVec2(cx + 4.4 * s, cy + 3.4 * s), col, 0.8 * s, max(1.0, 1.2 * s))


def _draw_edit_text(dl: imgui.ImDrawList, cx: float, cy: float, r: float, col: int) -> None:
    s = r / 7.0
    t = max(1.2, 1.6 * s)
    dl.add_line(ImVec2(cx - 5.5 * s, cy - 4.8 * s), ImVec2(cx + 1.5 * s, cy - 4.8 * s), col, t)
    dl.add_line(ImVec2(cx - 2.0 * s, cy - 4.8 * s), ImVec2(cx - 2.0 * s, cy + 4.8 * s), col, t)
    dl.add_line(ImVec2(cx + 1.5 * s, cy + 5.0 * s), ImVec2(cx + 5.8 * s, cy - 1.5 * s), col, t)


def _draw_merge_bbox(dl: imgui.ImDrawList, cx: float, cy: float, r: float, col: int) -> None:
    s = r / 7.0
    dl.add_rect(ImVec2(cx - 6.5 * s, cy - 5.5 * s), ImVec2(cx + 6.5 * s, cy + 5.5 * s), col, 1.5 * s, max(1.1, 1.3 * s))
    dl.add_rect_filled(ImVec2(cx - 4.5 * s, cy - 3.5 * s), ImVec2(cx - 0.5 * s, cy - 0.2 * s), col, 0.8 * s)
    dl.add_rect_filled(ImVec2(cx + 0.5 * s, cy + 0.2 * s), ImVec2(cx + 4.5 * s, cy + 3.5 * s), col, 0.8 * s)


def _draw_merge_v(dl: imgui.ImDrawList, cx: float, cy: float, r: float, col: int) -> None:
    s = r / 7.0
    dl.add_rect_filled(ImVec2(cx - 5.2 * s, cy - 5.8 * s), ImVec2(cx + 5.2 * s, cy - 1.0 * s), col, 1.0 * s)
    dl.add_rect_filled(ImVec2(cx - 5.2 * s, cy + 1.0 * s), ImVec2(cx + 5.2 * s, cy + 5.8 * s), col, 1.0 * s)


def _draw_merge_h(dl: imgui.ImDrawList, cx: float, cy: float, r: float, col: int) -> None:
    s = r / 7.0
    dl.add_rect_filled(ImVec2(cx - 5.8 * s, cy - 5.0 * s), ImVec2(cx - 1.0 * s, cy + 5.0 * s), col, 1.0 * s)
    dl.add_rect_filled(ImVec2(cx + 1.0 * s, cy - 5.0 * s), ImVec2(cx + 5.8 * s, cy + 5.0 * s), col, 1.0 * s)


def _draw_merge_pack(dl: imgui.ImDrawList, cx: float, cy: float, r: float, col: int) -> None:
    s = r / 7.0
    dl.add_rect_filled(ImVec2(cx - 6.0 * s, cy - 5.5 * s), ImVec2(cx - 0.6 * s, cy + 5.5 * s), col, 1.0 * s)
    dl.add_rect_filled(ImVec2(cx + 1.0 * s, cy - 5.5 * s), ImVec2(cx + 6.0 * s, cy - 0.8 * s), col, 1.0 * s)
    dl.add_rect_filled(ImVec2(cx + 1.0 * s, cy + 0.8 * s), ImVec2(cx + 6.0 * s, cy + 5.5 * s), col, 1.0 * s)


_GLYPH_DRAWERS: dict[str, GlyphDrawFn] = {
    "folder": _draw_folder,
    "config": _draw_config,
    "settings": _draw_config,
    "dev": _draw_dev,
    "code": _draw_code,
    "tools": _draw_tools,
    "device": _draw_device,
    "win_settings": _draw_win_settings,
    "commander": _draw_commander,
    "calc": _draw_calc,
    "app": _draw_app,
    "note": _draw_note,
    "star": _draw_star,
    "link": _draw_link,
    "mail": _draw_mail,
    "key": _draw_key,
    "cloud": _draw_cloud,
    "server": _draw_server,
    "chat": _draw_chat,
    "gear": _draw_gear,
    "pin": _draw_pin,
    "clock": _draw_clock,
    "layers": _draw_layers,
    "refresh": _draw_refresh,
    "rerun": _draw_refresh,
    "sidebar": _draw_sidebar,
    "console": _draw_console,
    "play": _draw_play,
    "stop": _draw_stop,
    "plus": _draw_plus,
    "trash": _draw_trash,
    "copy": _draw_copy,
    "search": _draw_search,
    "download": _draw_download,
    "back": _draw_back,
    "undo": _draw_undo,
    "redo": _draw_redo,
    "clear": _draw_clear,
    "cursor": _draw_cursor,
    "select": _draw_cursor,
    "rect": _draw_rect,
    "ellipse": _draw_ellipse,
    "arrow": _draw_arrow,
    "pen": _draw_pen,
    "mosaic": _draw_mosaic,
    "text": _draw_text,
    "fullscreen": _draw_fullscreen,
    "multi": _draw_multi,
    "magic": _draw_magic,
    "cv": _draw_magic,
    "crosshair": _draw_crosshair,
    "manual": _draw_crosshair,
    "uia": _draw_uia,
    "edit_text": _draw_edit_text,
    "merge_bbox": _draw_merge_bbox,
    "merge_v": _draw_merge_v,
    "merge_h": _draw_merge_h,
    "merge_pack": _draw_merge_pack,
}


def _make_default_icon_fn(glyph_fn: GlyphDrawFn) -> IconDrawFn:
    def _draw(dl: imgui.ImDrawList, cx: float, cy: float, col: int) -> None:
        glyph_fn(dl, cx, cy, 7.0, col)

    return _draw


BUILTIN_ICONS: dict[str, IconDrawFn] = {
    key: _make_default_icon_fn(fn) for key, fn in _GLYPH_DRAWERS.items()
}


def draw_builtin_icon(
    dl: imgui.ImDrawList,
    icon: str | IconDrawFn,
    cx: float,
    cy: float,
    col: int,
    *,
    size: float = 14.0,
) -> bool:
    """Draw a ``BUILTIN_ICONS`` key (scaled to ``size``) or custom ``IconDrawFn`` centered at ``(cx, cy)``."""
    if callable(icon):
        icon(dl, cx, cy, col)
        return True
    glyph_fn = _GLYPH_DRAWERS.get(str(icon))
    if glyph_fn is None:
        return False
    glyph_fn(dl, cx, cy, max(2.0, float(size) * 0.5), col)
    return True


def draw_vector_icon(
    dl: imgui.ImDrawList,
    x: float,
    y: float,
    size: float,
    icon_key: str,
    color_key: str,
    theme: ThemePalette,
) -> None:
    """Draw a unified squircle vector icon badge at ``(x, y)`` of size ``size x size``."""
    col_vec = resolve_semantic_color(theme, color_key)
    bg_alpha = 0.20 if theme.is_dark else 0.14
    bd_alpha = 0.45 if theme.is_dark else 0.35

    p0 = ImVec2(x, y)
    p1 = ImVec2(x + size, y + size)
    rounding = max(5.0, size * 0.25)
    dl.add_rect_filled(p0, p1, u32(with_alpha(col_vec, bg_alpha)), rounding)
    dl.add_rect(p0, p1, u32(with_alpha(col_vec, bd_alpha)), rounding, 1.0)

    cx = x + size * 0.5
    cy = y + size * 0.5
    r = size * 0.27
    fg = u32(col_vec)

    glyph_fn = _GLYPH_DRAWERS.get(icon_key, _draw_app)
    glyph_fn(dl, cx, cy, r, fg)


def icon_picker_combo(
    widget_id: str,
    current_key: str,
    theme: ThemePalette,
    *,
    color_key: str = "accent",
    width: float = -1.0,
    lang: str | None = None,
) -> tuple[bool, str]:
    """Combo box displaying each vector icon directly in both the preview button and dropdown rows."""
    lc = current_lang(lang)
    key_map = dict(ICON_KEYS)
    cur_key = current_key if current_key in key_map else ICON_KEYS[0][0]
    cur_lbl = icon_display_name(cur_key, lc)

    parent_dl = imgui.get_window_draw_list()
    p0 = imgui.get_cursor_screen_pos()
    fh = imgui.get_frame_height()
    if width != 0.0:
        imgui.set_next_item_width(width)

    changed = False
    if imgui.begin_combo(widget_id, f"      {cur_lbl}"):
        pop_dl = imgui.get_window_draw_list()
        row_h = max(24.0, imgui.get_text_line_height() + 8.0)
        for key, _lbl_zh in ICON_KEYS:
            lbl = icon_display_name(key, lc)
            rp = imgui.get_cursor_screen_pos()
            is_sel = key == cur_key
            if imgui.selectable(f"      {lbl}##{widget_id}_{key}", is_sel, 0, ImVec2(0.0, row_h))[0]:
                cur_key = key
                changed = True
            if is_sel:
                imgui.set_item_default_focus()
            draw_vector_icon(pop_dl, rp.x + 4.0, rp.y + (row_h - 18.0) * 0.5, 18.0, key, color_key, theme)
        imgui.end_combo()

    icon_sz = min(18.0, max(14.0, fh - 6.0))
    draw_vector_icon(parent_dl, p0.x + 6.0, p0.y + (fh - icon_sz) * 0.5, icon_sz, cur_key, color_key, theme)
    return changed, cur_key


def color_picker_combo(
    widget_id: str,
    current_key: str,
    theme: ThemePalette,
    *,
    width: float = -1.0,
    lang: str | None = None,
) -> tuple[bool, str]:
    """Combo box displaying each theme color swatch directly in both the preview button and dropdown rows."""
    lc = current_lang(lang)
    key_map = dict(COLOR_KEYS)
    cur_key = current_key if current_key in key_map else COLOR_KEYS[0][0]
    cur_lbl = color_display_name(cur_key, lc)

    parent_dl = imgui.get_window_draw_list()
    p0 = imgui.get_cursor_screen_pos()
    fh = imgui.get_frame_height()
    if width != 0.0:
        imgui.set_next_item_width(width)

    changed = False
    if imgui.begin_combo(widget_id, f"     {cur_lbl}"):
        pop_dl = imgui.get_window_draw_list()
        row_h = max(22.0, imgui.get_text_line_height() + 6.0)
        sw = 13.0
        for key, _lbl_zh in COLOR_KEYS:
            lbl = color_display_name(key, lc)
            rp = imgui.get_cursor_screen_pos()
            is_sel = key == cur_key
            if imgui.selectable(f"     {lbl}##{widget_id}_{key}", is_sel, 0, ImVec2(0.0, row_h))[0]:
                cur_key = key
                changed = True
            if is_sel:
                imgui.set_item_default_focus()
            col = resolve_semantic_color(theme, key)
            sy = rp.y + (row_h - sw) * 0.5
            pop_dl.add_rect_filled(ImVec2(rp.x + 5.0, sy), ImVec2(rp.x + 5.0 + sw, sy + sw), u32(col), 3.0)
            pop_dl.add_rect(
                ImVec2(rp.x + 5.0, sy),
                ImVec2(rp.x + 5.0 + sw, sy + sw),
                u32(with_alpha(theme.text, 0.25)),
                3.0,
                1.0,
            )
        imgui.end_combo()

    sw = min(14.0, max(10.0, fh - 8.0))
    sy = p0.y + (fh - sw) * 0.5
    cur_col = resolve_semantic_color(theme, cur_key)
    parent_dl.add_rect_filled(ImVec2(p0.x + 7.0, sy), ImVec2(p0.x + 7.0 + sw, sy + sw), u32(cur_col), 3.0)
    parent_dl.add_rect(
        ImVec2(p0.x + 7.0, sy),
        ImVec2(p0.x + 7.0 + sw, sy + sw),
        u32(with_alpha(theme.text, 0.25)),
        3.0,
        1.0,
    )
    return changed, cur_key
