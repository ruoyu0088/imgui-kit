"""Global unified theme system & registry for imgui-kit.

Contains 12 standardized themes collected across all workspace projects
(8 dark, 4 light), plus dynamic registration via ``palette_from_dict`` /
``register_theme`` and safe ``setup_imgui_style`` + ``pre_new_frame`` helpers.
"""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass, fields
from typing import Any, Callable, Iterable, Mapping

from imgui_bundle import hello_imgui, imgui


def hex_to_vec4(h: str, a: float = 1.0) -> imgui.ImVec4:
    """Parse ``#RRGGBB`` or ``#RRGGBBAA`` into an ``ImVec4``."""
    s = h.strip().lstrip("#")
    if len(s) == 3:
        s = "".join(c * 2 for c in s)
    r = int(s[0:2], 16) / 255.0
    g = int(s[2:4], 16) / 255.0
    b = int(s[4:6], 16) / 255.0
    if len(s) == 8:
        a = int(s[6:8], 16) / 255.0
    return imgui.ImVec4(r, g, b, a)


def blend_vec4(c1: imgui.ImVec4, c2: imgui.ImVec4, t: float) -> imgui.ImVec4:
    """Linearly interpolate between two ImVec4 colors (t in [0, 1])."""
    t = max(0.0, min(1.0, float(t)))
    return imgui.ImVec4(
        c1.x + (c2.x - c1.x) * t,
        c1.y + (c2.y - c1.y) * t,
        c1.z + (c2.z - c1.z) * t,
        c1.w + (c2.w - c1.w) * t,
    )


def with_alpha(c: imgui.ImVec4, a: float) -> imgui.ImVec4:
    """Return a copy of ``col`` with its alpha channel replaced by ``alpha``."""
    return imgui.ImVec4(c.x, c.y, c.z, max(0.0, min(1.0, float(a))))


def luminance(c: imgui.ImVec4) -> float:
    """Relative sRGB perceived luminance in [0, 1]."""
    return 0.2126 * c.x + 0.7152 * c.y + 0.0722 * c.z


def contrast_text(bg: imgui.ImVec4) -> imgui.ImVec4:
    """Return crisp dark or white text color with high contrast against ``bg``."""
    return hex_to_vec4("#0B0F14") if luminance(bg) > 0.52 else hex_to_vec4("#FFFFFF")


def u32(c: imgui.ImVec4) -> int:
    """Convert an ``ImVec4`` color into a packed ImGui ``ImU32`` integer."""
    return imgui.get_color_u32(c)


def _to_vec2(val: tuple[float, float] | list[float] | imgui.ImVec2) -> imgui.ImVec2:
    if isinstance(val, imgui.ImVec2):
        return imgui.ImVec2(val.x, val.y)
    return imgui.ImVec2(float(val[0]), float(val[1]))


def _to_vec4(val: imgui.ImVec4 | str | tuple[float, ...] | list[float]) -> imgui.ImVec4:
    if isinstance(val, imgui.ImVec4):
        return imgui.ImVec4(val.x, val.y, val.z, val.w)
    if isinstance(val, str):
        return hex_to_vec4(val)
    if len(val) == 3:
        return imgui.ImVec4(float(val[0]), float(val[1]), float(val[2]), 1.0)
    return imgui.ImVec4(float(val[0]), float(val[1]), float(val[2]), float(val[3]))


def _resolve_col(col: imgui.Col_ | str) -> imgui.Col_:
    if isinstance(col, str):
        return getattr(imgui.Col_, col.strip().lower())
    return col


@dataclass(frozen=True)
class ThemeConfig:
    """App-level pinned theme overrides applied on top of every selected theme.

    Any non-``None`` field is always re-applied after a ``ThemePalette`` is
    applied (both on startup and on every theme switch), allowing an app to
    lock specific layout/style metrics (e.g. ``item_spacing``, ``frame_padding``,
    ``window_padding``, rounding, borders) or colors regardless of which theme
    the user chooses.
    """

    # Spacing & padding
    window_padding: tuple[float, float] | imgui.ImVec2 | None = None
    frame_padding: tuple[float, float] | imgui.ImVec2 | None = None
    item_spacing: tuple[float, float] | imgui.ImVec2 | None = None
    item_inner_spacing: tuple[float, float] | imgui.ImVec2 | None = None
    cell_padding: tuple[float, float] | imgui.ImVec2 | None = None
    touch_extra_padding: tuple[float, float] | imgui.ImVec2 | None = None
    indent_spacing: float | None = None

    # Rounding
    window_rounding: float | None = None
    child_rounding: float | None = None
    frame_rounding: float | None = None
    popup_rounding: float | None = None
    scrollbar_rounding: float | None = None
    grab_rounding: float | None = None
    tab_rounding: float | None = None

    # Borders & sizes
    window_border_size: float | None = None
    child_border_size: float | None = None
    popup_border_size: float | None = None
    frame_border_size: float | None = None
    tab_border_size: float | None = None
    scrollbar_size: float | None = None
    grab_min_size: float | None = None

    # Generic escape hatches
    style_overrides: Mapping[str, Any] | None = None
    color_overrides: Mapping[imgui.Col_ | str, imgui.ImVec4 | str | tuple[float, ...]] | None = None
    post_apply: Callable[[imgui.Style, ThemePalette | None], None] | None = None

    _VEC2_FIELDS = (
        "window_padding",
        "frame_padding",
        "item_spacing",
        "item_inner_spacing",
        "cell_padding",
        "touch_extra_padding",
    )
    _FLOAT_FIELDS = (
        "indent_spacing",
        "window_rounding",
        "child_rounding",
        "frame_rounding",
        "popup_rounding",
        "scrollbar_rounding",
        "grab_rounding",
        "tab_rounding",
        "window_border_size",
        "child_border_size",
        "popup_border_size",
        "frame_border_size",
        "tab_border_size",
        "scrollbar_size",
        "grab_min_size",
    )

    @classmethod
    def from_mapping(cls, data: Mapping[str, Any]) -> ThemeConfig:
        """Build a ``ThemeConfig`` from a dict; unknown keys go into ``style_overrides``."""
        known = {f.name for f in fields(cls)}
        kwargs: dict[str, Any] = {}
        extra: dict[str, Any] = {}
        for key, value in data.items():
            if key in known:
                kwargs[key] = value
            else:
                extra[key] = value
        if extra:
            merged_extra = dict(kwargs.get("style_overrides") or {})
            merged_extra.update(extra)
            kwargs["style_overrides"] = merged_extra
        return cls(**kwargs)

    def apply(
        self,
        style: imgui.Style | None = None,
        palette: ThemePalette | None = None,
    ) -> None:
        """Apply all non-``None`` overrides onto ``style`` (defaults to ``imgui.get_style()``)."""
        if style is None:
            style = imgui.get_style()

        for attr in self._VEC2_FIELDS:
            val = getattr(self, attr)
            if val is not None:
                setattr(style, attr, _to_vec2(val))

        for attr in self._FLOAT_FIELDS:
            val = getattr(self, attr)
            if val is not None:
                setattr(style, attr, float(val))

        if self.style_overrides:
            for attr, val in self.style_overrides.items():
                if val is None:
                    continue
                if isinstance(val, (tuple, list)) and len(val) == 2:
                    cur = getattr(style, attr, None)
                    if isinstance(cur, imgui.ImVec2):
                        setattr(style, attr, _to_vec2(val))
                        continue
                setattr(style, attr, val)

        if self.color_overrides:
            sc = style.set_color_
            for col_key, col_val in self.color_overrides.items():
                if col_val is None:
                    continue
                sc(_resolve_col(col_key), _to_vec4(col_val))

        if self.post_apply is not None:
            self.post_apply(style, palette)


def coerce_theme_config(config: ThemeConfig | Mapping[str, Any] | None) -> ThemeConfig | None:
    """Normalize ``ThemeConfig``, mapping, or ``None`` into ``ThemeConfig | None``."""
    if config is None or isinstance(config, ThemeConfig):
        return config
    if isinstance(config, Mapping):
        return ThemeConfig.from_mapping(config)
    raise TypeError(f"Expected ThemeConfig, mapping, or None, got {type(config).__name__}")


@dataclass(frozen=True)
class ThemePalette:
    """Complete color palette and style descriptor for an ``imgui-kit`` theme."""
    name: str
    display_name: str
    is_dark: bool

    # Surfaces
    window_bg: imgui.ImVec4
    card_bg: imgui.ImVec4
    surface_alt: imgui.ImVec4
    popup_bg: imgui.ImVec4
    input_bg: imgui.ImVec4
    input_hover: imgui.ImVec4
    input_active: imgui.ImVec4
    border: imgui.ImVec4

    # Text
    text: imgui.ImVec4
    text_muted: imgui.ImVec4
    text_on_accent: imgui.ImVec4
    text_on_success: imgui.ImVec4
    text_on_danger: imgui.ImVec4

    # Accent
    accent: imgui.ImVec4
    accent_hover: imgui.ImVec4
    accent_active: imgui.ImVec4

    # Semantic status colors
    cyan: imgui.ImVec4
    green: imgui.ImVec4
    green_hover: imgui.ImVec4
    green_active: imgui.ImVec4
    red: imgui.ImVec4
    red_hover: imgui.ImVec4
    red_active: imgui.ImVec4
    amber: imgui.ImVec4
    purple: imgui.ImVec4
    purple_hover: imgui.ImVec4
    teal: imgui.ImVec4
    teal_hover: imgui.ImVec4

    # Interactive controls
    btn_neutral: imgui.ImVec4
    btn_neutral_hover: imgui.ImVec4
    btn_neutral_active: imgui.ImVec4
    header: imgui.ImVec4
    header_hover: imgui.ImVec4
    header_active: imgui.ImVec4
    tab_inactive: imgui.ImVec4
    tab_hover: imgui.ImVec4
    tab_active: imgui.ImVec4
    tab_dimmed_selected: imgui.ImVec4
    table_header: imgui.ImVec4
    table_row_alt: imgui.ImVec4
    modal_dim: imgui.ImVec4

    # Console / Stats / Editor / Canvas
    stats_bg: imgui.ImVec4
    log_text: imgui.ImVec4
    log_ok: imgui.ImVec4
    log_err: imgui.ImVec4
    log_cmd: imgui.ImVec4
    log_dim: imgui.ImVec4
    editor_line_fill: imgui.ImVec4
    editor_line_edge: imgui.ImVec4
    highlight: imgui.ImVec4
    highlight_fg: imgui.ImVec4
    card_selected_border: imgui.ImVec4
    canvas_bg: imgui.ImVec4
    canvas_gap: imgui.ImVec4

    aliases: tuple[str, ...] = ()

    @property
    def is_light(self) -> bool:
        """Return ``True`` when this palette is a light theme."""
        return not self.is_dark

    # Common convenience aliases used across apps
    @property
    def bg(self) -> imgui.ImVec4:
        """Alias for ``window_bg``."""
        return self.window_bg

    @property
    def surface(self) -> imgui.ImVec4:
        """Alias for ``card_bg``."""
        return self.card_bg

    @property
    def text_dim(self) -> imgui.ImVec4:
        """Alias for ``text_muted``."""
        return self.text_muted

    @property
    def success(self) -> imgui.ImVec4:
        """Alias for ``green``."""
        return self.green

    @property
    def warning(self) -> imgui.ImVec4:
        """Alias for ``amber``."""
        return self.amber

    @property
    def danger(self) -> imgui.ImVec4:
        """Alias for ``red``."""
        return self.red

    @property
    def danger_hover(self) -> imgui.ImVec4:
        """Alias for ``red_hover``."""
        return self.red_hover

    @property
    def danger_active(self) -> imgui.ImVec4:
        """Alias for ``red_active``."""
        return self.red_active

    @property
    def info(self) -> imgui.ImVec4:
        """Alias for ``cyan``."""
        return self.cyan

    @property
    def gold(self) -> imgui.ImVec4:
        """Alias for ``amber``."""
        return self.amber

    @property
    def log_bg(self) -> imgui.ImVec4:
        """Alias for ``stats_bg``."""
        return self.stats_bg

    def u32(self, color: imgui.ImVec4) -> int:
        """Convert an ``ImVec4`` color to packed ``ImU32``."""
        return imgui.get_color_u32(color)

    def apply(self, config: ThemeConfig | Mapping[str, Any] | None = None) -> None:
        """Apply this palette (and optional ``ThemeConfig`` overrides) to the active ImGui style."""
        style = imgui.get_style()
        if self.is_dark:
            imgui.style_colors_dark(style)
        else:
            imgui.style_colors_light(style)

        style.window_rounding = 8.0
        style.child_rounding = 8.0
        style.frame_rounding = 6.0
        style.popup_rounding = 6.0
        style.scrollbar_rounding = 6.0
        style.grab_rounding = 6.0
        style.tab_rounding = 6.0
        style.window_padding = imgui.ImVec2(12.0, 10.0)
        style.frame_padding = imgui.ImVec2(10.0, 5.0)
        style.item_spacing = imgui.ImVec2(8.0, 7.0)
        style.item_inner_spacing = imgui.ImVec2(6.0, 4.0)
        style.child_border_size = 1.0
        style.frame_border_size = 1.0 if self.is_light else 0.0
        style.scrollbar_size = 11.0

        sc = style.set_color_
        sc(imgui.Col_.window_bg, self.window_bg)
        sc(imgui.Col_.child_bg, self.card_bg)
        sc(imgui.Col_.popup_bg, self.popup_bg)
        sc(imgui.Col_.border, self.border)
        sc(imgui.Col_.border_shadow, imgui.ImVec4(0.0, 0.0, 0.0, 0.0))
        sc(imgui.Col_.text, self.text)
        sc(imgui.Col_.text_disabled, self.text_muted)

        sc(imgui.Col_.frame_bg, self.input_bg)
        sc(imgui.Col_.frame_bg_hovered, self.input_hover)
        sc(imgui.Col_.frame_bg_active, self.input_active)

        sc(imgui.Col_.button, self.btn_neutral)
        sc(imgui.Col_.button_hovered, self.btn_neutral_hover)
        sc(imgui.Col_.button_active, self.btn_neutral_active)

        sc(imgui.Col_.header, self.header)
        sc(imgui.Col_.header_hovered, self.header_hover)
        sc(imgui.Col_.header_active, self.header_active)

        sc(imgui.Col_.check_mark, self.cyan if self.is_dark else self.accent)
        sc(imgui.Col_.slider_grab, self.accent)
        sc(imgui.Col_.slider_grab_active, self.accent_hover)

        sc(imgui.Col_.tab, self.tab_inactive)
        sc(imgui.Col_.tab_hovered, self.tab_hover)
        sc(imgui.Col_.tab_selected, self.tab_active)
        sc(imgui.Col_.tab_dimmed, self.tab_inactive)
        sc(imgui.Col_.tab_dimmed_selected, self.tab_dimmed_selected)

        sc(imgui.Col_.table_header_bg, self.table_header)
        sc(imgui.Col_.table_border_strong, self.border)
        sc(imgui.Col_.table_border_light, with_alpha(self.border, 0.55))
        sc(imgui.Col_.table_row_bg, imgui.ImVec4(0.0, 0.0, 0.0, 0.0))
        sc(imgui.Col_.table_row_bg_alt, self.table_row_alt)

        sc(imgui.Col_.title_bg, self.card_bg)
        sc(imgui.Col_.title_bg_active, self.card_bg)
        sc(imgui.Col_.separator, self.border)
        sc(imgui.Col_.separator_hovered, self.accent)
        sc(imgui.Col_.separator_active, self.accent_hover)
        sc(imgui.Col_.modal_window_dim_bg, self.modal_dim)
        sc(imgui.Col_.text_selected_bg, with_alpha(self.accent, 0.35))
        sc(imgui.Col_.nav_cursor, self.accent)

        cfg = coerce_theme_config(config)
        if cfg is not None:
            cfg.apply(style, self)


def _make_theme(
    *,
    name: str,
    display_name: str,
    is_dark: bool,
    window_bg: str,
    card_bg: str,
    surface_alt: str,
    input_bg: str,
    border: str,
    text: str,
    text_muted: str,
    accent: str,
    accent_hover: str,
    accent_active: str,
    cyan: str,
    green: str,
    green_hover: str,
    green_active: str,
    red: str,
    red_hover: str,
    red_active: str,
    amber: str,
    purple: str,
    purple_hover: str,
    teal: str,
    teal_hover: str,
    btn_neutral: str,
    btn_neutral_hover: str,
    btn_neutral_active: str,
    header: str,
    header_hover: str,
    header_active: str,
    tab_inactive: str,
    tab_hover: str,
    tab_active: str,
    stats_bg: str,
    log_text: str | None = None,
    log_ok: str | None = None,
    log_err: str | None = None,
    log_cmd: str | None = None,
    log_dim: str | None = None,
    popup_bg: str | None = None,
    input_hover: str | None = None,
    input_active: str | None = None,
    table_header: str | None = None,
    highlight: str | None = None,
    highlight_fg: str | None = None,
    canvas_bg: str | None = None,
    canvas_gap: str | None = None,
    aliases: tuple[str, ...] = (),
) -> ThemePalette:
    w_bg = hex_to_vec4(window_bg)
    c_bg = hex_to_vec4(card_bg)
    s_alt = hex_to_vec4(surface_alt)
    i_bg = hex_to_vec4(input_bg)
    bdr = hex_to_vec4(border)
    txt = hex_to_vec4(text)
    txt_m = hex_to_vec4(text_muted)
    acc = hex_to_vec4(accent)
    acc_h = hex_to_vec4(accent_hover)
    acc_a = hex_to_vec4(accent_active)
    cy = hex_to_vec4(cyan)
    gr = hex_to_vec4(green)
    gr_h = hex_to_vec4(green_hover)
    gr_a = hex_to_vec4(green_active)
    rd = hex_to_vec4(red)
    rd_h = hex_to_vec4(red_hover)
    rd_a = hex_to_vec4(red_active)
    amb = hex_to_vec4(amber)
    pur = hex_to_vec4(purple)
    pur_h = hex_to_vec4(purple_hover)
    tl = hex_to_vec4(teal)
    tl_h = hex_to_vec4(teal_hover)
    btn = hex_to_vec4(btn_neutral)
    btn_h = hex_to_vec4(btn_neutral_hover)
    btn_a = hex_to_vec4(btn_neutral_active)
    hdr = hex_to_vec4(header)
    hdr_h = hex_to_vec4(header_hover)
    hdr_a = hex_to_vec4(header_active)
    t_in = hex_to_vec4(tab_inactive)
    t_hv = hex_to_vec4(tab_hover)
    t_ac = hex_to_vec4(tab_active)
    st_bg = hex_to_vec4(stats_bg)

    i_hov = hex_to_vec4(input_hover) if input_hover else blend_vec4(i_bg, s_alt, 0.55)
    i_act = hex_to_vec4(input_active) if input_active else (
        blend_vec4(i_bg, acc, 0.28) if is_dark else blend_vec4(i_bg, acc, 0.22)
    )
    pop_bg = hex_to_vec4(popup_bg) if popup_bg else c_bg
    tbl_hdr = hex_to_vec4(table_header) if table_header else s_alt
    tbl_alt = imgui.ImVec4(1.0, 1.0, 1.0, 0.025) if is_dark else imgui.ImVec4(0.06, 0.09, 0.16, 0.028)
    m_dim = imgui.ImVec4(0.03, 0.04, 0.06, 0.62) if is_dark else imgui.ImVec4(0.06, 0.09, 0.16, 0.35)

    hl = hex_to_vec4(highlight) if highlight else blend_vec4(c_bg, acc, 0.25 if is_dark else 0.18)
    hl_fg = hex_to_vec4(highlight_fg) if highlight_fg else (txt if is_dark else acc_a)
    cv_bg = hex_to_vec4(canvas_bg) if canvas_bg else (
        blend_vec4(w_bg, hex_to_vec4("#000000"), 0.55) if is_dark else blend_vec4(w_bg, hex_to_vec4("#141722"), 0.85)
    )
    cv_gap = hex_to_vec4(canvas_gap) if canvas_gap else blend_vec4(cv_bg, hex_to_vec4("#000000"), 0.35)

    return ThemePalette(
        name=name,
        display_name=display_name,
        is_dark=is_dark,
        window_bg=w_bg,
        card_bg=c_bg,
        surface_alt=s_alt,
        popup_bg=pop_bg,
        input_bg=i_bg,
        input_hover=i_hov,
        input_active=i_act,
        border=bdr,
        text=txt,
        text_muted=txt_m,
        text_on_accent=contrast_text(acc),
        text_on_success=contrast_text(gr),
        text_on_danger=contrast_text(rd),
        accent=acc,
        accent_hover=acc_h,
        accent_active=acc_a,
        cyan=cy,
        green=gr,
        green_hover=gr_h,
        green_active=gr_a,
        red=rd,
        red_hover=rd_h,
        red_active=rd_a,
        amber=amb,
        purple=pur,
        purple_hover=pur_h,
        teal=tl,
        teal_hover=tl_h,
        btn_neutral=btn,
        btn_neutral_hover=btn_h,
        btn_neutral_active=btn_a,
        header=hdr,
        header_hover=hdr_h,
        header_active=hdr_a,
        tab_inactive=t_in,
        tab_hover=t_hv,
        tab_active=t_ac,
        tab_dimmed_selected=blend_vec4(t_ac, t_in, 0.25),
        table_header=tbl_hdr,
        table_row_alt=tbl_alt,
        modal_dim=m_dim,
        stats_bg=st_bg,
        log_text=hex_to_vec4(log_text) if log_text else (txt if luminance(st_bg) < 0.5 else hex_to_vec4("#1E293B")),
        log_ok=hex_to_vec4(log_ok) if log_ok else gr,
        log_err=hex_to_vec4(log_err) if log_err else rd,
        log_cmd=hex_to_vec4(log_cmd) if log_cmd else cy,
        log_dim=hex_to_vec4(log_dim) if log_dim else txt_m,
        editor_line_fill=with_alpha(acc, 0.14 if is_dark else 0.09),
        editor_line_edge=with_alpha(acc, 0.34 if is_dark else 0.26),
        highlight=hl,
        highlight_fg=hl_fg,
        card_selected_border=acc_h if is_dark else acc,
        canvas_bg=cv_bg,
        canvas_gap=cv_gap,
        aliases=aliases,
    )


# ---------------------------------------------------------------------------
# 12 Standardized Global Themes (8 Dark, 4 Light)
# ---------------------------------------------------------------------------

DARK_THEME = _make_theme(
    name="dark",
    display_name="深邃暗黑 (Dark)",
    is_dark=True,
    window_bg="#111318",
    card_bg="#1A1D24",
    surface_alt="#222631",
    input_bg="#252934",
    input_hover="#2E3442",
    input_active="#363D4E",
    border="#2B3140",
    text="#F2F4F8",
    text_muted="#94A3B8",
    accent="#2563EB",
    accent_hover="#3B82F6",
    accent_active="#1D4ED8",
    cyan="#38BDF8",
    green="#22C55E",
    green_hover="#34D399",
    green_active="#16A34A",
    red="#EF4444",
    red_hover="#F87171",
    red_active="#DC2626",
    amber="#FACC15",
    purple="#A855F7",
    purple_hover="#C084FC",
    teal="#14B8A6",
    teal_hover="#2DD4BF",
    btn_neutral="#282D3A",
    btn_neutral_hover="#343B4D",
    btn_neutral_active="#3E475C",
    header="#232A3B",
    header_hover="#2E384E",
    header_active="#394662",
    tab_inactive="#20242E",
    tab_hover="#2C3344",
    tab_active="#2563EB",
    stats_bg="#13161D",
    log_text="#DCDFE6",
    log_ok="#4ADE80",
    log_err="#F87171",
    log_cmd="#60A5FA",
    log_dim="#8B95A8",
)

LIGHT_THEME = _make_theme(
    name="light",
    display_name="清爽浅色 (Light)",
    is_dark=False,
    window_bg="#F1F5F9",
    card_bg="#FFFFFF",
    surface_alt="#EDF1F7",
    input_bg="#F8FAFC",
    input_hover="#E2E8F0",
    input_active="#BFDBFE",
    border="#CBD5E1",
    text="#0F172A",
    text_muted="#475569",
    accent="#2563EB",
    accent_hover="#3B82F6",
    accent_active="#1D4ED8",
    cyan="#0284C7",
    green="#16A34A",
    green_hover="#22C55E",
    green_active="#15803D",
    red="#DC2626",
    red_hover="#EF4444",
    red_active="#B91C1C",
    amber="#D97706",
    purple="#7C3AED",
    purple_hover="#8B5CF6",
    teal="#0F766E",
    teal_hover="#14B8A6",
    btn_neutral="#E2E8F0",
    btn_neutral_hover="#CBD5E1",
    btn_neutral_active="#BFDBFE",
    header="#E2ECFC",
    header_hover="#D0E2FC",
    header_active="#BFDBFE",
    tab_inactive="#E2E8F0",
    tab_hover="#CBD5E1",
    tab_active="#2563EB",
    stats_bg="#F8FAFC",
    log_text="#1E293B",
    log_ok="#15803D",
    log_err="#DC2626",
    log_cmd="#1D4ED8",
    log_dim="#64748B",
)

NORD_THEME = _make_theme(
    name="nord",
    display_name="北欧极光 (Nord)",
    is_dark=True,
    window_bg="#242933",
    card_bg="#2E3440",
    surface_alt="#353C4A",
    input_bg="#3B4252",
    input_hover="#434C5E",
    input_active="#4C566A",
    border="#4C566A",
    text="#ECEFF4",
    text_muted="#A5B1C2",
    accent="#5E81AC",
    accent_hover="#81A1C1",
    accent_active="#4C6B91",
    cyan="#88C0D0",
    green="#4F9D69",
    green_hover="#63B27E",
    green_active="#3E8557",
    red="#BF616A",
    red_hover="#D07780",
    red_active="#A94E57",
    amber="#EBCB8B",
    purple="#9B72AA",
    purple_hover="#B48EAD",
    teal="#4C9A9A",
    teal_hover="#64B2B2",
    btn_neutral="#3B4252",
    btn_neutral_hover="#434C5E",
    btn_neutral_active="#4C566A",
    header="#3B4A62",
    header_hover="#465975",
    header_active="#5E81AC",
    tab_inactive="#2B303B",
    tab_hover="#3B4252",
    tab_active="#5E81AC",
    stats_bg="#1E222A",
    log_text="#E5E9F0",
    log_ok="#A3BE8C",
    log_err="#BF616A",
    log_cmd="#88C0D0",
    log_dim="#94A3B8",
)

DRACULA_THEME = _make_theme(
    name="dracula",
    display_name="德古拉 (Dracula)",
    is_dark=True,
    window_bg="#1E1F29",
    card_bg="#282A36",
    surface_alt="#313342",
    input_bg="#343746",
    input_hover="#3E4254",
    input_active="#44475A",
    border="#44475A",
    text="#F8F8F2",
    text_muted="#A4AECB",
    accent="#8B5CF6",
    accent_hover="#A78BFA",
    accent_active="#7C3AED",
    cyan="#8BE9FD",
    green="#22C55E",
    green_hover="#50FA7B",
    green_active="#16A34A",
    red="#E11D48",
    red_hover="#FF5555",
    red_active="#BE123C",
    amber="#FFB86C",
    purple="#BD93F9",
    purple_hover="#CFA9FF",
    teal="#0D9488",
    teal_hover="#14B8A6",
    btn_neutral="#383B4C",
    btn_neutral_hover="#44475A",
    btn_neutral_active="#52566E",
    header="#423A61",
    header_hover="#4F4575",
    header_active="#625592",
    tab_inactive="#242632",
    tab_hover="#343746",
    tab_active="#7C3AED",
    stats_bg="#191A21",
    log_text="#F8F8F2",
    log_ok="#50FA7B",
    log_err="#FF5555",
    log_cmd="#8BE9FD",
    log_dim="#8E97B8",
)

CATPPUCCIN_LATTE_THEME = _make_theme(
    name="catppuccin_latte",
    display_name="拿铁浅色 (Catppuccin Latte)",
    is_dark=False,
    window_bg="#EFF1F5",
    card_bg="#FFFFFF",
    surface_alt="#E6E9EF",
    input_bg="#F5F7FA",
    input_hover="#DCE0E8",
    input_active="#CCD0DA",
    border="#BCC0CC",
    text="#4C4F69",
    text_muted="#6C6F85",
    accent="#1E66F5",
    accent_hover="#3B7BF7",
    accent_active="#1755D1",
    cyan="#04A5E5",
    green="#40A02B",
    green_hover="#52B53D",
    green_active="#348522",
    red="#D20F39",
    red_hover="#E62952",
    red_active="#B10C30",
    amber="#DF8E1D",
    purple="#8839EF",
    purple_hover="#9B56F5",
    teal="#179299",
    teal_hover="#20A9B1",
    btn_neutral="#DCE0E8",
    btn_neutral_hover="#CCD0DA",
    btn_neutral_active="#B8D1FA",
    header="#D5E2FA",
    header_hover="#C2D5F8",
    header_active="#B0CAF6",
    tab_inactive="#E6E9EF",
    tab_hover="#D6DCE8",
    tab_active="#1E66F5",
    stats_bg="#F5F7FA",
    log_text="#4C4F69",
    log_ok="#40A02B",
    log_err="#D20F39",
    log_cmd="#1E66F5",
    log_dim="#6C6F85",
)

PURPLE_NIGHT_THEME = _make_theme(
    name="purple_night",
    display_name="紫夜 (Purple Night)",
    is_dark=True,
    window_bg="#121016",
    card_bg="#1B1624",
    surface_alt="#241C31",
    input_bg="#16121D",
    input_hover="#261F34",
    input_active="#322845",
    border="#382C4A",
    text="#F0EAF8",
    text_muted="#A99FB8",
    accent="#7C56AD",
    accent_hover="#946BC9",
    accent_active="#664494",
    cyan="#7DD3FC",
    green="#5CD69A",
    green_hover="#74E0AA",
    green_active="#3BB87C",
    red="#B83B56",
    red_hover="#D14966",
    red_active="#962D44",
    amber="#E5D79C",
    purple="#A47AE0",
    purple_hover="#BA94F0",
    teal="#2DD4BF",
    teal_hover="#5EEAD4",
    btn_neutral="#271F35",
    btn_neutral_hover="#352949",
    btn_neutral_active="#44355E",
    header="#292038",
    header_hover="#362B4A",
    header_active="#45375F",
    tab_inactive="#201A2A",
    tab_hover="#322845",
    tab_active="#7C56AD",
    stats_bg="#14101B",
    highlight="#3A2A52",
    highlight_fg="#F3ECFF",
    canvas_bg="#0E0B14",
    canvas_gap="#0B0910",
    aliases=("紫夜",),
)

LAVENDER_LIGHT_THEME = _make_theme(
    name="lavender_light",
    display_name="紫雾浅色 (Lavender Light)",
    is_dark=False,
    window_bg="#F3F1F7",
    card_bg="#FFFFFF",
    surface_alt="#EAE5F4",
    input_bg="#FAF9FC",
    input_hover="#E5DFF0",
    input_active="#D6CBEB",
    border="#D2CAE0",
    text="#1E1829",
    text_muted="#615675",
    accent="#6D48A8",
    accent_hover="#7F58BD",
    accent_active="#593791",
    cyan="#0284C7",
    green="#167C4B",
    green_hover="#1E965C",
    green_active="#12643D",
    red="#C83753",
    red_hover="#DE4663",
    red_active="#A82A42",
    amber="#8A620F",
    purple="#6D48A8",
    purple_hover="#7F58BD",
    teal="#0F766E",
    teal_hover="#14B8A6",
    btn_neutral="#ECE7F5",
    btn_neutral_hover="#DFD7EE",
    btn_neutral_active="#CFC2E8",
    header="#EBE5F5",
    header_hover="#DED6EE",
    header_active="#CFC2E8",
    tab_inactive="#E8E4F0",
    tab_hover="#DAD2E8",
    tab_active="#6D48A8",
    stats_bg="#FAF9FC",
    highlight="#E5DBF7",
    highlight_fg="#3B1D70",
    canvas_bg="#1C1726",
    canvas_gap="#120F1A",
    aliases=("亮色", "紫雾浅色"),
)

GRAPHITE_THEME = _make_theme(
    name="graphite",
    display_name="石墨 (Graphite)",
    is_dark=True,
    window_bg="#161616",
    card_bg="#1F1F1F",
    surface_alt="#2A2A2A",
    input_bg="#121212",
    input_hover="#242424",
    input_active="#303030",
    border="#333333",
    text="#E8E8E8",
    text_muted="#9A9A9A",
    accent="#4A7D9E",
    accent_hover="#5C92B6",
    accent_active="#3B6682",
    cyan="#67B7DC",
    green="#4ADE80",
    green_hover="#6CE699",
    green_active="#22C55E",
    red="#D9485F",
    red_hover="#EC5E74",
    red_active="#B8354B",
    amber="#C9B26A",
    purple="#A78BFA",
    purple_hover="#C4B5FD",
    teal="#2DD4BF",
    teal_hover="#5EEAD4",
    btn_neutral="#282828",
    btn_neutral_hover="#343434",
    btn_neutral_active="#404040",
    header="#26323B",
    header_hover="#30414E",
    header_active="#3D5466",
    tab_inactive="#222222",
    tab_hover="#313131",
    tab_active="#4A7D9E",
    stats_bg="#141414",
    highlight="#2B3F4D",
    highlight_fg="#EAF4FB",
    aliases=("石墨",),
)

OCEAN_THEME = _make_theme(
    name="ocean",
    display_name="海洋 (Ocean)",
    is_dark=True,
    window_bg="#0E1621",
    card_bg="#16212E",
    surface_alt="#1D2C3D",
    input_bg="#101A26",
    input_hover="#1A293B",
    input_active="#233852",
    border="#26374A",
    text="#E3EDF7",
    text_muted="#8FA3B8",
    accent="#3B82F6",
    accent_hover="#5599FF",
    accent_active="#2563EB",
    cyan="#38BDF8",
    green="#34D399",
    green_hover="#5CE1AE",
    green_active="#10B981",
    red="#EF4444",
    red_hover="#F87171",
    red_active="#DC2626",
    amber="#F2C14E",
    purple="#A78BFA",
    purple_hover="#C4B5FD",
    teal="#2DD4BF",
    teal_hover="#5EEAD4",
    btn_neutral="#1C2A3B",
    btn_neutral_hover="#25374D",
    btn_neutral_active="#304866",
    header="#1B3A5C",
    header_hover="#244B75",
    header_active="#2E5D91",
    tab_inactive="#15202D",
    tab_hover="#213247",
    tab_active="#3B82F6",
    stats_bg="#0C131C",
    highlight="#1B3A5C",
    highlight_fg="#EAF2FF",
    aliases=("海洋",),
)

WARM_SAND_THEME = _make_theme(
    name="warm_sand",
    display_name="暖沙 (Warm Sand)",
    is_dark=True,
    window_bg="#1A1613",
    card_bg="#241E19",
    surface_alt="#302720",
    input_bg="#171310",
    input_hover="#2B231D",
    input_active="#3A2F26",
    border="#3D3129",
    text="#F0E6DC",
    text_muted="#B3A293",
    accent="#C2703F",
    accent_hover="#D98551",
    accent_active="#A65B30",
    cyan="#7CC4CF",
    green="#68C182",
    green_hover="#80D198",
    green_active="#4DA667",
    red="#D45353",
    red_hover="#E56B6B",
    red_active="#B83E3E",
    amber="#E0B070",
    purple="#C394D8",
    purple_hover="#D4ADE6",
    teal="#5EB2A6",
    teal_hover="#76C7BB",
    btn_neutral="#2E261F",
    btn_neutral_hover="#3C3128",
    btn_neutral_active="#4C3E32",
    header="#4A3426",
    header_hover="#5C4130",
    header_active="#704F3A",
    tab_inactive="#231D18",
    tab_hover="#362C24",
    tab_active="#C2703F",
    stats_bg="#16120F",
    highlight="#4A3426",
    highlight_fg="#FFEEDA",
    aliases=("暖沙",),
)

AMBER_DARK_THEME = _make_theme(
    name="amber_dark",
    display_name="橙夜暗黑 (Amber Dark)",
    is_dark=True,
    window_bg="#111318",
    card_bg="#181C24",
    surface_alt="#222834",
    input_bg="#13161D",
    input_hover="#202633",
    input_active="#2C3445",
    border="#2F3747",
    text="#F1F5F9",
    text_muted="#94A3B8",
    accent="#EA580C",
    accent_hover="#F97316",
    accent_active="#C2410C",
    cyan="#38BDF8",
    green="#34D399",
    green_hover="#5EE3B0",
    green_active="#10B981",
    red="#DC2626",
    red_hover="#EF4444",
    red_active="#B91C1C",
    amber="#FBBF24",
    purple="#C084FC",
    purple_hover="#D8B4FE",
    teal="#2DD4BF",
    teal_hover="#5EEAD4",
    btn_neutral="#232936",
    btn_neutral_hover="#2E3647",
    btn_neutral_active="#3B465C",
    header="#232936",
    header_hover="#2E3647",
    header_active="#3B465C",
    tab_inactive="#1C212B",
    tab_hover="#2B3342",
    tab_active="#EA580C",
    stats_bg="#13161D",
    aliases=("橙夜",),
)

AMBER_LIGHT_THEME = _make_theme(
    name="amber_light",
    display_name="橙光浅色 (Amber Light)",
    is_dark=False,
    window_bg="#F3F5F9",
    card_bg="#FFFFFF",
    surface_alt="#E8EDF5",
    input_bg="#F8FAFC",
    input_hover="#E2E8F0",
    input_active="#FED7AA",
    border="#CBD5E1",
    text="#0F172A",
    text_muted="#475569",
    accent="#EA580C",
    accent_hover="#F97316",
    accent_active="#C2410C",
    cyan="#0284C7",
    green="#15803D",
    green_hover="#22C55E",
    green_active="#166534",
    red="#DC2626",
    red_hover="#EF4444",
    red_active="#B91C1C",
    amber="#B45309",
    purple="#7C3AED",
    purple_hover="#8B5CF6",
    teal="#0F766E",
    teal_hover="#14B8A6",
    btn_neutral="#E9EEF6",
    btn_neutral_hover="#DCE4F0",
    btn_neutral_active="#FED7AA",
    header="#E9EEF6",
    header_hover="#DCE4F0",
    header_active="#FED7AA",
    tab_inactive="#E5EAF2",
    tab_hover="#D6DFEC",
    tab_active="#EA580C",
    stats_bg="#F8FAFC",
    aliases=("橙光浅色",),
)

# Ordered global registry
_THEMES: dict[str, ThemePalette] = {}
_ALIASES: dict[str, str] = {}
_THEME_ORDER: list[str] = []


def register_theme(palette: ThemePalette, aliases: Iterable[str] = ()) -> None:
    """Register (or update) a theme in the global imgui-kit registry."""
    key = palette.name.strip()
    if key not in _THEMES:
        _THEME_ORDER.append(key)
    _THEMES[key] = palette
    _ALIASES[key.lower()] = key
    for a in (*palette.aliases, *aliases):
        if a:
            _ALIASES[a.strip().lower()] = key


for _t in (
    DARK_THEME,
    LIGHT_THEME,
    NORD_THEME,
    DRACULA_THEME,
    CATPPUCCIN_LATTE_THEME,
    PURPLE_NIGHT_THEME,
    LAVENDER_LIGHT_THEME,
    GRAPHITE_THEME,
    OCEAN_THEME,
    WARM_SAND_THEME,
    AMBER_DARK_THEME,
    AMBER_LIGHT_THEME,
):
    register_theme(_t)


def list_themes() -> list[ThemePalette]:
    """Return all registered themes in display order."""
    return [_THEMES[k] for k in _THEME_ORDER]


# Trilingual (zh / en / ja) theme display names
THEME_LABELS: dict[str, dict[str, str]] = {
    "dark": {"zh": "深邃暗黑", "en": "Dark", "ja": "ダーク"},
    "light": {"zh": "清爽浅色", "en": "Light", "ja": "ライト"},
    "nord": {"zh": "北欧极光 (Nord)", "en": "Nord", "ja": "ノード (Nord)"},
    "dracula": {"zh": "德古拉 (Dracula)", "en": "Dracula", "ja": "ドラキュラ (Dracula)"},
    "catppuccin_latte": {
        "zh": "拿铁浅色 (Catppuccin Latte)",
        "en": "Catppuccin Latte",
        "ja": "カプチーノ ラテ (Catppuccin Latte)",
    },
    "purple_night": {"zh": "紫夜", "en": "Purple Night", "ja": "パープルナイト"},
    "lavender_light": {"zh": "紫雾浅色", "en": "Lavender Light", "ja": "ラベンダーライト"},
    "graphite": {"zh": "石墨", "en": "Graphite", "ja": "グラファイト"},
    "ocean": {"zh": "海洋", "en": "Ocean", "ja": "オーシャン"},
    "warm_sand": {"zh": "暖沙", "en": "Warm Sand", "ja": "ウォームサンド"},
    "amber_dark": {"zh": "橙夜暗黑", "en": "Amber Dark", "ja": "アンバーダーク"},
    "amber_light": {"zh": "橙光浅色", "en": "Amber Light", "ja": "アンバーライト"},
}


def normalize_lang(lang: str | None) -> str:
    """Normalize a language tag to 'zh', 'en', or 'ja' (defaults to 'zh')."""
    raw = (lang or "zh").strip().lower()
    if raw.startswith("ja") or raw.startswith("jp"):
        return "ja"
    if raw.startswith("en"):
        return "en"
    return "zh"


def theme_display_name(theme: ThemePalette, lang: str | None = "zh") -> str:
    """Return the localized display name for ``theme`` in 'zh', 'en', or 'ja'."""
    code = normalize_lang(lang)
    entry = THEME_LABELS.get(theme.name)
    if entry and code in entry:
        return entry[code]
    return theme.display_name


def get_theme(name: str, default: str = "dark") -> ThemePalette:
    """Lookup a theme by id or alias (case-insensitive); falls back to ``default``."""
    if name:
        k = _ALIASES.get(str(name).strip().lower())
        if k and k in _THEMES:
            return _THEMES[k]
    fallback = _ALIASES.get(default.strip().lower(), "dark")
    return _THEMES.get(fallback, DARK_THEME)


def palette_from_dict(name: str, data: dict, display_name: str | None = None) -> ThemePalette:
    """Build a full ThemePalette from a compact dict (e.g. ditoo-plus themes.json)."""
    bg = str(data.get("bg", "#121016"))
    is_dark = luminance(hex_to_vec4(bg)) <= 0.5
    surface = str(data.get("surface", "#1B1624" if is_dark else "#FFFFFF"))
    surface_alt = str(data.get("surface_alt", "#241C31" if is_dark else "#EAE5F4"))
    fg = str(data.get("fg", "#F0EAF8" if is_dark else "#1E1829"))
    fg_dim = str(data.get("fg_dim", "#A99FB8" if is_dark else "#615675"))
    accent = str(data.get("accent", "#7C56AD"))
    accent_hover = str(data.get("accent_hover", accent))
    entry_bg = str(data.get("entry_bg", bg))
    border = str(data.get("border", "#382C4A" if is_dark else "#D2CAE0"))
    highlight = str(data.get("highlight", surface_alt))
    highlight_fg = str(data.get("highlight_fg", fg))
    gold = str(data.get("gold", "#E5D79C" if is_dark else "#8A620F"))

    return _make_theme(
        name=name,
        display_name=display_name or name,
        is_dark=is_dark,
        window_bg=bg,
        card_bg=surface,
        surface_alt=surface_alt,
        input_bg=entry_bg,
        border=border,
        text=fg,
        text_muted=fg_dim,
        accent=accent,
        accent_hover=accent_hover,
        accent_active=accent,
        cyan="#38BDF8" if is_dark else "#0284C7",
        green="#5CD69A" if is_dark else "#167C4B",
        green_hover="#74E0AA" if is_dark else "#1E965C",
        green_active="#3BB87C" if is_dark else "#12643D",
        red="#B83B56" if is_dark else "#C83753",
        red_hover="#D14966" if is_dark else "#DE4663",
        red_active="#962D44" if is_dark else "#A82A42",
        amber=gold,
        purple=accent,
        purple_hover=accent_hover,
        teal="#2DD4BF" if is_dark else "#0F766E",
        teal_hover="#5EEAD4" if is_dark else "#14B8A6",
        btn_neutral=surface_alt,
        btn_neutral_hover=highlight,
        btn_neutral_active=highlight,
        header=surface_alt,
        header_hover=highlight,
        header_active=highlight,
        tab_inactive=surface,
        tab_hover=surface_alt,
        tab_active=accent,
        stats_bg=entry_bg,
        highlight=highlight,
        highlight_fg=highlight_fg,
    )


def sync_hello_imgui_theme(runner_params: hello_imgui.RunnerParams, theme: ThemePalette) -> None:
    """Keep hello_imgui's base theme & window clear color synced with ``theme``."""
    runner_params.imgui_window_params.remember_theme = False
    runner_params.imgui_window_params.tweaked_theme.theme = (
        hello_imgui.ImGuiTheme_.imgui_colors_dark
        if theme.is_dark
        else hello_imgui.ImGuiTheme_.imgui_colors_light
    )
    runner_params.imgui_window_params.background_color = theme.window_bg


@contextmanager
def colored_button(
    bg: imgui.ImVec4,
    hover: imgui.ImVec4,
    active: imgui.ImVec4,
    text: imgui.ImVec4 | None = None,
):
    """Context manager pushing custom button background, hover, active, and text colors."""
    n = 3
    imgui.push_style_color(imgui.Col_.button, bg)
    imgui.push_style_color(imgui.Col_.button_hovered, hover)
    imgui.push_style_color(imgui.Col_.button_active, active)
    if text is not None:
        imgui.push_style_color(imgui.Col_.text, text)
        n = 4
    try:
        yield
    finally:
        imgui.pop_style_color(n)


@contextmanager
def accent_button(theme: ThemePalette):
    """Context manager styling buttons with the theme's primary accent color."""
    with colored_button(theme.accent, theme.accent_hover, theme.accent_active, theme.text_on_accent):
        yield


@contextmanager
def success_button(theme: ThemePalette):
    """Context manager styling buttons with the theme's success/green color."""
    with colored_button(theme.green, theme.green_hover, theme.green_active, theme.text_on_success):
        yield


@contextmanager
def danger_button(theme: ThemePalette):
    """Context manager styling buttons with the theme's danger/red color."""
    with colored_button(theme.red, theme.red_hover, theme.red_active, theme.text_on_danger):
        yield


@contextmanager
def purple_button(theme: ThemePalette):
    """Context manager styling buttons with the theme's purple accent color."""
    with colored_button(theme.purple, theme.purple_hover, theme.purple, contrast_text(theme.purple)):
        yield


@contextmanager
def teal_button(theme: ThemePalette):
    """Context manager styling buttons with the theme's teal accent color."""
    with colored_button(theme.teal, theme.teal_hover, theme.teal, contrast_text(theme.teal)):
        yield


@contextmanager
def active_tab_text(theme: ThemePalette, is_active: bool):
    """Push high-contrast text color around ``begin_tab_item`` when a tab is active."""
    if is_active:
        imgui.push_style_color(imgui.Col_.text, theme.text_on_accent)
    try:
        yield
    finally:
        if is_active:
            imgui.pop_style_color(1)
