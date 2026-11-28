"""Process and configuration management for the desktop MCP Manager."""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from ..config import APP_NAME, DATA_DIR, ROOT
from ..db import Database
from .service import MCPService, TOOL_DEFINITIONS, redact_text

CLIENTS: list[dict[str, str]] = [
    {
        "key": "claude",
        "name": "Claude Code",
        "icon": "claude.png",
        "config": ".mcp.json (project) or ~/.claude.json",
        "transports": "STDIO + Streamable HTTP",
        "docs": "https://code.claude.com/docs/en/mcp",
    },
    {
        "key": "cursor",
        "name": "Cursor",
        "icon": "Cursor.png",
        "config": ".cursor/mcp.json or ~/.cursor/mcp.json",
        "transports": "STDIO + Streamable HTTP",
        "docs": "https://cursor.com/docs/mcp",
    },
    {
        "key": "codex",
        "name": "Codex",
        "icon": "Codex.jpg",
        "config": "~/.codex/config.toml or .codex/config.toml",
        "transports": "STDIO + Streamable HTTP",
        "docs": "https://developers.openai.com/codex/mcp",
    },
    {
        "key": "opencode",
        "name": "OpenCode",
        "icon": "OpenCode.png",
        "config": "opencode.json(c) · mcp.servers",
        "transports": "STDIO + Streamable HTTP",
        "docs": "https://opencode.ai/docs/mcp-servers",
    },
    {
        "key": "kilo",
        "name": "Kilo Code",
        "icon": "Kilo Code.png",
        "config": "kilo.jsonc (project or ~/.config/kilo)",
        "transports": "STDIO + Streamable HTTP",
        "docs": "https://kilo.ai/docs/automate/mcp/using-in-kilo-code",
    },
]


def _json(value: dict[str, Any]) -> str:
    return json.dumps(value, indent=2, ensure_ascii=False)


def _toml_string(value: str) -> str:
    return json.dumps(str(value), ensure_ascii=False)


def _environment(data_dir: Path | None = None) -> dict[str, str]:
    return {
        "PYTHONPATH": str(ROOT / "src"),
        "REPOPILOT_DATA_DIR": str(data_dir or DATA_DIR),
        "PYTHONUTF8": "1",
    }


def _stdio_config() -> dict[str, Any]:
    return {
        "type": "stdio",
        "command": sys.executable,
        "args": ["-m", "repopilot.mcp.server", "--transport", "stdio"],
        "env": _environment(),
    }


def _http_config(port: int) -> dict[str, Any]:
    return {"type": "http", "url": f"http://127.0.0.1:{port}/mcp"}


def client_config(client: str, transport: str, port: int) -> str:
    """Return a ready-to-paste configuration for one supported MCP client."""
    mode = "http" if transport == "http" else "stdio"
    stdio = _stdio_config()
    http = _http_config(port)
    if client == "claude":
        if mode == "stdio":
            payload = {"mcpServers": {"repopilot": stdio}}
        else:
            payload = {"mcpServers": {"repopilot": http}}
        return _json(payload)
    if client == "cursor":
        if mode == "stdio":
            payload = {"mcpServers": {"repopilot": stdio}}
        else:
            # Cursor accepts a URL without a type for remote servers.
            payload = {
                "mcpServers": {
                    "repopilot": {"url": f"http://127.0.0.1:{port}/mcp"}
                }
            }
        return _json(payload)
    if client == "codex":
        if mode == "stdio":
            env = ", ".join(
                f"{key} = {_toml_string(value)}"
                for key, value in _environment().items()
            )
            return (
                "[mcp_servers.repopilot]\n"
                f"command = {_toml_string(sys.executable)}\n"
                'args = ["-m", "repopilot.mcp.server", "--transport", "stdio"]\n'
                f"env = {{ {env} }}\n"
            )
        return (
            "[mcp_servers.repopilot]\n"
            f"url = {_toml_string(f'http://127.0.0.1:{port}/mcp')}\n"
            "startup_timeout_sec = 20\n"
        )
    if client in {"opencode", "kilo"}:
        if mode == "stdio":
            server = {
                "type": "local",
                "command": [
                    sys.executable,
                    "-m",
                    "repopilot.mcp.server",
                    "--transport",
                    "stdio",
                ],
                "environment": _environment(),
            }
            if client == "kilo":
                server.update({"enabled": True, "timeout": 300000})
        else:
            server = {
                "type": "remote",
                "url": f"http://127.0.0.1:{port}/mcp",
                "oauth": False,
            }
            if client == "kilo":
                server.update({"enabled": True, "timeout": 300000})
        if client == "opencode":
            payload = {"$schema": "https://opencode.ai/config.json", "mcp": {"servers": {"repopilot": server}}}
        else:
            payload = {"mcp": {"repopilot": server}}
        return _json(payload)
    raise ValueError(f"Unknown MCP client: {client}")


class MCPManager:
    """Owns the optional loopback HTTP process and the MCP test client."""

    def __init__(self, db: Database) -> None:
        self.db = db
        self.process: subprocess.Popen[bytes] | None = None
        self.started_at: float | None = None
        self.log_path = self.db.path.parent / "mcp-server.log"

    # -- persisted settings ---------------------------------------------

    def enabled(self) -> bool:
        return self.db.get_setting("mcp_enabled", "0") == "1"

    def transport(self) -> str:
        value = self.db.get_setting("mcp_transport", "stdio")
        return value if value in {"stdio", "http"} else "stdio"

    def port(self) -> int:
        try:
            value = int(self.db.get_setting("mcp_http_port", "8765") or "8765")
        except (TypeError, ValueError):
            value = 8765
        return value if 1024 <= value <= 65535 else 8765

    def set_enabled(self, enabled: bool) -> None:
        self.db.set_settings({"mcp_enabled": "1" if enabled else "0"})
        if not enabled:
            self.stop()

    def set_transport(self, transport: str) -> None:
        if transport not in {"stdio", "http"}:
            raise ValueError("transport must be stdio or http")
        if self.is_running():
            self.stop()
        self.db.set_settings({"mcp_transport": transport})

    def set_port(self, port: int) -> None:
        if not 1024 <= int(port) <= 65535:
            raise ValueError("port must be between 1024 and 65535")
        if self.is_running():
            self.stop()
        self.db.set_settings({"mcp_http_port": str(port)})

    # -- HTTP process ----------------------------------------------------

    def is_running(self) -> bool:
        return self.process is not None and self.process.poll() is None

    def status(self) -> dict[str, Any]:
        transport = self.transport()
        return {
            "enabled": self.enabled(),
            "transport": transport,
            "port": self.port(),
            "endpoint": f"http://127.0.0.1:{self.port()}/mcp",
            "running": self.is_running(),
            "pid": self.process.pid if self.is_running() and self.process else None,
            "started_at": self.started_at,
            "log_path": str(self.log_path),
        }

    def _command(self) -> list[str]:
        return [
            sys.executable,
            "-m",
            "repopilot.mcp.server",
            "--transport",
            "streamable-http",
            "--port",
            str(self.port()),
            "--host",
            "127.0.0.1",
        ]

    def _environment(self) -> dict[str, str]:
        env = dict(os.environ)
        env.update(_environment(self.db.path.parent))
        return env

    def start(self) -> tuple[bool, str]:
        if not self.enabled():
            return False, "Enable the MCP server first."
        if self.transport() != "http":
            return False, "STDIO servers are launched on demand by each MCP client."
        if self.is_running():
            return True, "The Streamable HTTP server is already running."
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        try:
            if self.log_path.exists() and self.log_path.stat().st_size > 1_000_000:
                self.log_path.unlink()
            log = self.log_path.open("ab")
            creationflags = 0
            if os.name == "nt":
                creationflags = (
                    subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW
                )
            self.process = subprocess.Popen(
                self._command(),
                cwd=str(ROOT),
                env=self._environment(),
                stdout=log,
                stderr=subprocess.STDOUT,
                stdin=subprocess.DEVNULL,
                creationflags=creationflags,
                start_new_session=os.name != "nt",
            )
            log.close()
        except OSError as exc:
            self.process = None
            return False, f"Could not start the MCP server: {exc}"
        self.started_at = time.time()
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            if self.process.poll() is not None:
                tail = self.logs_tail(1500)
                self.process = None
                return False, "The MCP server exited during startup.\n" + tail
            try:
                with socket.create_connection(("127.0.0.1", self.port()), timeout=0.4):
                    return True, f"Streamable HTTP server listening at {self.status()['endpoint']}."
            except OSError:
                time.sleep(0.15)
        self.stop()
        return False, "The MCP server did not become ready on the configured port."

    def stop(self) -> None:
        process = self.process
        self.process = None
        self.started_at = None
        if process is None or process.poll() is not None:
            return
        try:
            process.terminate()
            process.wait(timeout=4)
        except Exception:
            try:
                process.kill()
            except Exception:
                pass

    def logs_tail(self, chars: int = 5000) -> str:
        try:
            data = self.log_path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return ""
        return redact_text(data[-max(200, int(chars)):], max(200, int(chars)))

    def autostart(self) -> None:
        if self.enabled() and self.transport() == "http" and not self.is_running():
            self.start()

    # -- tool/client information ----------------------------------------

    def tool_definitions(self) -> list[dict[str, str]]:
        return list(TOOL_DEFINITIONS)

    def docs_path(self):
        return ROOT / "docs" / "MCP.md"

    def connected_clients(self, limit: int = 8) -> list[str]:
        rows = self.db.list_mcp_audit(limit=100)
        seen: list[str] = []
        for row in rows:
            name = str(row.get("client") or "").strip()
            if not name or name == "RepoPilot MCP Manager":
                continue
            if name and name not in seen:
                seen.append(name)
            if len(seen) >= limit:
                break
        return seen

    def approvals(self) -> list[dict[str, Any]]:
        self.db.expire_mcp_approvals()
        return self.db.list_mcp_approvals(status="pending", limit=30)

    def config(self, client: str, transport: str | None = None) -> str:
        return client_config(client, transport or self.transport(), self.port())

    def configuration_preview(self) -> str:
        mode = self.transport()
        if mode == "http":
            return (
                f"Transport: Streamable HTTP\n"
                f"Endpoint: http://127.0.0.1:{self.port()}/mcp\n"
                f"Bind: 127.0.0.1 only\n"
                f"Launch: {' '.join(self._command())}\n\n"
                f"{client_config('claude', 'http', self.port())}"
            )
        return (
            "Transport: STDIO (client-managed)\n"
            f"Launch: {sys.executable} -m repopilot.mcp.server --transport stdio\n"
            "Working directory: any; PYTHONPATH below points at the RepoPilot source.\n\n"
            f"{client_config('claude', 'stdio', self.port())}"
        )

    # -- actual MCP client test ----------------------------------------

    def test_connection(self, transport: str | None = None) -> dict[str, Any]:
        """Connect with the official MCP client and exercise a tool."""
        mode = transport or self.transport()
        if not self.enabled():
            return {"ok": False, "message": "Enable the MCP server first."}
        started_here = False
        try:
            if mode == "http":
                if not self.is_running():
                    ok, message = self.start()
                    if not ok:
                        return {"ok": False, "message": message}
                    started_here = True
            target = self._client_target(mode)
            result = _run_client_test(target, self.db)
            self.db.record_mcp_audit(
                tool="connection_test",
                args={"transport": mode},
                status="ok" if result.get("ok") else "error",
                message=str(result.get("message") or "")[:500],
                client="RepoPilot MCP Manager",
            )
            return result
        except Exception as exc:
            message = redact_text(str(exc), 700)
            try:
                self.db.record_mcp_audit(
                    tool="connection_test",
                    args={"transport": mode},
                    status="error",
                    message=message,
                    client="RepoPilot MCP Manager",
                )
            except Exception:
                pass
            return {"ok": False, "message": message}
        finally:
            if started_here:
                self.stop()

    def _client_target(self, mode: str):
        from mcp import StdioServerParameters

        if mode == "stdio":
            return StdioServerParameters(
                command=sys.executable,
                args=["-m", "repopilot.mcp.server", "--transport", "stdio"],
                env=self._environment(),
                cwd=str(ROOT),
            )
        return f"http://127.0.0.1:{self.port()}/mcp"


def _extract_tool_result(result: Any) -> Any:
    structured = getattr(result, "structured_content", None)
    if structured is not None:
        return structured
    for item in getattr(result, "content", []) or []:
        text = getattr(item, "text", None)
        if text:
            try:
                return json.loads(text)
            except ValueError:
                return text
    return None


def _run_client_test(target: Any, db: Database) -> dict[str, Any]:
    import asyncio

    async def run() -> dict[str, Any]:
        from mcp import Client

        async with Client(target, read_timeout_seconds=30) as client:
            tools = await client.list_tools()
            names = [tool.name for tool in tools.tools]
            authorized = [
                project for project in MCPService(db).authorized_projects() if project.get("id")
            ]
            tool_result = None
            tool_call_ok = True
            if authorized:
                result = await client.call_tool(
                    "repopilot_get_project_info",
                    {"project_id": authorized[0]["id"]},
                )
                tool_call_ok = not bool(getattr(result, "is_error", False))
                tool_result = _extract_tool_result(result)
            server_info = client.server_info
            return {
                "ok": tool_call_ok,
                "protocol": client.protocol_version,
                "server": getattr(server_info, "name", APP_NAME),
                "tool_count": len(names),
                "tools": names,
                "tool_call": tool_result,
                "message": (
                    f"MCP handshake OK · {len(names)} tools · official Python MCP client"
                    + (
                        " · tool call succeeded."
                        if tool_result is not None
                        else " · authorize a project to test a tool call."
                    )
                    if tool_call_ok
                    else "MCP handshake OK, but the test tool call returned an error."
                ),
            }

    return asyncio.run(run())
