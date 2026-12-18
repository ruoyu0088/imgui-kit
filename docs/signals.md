# Signals & Thread-Safe Dispatch (`imgui_kit.signals`)

`imgui-kit` ships a zero-dependency typed `Signal` / Slot system designed specifically for Dear ImGui's immediate-mode loop.

## Hybrid Callback + Signal Pattern

Every widget exposes named `Signal` attributes (`clicked`, `changed`, `closed`, `selection_changed`, `row_activated`, `resized`, `collapsed_changed`, `cleared`).

Constructor parameters like `on_click=` or `on_change=` are simply convenience shortcuts that automatically call `.connect(...)`:

```python
from imgui_kit import IconButton, TabControl, TabItem

# 1. Simple 1-to-1 binding via constructor sugar
btn = IconButton("##refresh", "refresh", on_click=self.refresh_data)

# 2. Multi-listener Qt-style binding
tabs = TabControl("##main", [TabItem("a", "Overview", self.draw_overview)])
tabs.changed.connect(self.sidebar.on_tab_changed)
tabs.changed.connect(self.statusbar.on_tab_changed)

# 3. Decorator syntax
@tabs.changed.connect
def log_switch(key: str) -> None:
    print("Active tab:", key)
```

## Thread-Safe UI Updates (`emit_queued`)

Dear ImGui APIs must only be called on the main UI thread. Use `Signal.emit_queued()` from background worker threads (downloads, BLE/serial I/O, subprocesses) — `DesktopApp._internal_pre_new_frame()` drains the queue automatically on the UI thread every frame:

```python
import threading
from imgui_kit import Signal

progress_updated: Signal[[float, str]] = Signal()


@progress_updated.connect
def on_progress(ratio: float, message: str) -> None:
    # Always runs safely on the ImGui main thread
    self.progress = ratio
    self.status_text = message


def background_worker() -> None:
    for step in range(1, 5):
        progress_updated.emit_queued(step / 4.0, f"Step {step}/4")


threading.Thread(target=background_worker, daemon=True).start()
```

## Widget Signal Reference

| Widget | Signal | Arguments |
| --- | --- | --- |
| `TabControl` | `changed` / `closed` | `(tab_key: str)` |
| `IconButton` / `ToolbarButton` | `clicked` | `()` |
| `ToolbarCombo` | `changed` | `(index: int, text: str)` |
| `DataTable[T]` | `selection_changed` / `row_activated` / `cell_edited` | `(selected: list[T])` / `(row: T)` / `(row: T, col_key: str, value: Any)` |
| `SplitPane` | `resized` / `collapsed_changed` | `(size: float)` / `(collapsed: bool)` |
| `LogConsole` | `cleared` | `()` |
| `PathPicker` | `changed` | `(path: str)` |
| `ModalDialog` | `confirmed` / `cancelled` | `()` |
| `CodeEditor` | `changed` / `saved` | `(text: str)` |
| `SearchInput` | `changed` / `submitted` | `(query: str)` |
| `ColorPickerButton` | `changed` | `(rgba: tuple[float, float, float, float])` |
| `CollapsibleCard` | `toggled` | `(expanded: bool)` |
| `CommandPalette` | `executed` | `(command: CommandItem)` |
| `TreeView` | `selected` / `activated` | `(node: TreeNode)` |
