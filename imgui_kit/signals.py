"""Lightweight typed Signal / Slot system with thread-safe UI-thread dispatch.

Supports three ergonomic patterns:
1. Constructor callback sugar (``on_click=...`` auto-connects to ``clicked``).
2. Qt-style multi-listener ``sig.connect(slot)`` / ``@sig.connect`` / ``sig.disconnect(slot)``.
3. Thread-safe ``sig.emit_queued(*args, **kwargs)`` drained automatically on the
   UI thread in ``DesktopApp._internal_pre_new_frame()``.
"""

from __future__ import annotations

import queue
from typing import Any, Callable, Generic, ParamSpec

P = ParamSpec("P")

_UI_SIGNAL_QUEUE: "queue.Queue[tuple[Signal[Any], tuple[Any, ...], dict[str, Any]]]" = queue.Queue()


class Signal(Generic[P]):
    """Zero-dependency typed signal supporting sync and thread-safe queued dispatch."""

    def __init__(self) -> None:
        self._slots: list[Callable[P, Any]] = []

    def connect(self, slot: Callable[P, Any]) -> Callable[P, Any]:
        """Connect ``slot`` to this signal. Returns ``slot`` so it also works as a decorator."""
        if slot not in self._slots:
            self._slots.append(slot)
        return slot

    def disconnect(self, slot: Callable[P, Any]) -> None:
        """Remove ``slot`` if connected (no-op if absent)."""
        try:
            self._slots.remove(slot)
        except ValueError:
            pass

    def clear(self) -> None:
        """Remove all connected slots."""
        self._slots.clear()

    def __len__(self) -> int:
        return len(self._slots)

    def emit(self, *args: P.args, **kwargs: P.kwargs) -> None:
        """Synchronously invoke all connected slots on the current thread."""
        for slot in list(self._slots):
            slot(*args, **kwargs)

    def emit_queued(self, *args: P.args, **kwargs: P.kwargs) -> None:
        """Thread-safe: enqueue emission to run on the ImGui main thread next frame."""
        _UI_SIGNAL_QUEUE.put((self, args, kwargs))


def drain_ui_signals(max_items: int = 256) -> int:
    """Drain queued cross-thread signal emissions on the UI main thread.

    Called automatically every frame by ``DesktopApp._internal_pre_new_frame()``.
    Returns the number of dispatched events.
    """
    dispatched = 0
    for _ in range(max_items):
        try:
            sig, args, kwargs = _UI_SIGNAL_QUEUE.get_nowait()
        except queue.Empty:
            break
        sig.emit(*args, **kwargs)
        dispatched += 1
    return dispatched


def clear_ui_signal_queue() -> None:
    """Discard any pending queued signals (primarily useful in unit tests)."""
    while True:
        try:
            _UI_SIGNAL_QUEUE.get_nowait()
        except queue.Empty:
            break
