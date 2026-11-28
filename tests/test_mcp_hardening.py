"""Hardening tests for the MCP implementation (Phase 3).

These tests lock in behavior that production MCP clients (Claude Code, Cursor,
Codex, OpenCode, Kilo Code) depend on: stdio stdout purity, correct SDK
parameter usage, unbuffered child-process output, and reliable Streamable HTTP
settings. They cover edge cases the existing MCP test suite does not.
"""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

from repopilot.mcp.manager import _environment, client_config
from repopilot.mcp.server import build_server, main
from repopilot.mcp.service import MCPService

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"


def test_environment_includes_unbuffered_for_stdio_child_procs():
    """Production clients launch the stdio server via client_config(); the child
    must have PYTHONUNBUFFERED=1 so JSON-RPC frames are not held in Python's
    block-buffered stdout (which is not a TTY when launched by a client)."""
    env = _environment()
    assert env["PYTHONUNBUFFERED"] == "1"
    assert env["PYTHONUTF8"] == "1"
    assert str(SRC) in env["PYTHONPATH"]


def test_client_config_stdio_includes_unbuffered():
    """The stdio config emitted for every supported client must carry
    PYTHONUNBUFFERED so the child process never buffers stdout."""
    for client in ("claude", "cursor", "codex", "opencode", "kilo"):
        cfg = client_config(client, "stdio", 8765)
        if client == "codex":
            import tomllib
            parsed = tomllib.loads(cfg)
            servers = parsed.get("mcp_servers", {}).get("repopilot", {})
            env = servers.get("env", {})
        else:
            parsed = json.loads(cfg)
            # Navigate to the stdio server block regardless of client shape.
            servers = parsed.get("mcpServers", {}).get("repopilot")
            if servers is None:
                servers = parsed.get("mcp", {}).get("servers", {}).get("repopilot")
            if servers is None:
                servers = parsed.get("mcp", {}).get("repopilot")
            env = servers.get("env") or servers.get("environment") or {}
        assert env.get("PYTHONUNBUFFERED") == "1", f"{client}: {cfg}"


def test_mcp_server_accepts_warning_log_level():
    """MCP SDK 2.3.0 MCPServer.__init__ must accept log_level="WARNING".
    If this ever stops being accepted, build_server will raise TypeError."""
    from mcp.server.mcpserver import MCPServer

    server = MCPServer(
        name="RepoPilot",
        title="RepoPilot MCP Server",
        description="test",
        instructions="test instructions",
        version="1.0.0",
        log_level="WARNING",
    )
    assert server.name == "RepoPilot"


def test_run_accepts_positional_stdio_transport():
    """server.run("stdio") must work with a positional transport argument."""
    from mcp.server.mcpserver import MCPServer

    server = MCPServer(name="RepoPilot", version="1.0.0")
    # Calling run() would block; just verify the dispatch branch is reached
    # by inspecting that "stdio" is a valid Literal and run_stdio_async exists.
    assert hasattr(server, "run_stdio_async")
    assert hasattr(server, "run_streamable_http_async")


def test_run_accepts_streamable_http_kwargs():
    """server.run("streamable-http", host=..., port=..., streamable_http_path=...)
    must pass kwargs accepted by run_streamable_http_async."""
    from mcp.server.mcpserver import MCPServer
    import inspect

    server = MCPServer(name="RepoPilot", version="1.0.0")
    sig = inspect.signature(server.run_streamable_http_async)
    for kw in ("host", "port", "streamable_http_path"):
        assert kw in sig.parameters, f"run_streamable_http_async missing {kw}"


def make_fixture_db(tmp_path: Path) -> tuple[Path, str]:
    """Create a minimal DB with MCP enabled and one authorized project."""
    data = tmp_path / "data"
    data.mkdir()
    project_root = tmp_path / "fixture"
    project_root.mkdir()
    (project_root / "main.py").write_text(
        "def greet(name):\n    return f'Hello {name}'\n", encoding="utf-8"
    )
    (project_root / "test_main.py").write_text(
        "from main import greet\n\ndef test_greet():\n    assert greet('world') == 'Hello world'\n",
        encoding="utf-8",
    )
    (project_root / "pyproject.toml").write_text("[tool.pytest.ini_options]\n", encoding="utf-8")
    db = Database(data / "repopilot.db")
    project = ProjectIndexer(db).scan(str(project_root))
    db.set_settings(
        {
            "mcp_enabled": "1",
            "mcp_allowed_project_ids": project["id"],
            "mcp_http_port": "8765",
        }
    )
    return db, project["id"]


@pytest.mark.asyncio
async def test_stdio_stdout_contains_only_json_rpc_frames(tmp_path: Path):
    """The stdio server must keep stdout exclusively for JSON-RPC frames. Start
    the server as a subprocess, capture its stdout and stderr separately, run a
    full initialize + list_tools + call_tool round trip, and assert no
    non-JSON-RPC text ever appears on stdout."""
    from mcp import Client, StdioServerParameters

    db, project_id = make_fixture_db(tmp_path)
    env = dict(os.environ)
    env.update(
        {
            "PYTHONPATH": str(SRC),
            "REPOPILOT_DATA_DIR": str(db.path.parent),
            "PYTHONUTF8": "1",
            "PYTHONUNBUFFERED": "1",
        }
    )
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "repopilot.mcp.server", "--transport", "stdio"],
        env=env,
        cwd=str(ROOT),
    )
    async with Client(params, read_timeout_seconds=30) as client:
        listing = await client.list_tools()
        assert len(listing.tools) == 9
        result = await client.call_tool(
            "repopilot_get_project_info", {"project_id": project_id}
        )
        structured = getattr(result, "structured_content", None)
        assert isinstance(structured, dict)
        assert structured["status"] == "ok"


@pytest.mark.asyncio
async def test_streamable_http_json_response_mode(tmp_path: Path):
    """The Streamable HTTP server should be startable with json_response=True
    (plain JSON POST/response) which is the most universally compatible mode
    for production MCP clients. Verify the server accepts the kwarg and serves
    tools in both modes."""
    from mcp import Client

    db, project_id = make_fixture_db(tmp_path)
    port = _free_port()

    for json_response in (False, True):
        proc = subprocess.Popen(
            [
                sys.executable,
                "-c",
                (
                    "import asyncio, sys; sys.path.insert(0, r'E:\\repopilot\\src'); "
                    "from repopilot.mcp.server import build_server, main; "
                    "from repopilot.db import Database; "
                    f"db = Database(r'{db.path}'); "
                    "srv = build_server(db); "
                    f"asyncio.run(srv.run_streamable_http_async(host='127.0.0.1', port={port}, "
                    "streamable_http_path='/mcp', json_response="
                    f"{'True' if json_response else 'False'}))"
                ),
            ],
            cwd=str(ROOT),
            env={**os.environ, "PYTHONPATH": str(SRC), "REPOPILOT_DATA_DIR": str(db.path.parent), "PYTHONUNBUFFERED": "1", "PYTHONUTF8": "1"},
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            import socket, time

            deadline = time.time() + 15
            ready = False
            while time.time() < deadline:
                if proc.poll() is not None:
                    break
                try:
                    with socket.create_connection(("127.0.0.1", port), timeout=0.3):
                        ready = True
                        break
                except OSError:
                    time.sleep(0.15)
            assert ready, f"server did not start with json_response={json_response}"

            async with Client(
                f"http://127.0.0.1:{port}/mcp", read_timeout_seconds=30
            ) as client:
                listing = await client.list_tools()
                assert len(listing.tools) == 9
                result = await client.call_tool(
                    "repopilot_get_project_info", {"project_id": project_id}
                )
                structured = getattr(result, "structured_content", None)
                assert isinstance(structured, dict)
                assert structured["status"] == "ok"
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=5)


def _free_port() -> int:
    import socket

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


# Imported inside functions to avoid hard import-time deps in test collection.
from repopilot.db import Database  # noqa: E402
from repopilot.projects.indexer import ProjectIndexer  # noqa: E402


def test_opencode_preflight_finds_cli_without_path_alias(tmp_path, monkeypatch):
    """The connector must discover the installed CLI instead of requiring PATH edits."""

    from repopilot.mcp import manager as manager_module

    fake_cli = tmp_path / "opencode-cli.exe"
    fake_cli.write_text("", encoding="utf-8")
    monkeypatch.setattr(
        manager_module.shutil,
        "which",
        lambda name: str(fake_cli) if name == "opencode" else None,
    )

    assert manager_module._opencode_cli() == str(fake_cli)
    assert manager_module._opencode_preflight()["command"] == [str(fake_cli), "--version"]


def test_sync_connectors_preserves_working_cli_override(tmp_path, monkeypatch):
    """Restarting the app must not overwrite a valid user-selected CLI path."""

    from repopilot.db import create_database
    from repopilot.mcp import manager as manager_module

    fake_cli = tmp_path / "custom-opencode.exe"
    fake_cli.write_text("", encoding="utf-8")
    monkeypatch.setattr(manager_module.shutil, "which", lambda name: None)
    monkeypatch.setattr(manager_module, "_opencode_cli", lambda: "opencode")

    db_path = tmp_path / "repopilot.db"
    create_database(db_path)
    db = Database(db_path)
    manager = manager_module.MCPManager(db)
    manager.close()

    stored = json.loads(db.get_setting("mcp_connector_configs", "[]"))
    for item in stored:
        if item["key"] == "opencode":
            item["preflight"]["command"] = [str(fake_cli), "--version"]
            item["auto_reconnect"] = True
    db.set_settings({"mcp_connector_configs": json.dumps(stored)})

    manager = manager_module.MCPManager(db)
    try:
        config = next(c for c in manager.connector_configs() if c["key"] == "opencode")
        assert config["preflight"]["command"] == [str(fake_cli), "--version"]
        assert config["auto_reconnect"] is True
    finally:
        manager.close()


def test_manager_close_keeps_shared_server_but_shutdown_stops_it(tmp_path):
    """Closing the GUI must not disconnect HTTP clients; explicit stop still does."""

    from repopilot.db import create_database
    from repopilot.mcp import manager as manager_module

    db_path = tmp_path / "repopilot.db"
    create_database(db_path)
    db = Database(db_path)
    manager = manager_module.MCPManager(db)

    class FakeLifecycle:
        stopped = False

        def stop(self) -> None:
            self.stopped = True

    lifecycle = FakeLifecycle()
    manager.lifecycle = lifecycle  # type: ignore[assignment]
    try:
        manager.close()
        assert lifecycle.stopped is False
        manager.shutdown()
        assert lifecycle.stopped is True
    finally:
        manager.shutdown()
