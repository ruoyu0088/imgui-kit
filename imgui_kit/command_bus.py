"""Cross-app Command Bus: JSON command registry, local asyncio IPC server, cold-start args, and client API."""

from __future__ import annotations

import asyncio
from collections import deque
from collections.abc import Mapping, Sequence
import ctypes
from dataclasses import dataclass, field
import hmac
import json
import os
from pathlib import Path
import re
import secrets
import socket
import subprocess
import sys
import tempfile
import time
from typing import Any, Callable

from .widgets.base import resolve_text
from .widgets.command_palette import (
    CommandArgChoice,
    CommandContext,
    CommandItem,
    CommandPalette,
    invoke_command,
)

SCHEMA_VERSION = 1
MAX_MANIFEST_ARG_CHOICES = 200

ENV_REGISTRY_DIR = "IMGUI_KIT_REGISTRY_DIR"
ENV_PENDING_CMD = "IMGUI_KIT_PENDING_CMD"
ENV_PENDING_ARGS = "IMGUI_KIT_PENDING_ARGS"
ENV_PENDING_CALLER = "IMGUI_KIT_PENDING_CALLER"

CLI_FLAG_CMD = "--ik-cmd"
CLI_FLAG_ARGS = "--ik-args"
CLI_FLAG_CALLER = "--ik-caller"

_SAFE_NAME_RE = re.compile(r"[^A-Za-z0-9._-]+")
_IS_WIN = sys.platform == "win32"


# ---------------------------------------------------------------------------
# Registry directory & manifest helpers
# ---------------------------------------------------------------------------
def command_registry_dir(registry_dir: Path | str | None = None) -> Path:
    """Return the command registry directory (honoring ``IMGUI_KIT_REGISTRY_DIR``)."""
    if registry_dir is not None and str(registry_dir).strip():
        return Path(os.path.expandvars(str(registry_dir))).expanduser().resolve()
    env_dir = os.environ.get(ENV_REGISTRY_DIR, "").strip()
    if env_dir:
        return Path(os.path.expandvars(env_dir)).expanduser().resolve()
    if _IS_WIN:
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return (Path(base) / "imgui-kit" / "command_registry").resolve()
    xdg = os.environ.get("XDG_DATA_HOME", "").strip()
    base_dir = Path(xdg).expanduser() if xdg else (Path.home() / ".local" / "share")
    return (base_dir / "imgui-kit" / "command_registry").resolve()


def _safe_app_filename(app_id: str) -> str:
    cleaned = _SAFE_NAME_RE.sub("_", str(app_id or "app").strip()).strip("._")
    return f"{cleaned or 'app'}.json"


def _atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    data = json.dumps(payload, ensure_ascii=False, indent=2)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.stem}_", suffix=".tmp", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(data)
            fh.flush()
        os.replace(str(tmp_path), str(path))
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def _is_pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if _IS_WIN:
        try:
            kernel32 = ctypes.windll.kernel32
            PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
            STILL_ACTIVE = 259
            handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
            if not handle:
                return False
            try:
                code = ctypes.c_ulong(0)
                if kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
                    return int(code.value) == STILL_ACTIVE
                return True
            finally:
                kernel32.CloseHandle(handle)
        except Exception:
            return False
    try:
        os.kill(int(pid), 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False


def serialize_arg_choice(choice: CommandArgChoice) -> dict[str, str]:
    """Serialize a ``CommandArgChoice`` into a JSON-safe dictionary."""
    return {
        "value": str(choice.value),
        "title": str(choice.title),
        "subtitle": str(choice.subtitle or ""),
        "keywords": str(choice.keywords or ""),
        "badge": str(choice.badge or ""),
    }


def _parse_arg_choices(raw_choices: Any) -> tuple[CommandArgChoice, ...]:
    if not isinstance(raw_choices, list):
        return ()
    out: list[CommandArgChoice] = []
    for entry in raw_choices:
        if not isinstance(entry, dict):
            continue
        val = entry.get("value")
        if val is None:
            continue
        val_s = str(val)
        title_raw = entry.get("title")
        title_s = val_s if title_raw is None else str(title_raw)
        out.append(
            CommandArgChoice(
                value=val_s,
                title=title_s,
                subtitle=str(entry.get("subtitle", "") or ""),
                keywords=str(entry.get("keywords", "") or ""),
                badge=str(entry.get("badge", "") or ""),
            )
        )
    return tuple(out)


def serialize_command_item(
    item: CommandItem,
    *,
    max_choices: int = MAX_MANIFEST_ARG_CHOICES,
) -> dict[str, Any]:
    """Serialize a ``CommandItem`` into a JSON-safe registry dictionary."""
    raw_choices = getattr(item, "arg_choices", ()) or ()
    cap = max(0, int(max_choices))
    serialized_choices = [serialize_arg_choice(c) for c in list(raw_choices)[:cap]]
    return {
        "id": str(item.id),
        "title": resolve_text(item.title),
        "category": resolve_text(item.category) if item.category else "",
        "keywords": str(item.keywords or ""),
        "shortcut": str(item.shortcut or ""),
        "ask_args": bool(item.ask_args),
        "args_hint": str(item.args_hint or ""),
        "accepts_args": bool(item.accepts_args),
        "args_source": str(getattr(item, "args_source", "") or ""),
        "arg_choices": serialized_choices,
        "allow_custom_args": bool(getattr(item, "allow_custom_args", True)),
    }


def default_launch_argv(argv: Sequence[str] | None = None) -> list[str]:
    """Build a clean ``[sys.executable, ...]`` launch argv with cold-start flags stripped."""
    raw = list(sys.argv if argv is None else argv)
    cleaned: list[str] = []
    skip_next = False
    flags = (CLI_FLAG_CMD, CLI_FLAG_ARGS, CLI_FLAG_CALLER)
    for tok in raw:
        if skip_next:
            skip_next = False
            continue
        if tok in flags:
            skip_next = True
            continue
        if any(tok.startswith(f + "=") for f in flags):
            continue
        cleaned.append(str(tok))
    if not cleaned:
        return [sys.executable]
    # Convert relative script path (argv[0]) to absolute path when it exists on disk
    first = cleaned[0]
    if first and not first.startswith("-") and os.path.exists(first):
        cleaned[0] = str(Path(first).resolve())
    return [sys.executable, *cleaned]


# ---------------------------------------------------------------------------
# Cold-start CLI / Environment parsing
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class PendingExternalCommand:
    """External command parsed from CLI arguments or environment variables on cold start."""

    command_id: str
    args: str = ""
    caller: str = "external"
    cold_start: bool = True


def parse_cold_start_command(
    argv: Sequence[str] | None = None,
    environ: Mapping[str, str] | None = None,
) -> PendingExternalCommand | None:
    """Parse ``--ik-cmd`` / ``--ik-args`` / ``--ik-caller`` or ``IMGUI_KIT_PENDING_*`` env vars."""
    env = os.environ if environ is None else environ
    cmd_id = str(env.get(ENV_PENDING_CMD, "") or "").strip()
    args_val = str(env.get(ENV_PENDING_ARGS, "") or "")
    caller_val = str(env.get(ENV_PENDING_CALLER, "") or "").strip()

    raw_argv = list(sys.argv[1:] if argv is None else argv)
    i = 0
    while i < len(raw_argv):
        tok = str(raw_argv[i])
        if tok == CLI_FLAG_CMD and i + 1 < len(raw_argv):
            cmd_id = str(raw_argv[i + 1]).strip()
            i += 2
            continue
        if tok.startswith(CLI_FLAG_CMD + "="):
            cmd_id = tok.split("=", 1)[1].strip()
            i += 1
            continue
        if tok == CLI_FLAG_ARGS and i + 1 < len(raw_argv):
            args_val = str(raw_argv[i + 1])
            i += 2
            continue
        if tok.startswith(CLI_FLAG_ARGS + "="):
            args_val = tok.split("=", 1)[1]
            i += 1
            continue
        if tok == CLI_FLAG_CALLER and i + 1 < len(raw_argv):
            caller_val = str(raw_argv[i + 1]).strip()
            i += 2
            continue
        if tok.startswith(CLI_FLAG_CALLER + "="):
            caller_val = tok.split("=", 1)[1].strip()
            i += 1
            continue
        i += 1

    if not cmd_id:
        return None
    return PendingExternalCommand(
        command_id=cmd_id,
        args=args_val,
        caller=caller_val or "external",
        cold_start=True,
    )


# ---------------------------------------------------------------------------
# Server-side Command Bus (runs on DesktopApp's asyncio loop)
# ---------------------------------------------------------------------------
@dataclass
class _QueuedRequest:
    command_id: str
    ctx: CommandContext
    focus: bool
    future: asyncio.Future[tuple[bool, str]]


class CommandBusServer:
    """Localhost JSON-line IPC server and atomic command registry publisher for a ``DesktopApp``."""

    def __init__(
        self,
        *,
        app_id: str,
        app_name: str,
        palette: CommandPalette,
        launch_argv: Sequence[str] | None = None,
        cwd: str | Path | None = None,
        icon_path: str = "",
        registry_dir: Path | str | None = None,
        on_focus: Callable[[], None] | None = None,
        on_executed: Callable[[CommandItem, CommandContext], None] | None = None,
        defer_to_ui: bool = True,
    ) -> None:
        self.app_id = str(app_id)
        self.app_name = str(app_name or app_id)
        self.palette = palette
        self.launch_argv: list[str] = list(launch_argv) if launch_argv is not None else default_launch_argv()
        self.cwd: str = str(Path(cwd).resolve()) if cwd is not None else os.getcwd()
        self.icon_path: str = str(icon_path or "")
        self.registry_dir: Path = command_registry_dir(registry_dir)
        self.manifest_path: Path = self.registry_dir / _safe_app_filename(self.app_id)
        self._on_focus = on_focus
        self._on_executed = on_executed
        self._defer_to_ui = bool(defer_to_ui)

        self.host: str = "127.0.0.1"
        self.port: int = 0
        self.pid: int = os.getpid()
        self.token: str = secrets.token_hex(16)

        self._server: asyncio.AbstractServer | None = None
        self._queue: deque[_QueuedRequest] = deque()
        self._running: bool = False

    @property
    def is_running(self) -> bool:
        return self._running and self._server is not None and self.port > 0

    @property
    def has_pending(self) -> bool:
        return bool(self._queue)

    def _build_manifest(self, *, online: bool) -> dict[str, Any]:
        cmds = [
            serialize_command_item(item)
            for item in self.palette.commands
            if getattr(item, "expose_external", True)
        ]
        return {
            "schema_version": SCHEMA_VERSION,
            "app_id": self.app_id,
            "app_name": self.app_name,
            "launch_argv": list(self.launch_argv),
            "cwd": self.cwd,
            "icon_path": self.icon_path,
            "updated_at": time.time(),
            "ipc": {
                "host": self.host,
                "port": self.port if online else 0,
                "pid": self.pid if online else 0,
                "token": self.token if online else "",
            },
            "commands": cmds,
        }

    def sync_manifest(self, *, online: bool | None = None) -> Path:
        """Atomically write the app's command manifest JSON to the registry directory."""
        is_on = self.is_running if online is None else bool(online)
        _atomic_write_json(self.manifest_path, self._build_manifest(online=is_on))
        return self.manifest_path

    async def start(self) -> int:
        """Bind ``127.0.0.1:0``, start accepting IPC requests, and publish the online manifest."""
        if self._running and self._server is not None:
            return self.port
        self._server = await asyncio.start_server(self._handle_client, host=self.host, port=0)
        sock = self._server.sockets[0] if self._server.sockets else None
        self.port = int(sock.getsockname()[1]) if sock is not None else 0
        self._running = True
        self.sync_manifest(online=True)
        return self.port

    async def stop(self) -> None:
        """Close the IPC server and write offline manifest (keeping ``launch_argv`` & ``commands``)."""
        self._running = False
        while self._queue:
            req = self._queue.popleft()
            if not req.future.done():
                req.future.set_result((False, "Application shutting down"))
        if self._server is not None:
            self._server.close()
            try:
                await self._server.wait_closed()
            except Exception:
                pass
            self._server = None
        self.port = 0
        try:
            self.sync_manifest(online=False)
        except Exception:
            pass

    def _execute_now(self, command_id: str, ctx: CommandContext, *, focus: bool) -> tuple[bool, str]:
        item = self.palette.find_command(command_id)
        if item is None or not getattr(item, "expose_external", True):
            return False, f"Command not found: {command_id}"
        if focus and self._on_focus is not None:
            try:
                self._on_focus()
            except Exception:
                pass
        try:
            invoke_command(item, ctx)
            self.palette.executed.emit(item)
            if self._on_executed is not None:
                self._on_executed(item, ctx)
            return True, f"Executed {command_id}"
        except Exception as exc:
            return False, f"Command '{command_id}' failed: {exc}"

    def drain_ui_requests(self) -> int:
        """Execute queued IPC requests on the UI thread (called in ``DesktopApp._internal_pre_new_frame``)."""
        count = 0
        while self._queue:
            req = self._queue.popleft()
            res = self._execute_now(req.command_id, req.ctx, focus=req.focus)
            if not req.future.done():
                req.future.set_result(res)
            count += 1
        return count

    def _query_choices_now(
        self,
        command_id: str,
        query: str,
        limit: int,
    ) -> tuple[bool, str, list[dict[str, str]]]:
        item = self.palette.find_command(command_id)
        if item is None or not getattr(item, "expose_external", True):
            return False, f"Command not found: {command_id}", []
        provider = getattr(item, "arg_choices_provider", None)
        try:
            raw = provider(query) if callable(provider) else (getattr(item, "arg_choices", ()) or ())
            choices = [serialize_arg_choice(c) for c in list(raw or ())[: max(0, int(limit))]]
            return True, "", choices
        except Exception as exc:
            return False, f"Choices provider for '{command_id}' failed: {exc}", []

    async def _handle_client(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            raw = await asyncio.wait_for(reader.readline(), timeout=2.0)
            if not raw:
                return
            try:
                req = json.loads(raw.decode("utf-8"))
            except Exception:
                await self._write_resp(writer, False, "Invalid JSON request")
                return
            if not isinstance(req, dict):
                await self._write_resp(writer, False, "Request must be a JSON object")
                return

            req_token = str(req.get("token", ""))
            if not hmac.compare_digest(req_token, self.token):
                await self._write_resp(writer, False, "Invalid IPC token")
                return

            command_id = str(req.get("command_id", "")).strip()
            if not command_id:
                await self._write_resp(writer, False, "Missing command_id")
                return

            op = str(req.get("op", "execute") or "execute").strip().lower()
            if op == "choices":
                query = str(req.get("query", "") or "")
                try:
                    limit = int(req.get("limit", 100))
                except (TypeError, ValueError):
                    limit = 100
                limit = max(0, limit)
                ok, msg, choices = self._query_choices_now(command_id, query, limit)
                payload: dict[str, Any] = {"ok": bool(ok), "choices": choices}
                if msg:
                    payload["message"] = msg
                await self._write_json(writer, payload)
                return

            if op != "execute":
                await self._write_resp(writer, False, f"Unsupported op: {op}")
                return

            src = "internal" if req.get("source") == "internal" else "external"
            ctx = CommandContext(
                source=src,
                caller=str(req.get("caller", "")),
                args=str(req.get("args", "")),
                cold_start=False,
            )
            focus = bool(req.get("focus", True))

            if self._defer_to_ui:
                loop = asyncio.get_running_loop()
                fut: asyncio.Future[tuple[bool, str]] = loop.create_future()
                self._queue.append(_QueuedRequest(command_id=command_id, ctx=ctx, focus=focus, future=fut))
                try:
                    ok, msg = await asyncio.wait_for(fut, timeout=5.0)
                except asyncio.TimeoutError:
                    ok, msg = False, "UI thread timed out executing command"
            else:
                ok, msg = self._execute_now(command_id, ctx, focus=focus)

            await self._write_resp(writer, ok, msg)
        except Exception:
            pass
        finally:
            try:
                writer.close()
                await writer.wait_closed()
            except Exception:
                pass

    @staticmethod
    async def _write_json(writer: asyncio.StreamWriter, payload: dict[str, Any]) -> None:
        line = (json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8")
        writer.write(line)
        await writer.drain()

    @classmethod
    async def _write_resp(cls, writer: asyncio.StreamWriter, ok: bool, message: str) -> None:
        await cls._write_json(writer, {"ok": bool(ok), "message": str(message)})


# ---------------------------------------------------------------------------
# Client-side Discovery & Invocation API (for external launchers like KeyDeck)
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class RegisteredCommand:
    """Metadata of a single externally-exposed command read from a registry manifest."""

    id: str
    title: str
    category: str = ""
    keywords: str = ""
    shortcut: str = ""
    ask_args: bool = False
    args_hint: str = ""
    accepts_args: bool = True
    args_source: str = ""
    arg_choices: tuple[CommandArgChoice, ...] = ()
    allow_custom_args: bool = True


@dataclass
class RegisteredApp:
    """Registered ``imgui-kit`` application entry discovered from the command registry."""

    app_id: str
    app_name: str
    launch_argv: list[str] = field(default_factory=list)
    cwd: str = ""
    icon_path: str = ""
    updated_at: float = 0.0
    ipc_host: str = "127.0.0.1"
    ipc_port: int = 0
    ipc_pid: int = 0
    ipc_token: str = ""
    commands: list[RegisteredCommand] = field(default_factory=list)
    is_online: bool = False
    manifest_path: Path | None = None

    def find_command(self, command_id: str) -> RegisteredCommand | None:
        for cmd in self.commands:
            if cmd.id == command_id:
                return cmd
        return None


def discover_registered_apps(
    registry_dir: Path | str | None = None,
    *,
    check_online: bool = True,
) -> list[RegisteredApp]:
    """Discover all registered ``imgui-kit`` apps and their commands from ``registry_dir``."""
    rdir = command_registry_dir(registry_dir)
    if not rdir.is_dir():
        return []
    apps: list[RegisteredApp] = []
    for p in sorted(rdir.glob("*.json"), key=lambda x: x.name.lower()):
        try:
            raw = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            continue
        if not isinstance(raw, dict) or int(raw.get("schema_version", 0)) != SCHEMA_VERSION:
            continue
        app_id = str(raw.get("app_id", "")).strip()
        if not app_id:
            continue
        ipc = raw.get("ipc") if isinstance(raw.get("ipc"), dict) else {}
        host = str(ipc.get("host", "127.0.0.1") or "127.0.0.1")
        port = int(ipc.get("port", 0) or 0)
        pid = int(ipc.get("pid", 0) or 0)
        token = str(ipc.get("token", "") or "")

        cmds: list[RegisteredCommand] = []
        raw_cmds = raw.get("commands")
        if isinstance(raw_cmds, list):
            for c in raw_cmds:
                if not isinstance(c, dict) or not c.get("id"):
                    continue
                cmds.append(
                    RegisteredCommand(
                        id=str(c["id"]),
                        title=str(c.get("title", c["id"])),
                        category=str(c.get("category", "")),
                        keywords=str(c.get("keywords", "")),
                        shortcut=str(c.get("shortcut", "")),
                        ask_args=bool(c.get("ask_args", False)),
                        args_hint=str(c.get("args_hint", "")),
                        accepts_args=bool(c.get("accepts_args", True)),
                        args_source=str(c.get("args_source", "") or ""),
                        arg_choices=_parse_arg_choices(c.get("arg_choices")),
                        allow_custom_args=bool(c.get("allow_custom_args", True)),
                    )
                )

        online = bool(port > 0 and pid > 0 and _is_pid_alive(pid)) if check_online else (port > 0)
        apps.append(
            RegisteredApp(
                app_id=app_id,
                app_name=str(raw.get("app_name", app_id) or app_id),
                launch_argv=[str(x) for x in (raw.get("launch_argv") or [])],
                cwd=str(raw.get("cwd", "") or ""),
                icon_path=str(raw.get("icon_path", "") or ""),
                updated_at=float(raw.get("updated_at", 0.0) or 0.0),
                ipc_host=host,
                ipc_port=port,
                ipc_pid=pid,
                ipc_token=token,
                commands=cmds,
                is_online=online,
                manifest_path=p.resolve(),
            )
        )
    return apps


def invoke_registered_command(
    app: RegisteredApp,
    command_id: str,
    *,
    args: str = "",
    caller: str = "external",
    focus: bool = True,
    timeout: float = 1.5,
) -> tuple[bool, str]:
    """Invoke ``command_id`` on ``app`` via hot local IPC, falling back to cold-start launch."""
    cmd_id = str(command_id or "").strip()
    if not cmd_id:
        return False, "Missing command_id"

    # 1. Try hot local IPC when a port is registered
    if app.ipc_port > 0:
        payload = (
            json.dumps(
                {
                    "token": app.ipc_token,
                    "command_id": cmd_id,
                    "source": "external",
                    "caller": str(caller or "external"),
                    "args": str(args or ""),
                    "focus": bool(focus),
                },
                ensure_ascii=False,
            )
            + "\n"
        ).encode("utf-8")
        try:
            with socket.create_connection((app.ipc_host or "127.0.0.1", int(app.ipc_port)), timeout=float(timeout)) as sock:
                sock.settimeout(float(timeout))
                sock.sendall(payload)
                buf = bytearray()
                while b"\n" not in buf:
                    chunk = sock.recv(4096)
                    if not chunk:
                        break
                    buf.extend(chunk)
                if buf:
                    resp = json.loads(buf.split(b"\n", 1)[0].decode("utf-8"))
                    if isinstance(resp, dict):
                        return bool(resp.get("ok", False)), str(resp.get("message", ""))
        except (OSError, ValueError, json.JSONDecodeError):
            # Offline or stale port -> fall through to cold-start launch
            pass

    # 2. Cold-start fallback using launch_argv + env vars + CLI flags
    if not app.launch_argv:
        return False, f"App '{app.app_name}' is offline and has no launch_argv"

    env = os.environ.copy()
    env[ENV_PENDING_CMD] = cmd_id
    env[ENV_PENDING_ARGS] = str(args or "")
    env[ENV_PENDING_CALLER] = str(caller or "external")

    launch_cmd = list(app.launch_argv) + [CLI_FLAG_CMD, cmd_id, CLI_FLAG_CALLER, str(caller or "external")]
    if args and "\n" not in args and "\r" not in args and len(args) <= 512:
        launch_cmd.extend([CLI_FLAG_ARGS, str(args)])

    cwd = app.cwd if (app.cwd and os.path.isdir(app.cwd)) else None
    flags = (
        getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        | getattr(subprocess, "DETACHED_PROCESS", 0)
    )
    try:
        subprocess.Popen(
            launch_cmd,
            cwd=cwd,
            env=env,
            creationflags=flags,
            close_fds=True,
        )
        return True, f"Launched {app.app_name} (cold start: {cmd_id})"
    except OSError as exc:
        return False, f"Failed to launch {app.app_name}: {exc}"


def query_registered_command_choices(
    app: RegisteredApp,
    command_id: str,
    *,
    query: str = "",
    limit: int = 100,
    timeout: float = 1.0,
) -> tuple[bool, list[CommandArgChoice]]:
    """Query live argument choices via TCP IPC ``op='choices'``, falling back to manifest ``arg_choices``.

    Returns ``(is_live, choices)`` where ``is_live`` is ``True`` if the response came from
    the running app's IPC server and ``False`` when falling back to offline manifest cache.
    """
    cmd_id = str(command_id or "").strip()
    if not cmd_id:
        return False, []
    eff_limit = max(0, int(limit))
    cmd_meta = app.find_command(cmd_id)
    fallback = list(cmd_meta.arg_choices[:eff_limit]) if cmd_meta is not None else []

    if app.ipc_port > 0:
        payload = (
            json.dumps(
                {
                    "op": "choices",
                    "token": app.ipc_token,
                    "command_id": cmd_id,
                    "query": str(query or ""),
                    "limit": eff_limit,
                },
                ensure_ascii=False,
            )
            + "\n"
        ).encode("utf-8")
        try:
            with socket.create_connection(
                (app.ipc_host or "127.0.0.1", int(app.ipc_port)),
                timeout=float(timeout),
            ) as sock:
                sock.settimeout(float(timeout))
                sock.sendall(payload)
                buf = bytearray()
                while b"\n" not in buf:
                    chunk = sock.recv(8192)
                    if not chunk:
                        break
                    buf.extend(chunk)
                if buf:
                    resp = json.loads(buf.split(b"\n", 1)[0].decode("utf-8"))
                    if isinstance(resp, dict) and resp.get("ok"):
                        live = list(_parse_arg_choices(resp.get("choices")))[:eff_limit]
                        return True, live
        except (OSError, ValueError, json.JSONDecodeError):
            pass

    return False, fallback
