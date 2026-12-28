"""Unit tests for Cross-App Command Bus (registry, local IPC, cold-start, CommandContext)."""

from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest

import imgui_kit
from imgui_kit import (
    CommandArgChoice,
    CommandBusServer,
    CommandContext,
    CommandItem,
    CommandPalette,
    DesktopApp,
    MAX_MANIFEST_ARG_CHOICES,
    command_registry_dir,
    default_launch_argv,
    discover_registered_apps,
    invoke_command,
    invoke_registered_command,
    parse_cold_start_command,
    query_registered_command_choices,
    serialize_command_item,
)


class CommandBusTests(unittest.TestCase):
    def test_top_level_exports_present(self) -> None:
        for name in (
            "CommandArgChoice",
            "CommandContext",
            "invoke_command",
            "CommandBusServer",
            "MAX_MANIFEST_ARG_CHOICES",
            "PendingExternalCommand",
            "RegisteredApp",
            "RegisteredCommand",
            "command_registry_dir",
            "discover_registered_apps",
            "invoke_registered_command",
            "parse_cold_start_command",
            "query_registered_command_choices",
            "serialize_arg_choice",
        ):
            self.assertIn(name, imgui_kit.__all__)
            self.assertTrue(hasattr(imgui_kit, name))

    def test_invoke_command_legacy_zero_arg_and_context_arg(self) -> None:
        seen_legacy: list[str] = []
        seen_ctx: list[CommandContext] = []

        c_legacy = CommandItem("old", "Legacy", lambda: seen_legacy.append("ran"))
        c_new = CommandItem("new", "Context", lambda ctx: seen_ctx.append(ctx), ask_args=True, args_hint="query")

        invoke_command(c_legacy, CommandContext(source="external", caller="keydeck", args="abc"))
        self.assertEqual(seen_legacy, ["ran"])

        ext_ctx = CommandContext(source="external", caller="keydeck", args="hello world", cold_start=True)
        invoke_command(c_new, ext_ctx)
        self.assertEqual(seen_ctx, [ext_ctx])

        # Default internal context
        invoke_command(c_new)
        self.assertEqual(seen_ctx[-1], CommandContext(source="internal"))

    def test_parse_cold_start_command_cli_and_env(self) -> None:
        # Env only
        p_env = parse_cold_start_command(
            argv=[],
            environ={
                "IMGUI_KIT_PENDING_CMD": "open_settings",
                "IMGUI_KIT_PENDING_ARGS": "line1\nline2",
                "IMGUI_KIT_PENDING_CALLER": "keydeck",
            },
        )
        self.assertIsNotNone(p_env)
        assert p_env is not None
        self.assertEqual((p_env.command_id, p_env.args, p_env.caller, p_env.cold_start), ("open_settings", "line1\nline2", "keydeck", True))

        # CLI overrides env
        p_cli = parse_cold_start_command(
            argv=["--ik-cmd", "run_task", "--ik-args=foo bar", "--ik-caller", "launcher"],
            environ={"IMGUI_KIT_PENDING_CMD": "ignored"},
        )
        assert p_cli is not None
        self.assertEqual((p_cli.command_id, p_cli.args, p_cli.caller), ("run_task", "foo bar", "launcher"))

        # default_launch_argv strips cold-start flags
        argv_clean = default_launch_argv(["app.py", "--theme", "dark", "--ik-cmd", "x", "--ik-args=y", "--ik-caller", "z"])
        self.assertNotIn("--ik-cmd", argv_clean)
        self.assertNotIn("--ik-args=y", argv_clean)
        self.assertIn("--theme", argv_clean)
        self.assertIn("dark", argv_clean)

    def test_registry_atomic_write_offline_retention_and_hot_ipc_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            reg_dir = Path(tmp)
            received: list[tuple[str, CommandContext]] = []
            focused = [0]

            pal = CommandPalette(
                commands=[
                    CommandItem("ping", "Ping Action", lambda ctx: received.append(("ping", ctx)), category="Net", ask_args=True, args_hint="host"),
                    CommandItem("secret", "Hidden", lambda: None, expose_external=False),
                    CommandItem("legacy", "Legacy No-Arg", lambda: received.append(("legacy", CommandContext(source="internal")))),
                ]
            )

            async def _run() -> None:
                srv = CommandBusServer(
                    app_id="Demo.CommandBus",
                    app_name="Demo App",
                    palette=pal,
                    launch_argv=[sys.executable, "-c", "pass"],
                    cwd=tmp,
                    registry_dir=reg_dir,
                    on_focus=lambda: focused.__setitem__(0, focused[0] + 1),
                    defer_to_ui=False,
                )
                port = await srv.start()
                self.assertGreater(port, 0)

                # Discover online app; expose_external=False command must be omitted
                apps = discover_registered_apps(reg_dir)
                self.assertEqual(len(apps), 1)
                app = apps[0]
                self.assertTrue(app.is_online)
                self.assertEqual(app.ipc_port, port)
                self.assertEqual({c.id for c in app.commands}, {"ping", "legacy"})
                ping_meta = app.find_command("ping")
                assert ping_meta is not None
                self.assertTrue(ping_meta.ask_args)
                self.assertEqual(ping_meta.args_hint, "host")

                # Hot IPC roundtrip from worker thread (blocking client socket against asyncio server)
                res_holder: list[tuple[bool, str]] = []

                def _call_client() -> None:
                    res_holder.append(
                        invoke_registered_command(app, "ping", args="example.local", caller="keydeck", focus=True)
                    )
                    res_holder.append(
                        invoke_registered_command(app, "legacy", caller="keydeck", focus=False)
                    )
                    # Hidden command rejected
                    res_holder.append(
                        invoke_registered_command(app, "secret", caller="keydeck")
                    )

                t = threading.Thread(target=_call_client)
                t.start()
                while t.is_alive():
                    await asyncio.sleep(0.01)
                t.join()

                self.assertTrue(res_holder[0][0], res_holder[0][1])
                self.assertTrue(res_holder[1][0], res_holder[1][1])
                self.assertFalse(res_holder[2][0])
                self.assertEqual(focused[0], 1)  # Only ping requested focus=True
                self.assertEqual(received[0][0], "ping")
                self.assertEqual(received[0][1], CommandContext(source="external", caller="keydeck", args="example.local", cold_start=False))
                self.assertEqual(received[1][0], "legacy")

                # Invalid token rejected
                bad_app = discover_registered_apps(reg_dir)[0]
                bad_app.ipc_token = "wrong-token"
                bad_res: list[tuple[bool, str]] = []
                t2 = threading.Thread(target=lambda: bad_res.append(invoke_registered_command(bad_app, "ping")))
                t2.start()
                while t2.is_alive():
                    await asyncio.sleep(0.01)
                t2.join()
                self.assertFalse(bad_res[0][0])

                # Stop server -> offline manifest retains launch_argv & commands, clears port/pid/token
                await srv.stop()
                raw = json.loads(srv.manifest_path.read_text(encoding="utf-8"))
                self.assertEqual(raw["ipc"]["port"], 0)
                self.assertEqual(raw["ipc"]["pid"], 0)
                self.assertEqual(raw["ipc"]["token"], "")
                self.assertEqual(len(raw["commands"]), 2)
                self.assertEqual(raw["launch_argv"], [sys.executable, "-c", "pass"])

                apps_off = discover_registered_apps(reg_dir)
                self.assertEqual(len(apps_off), 1)
                self.assertFalse(apps_off[0].is_online)

            asyncio.run(_run())

    def test_cold_start_fallback_launches_process_with_env_and_args(self) -> None:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            reg_dir = Path(tmp) / "reg"
            marker = Path(tmp) / "cold_out.json"
            helper_script = Path(tmp) / "cold_target.py"
            helper_script.write_text(
                "import json, os, sys\n"
                "from pathlib import Path\n"
                "from imgui_kit.command_bus import parse_cold_start_command\n"
                "p = parse_cold_start_command()\n"
                f"Path({str(marker)!r}).write_text(json.dumps({{'id': p.command_id, 'args': p.args, 'caller': p.caller, 'cold': p.cold_start}}), encoding='utf-8')\n",
                encoding="utf-8",
            )

            # Write an offline manifest pointing to helper_script
            pal = CommandPalette(commands=[CommandItem("export", "Export", lambda ctx: None)])
            srv = CommandBusServer(
                app_id="Demo.ColdStart",
                app_name="Cold App",
                palette=pal,
                launch_argv=[sys.executable, str(helper_script)],
                cwd=tmp,
                registry_dir=reg_dir,
            )
            srv.sync_manifest(online=False)

            app = discover_registered_apps(reg_dir)[0]
            self.assertFalse(app.is_online)
            ok, msg = invoke_registered_command(app, "export", args="multi\nline args", caller="keydeck")
            self.assertTrue(ok, msg)

            # Wait briefly for spawned Python helper to write marker
            import time

            for _ in range(60):
                if marker.exists():
                    break
                time.sleep(0.05)
            self.assertTrue(marker.exists(), "Cold-start process did not execute")
            data = json.loads(marker.read_text(encoding="utf-8"))
            self.assertEqual(data, {"id": "export", "args": "multi\nline args", "caller": "keydeck", "cold": True})

    def test_desktop_app_bind_palette_and_deferred_cold_start_dispatch(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            reg_dir = Path(tmp)
            ran: list[CommandContext] = []

            class _App(DesktopApp):
                def render_body(self) -> None:
                    pass

            app = _App(app_id="Demo.Deferred", title="Deferred App")
            # Simulate a cold-start pending command whose handler isn't registered yet
            app._pending_external_cmd = parse_cold_start_command(
                argv=["--ik-cmd", "late_cmd", "--ik-args", "payload", "--ik-caller", "keydeck"],
                environ={},
            )
            pal = CommandPalette(commands=[CommandItem("early", "Early", lambda: None)])
            app.bind_command_palette(pal, registry_dir=reg_dir)

            # First dispatch attempt fails because "late_cmd" is not registered yet -> preserved!
            self.assertFalse(app.dispatch_pending_external_command())
            self.assertIsNotNone(app._pending_external_cmd)

            # Dynamically register "late_cmd", sync manifest, then dispatch succeeds!
            pal.add_command(CommandItem("late_cmd", "Late", lambda ctx: ran.append(ctx)))
            app.sync_external_commands()
            self.assertTrue(app.dispatch_pending_external_command())
            self.assertIsNone(app._pending_external_cmd)
            self.assertEqual(ran, [CommandContext(source="external", caller="keydeck", args="payload", cold_start=True)])

            # Registry JSON reflects the newly synced command
            apps = discover_registered_apps(reg_dir)
            self.assertEqual({c.id for c in apps[0].commands}, {"early", "late_cmd"})

            # Respect IMGUI_KIT_REGISTRY_DIR env var
            old_env = os.environ.get("IMGUI_KIT_REGISTRY_DIR")
            try:
                os.environ["IMGUI_KIT_REGISTRY_DIR"] = str(reg_dir)
                self.assertEqual(command_registry_dir(), reg_dir.resolve())
            finally:
                if old_env is None:
                    os.environ.pop("IMGUI_KIT_REGISTRY_DIR", None)
                else:
                    os.environ["IMGUI_KIT_REGISTRY_DIR"] = old_env

    def test_arg_choices_manifest_roundtrip_and_cap(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            reg_dir = Path(tmp)
            many_choices = [
                CommandArgChoice(
                    value=f"item_{i}",
                    title=f"Item {i}",
                    subtitle=f"Sub {i}",
                    keywords=f"kw{i}",
                    badge=f"#{i}",
                )
                for i in range(MAX_MANIFEST_ARG_CHOICES + 35)
            ]
            pal = CommandPalette(
                commands=[
                    CommandItem(
                        "paste_clip",
                        "Paste Clip",
                        lambda ctx: None,
                        ask_args=True,
                        args_source="clipboard:text",
                        allow_custom_args=True,
                    ),
                    CommandItem(
                        "play_list",
                        "Play List",
                        lambda ctx: None,
                        ask_args=True,
                        args_source="dynamic",
                        arg_choices=many_choices,
                        arg_choices_provider=lambda q: [],
                        allow_custom_args=False,
                    ),
                ]
            )
            srv = CommandBusServer(
                app_id="Demo.ChoicesRoundtrip",
                app_name="Choices App",
                palette=pal,
                launch_argv=[sys.executable, "-c", "pass"],
                cwd=tmp,
                registry_dir=reg_dir,
            )
            srv.sync_manifest(online=False)

            raw = json.loads(srv.manifest_path.read_text(encoding="utf-8"))
            raw_by_id = {c["id"]: c for c in raw["commands"]}
            self.assertNotIn("arg_choices_provider", raw_by_id["play_list"])
            self.assertEqual(len(raw_by_id["play_list"]["arg_choices"]), MAX_MANIFEST_ARG_CHOICES)

            apps = discover_registered_apps(reg_dir)
            self.assertEqual(len(apps), 1)
            clip_cmd = apps[0].find_command("paste_clip")
            play_cmd = apps[0].find_command("play_list")
            assert clip_cmd is not None and play_cmd is not None

            self.assertEqual(clip_cmd.args_source, "clipboard:text")
            self.assertTrue(clip_cmd.allow_custom_args)
            self.assertEqual(clip_cmd.arg_choices, ())

            self.assertEqual(play_cmd.args_source, "dynamic")
            self.assertFalse(play_cmd.allow_custom_args)
            self.assertEqual(len(play_cmd.arg_choices), MAX_MANIFEST_ARG_CHOICES)
            self.assertEqual(
                play_cmd.arg_choices[0],
                CommandArgChoice(value="item_0", title="Item 0", subtitle="Sub 0", keywords="kw0", badge="#0"),
            )

            # serialize_command_item respects custom max_choices
            d = serialize_command_item(pal.commands[1], max_choices=5)
            self.assertEqual(len(d["arg_choices"]), 5)

    def test_ipc_choices_dynamic_static_offline_fallback_and_execute_compat(self) -> None:
        import socket

        with tempfile.TemporaryDirectory() as tmp:
            reg_dir = Path(tmp)
            cached_choices = [
                CommandArgChoice("cached_1", "Cached Playlist 1", subtitle="offline", badge="10"),
                CommandArgChoice("cached_2", "Cached Playlist 2", subtitle="offline", badge="20"),
            ]
            live_pool = [
                CommandArgChoice("live_rock", "Rock Classics", subtitle="32 tracks", keywords="rock", badge="32"),
                CommandArgChoice("live_jazz", "Late Night Jazz", subtitle="18 tracks", keywords="jazz", badge="18"),
                CommandArgChoice("live_lofi", "Lo-Fi Study", subtitle="45 tracks", keywords="lofi", badge="45"),
            ]
            executed_args: list[str] = []

            def _provider(query: str) -> list[CommandArgChoice]:
                q = query.strip().lower()
                if not q:
                    return list(live_pool)
                return [c for c in live_pool if q in c.title.lower() or q in c.keywords.lower()]

            pal = CommandPalette(
                commands=[
                    CommandItem(
                        "play",
                        "Play Playlist",
                        lambda ctx: executed_args.append(ctx.args),
                        ask_args=True,
                        args_source="dynamic",
                        arg_choices=cached_choices,
                        arg_choices_provider=_provider,
                        allow_custom_args=False,
                    ),
                    CommandItem(
                        "preset",
                        "Apply Preset",
                        lambda ctx: executed_args.append(ctx.args),
                        ask_args=True,
                        args_source="static",
                        arg_choices=(
                            CommandArgChoice("dark", "Dark Mode", badge="theme"),
                            CommandArgChoice("light", "Light Mode", badge="theme"),
                        ),
                    ),
                    CommandItem("hidden", "Hidden", lambda: None, expose_external=False),
                ]
            )

            async def _run() -> None:
                srv = CommandBusServer(
                    app_id="Demo.ChoicesIPC",
                    app_name="Music App",
                    palette=pal,
                    launch_argv=[sys.executable, "-c", "pass"],
                    cwd=tmp,
                    registry_dir=reg_dir,
                    defer_to_ui=False,
                )
                port = await srv.start()
                self.assertGreater(port, 0)
                app = discover_registered_apps(reg_dir)[0]

                results: dict[str, object] = {}

                def _client_checks() -> None:
                    # 1. Dynamic provider with query & limit
                    results["all"] = query_registered_command_choices(app, "play")
                    results["filtered"] = query_registered_command_choices(app, "play", query="jazz")
                    results["limited"] = query_registered_command_choices(app, "play", limit=2)
                    # 2. Static command without provider falls back to item.arg_choices on server
                    results["static"] = query_registered_command_choices(app, "preset")
                    # 3. Explicit op="execute" works alongside legacy omitted op
                    with socket.create_connection((app.ipc_host, app.ipc_port), timeout=1.5) as s:
                        s.sendall(
                            (
                                json.dumps(
                                    {
                                        "op": "execute",
                                        "token": app.ipc_token,
                                        "command_id": "play",
                                        "args": "live_jazz",
                                        "caller": "keydeck",
                                        "focus": False,
                                    }
                                )
                                + "\n"
                            ).encode("utf-8")
                        )
                        results["explicit_exec"] = json.loads(s.recv(4096).decode("utf-8"))
                    # 4. Legacy request omitting "op" still works
                    results["legacy_exec"] = invoke_registered_command(app, "play", args="live_rock", focus=False)
                    # 5. Hidden command returns not live / empty
                    results["hidden"] = query_registered_command_choices(app, "hidden")
                    # 6. Unknown op rejected cleanly
                    with socket.create_connection((app.ipc_host, app.ipc_port), timeout=1.5) as s:
                        s.sendall(
                            (
                                json.dumps({"op": "unknown_op", "token": app.ipc_token, "command_id": "play"}) + "\n"
                            ).encode("utf-8")
                        )
                        results["bad_op"] = json.loads(s.recv(4096).decode("utf-8"))

                t = threading.Thread(target=_client_checks)
                t.start()
                while t.is_alive():
                    await asyncio.sleep(0.01)
                t.join()

                self.assertEqual(results["all"], (True, live_pool))
                self.assertEqual(results["filtered"], (True, [live_pool[1]]))
                self.assertEqual(results["limited"], (True, live_pool[:2]))
                self.assertEqual(
                    results["static"],
                    (
                        True,
                        [
                            CommandArgChoice("dark", "Dark Mode", badge="theme"),
                            CommandArgChoice("light", "Light Mode", badge="theme"),
                        ],
                    ),
                )
                self.assertTrue(results["explicit_exec"]["ok"])  # type: ignore[index]
                self.assertTrue(results["legacy_exec"][0])  # type: ignore[index]
                self.assertEqual(executed_args, ["live_jazz", "live_rock"])
                self.assertEqual(results["hidden"], (False, []))
                self.assertFalse(results["bad_op"]["ok"])  # type: ignore[index]

                # 7. Stop server -> stale port connection fails -> automatic fallback to cached arg_choices
                stale_app = discover_registered_apps(reg_dir)[0]
                await srv.stop()
                is_live_stale, stale_choices = query_registered_command_choices(stale_app, "play")
                self.assertFalse(is_live_stale)
                self.assertEqual(stale_choices, cached_choices)

                # 8. Re-discover offline app (ipc_port == 0) -> immediate fallback to cached arg_choices
                offline_app = discover_registered_apps(reg_dir)[0]
                self.assertEqual(offline_app.ipc_port, 0)
                is_live_off, off_choices = query_registered_command_choices(offline_app, "play", limit=1)
                self.assertFalse(is_live_off)
                self.assertEqual(off_choices, cached_choices[:1])

            asyncio.run(_run())


if __name__ == "__main__":
    unittest.main()
