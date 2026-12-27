"""Zero-font-dependency vector icon library and live-preview icon/color picker combos."""

from __future__ import annotations

import math

from imgui_bundle import ImVec2, ImVec4, imgui

from ..theme import ThemePalette, u32, with_alpha

ICON_KEYS: tuple[tuple[str, str], ...] = (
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
    t = max(1.4, size * 0.058)

    if icon_key == "folder":
        pts = [
            ImVec2(cx - r, cy - r * 0.75),
            ImVec2(cx - r * 0.15, cy - r * 0.75),
            ImVec2(cx + r * 0.08, cy - r * 0.42),
            ImVec2(cx + r, cy - r * 0.42),
            ImVec2(cx + r, cy + r * 0.78),
            ImVec2(cx - r, cy + r * 0.78),
            ImVec2(cx - r, cy - r * 0.75),
        ]
        dl.add_polyline(pts, fg, t, 0)

    elif icon_key == "config":
        y1, y2 = cy - r * 0.42, cy + r * 0.42
        dl.add_line(ImVec2(cx - r, y1), ImVec2(cx + r, y1), fg, t)
        dl.add_line(ImVec2(cx - r, y2), ImVec2(cx + r, y2), fg, t)
        dl.add_circle_filled(ImVec2(cx - r * 0.3, y1), t * 1.45, fg, 12)
        dl.add_circle_filled(ImVec2(cx + r * 0.35, y2), t * 1.45, fg, 12)

    elif icon_key == "dev":
        dl.add_polyline(
            [
                ImVec2(cx - r * 0.85, cy - r * 0.52),
                ImVec2(cx - r * 0.18, cy),
                ImVec2(cx - r * 0.85, cy + r * 0.52),
            ],
            fg,
            t,
            0,
        )
        dl.add_line(ImVec2(cx + r * 0.08, cy + r * 0.52), ImVec2(cx + r * 0.88, cy + r * 0.52), fg, t)

    elif icon_key == "tools":
        pts = [
            ImVec2(cx + r * 0.15, cy - r * 0.92),
            ImVec2(cx - r * 0.68, cy + r * 0.08),
            ImVec2(cx + r * 0.02, cy + r * 0.08),
            ImVec2(cx - r * 0.18, cy + r * 0.92),
            ImVec2(cx + r * 0.68, cy - r * 0.12),
            ImVec2(cx - r * 0.02, cy - r * 0.12),
            ImVec2(cx + r * 0.15, cy - r * 0.92),
        ]
        dl.add_polyline(pts, fg, t, 0)

    elif icon_key == "device":
        dl.add_rect(ImVec2(cx - r, cy - r * 0.78), ImVec2(cx + r, cy + r * 0.35), fg, 2.0, t)
        dl.add_line(ImVec2(cx, cy + r * 0.35), ImVec2(cx, cy + r * 0.80), fg, t)
        dl.add_line(ImVec2(cx - r * 0.5, cy + r * 0.80), ImVec2(cx + r * 0.5, cy + r * 0.80), fg, t)

    elif icon_key == "calc":
        dl.add_line(ImVec2(cx - r * 0.85, cy - r * 0.38), ImVec2(cx - r * 0.1, cy - r * 0.38), fg, t)
        dl.add_line(ImVec2(cx - r * 0.48, cy - r * 0.75), ImVec2(cx - r * 0.48, cy), fg, t)
        dl.add_line(ImVec2(cx + r * 0.08, cy + r * 0.22), ImVec2(cx + r * 0.85, cy + r * 0.22), fg, t)
        dl.add_line(ImVec2(cx + r * 0.08, cy + r * 0.62), ImVec2(cx + r * 0.85, cy + r * 0.62), fg, t)

    elif icon_key == "commander":
        for dx in (-r * 0.38, r * 0.22):
            dl.add_polyline(
                [
                    ImVec2(cx + dx - r * 0.35, cy - r * 0.55),
                    ImVec2(cx + dx + r * 0.25, cy),
                    ImVec2(cx + dx - r * 0.35, cy + r * 0.55),
                ],
                fg,
                t,
                0,
            )

    elif icon_key == "win_settings":
        g = r * 0.16
        dl.add_rect_filled(ImVec2(cx - r * 0.82, cy - r * 0.82), ImVec2(cx - g, cy - g), fg, 1.2)
        dl.add_rect_filled(ImVec2(cx + g, cy - r * 0.82), ImVec2(cx + r * 0.82, cy - g), fg, 1.2)
        dl.add_rect_filled(ImVec2(cx - r * 0.82, cy + g), ImVec2(cx - g, cy + r * 0.82), fg, 1.2)
        dl.add_rect_filled(ImVec2(cx + g, cy + g), ImVec2(cx + r * 0.82, cy + r * 0.82), fg, 1.2)

    elif icon_key == "code":
        dl.add_line(ImVec2(cx - r * 0.42, cy - r * 0.45), ImVec2(cx - r * 0.85, cy), fg, t)
        dl.add_line(ImVec2(cx - r * 0.85, cy), ImVec2(cx - r * 0.42, cy + r * 0.45), fg, t)
        dl.add_line(ImVec2(cx + r * 0.42, cy - r * 0.45), ImVec2(cx + r * 0.85, cy), fg, t)
        dl.add_line(ImVec2(cx + r * 0.85, cy), ImVec2(cx + r * 0.42, cy + r * 0.45), fg, t)
        dl.add_line(ImVec2(cx + r * 0.14, cy - r * 0.62), ImVec2(cx - r * 0.14, cy + r * 0.62), fg, t)

    elif icon_key == "note":
        dl.add_rect(ImVec2(cx - r * 0.68, cy - r * 0.86), ImVec2(cx + r * 0.68, cy + r * 0.86), fg, 2.0, t)
        dl.add_line(ImVec2(cx - r * 0.36, cy - r * 0.34), ImVec2(cx + r * 0.36, cy - r * 0.34), fg, t * 0.9)
        dl.add_line(ImVec2(cx - r * 0.36, cy + r * 0.04), ImVec2(cx + r * 0.36, cy + r * 0.04), fg, t * 0.9)
        dl.add_line(ImVec2(cx - r * 0.36, cy + r * 0.42), ImVec2(cx + r * 0.14, cy + r * 0.42), fg, t * 0.9)

    elif icon_key == "star":
        pts = []
        for k in range(10):
            ang = -math.pi * 0.5 + k * math.pi / 5.0
            rad = r * 0.90 if k % 2 == 0 else r * 0.40
            pts.append(ImVec2(cx + math.cos(ang) * rad, cy + math.sin(ang) * rad))
        for k in range(10):
            dl.add_line(pts[k], pts[(k + 1) % 10], fg, t)

    elif icon_key == "link":
        dl.add_rect(ImVec2(cx - r * 0.92, cy - r * 0.36), ImVec2(cx + r * 0.12, cy + r * 0.36), fg, r * 0.36, t)
        dl.add_rect(ImVec2(cx - r * 0.12, cy - r * 0.36), ImVec2(cx + r * 0.92, cy + r * 0.36), fg, r * 0.36, t)

    elif icon_key == "mail":
        dl.add_rect(ImVec2(cx - r * 0.88, cy - r * 0.62), ImVec2(cx + r * 0.88, cy + r * 0.62), fg, 2.0, t)
        dl.add_line(ImVec2(cx - r * 0.82, cy - r * 0.52), ImVec2(cx, cy + r * 0.08), fg, t)
        dl.add_line(ImVec2(cx + r * 0.82, cy - r * 0.52), ImVec2(cx, cy + r * 0.08), fg, t)

    elif icon_key == "key":
        dl.add_circle(ImVec2(cx - r * 0.44, cy), r * 0.38, fg, 16, t)
        dl.add_line(ImVec2(cx - r * 0.06, cy), ImVec2(cx + r * 0.86, cy), fg, t)
        dl.add_line(ImVec2(cx + r * 0.44, cy), ImVec2(cx + r * 0.44, cy + r * 0.36), fg, t)
        dl.add_line(ImVec2(cx + r * 0.78, cy), ImVec2(cx + r * 0.78, cy + r * 0.28), fg, t)

    elif icon_key == "cloud":
        dl.add_circle(ImVec2(cx - r * 0.42, cy + r * 0.12), r * 0.36, fg, 16, t)
        dl.add_circle(ImVec2(cx + r * 0.06, cy - r * 0.14), r * 0.46, fg, 18, t)
        dl.add_circle(ImVec2(cx + r * 0.52, cy + r * 0.16), r * 0.32, fg, 16, t)
        dl.add_line(ImVec2(cx - r * 0.46, cy + r * 0.48), ImVec2(cx + r * 0.56, cy + r * 0.48), fg, t)

    elif icon_key == "server":
        dl.add_rect(ImVec2(cx - r * 0.86, cy - r * 0.76), ImVec2(cx + r * 0.86, cy - r * 0.10), fg, 2.0, t)
        dl.add_rect(ImVec2(cx - r * 0.86, cy + r * 0.10), ImVec2(cx + r * 0.86, cy + r * 0.76), fg, 2.0, t)
        dl.add_circle_filled(ImVec2(cx - r * 0.50, cy - r * 0.43), t * 0.75, fg, 8)
        dl.add_circle_filled(ImVec2(cx - r * 0.50, cy + r * 0.43), t * 0.75, fg, 8)
        dl.add_line(ImVec2(cx + r * 0.08, cy - r * 0.43), ImVec2(cx + r * 0.56, cy - r * 0.43), fg, t * 0.9)
        dl.add_line(ImVec2(cx + r * 0.08, cy + r * 0.43), ImVec2(cx + r * 0.56, cy + r * 0.43), fg, t * 0.9)

    elif icon_key == "chat":
        dl.add_rect(ImVec2(cx - r * 0.84, cy - r * 0.72), ImVec2(cx + r * 0.84, cy + r * 0.38), fg, 3.0, t)
        dl.add_line(ImVec2(cx - r * 0.34, cy + r * 0.38), ImVec2(cx - r * 0.56, cy + r * 0.82), fg, t)
        dl.add_line(ImVec2(cx - r * 0.56, cy + r * 0.82), ImVec2(cx + r * 0.06, cy + r * 0.38), fg, t)
        dl.add_line(ImVec2(cx - r * 0.44, cy - r * 0.24), ImVec2(cx + r * 0.44, cy - r * 0.24), fg, t * 0.85)
        dl.add_line(ImVec2(cx - r * 0.44, cy + r * 0.06), ImVec2(cx + r * 0.18, cy + r * 0.06), fg, t * 0.85)

    elif icon_key == "gear":
        draw_gear_icon(dl, cx, cy, r * 2.0, fg)

    elif icon_key == "pin":
        draw_pin_icon(dl, cx, cy, r * 2.1, fg, pinned=True)

    else:
        from .toolbar import BUILTIN_ICONS

        builtin_fn = BUILTIN_ICONS.get(icon_key)
        if builtin_fn is not None:
            builtin_fn(dl, cx, cy, fg)
        else:  # "app" fallback
            dl.add_rect(ImVec2(cx - r * 0.9, cy - r * 0.78), ImVec2(cx + r * 0.9, cy + r * 0.78), fg, 2.5, t)
            dl.add_line(ImVec2(cx - r * 0.9, cy - r * 0.28), ImVec2(cx + r * 0.9, cy - r * 0.28), fg, t * 0.85)
            dl.add_circle_filled(ImVec2(cx - r * 0.52, cy - r * 0.53), t * 0.7, fg, 8)


def icon_picker_combo(
    widget_id: str,
    current_key: str,
    theme: ThemePalette,
    *,
    color_key: str = "accent",
    width: float = -1.0,
) -> tuple[bool, str]:
    """Combo box displaying each vector icon directly in both the preview button and dropdown rows."""
    key_map = dict(ICON_KEYS)
    cur_key = current_key if current_key in key_map else ICON_KEYS[0][0]
    cur_lbl = key_map[cur_key]

    parent_dl = imgui.get_window_draw_list()
    p0 = imgui.get_cursor_screen_pos()
    fh = imgui.get_frame_height()
    if width != 0.0:
        imgui.set_next_item_width(width)

    changed = False
    if imgui.begin_combo(widget_id, f"      {cur_lbl}"):
        pop_dl = imgui.get_window_draw_list()
        row_h = max(24.0, imgui.get_text_line_height() + 8.0)
        for key, lbl in ICON_KEYS:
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
) -> tuple[bool, str]:
    """Combo box displaying each theme color swatch directly in both the preview button and dropdown rows."""
    key_map = dict(COLOR_KEYS)
    cur_key = current_key if current_key in key_map else COLOR_KEYS[0][0]
    cur_lbl = key_map[cur_key]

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
        for key, lbl in COLOR_KEYS:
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
