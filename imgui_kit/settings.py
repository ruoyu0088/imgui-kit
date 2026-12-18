"""Persistent JSON application settings (theme, fonts, window geometry + custom fields)."""

from __future__ import annotations

import json
import os
from typing import Any


def default_settings_path(app_name: str, filename: str = "ui_settings.json") -> str:
    """Return ``%APPDATA%\\<app_name>\\<filename>`` (or ``~/.config/<app_name>/<filename>``)."""
    safe = "".join(c if (c.isalnum() or c in "-_.") else "_" for c in app_name).strip("_") or "ImGuiKitApp"
    base = os.environ.get("APPDATA") or os.path.join(os.path.expanduser("~"), ".config")
    return os.path.join(base, safe, filename)


class AppSettings:
    """JSON-backed settings store supporting core UI fields plus arbitrary app keys."""

    CORE_DEFAULTS: dict[str, Any] = {
        "theme": "dark",
        "ui_font_path": "",
        "ui_font_size": 16.0,
        "mono_font_path": "",
        "mono_font_size": 15.0,
        "window_x": None,
        "window_y": None,
        "window_w": None,
        "window_h": None,
    }

    def __init__(
        self,
        app_name: str,
        path: str | None = None,
        defaults: dict[str, Any] | None = None,
    ):
        self.app_name = app_name
        self.path = path or default_settings_path(app_name)
        self.data: dict[str, Any] = dict(self.CORE_DEFAULTS)
        if defaults:
            self.data.update(defaults)
        self.load()

    def load(self) -> dict[str, Any]:
        """Load settings from the JSON file on disk, falling back to defaults."""
        if self.path and os.path.isfile(self.path):
            try:
                with open(self.path, "r", encoding="utf-8") as f:
                    loaded = json.load(f)
                if isinstance(loaded, dict):
                    self.data.update(loaded)
            except Exception:
                pass
        return self.data

    def save(self) -> bool:
        """Atomically write current settings to the JSON file on disk."""
        if not self.path:
            return False
        try:
            parent = os.path.dirname(os.path.abspath(self.path))
            if parent:
                os.makedirs(parent, exist_ok=True)
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self.data, f, indent=2, ensure_ascii=False)
            os.replace(tmp, self.path)
            return True
        except Exception:
            return False

    def get(self, key: str, default: Any = None) -> Any:
        """Return the stored setting value for ``key`` or ``default`` if absent."""
        return self.data.get(key, default)

    def set(self, key: str, value: Any) -> None:
        """Set ``key`` to ``value`` in memory (call ``save()`` to persist)."""
        self.data[key] = value

    def update(self, mapping: dict[str, Any]) -> None:
        """Merge multiple key-value pairs into the in-memory settings dictionary."""
        self.data.update(mapping)

    def __getitem__(self, key: str) -> Any:
        return self.data[key]

    def __setitem__(self, key: str, value: Any) -> None:
        self.data[key] = value
