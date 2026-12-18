"""Non-blocking native OS file/folder dialogs backed by portable_file_dialogs."""

from __future__ import annotations

from typing import Callable

from imgui_bundle import portable_file_dialogs as pfd


class NativeFileDialogManager:
    """Queue and poll ``portable_file_dialogs`` non-blockingly once per frame."""

    def __init__(self) -> None:
        self._pending: list[tuple[object, Callable, str]] = []

    def is_active(self) -> bool:
        """Return ``True`` if a native file or folder dialog is currently open."""
        return bool(self._pending)

    def open_file(
        self,
        title: str,
        initial_path: str = "",
        filters: list[str] | None = None,
        callback: Callable[[str], None] | None = None,
        multiselect: bool = False,
    ) -> None:
        """Open a non-blocking native file picker and invoke ``callback`` with the selected path."""
        flt = filters or ["All Files", "*.*"]
        opts = pfd.opt.multiselect if multiselect else pfd.opt.none
        dlg = pfd.open_file(title, initial_path, flt, opts)
        if callback is not None:
            self._pending.append((dlg, callback, "multi" if multiselect else "single"))

    def save_file(
        self,
        title: str,
        initial_path: str = "",
        filters: list[str] | None = None,
        callback: Callable[[str], None] | None = None,
    ) -> None:
        """Open a non-blocking native save-file dialog and invoke ``callback`` with the chosen path."""
        flt = filters or ["All Files", "*.*"]
        dlg = pfd.save_file(title, initial_path, flt)
        if callback is not None:
            self._pending.append((dlg, callback, "str"))

    def select_folder(
        self,
        title: str,
        initial_path: str = "",
        callback: Callable[[str], None] | None = None,
    ) -> None:
        """Open a non-blocking native folder picker and invoke ``callback`` with the chosen directory."""
        dlg = pfd.select_folder(title, initial_path)
        if callback is not None:
            self._pending.append((dlg, callback, "str"))

    def poll(self) -> bool:
        """Poll active dialogs in ``pre_new_frame``. Returns True if any completed."""
        if not self._pending:
            return False
        still: list[tuple[object, Callable, str]] = []
        handled = False
        for dlg, cb, mode in self._pending:
            if dlg.ready(0):
                handled = True
                res = dlg.result()
                if mode == "multi":
                    if res:
                        cb(list(res))
                elif mode == "single":
                    if res:
                        cb(res[0])
                else:
                    if res:
                        cb(str(res))
            else:
                still.append((dlg, cb, mode))
        self._pending = still
        return handled
