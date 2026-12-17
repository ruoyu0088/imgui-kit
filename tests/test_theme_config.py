"""Tests for ThemeConfig app-pinned theme overrides."""

from __future__ import annotations

import pytest
from imgui_bundle import imgui

from imgui_kit import (
    DARK_THEME,
    LIGHT_THEME,
    NORD_THEME,
    DesktopApp,
    ThemeConfig,
    coerce_theme_config,
    hex_to_vec4,
)


def test_from_mapping_and_coerce() -> None:
    cfg = ThemeConfig.from_mapping(
        {
            "item_spacing": (4.0, 3.0),
            "frame_rounding": 2.0,
            "alpha": 0.95,
        }
    )
    assert cfg.item_spacing == (4.0, 3.0)
    assert cfg.frame_rounding == 2.0
    assert cfg.style_overrides == {"alpha": 0.95}
    assert coerce_theme_config(cfg) is cfg
    assert coerce_theme_config(None) is None
    assert coerce_theme_config({"item_spacing": (5.0, 4.0)}) == ThemeConfig(item_spacing=(5.0, 4.0))
    with pytest.raises(TypeError):
        coerce_theme_config(123)  # type: ignore[arg-type]


def test_theme_config_persists_across_all_theme_switches() -> None:
    observed: list[tuple[str, float, float, float, float, float, float, float]] = []
    pinned_border = "#FF00AA"
    post_apply_seen: list[str] = []

    class SampleApp(DesktopApp):
        def __init__(self) -> None:
            super().__init__(
                app_id="ImGuiKit.TestThemeConfig",
                title="Test",
                size=(640, 400),
                default_theme="dark",
                theme_config=ThemeConfig(
                    item_spacing=(4.5, 3.5),
                    window_padding=(7.0, 5.0),
                    frame_padding=(6.0, 3.0),
                    frame_rounding=3.0,
                    color_overrides={"border": pinned_border},
                    post_apply=lambda style, palette: post_apply_seen.append(
                        palette.name if palette is not None else ""
                    ),
                ),
                restore_geometry=False,
            )

    app = SampleApp()

    def on_frame(idx: int, a: DesktopApp) -> None:
        s = imgui.get_style()
        observed.append(
            (
                a.theme.name,
                s.item_spacing.x,
                s.item_spacing.y,
                s.window_padding.x,
                s.window_padding.y,
                s.frame_padding.x,
                s.frame_padding.y,
                s.frame_rounding,
            )
        )
        # Verify color override is pinned while the initial ThemeConfig is active
        border = s.color_(imgui.Col_.border)
        if idx < 6:
            expected = hex_to_vec4(pinned_border)
            assert abs(border.x - expected.x) < 1e-3
            assert abs(border.y - expected.y) < 1e-3
            assert abs(border.z - expected.z) < 1e-3
        else:
            assert abs(border.x - NORD_THEME.border.x) < 1e-3
            assert abs(border.y - NORD_THEME.border.y) < 1e-3
            assert abs(border.z - NORD_THEME.border.z) < 1e-3

        if idx == 1:
            a.request_theme("light")
        elif idx == 3:
            a.request_theme("nord")
        elif idx == 5:
            a.set_theme_config({"item_spacing": (2.0, 2.0)})

    app.run(hidden=True, smoke_frames=7, on_frame=on_frame)

    # Frame 0..1: dark, 2..3: light, 4..5: nord — all must keep pinned spacing
    assert observed[0][0] == DARK_THEME.name
    assert observed[2][0] == LIGHT_THEME.name
    assert observed[4][0] == NORD_THEME.name
    for rec in observed[:6]:
        assert rec[1:] == (4.5, 3.5, 7.0, 5.0, 6.0, 3.0, 3.0)

    # Frame 6: updated runtime ThemeConfig took effect cleanly, resetting unspecified fields to theme defaults
    assert observed[6][1:3] == (2.0, 2.0)
    assert observed[6][3:5] == (12.0, 10.0)
    assert post_apply_seen == ["dark", "light", "nord"]
