"""VS Code-style Ctrl+K CommandPalette with fuzzy search and keyboard navigation."""

from __future__ import annotations

from dataclasses import dataclass
import inspect
from typing import Any, Callable, Literal, Sequence

from imgui_bundle import ImVec2, imgui

from ..pinyin import MIN_SCORE, fuzzy_pinyin_score
from ..signals import Signal
from ..theme import ThemePalette, u32, with_alpha
from .base import TextOrFn, current_lang, current_theme, resolve_text

_PAL_I18N: dict[str, dict[str, str]] = {
    "zh": {"hint": "输入命令关键词... (↑↓ 选择, Enter 执行, Esc 关闭)", "empty": "无匹配命令"},
    "en": {"hint": "Type a command... (Up/Down select, Enter run, Esc close)", "empty": "No matching commands"},
    "ja": {"hint": "コマンドを入力... (↑↓ 選択, Enter 実行, Esc 閉じる)", "empty": "一致するコマンドなし"},
}


@dataclass(frozen=True)
class CommandContext:
    """Execution context passed to ``CommandItem.action`` when it accepts a parameter."""

    source: Literal["internal", "external"] = "internal"
    caller: str = ""
    args: str = ""
    cold_start: bool = False


@dataclass(frozen=True)
class CommandArgChoice:
    """Single argument candidate offered by a command for external launchers (e.g. KeyDeck ``/``)."""

    value: str
    title: str
    subtitle: str = ""
    keywords: str = ""
    badge: str = ""


@dataclass
class CommandItem:
    """Single executable entry displayed inside a ``CommandPalette`` and optionally exposed over IPC."""

    id: str
    title: TextOrFn
    action: Callable[..., Any]
    category: TextOrFn = ""
    shortcut: str = ""
    keywords: str = ""
    expose_external: bool = True
    ask_args: bool = False
    args_hint: str = ""
    accepts_args: bool = True
    args_source: str = ""
    arg_choices: Sequence[CommandArgChoice] = ()
    arg_choices_provider: Callable[[str], Sequence[CommandArgChoice]] | None = None
    allow_custom_args: bool = True


def invoke_command(item: CommandItem, ctx: CommandContext | None = None) -> Any:
    """Invoke ``item.action`` supporting both legacy 0-arg and ``(CommandContext)`` callables."""
    eff_ctx = ctx if ctx is not None else CommandContext(source="internal")
    action = item.action
    try:
        sig = inspect.signature(action)
        accepts_ctx = False
        for p in sig.parameters.values():
            if p.kind in (
                inspect.Parameter.POSITIONAL_ONLY,
                inspect.Parameter.POSITIONAL_OR_KEYWORD,
                inspect.Parameter.VAR_POSITIONAL,
            ):
                accepts_ctx = True
                break
        if accepts_ctx:
            return action(eff_ctx)
        return action()
    except (TypeError, ValueError):
        try:
            return action(eff_ctx)
        except TypeError:
            return action()


class CommandPalette:
    """Global fuzzy-searchable command overlay (supports Ctrl+K shortcut and Up/Down/Enter/Esc)."""

    def __init__(
        self,
        id: str = "##command_palette",
        commands: Sequence[CommandItem] = (),
        *,
        ctrl_k_shortcut: bool = True,
        pinyin_search: bool = True,
        width: float = 540.0,
        max_height: float = 340.0,
        on_execute: Callable[[CommandItem], None] | None = None,
    ) -> None:
        self.id = id
        self.commands: list[CommandItem] = list(commands)
        self.ctrl_k_shortcut = bool(ctrl_k_shortcut)
        self.pinyin_search = bool(pinyin_search)
        self.width = float(width)
        self.max_height = float(max_height)

        self._open_requested = False
        self._query = ""
        self._selected_idx = 0
        self._focus_input = False

        self.executed: Signal[[CommandItem]] = Signal()
        if on_execute is not None:
            self.executed.connect(on_execute)

    def add_command(self, item: CommandItem) -> None:
        """Append a ``CommandItem`` to the palette."""
        self.commands.append(item)

    def set_commands(self, items: Sequence[CommandItem]) -> None:
        """Replace all registered commands in the palette."""
        self.commands = list(items)

    def find_command(self, command_id: str) -> CommandItem | None:
        """Return the ``CommandItem`` matching ``command_id``, or ``None``."""
        for cmd in self.commands:
            if cmd.id == command_id:
                return cmd
        return None

    def open(self) -> None:
        """Open the command palette popup and reset the search query."""
        self._open_requested = True
        self._query = ""
        self._selected_idx = 0
        self._focus_input = True

    def filter_commands(self, query: str) -> list[CommandItem]:
        """Return commands matching ``query`` (supports Chinese full/initials/fuzzy pinyin when enabled)."""
        q = query.strip().lower()
        if not q:
            return list(self.commands)
        tokens = q.split()
        if not self.pinyin_search:
            out: list[CommandItem] = []
            for cmd in self.commands:
                hay = f"{resolve_text(cmd.category)} {resolve_text(cmd.title)} {cmd.keywords} {cmd.shortcut}".lower()
                if all(tok in hay for tok in tokens):
                    out.append(cmd)
            return out

        scored: list[tuple[int, int, CommandItem]] = []
        for idx, cmd in enumerate(self.commands):
            hay = f"{resolve_text(cmd.category)} {resolve_text(cmd.title)} {cmd.keywords} {cmd.shortcut}"
            hay_low = hay.lower()
            total = 0
            matched = True
            for tok in tokens:
                if tok in hay_low:
                    total += 100
                else:
                    sc = fuzzy_pinyin_score(tok, hay)
                    if sc >= MIN_SCORE:
                        total += sc
                    else:
                        matched = False
                        break
            if matched:
                scored.append((total, -idx, cmd))
        scored.sort(key=lambda x: (-x[0], -x[1]))
        return [x[2] for x in scored]

    def render(self, *, theme: ThemePalette | None = None, lang: str | None = None) -> None:
        """Handle ``Ctrl+K`` and render the command palette modal when open."""
        io = imgui.get_io()
        if (
            self.ctrl_k_shortcut
            and not io.want_text_input
            and io.key_ctrl
            and imgui.is_key_pressed(imgui.Key.k, False)
        ):
            self.open()

        if self._open_requested:
            imgui.open_popup(self.id)
            self._open_requested = False

        vp = imgui.get_main_viewport()
        imgui.set_next_window_pos(
            ImVec2(vp.work_pos.x + vp.work_size.x * 0.5, vp.work_pos.y + max(64.0, vp.work_size.y * 0.14)),
            imgui.Cond_.appearing,
            ImVec2(0.5, 0.0),
        )
        imgui.set_next_window_size_constraints(
            ImVec2(self.width, 0.0),
            ImVec2(self.width, self.max_height + 120.0),
        )
        flags = (
            imgui.WindowFlags_.no_title_bar
            | imgui.WindowFlags_.no_resize
            | imgui.WindowFlags_.always_auto_resize
            | imgui.WindowFlags_.no_saved_settings
        )
        if not imgui.begin_popup_modal(self.id, None, flags)[0]:
            return

        th = current_theme(theme)
        tr = _PAL_I18N.get(current_lang(lang), _PAL_I18N["zh"])

        if imgui.is_key_pressed(imgui.Key.escape, False):
            imgui.close_current_popup()
            imgui.end_popup()
            return

        if self._focus_input:
            imgui.set_keyboard_focus_here()
            self._focus_input = False

        enter_pressed = (
            imgui.is_key_pressed(imgui.Key.enter, False)
            or imgui.is_key_pressed(imgui.Key.keypad_enter, False)
        )

        imgui.set_next_item_width(-1.0)
        _, new_q = imgui.input_text_with_hint(f"{self.id}_q", tr["hint"], self._query)
        if new_q != self._query:
            self._query = new_q
            self._selected_idx = 0

        matches = self.filter_commands(self._query)
        if matches:
            if imgui.is_key_pressed(imgui.Key.down_arrow, True):
                self._selected_idx = (self._selected_idx + 1) % len(matches)
            elif imgui.is_key_pressed(imgui.Key.up_arrow, True):
                self._selected_idx = (self._selected_idx - 1) % len(matches)
            self._selected_idx = max(0, min(len(matches) - 1, self._selected_idx))

        trigger_cmd: CommandItem | None = None
        if matches and enter_pressed:
            trigger_cmd = matches[self._selected_idx]

        imgui.separator()
        row_h = max(28.0, imgui.get_text_line_height() + 10.0)
        list_h = min(self.max_height, max(row_h + 8.0, len(matches) * (row_h + 2.0) + 8.0))
        if imgui.begin_child(f"{self.id}_list", ImVec2(-1.0, list_h), imgui.ChildFlags_.none):
            if not matches:
                imgui.text_colored(th.text_muted, tr["empty"])
            else:
                dl = imgui.get_window_draw_list()
                avail_w = imgui.get_content_region_avail().x
                text_h = imgui.get_text_line_height()
                for idx, cmd in enumerate(matches):
                    is_sel = idx == self._selected_idx
                    p0 = imgui.get_cursor_screen_pos()
                    if imgui.selectable(f"##cmd_{cmd.id}", is_sel, 0, ImVec2(avail_w, row_h))[0]:
                        trigger_cmd = cmd
                    if imgui.is_item_hovered():
                        self._selected_idx = idx
                    ty = p0.y + (row_h - text_h) * 0.5
                    tx = p0.x + 10.0
                    cat = resolve_text(cmd.category) if cmd.category else ""
                    if cat:
                        dl.add_text(ImVec2(tx, ty), u32(th.accent), f"{cat}  ")
                        tx += imgui.calc_text_size(f"{cat}  ").x
                    dl.add_text(ImVec2(tx, ty), u32(th.text), resolve_text(cmd.title))
                    if cmd.shortcut:
                        sw = imgui.calc_text_size(cmd.shortcut).x
                        sx = p0.x + avail_w - sw - 12.0
                        dl.add_rect_filled(
                            ImVec2(sx - 5.0, ty - 2.0),
                            ImVec2(sx + sw + 5.0, ty + text_h + 2.0),
                            u32(with_alpha(th.border, 0.45)),
                            4.0,
                        )
                        dl.add_text(ImVec2(sx, ty), u32(th.text_muted), cmd.shortcut)
        imgui.end_child()

        if trigger_cmd is not None:
            imgui.close_current_popup()
            imgui.end_popup()
            invoke_command(trigger_cmd, CommandContext(source="internal"))
            self.executed.emit(trigger_cmd)
            return

        imgui.end_popup()
