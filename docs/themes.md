# Themes, Fonts & Utilities

## 12 Trilingual Themes

Built-in themes (8 dark, 4 light):
`dark`, `light`, `nord`, `dracula`, `catppuccin_latte`, `purple_night`, `lavender_light`, `graphite`, `ocean`, `warm_sand`, `amber_dark`, `amber_light`.

Switch themes safely from any UI callback (deferred to `pre_new_frame`):

```python
self.request_theme("nord")
```

Register a custom theme from a compact dictionary:

```python
from imgui_kit import palette_from_dict, register_theme

midnight = palette_from_dict(
    "midnight",
    {
        "bg": "#0F172A",
        "surface": "#1E293B",
        "surface_alt": "#334155",
        "fg": "#F8FAFC",
        "fg_dim": "#94A3B8",
        "accent": "#38BDF8",
    },
    display_name="Midnight",
)
register_theme(midnight)
```

## App-Pinned `ThemeConfig`

Pin layout metrics, specific colors, or a `post_apply` hook so your app keeps consistent spacing across every user-selected theme:

```python
from imgui_kit import ThemeConfig

COMPACT_STYLE = ThemeConfig(
    window_padding=(8.0, 6.0),
    frame_padding=(7.0, 3.5),
    item_spacing=(5.0, 4.0),
    cell_padding=(5.0, 3.0),
    frame_rounding=4.0,
    # Optional overrides:
    # style_overrides={"alpha": 0.98},
    # color_overrides={"border": "#3B82F6"},
    # post_apply=lambda style, palette: ...,
)
```

Pass `theme_config=COMPACT_STYLE` to `DesktopApp(...)` or update it dynamically via `self.set_theme_config(...)`.

## Fonts & Zero-Restart Live Reload

`FontManager` enumerates installed Windows fonts, automatically merges CJK and symbol fallbacks (`seguisym.ttf`), and reloads both font faces and sizes live (syncing `style.font_size_base` for ImGui 1.93).

```python
with self.fonts.use_mono():
    imgui.text_unformatted("0123456789 ABCDEF")

with self.fonts.use_ui(size=20.0):
    imgui.text_unformatted("Larger Heading")
```

## Native File Dialogs, Settings & OpenGL Textures

```python
# Non-blocking native file dialog
self.dialogs.open_file(
    "Select Config",
    filters=["TOML / JSON", "*.toml *.json", "All Files", "*.*"],
    callback=self.on_file_selected,
)

# Atomic JSON persistence
self.settings.set("last_project", "/path/to/project")
self.save_settings()

# Zero-dependency OpenGL 2D RGBA texture
from imgui_kit import GLTexture

tex = GLTexture(nearest=False)
tex.update_from_file("preview.png")
```

## Headless Visual Screenshot Testing

Verify UI layout, contrast, and widgets without displaying a window:

```python
from imgui_kit import run_screenshot_test

run_screenshot_test(
    app_factory=MyApp,
    output_path="artifacts/my_app_dark.png",
    theme="dark",
    frames=4,
)
```
