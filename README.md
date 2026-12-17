# imgui-kit

Shared Dear ImGui (`imgui-bundle` 1.93+) Windows desktop shell & toolkit with **zero Pillow dependency**:

- **Borderless Win11 Desktop Shell (`DesktopApp`)**: `borderless=True` with native Win11 rounded corners & drop shadow, non-modal titlebar dragging + double-click maximize, click-only 8-way edge resizing (60 FPS boost while active), integrated topbar (PNG icon + title + custom right slot + global theme switcher + font settings + `− / □ / ×`).
- **Global Theme Registry (12 themes) & App-Pinned `ThemeConfig`**: `dark`, `light`, `nord`, `dracula`, `catppuccin_latte`, `purple_night`, `lavender_light`, `graphite`, `ocean`, `warm_sand`, `amber_dark`, `amber_light`, plus `palette_from_dict()` / `register_theme()`, and `ThemeConfig` (`DesktopApp(..., theme_config=...)`) to lock specific style metrics (such as `item_spacing`, `frame_padding`, `window_padding`, rounding, borders, or colors) across every selected theme.
- **Windows CJK/Monospace Font Manager**: Registry + directory discovery, automatic CJK + `seguisym.ttf` fallback merge, zero-restart live reload in `pre_new_frame`, built-in Font Settings modal.
- **Zero-Dependency Window/Taskbar Icons & OpenGL Textures**: Decodes `.png` via `imgui-bundle`'s built-in `stb_image` (creating Win32 `HICON` in-memory via `CreateDIBSection` + `CreateIconIndirect`, and also supporting `.ico`), plus `ctypes.windll.opengl32` `GLTexture`.
- **GIL-free Async Loop & Visual Testing**: `asyncio.run(immapp.run_async(rp))` with dynamic `fps_idling` and zero-dependency PNG hidden-window screenshot testing.

## Editable Install (Pixi Python)

```powershell
C:\pixi_env\.pixi\envs\default\python.exe -m pip install -e C:\Users\ruoyu\workspace\imgui-kit --no-deps
```
