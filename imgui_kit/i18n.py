"""Centralized lightweight i18n registry for imgui-kit.

All built-in UI strings live in ``imgui_kit/locales/{zh,en,ja}.py``.
Applications can look up localized strings via ``t(key, lang=None, **kwargs)`` and
extend or override any language at runtime via ``register_translations(lang, mapping)``.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .locales import en as _en_locale
from .locales import ja as _ja_locale
from .locales import zh as _zh_locale

_LOCALES: dict[str, dict[str, str]] = {
    "zh": dict(_zh_locale.TRANSLATIONS),
    "en": dict(_en_locale.TRANSLATIONS),
    "ja": dict(_ja_locale.TRANSLATIONS),
}


def _resolve_lang(lang: str | None) -> str:
    if lang is not None:
        raw = str(lang).strip().lower()
        if raw in _LOCALES:
            return raw
        if raw.startswith("en"):
            return "en"
        if raw.startswith(("ja", "jp")):
            return "ja"
        if raw.startswith(("zh", "cn")):
            return "zh"
        return raw or "zh"
    from .widgets.base import current_lang

    return current_lang(None)


def t(key: str, lang: str | None = None, **kwargs: Any) -> str:
    """Return the localized string for ``key`` in ``lang`` (defaults to ``current_lang()``).

    Fallback chain: requested language -> ``en`` -> ``zh`` -> ``key``.
    Optional keyword arguments are interpolated with ``str.format(**kwargs)``.
    """
    lc = _resolve_lang(lang)
    table = _LOCALES.get(lc)
    text = table.get(key) if table is not None else None
    if text is None:
        text = _LOCALES["en"].get(key)
    if text is None:
        text = _LOCALES["zh"].get(key, key)
    if kwargs:
        try:
            return text.format(**kwargs)
        except Exception:
            return text
    return text


def register_translations(lang: str, mapping: Mapping[str, str]) -> None:
    """Register or override translation entries for ``lang`` (supports adding new languages)."""
    code = str(lang).strip().lower()
    if not code:
        return
    bucket = _LOCALES.setdefault(code, {})
    for k, v in mapping.items():
        bucket[str(k)] = str(v)


def get_locale_dict(lang: str | None = None) -> dict[str, str]:
    """Return a shallow copy of the translation dictionary for ``lang``."""
    lc = _resolve_lang(lang)
    return dict(_LOCALES.get(lc, _LOCALES["en"]))


def list_locales() -> tuple[str, ...]:
    """Return all registered locale language codes."""
    return tuple(_LOCALES.keys())
