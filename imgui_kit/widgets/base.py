"""Base protocols, Renderable dispatch, and per-frame UI context for imgui-kit widgets."""

from __future__ import annotations

from typing import Any, Callable, Protocol, Union, runtime_checkable

from ..theme import DARK_THEME, ThemePalette, normalize_lang

TextOrFn = Union[str, Callable[[], str]]
BoolOrFn = Union[bool, Callable[[], bool]]


@runtime_checkable
class Widget(Protocol):
    """Minimal protocol implemented by all reusable imgui-kit UI controls."""

    def render(self) -> None:
        """Render the widget for the current ImGui frame."""
        ...


Renderable = Union[Widget, Callable[[], None]]


def resolve_text(value: TextOrFn) -> str:
    """Evaluate a static string or dynamic text callable."""
    return str(value()) if callable(value) else str(value)


def resolve_bool(value: BoolOrFn) -> bool:
    """Evaluate a static bool or dynamic predicate callable."""
    return bool(value()) if callable(value) else bool(value)


def render_content(content: Renderable | None) -> None:
    """Render either a ``Widget`` object (via ``.render()``) or a plain callable."""
    if content is None:
        return
    if hasattr(content, "render") and callable(content.render):
        content.render()
    elif callable(content):
        content()


# ---------------------------------------------------------------------------
# Per-frame implicit UI context (updated automatically by DesktopApp)
# ---------------------------------------------------------------------------
class _UIContext:
    theme: ThemePalette = DARK_THEME
    lang: str = "zh"
    fonts: Any = None
    dialogs: Any = None


_CTX = _UIContext()


def set_ui_context(
    *,
    theme: ThemePalette | None = None,
    lang: str | None = None,
    fonts: Any = None,
    dialogs: Any = None,
) -> None:
    """Update the active UI context (called automatically each frame by DesktopApp)."""
    if theme is not None:
        _CTX.theme = theme
    if lang is not None:
        _CTX.lang = normalize_lang(lang)
    if fonts is not None:
        _CTX.fonts = fonts
    if dialogs is not None:
        _CTX.dialogs = dialogs


def current_theme(override: ThemePalette | None = None) -> ThemePalette:
    """Return ``override`` if provided, otherwise the active DesktopApp theme."""
    return override if override is not None else _CTX.theme


def current_lang(override: str | None = None) -> str:
    """Return normalized active UI language code ('zh', 'en', or 'ja')."""
    return normalize_lang(override) if override is not None else _CTX.lang


def current_fonts() -> Any:
    """Return the active FontManager if running inside DesktopApp, else None."""
    return _CTX.fonts


def current_dialogs() -> Any:
    """Return the active NativeFileDialogManager if running inside DesktopApp, else None."""
    return _CTX.dialogs
