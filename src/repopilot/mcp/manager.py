"""Public MCP manager used by the desktop app.

Configuration generation stays here; process lifecycle lives in
:mod:`repopilot.mcp.lifecycle`; every connection (including tests) goes through
the shared :class:`repopilot.mcp.connections.MCPConnectionManager`.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path
from typing import Any

try:  # pragma: no cover - stdlib name changed in 3.11
    import tomllib
except ImportError:  # pragma: no cover - Python 3.10 compatibility
    import tomli as tomllib  # type: ignore[no-redef]

from ..config import (
    APP_NAME,
    DATA_DIR,
    MCP_DEFAULT_PORT,
    MCP_ENDPOINT,
    MCP_HOST,
    ROOT,
    valid_mcp_port,
)
from ..db import Database
from .connections import (
    ConnectionResult,
    ConnectorConfig,
    MCPConnectionManager,
    _extract_result,
)
from .detection import detect_installed_clients
from .launch import server_command, stdio_command
from .lifecycle import MCPServerLifecycle, endpoint_url
from .local_apps import LocalAppStore
from .logging_utils import log_event
from .service import MCPService, TOOL_DEFINITIONS, redact_text

# User-level config files for the clients RepoPilot can configure itself.
CLIENT_CONFIG_PATHS: dict[str, tuple[str, ...]] = {
    "claude": (".claude.json",),
    "codex": (".codex", "config.toml"),
}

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


def _normal_port(port: int) -> int:
    return port if valid_mcp_port(port) else MCP_DEFAULT_PORT


def _environment(data_dir: Path | None = None) -> dict[str, str]:
    environment = {
        "REPOPILOT_DATA_DIR": str(data_dir or DATA_DIR),
        "PYTHONUTF8": "1",
        "PYTHONUNBUFFERED": "1",
    }
    # A frozen build already contains its modules; a source checkout does not.
    if not getattr(sys, "frozen", False):
        environment["PYTHONPATH"] = str(ROOT / "src")
    return environment


def _endpoint(port: int) -> str:
    host = MCP_HOST
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    return f"http://{host}:{_normal_port(port)}{MCP_ENDPOINT}"


def _stdio_config() -> dict[str, Any]:
    command = stdio_command()
    return {
        "type": "stdio",
        "command": command[0],
        "args": command[1:],
        "env": _environment(),
    }


def _http_config(port: int) -> dict[str, Any]:
    return {"type": "http", "url": _endpoint(port)}


def client_config(client: str, transport: str, port: int) -> str:
    """Return a ready-to-paste configuration for one supported MCP client."""

    mode = "http" if transport == "http" else "stdio"
    port = _normal_port(port)
    stdio = _stdio_config()
    http = _http_config(port)
    url = _endpoint(port)
    if client == "claude":
        payload = {"mcpServers": {"repopilot": http if mode == "http" else stdio}}
        return _json(payload)
    if client == "cursor":
        server = {"url": url} if mode == "http" else stdio
        return _json({"mcpServers": {"repopilot": server}})
    if client == "codex":
        if mode == "stdio":
            env = ", ".join(
                f"{key} = {_toml_string(value)}" for key, value in _environment().items()
            )
            command = stdio_command()
            return (
                "[mcp_servers.repopilot]\n"
                f"command = {_toml_string(command[0])}\n"
                f"args = {json.dumps(command[1:])}\n"
                f"env = {{ {env} }}\n"
            )
        return (
            "[mcp_servers.repopilot]\n"
            f"url = {_toml_string(url)}\n"
            "startup_timeout_sec = 20\n"
        )
    if client in {"opencode", "kilo"}:
        if mode == "stdio":
            server = {
                "type": "local",
                "command": stdio_command(),
                "environment": _environment(),
            }
        else:
            server = {"type": "remote", "url": url, "oauth": False}
        if client == "kilo":
            server.update({"enabled": True, "timeout": 300000})
        payload = (
            {"$schema": "https://opencode.ai/config.json", "mcp": {"servers": {"repopilot": server}}}
            if client == "opencode"
            else {"mcp": {"repopilot": server}}
        )
        return _json(payload)
    raise ValueError(f"Unknown MCP client: {client}")


def client_config_path(client: str) -> Path:
    """Return the user-level config file RepoPilot can safely update."""

    parts = CLIENT_CONFIG_PATHS.get(client)
    if parts is None:
        raise ValueError(f"No installable config path is known for client: {client}")
    return Path.home().joinpath(*parts)


def _replace_toml_section(text: str, section: str, body: str) -> str:
    """Replace one TOML table without disturbing unrelated client settings."""

    header = f"[{section}]"
    lines = text.splitlines()
    start = next((index for index, line in enumerate(lines) if line.strip() == header), None)
    replacement = [header, *body.rstrip().splitlines()]
    if start is None:
        prefix = text.rstrip()
        return f"{prefix}\n\n" + "\n".join(replacement) + "\n" if prefix else "\n".join(replacement) + "\n"
    end = len(lines)
    for index in range(start + 1, len(lines)):
        if lines[index].lstrip().startswith("["):
            end = index
            break
    return "\n".join([*lines[:start], *replacement, *lines[end:]]).rstrip() + "\n"


def install_client_config(
    client: str,
    transport: str = "stdio",
    port: int = MCP_DEFAULT_PORT,
    path: Path | None = None,
) -> tuple[bool, str]:
    """Install RepoPilot into a client's own config, preserving other settings."""

    target = Path(path).expanduser() if path is not None else client_config_path(client)
    generated = client_config(client, transport, port)
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        if client == "claude":
            server = json.loads(generated)["mcpServers"]["repopilot"]
            document: dict[str, Any] = {}
            if target.exists() and target.stat().st_size:
                document = json.loads(target.read_text(encoding="utf-8"))
                if not isinstance(document, dict):
                    raise ValueError("expected a JSON object")
            servers = document.setdefault("mcpServers", {})
            if not isinstance(servers, dict):
                raise ValueError("mcpServers must be a JSON object")
            servers["repopilot"] = server
            target.write_text(
                json.dumps(document, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
            )
        elif client == "codex":
            section = "mcp_servers.repopilot"
            body = generated.split("\n", 1)[1]
            existing = target.read_text(encoding="utf-8") if target.exists() else ""
            if existing.strip():
                tomllib.loads(existing)
            target.write_text(_replace_toml_section(existing, section, body), encoding="utf-8")
        else:
            return False, f"Automatic install is not available for {client}. Copy its config instead."
    except Exception as exc:
        return False, f"Could not update {target}: {exc}"
    return True, f"Installed RepoPilot for {client} at {target}."


def connection_prompt(
    client: str,
    transport: str = "http",
    port: int = MCP_DEFAULT_PORT,
    project_id: str = "",
) -> str:
    """Return a prompt an MCP client can paste to connect and verify RepoPilot."""

    name = next((item["name"] for item in CLIENTS if item["key"] == client), client)
    try:
        config_text = client_config(client, transport, port)
    except Exception:  # pragma: no cover - custom connectors have no preset config
        config_text = "Use the connector configuration shown in RepoPilot Settings."
    project = (
        f'Use project_id "{project_id}".'
        if project_id
        else "Leave project_id blank when one project is attached; otherwise pick one."
    )
    return (
        f"Connect {name} to the local RepoPilot MCP server and verify its tools.\n\n"
        "Report a STATUS line after each step:\n"
        "1. CONFIG — apply this client config and report the endpoint/transport.\n"
        "2. HANDSHAKE — initialize the MCP session and report PASS/FAIL.\n"
        "3. DISCOVERY — list tools and report the exact count and names.\n"
        "4. TOOL CALL — call repopilot_get_project_info, then repopilot_search_files "
        f"with a short query, and report the real result. {project}\n"
        "5. RESULT — say whether RepoPilot MCP is fully working.\n\n"
        f"Endpoint: {_endpoint(port)}\n\n"
        "Client config:\n"
        f"{config_text}\n"
    )


def _opencode_cli() -> str:
    """Find the installed OpenCode CLI without asking the user to edit PATH."""

    from_path = shutil.which("opencode")
    if from_path:
        return from_path

    bases = [
        Path(value).expanduser()
        for value in (os.environ.get("LOCALAPPDATA"), os.environ.get("APPDATA"))
        if value
    ]
    roots: list[Path] = list(bases)
    roots.extend(base / "Programs" / "ai.opencode.desktop" / "resources" for base in bases)
    roots.extend((Path.home() / ".local" / "bin", Path.home() / ".opencode" / "bin"))
    names = ("opencode-cli.exe", "opencode.exe", "opencode-cli", "opencode")
    for root in roots:
        for name in names:
            candidate = root / name
            if candidate.is_file():
                return str(candidate)
    return "opencode"


def _preflight_command_usable(preflight: dict[str, Any]) -> bool:
    """Keep a manually configured CLI path, but never keep a stale one."""

    command = preflight.get("command") if isinstance(preflight, dict) else None
    if not isinstance(command, list) or not command:
        return False
    target = os.path.expandvars(str(command[0]))
    path = Path(target).expanduser()
    return path.is_file() or shutil.which(target) is not None


def _opencode_preflight() -> dict[str, Any]:
    """Declarative prerequisite check; no RepoPilot code names the CLI internals."""

    database = (
        "${APPDATA}/opencode/opencode.db"
        if os.name == "nt"
        else "~/.local/share/opencode/opencode.db"
    )
    return {
        "command": [_opencode_cli(), "--version"],
        "version_prefix": "1.",
        "database": database,
        "required_tables_any": ["session"],
        "mismatch_message": (
            "OpenCode 1.x cannot open the OpenCode 2.x database "
            "('Database is not empty and has no session table')."
        ),
        "suggestion": (
            "Install an OpenCode CLI version that matches the 2.x service, or point the "
            "CLI at a separate data directory. RepoPilot did not modify that database."
        ),
    }


class MCPManager:
    """Facade for lifecycle, connector registry, tests and configuration text."""

    def __init__(self, db: Database) -> None:
        self.db = db
        self.log_path = db.path.parent / "mcp-server.log"
        self.lifecycle = MCPServerLifecycle(db)
        self.connections = MCPConnectionManager(
            db, log_path=db.path.parent / "mcp-manager.log"
        )
        self.local_apps = LocalAppStore(db)
        self._sync_connectors()

    # -- persisted settings ---------------------------------------------

    def enabled(self) -> bool:
        return self.db.get_setting("mcp_enabled", "0") == "1"

    def transport(self) -> str:
        value = (self.db.get_setting("mcp_transport", "stdio") or "stdio").strip().lower()
        return value if value in {"stdio", "http"} else "stdio"

    def port(self) -> int:
        raw = self.db.get_setting("mcp_http_port", str(MCP_DEFAULT_PORT))
        return int(raw) if valid_mcp_port(raw) else MCP_DEFAULT_PORT

    def opencode_cli_path(self) -> str:
        """Return the CLI path used by the OpenCode connector preflight."""

        return _opencode_cli()

    def set_enabled(self, enabled: bool) -> None:
        self.db.set_settings({"mcp_enabled": "1" if enabled else "0"})
        if not enabled:
            self.stop()
            self._disconnect_all("MCP disabled")
        else:
            self._sync_connectors()
        log_event("mcp_enabled_changed", enabled=enabled)

    def set_transport(self, transport: str) -> None:
        if transport not in {"stdio", "http"}:
            raise ValueError("transport must be stdio or http")
        if self.lifecycle.is_running():
            self.lifecycle.stop()
        self.db.set_settings({"mcp_transport": transport})
        self._sync_connectors()
        log_event("mcp_transport_changed", transport=transport)

    def set_port(self, port: int) -> None:
        value = int(port)
        if not valid_mcp_port(value):
            raise ValueError("port must be between 1024 and 65535")
        if self.lifecycle.is_running():
            self.lifecycle.stop()
        old = self.port()
        self.db.set_settings({"mcp_http_port": str(value)})
        self._sync_connectors()
        log_event("mcp_port_changed", old_port=old, new_port=value)

    # -- lifecycle delegation -------------------------------------------

    def is_running(self) -> bool:
        return self.lifecycle.is_running()

    def start(self) -> tuple[bool, str]:
        return self.lifecycle.start()

    def stop(self) -> None:
        self.lifecycle.stop()

    def ensure_running(self, reason: str = "on demand") -> tuple[bool, str]:
        return self.lifecycle.ensure_running(reason=reason)

    def autostart(self) -> tuple[bool, str]:
        return self.lifecycle.autostart()

    def status(self) -> dict[str, Any]:
        status = self.lifecycle.status()
        status["connectors"] = self.connector_states()
        return status

    def logs_tail(self, chars: int = 5000) -> str:
        try:
            data = self.log_path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return ""
        limit = max(200, int(chars))
        return redact_text(data[-limit:], limit)

    def close(self) -> None:
        """Close this app's client sessions without stopping the shared server.

        MCP clients may keep using the loopback HTTP server after the desktop
        window closes. The server adopts its PID file on the next app launch.
        """

        self.connections.close()

    def shutdown(self) -> None:
        """Explicitly stop the server and close all sessions."""

        self.stop()
        self.close()

    # -- connector registry ---------------------------------------------

    def _builtin_configs(self) -> list[ConnectorConfig]:
        mode = self.transport()
        port = self.port()
        configs: list[ConnectorConfig] = []
        for client in CLIENTS:
            if mode == "http":
                config = ConnectorConfig(
                    key=client["key"],
                    name=client["name"],
                    transport="http",
                    url=endpoint_url(port),
                    timeout_seconds=8,
                    retries=1,
                )
            else:
                command = stdio_command()
                config = ConnectorConfig(
                    key=client["key"],
                    name=client["name"],
                    transport="stdio",
                    command=command[0],
                    args=command[1:],
                    cwd=str(ROOT),
                    env=_environment(self.db.path.parent),
                    timeout_seconds=15,
                    retries=1,
                )
            if client["key"] == "opencode":
                config.preflight = _opencode_preflight()
            configs.append(config)
        return configs

    def _sync_connectors(self) -> None:
        # Persisted connector settings are user settings. Refresh transport details,
        # but keep choices such as auto-reconnect and a working CLI override.
        existing = {config.key: config for config in self.connections.configs()}
        for config in self._builtin_configs():
            old = existing.get(config.key)
            if old is not None:
                config.enabled = old.enabled
                config.auto_reconnect = old.auto_reconnect
                if old.headers:
                    config.headers = dict(old.headers)
                if old.env:
                    config.env = dict(old.env)
                custom = old.preflight.get("command") if isinstance(old.preflight, dict) else None
                if config.preflight and custom and _preflight_command_usable(old.preflight):
                    config.preflight = dict(config.preflight)
                    config.preflight["command"] = list(custom)
            self.connections.register(config)

    def _disconnect_all(self, reason: str) -> None:
        for config in self.connections.configs():
            try:
                self.connections.disconnect(config.key)
            except Exception as exc:  # pragma: no cover - isolation
                log_event("connector_disconnect_warning", connector=config.key, error=str(exc))
        log_event("connectors_disconnected", reason=reason)

    def connector_configs(self) -> list[dict[str, Any]]:
        return [config.safe_config() for config in self.connections.configs()]

    def detected_clients(
        self,
        home: Path | str | None = None,
        which: Any = None,
        environ: Any = None,
    ) -> list[dict[str, Any]]:
        """Combine supported-client metadata with local installation evidence."""

        detected = {
            str(row["key"]): row
            for row in detect_installed_clients(home=home, which=which, environ=environ)
        }
        clients: list[dict[str, Any]] = []
        for client in CLIENTS:
            entry: dict[str, Any] = dict(client)
            entry.update(detected.get(client["key"], {}))
            clients.append(entry)
        return clients

    def connector_states(self) -> list[dict[str, Any]]:
        states = {state["key"]: state for state in self.connections.states()}
        ordered: list[dict[str, Any]] = []
        for client in CLIENTS:
            state = states.pop(client["key"], None)
            if state is not None:
                ordered.append(state)
        ordered.extend(states.values())
        return ordered

    def connector_connect(self, key: str) -> dict[str, Any]:
        return self.connections.connect(key).to_dict()

    def connector_disconnect(self, key: str) -> dict[str, Any]:
        return self.connections.disconnect(key).to_dict()

    def connector_reconnect(self, key: str) -> dict[str, Any]:
        return self.connections.reconnect(key).to_dict()

    def connector_test(self, key: str) -> dict[str, Any]:
        return self.connections.test(key).to_dict()

    def connector_call_tool(
        self, key: str, tool: str, arguments: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        return self.connections.call_tool(key, tool, arguments or {}).to_dict()

    def register_connector(self, config: dict[str, Any]) -> None:
        """Register any future connector declaratively (no code change needed)."""

        self.connections.register(ConnectorConfig(**dict(config)))

    # -- tool/client information ----------------------------------------

    def tool_definitions(self) -> list[dict[str, str]]:
        return list(TOOL_DEFINITIONS)

    def docs_path(self) -> Path:
        return ROOT / "docs" / "MCP.md"

    def connected_clients(self, limit: int = 8) -> list[str]:
        rows = self.db.list_mcp_audit(limit=100)
        seen: list[str] = []
        for row in rows:
            name = str(row.get("client") or "").strip()
            if not name or name == "RepoPilot MCP Manager":
                continue
            if name not in seen:
                seen.append(name)
            if len(seen) >= limit:
                break
        return seen

    def approvals(self) -> list[dict[str, Any]]:
        self.db.expire_mcp_approvals()
        return self.db.list_mcp_approvals(status="pending", limit=30)

    def config(self, client: str, transport: str | None = None) -> str:
        return client_config(client, transport or self.transport(), self.port())

    def install_client_config(self, client: str, transport: str = "stdio") -> tuple[bool, str]:
        """Install a client-managed config using this app's port setting."""

        return install_client_config(client, transport, self.port())

    def connection_prompt(self, client: str) -> str:
        """Return a paste-ready prompt for connecting and verifying one client."""

        allowed = sorted(MCPService(self.db).allowed_project_ids())
        project_id = allowed[0] if len(allowed) == 1 else ""
        return connection_prompt(client, "http", self.port(), project_id)

    def configuration_preview(self) -> str:
        if self.transport() == "http":
            port = self.port()
            command = " ".join(server_command("streamable-http", MCP_HOST, port))
            return (
                "Transport: Streamable HTTP\n"
                f"Endpoint: {endpoint_url(port)}\n"
                f"Bind: {MCP_HOST} only\n"
                f"Launch: {command}\n\n"
                f"{client_config('claude', 'http', port)}"
            )
        return (
            "Transport: STDIO (client-managed)\n"
            f"Launch: {' '.join(stdio_command())}\n"
            "The client launches and owns this process; no desktop app is required.\n\n"
            f"{client_config('claude', 'stdio', self.port())}"
        )

    # -- actual MCP client test -----------------------------------------

    def test_connection(self, transport: str | None = None) -> dict[str, Any]:
        """Handshake and discover tools through the shared connection manager."""

        mode = transport or self.transport()
        mode = "http" if mode == "http" else "stdio"
        if not self.enabled():
            return {"ok": False, "message": "Enable the MCP server first."}
        try:
            if mode == "http":
                ok, message = self.ensure_running(reason="connection test")
                if not ok:
                    return {"ok": False, "message": message}
            if mode == "http":
                config = ConnectorConfig(
                    key="connection-test-http",
                    name="Connection test",
                    transport="http",
                    url=endpoint_url(self.port()),
                    timeout_seconds=8,
                    retries=0,
                )
            else:
                command = stdio_command()
                config = ConnectorConfig(
                    key="connection-test-stdio",
                    name="Connection test",
                    transport="stdio",
                    command=command[0],
                    args=command[1:],
                    cwd=str(ROOT),
                    env=_environment(self.db.path.parent),
                    timeout_seconds=15,
                    retries=0,
                )
            probe = MCPConnectionManager.probe(config)
            result = {
                "ok": probe.ok,
                "message": probe.message,
                "category": probe.category.value if probe.category else "",
                "suggestion": probe.suggestion,
                "protocol": probe.protocol,
                "server": probe.server or APP_NAME,
                "tool_count": len(probe.tools),
                "tools": probe.tools,
                "tool_call": None,
            }
            self.db.record_mcp_audit(
                tool="connection_test",
                args={"transport": mode},
                status="ok" if probe.ok else "error",
                message=str(probe.message)[:500],
                client="RepoPilot MCP Manager",
            )
            log_event(
                "connection_test_complete",
                transport=mode,
                ok=probe.ok,
                category=probe.category.value if probe.category else "",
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
            log_event("connection_test_error", transport=mode, error=message)
            return {"ok": False, "message": message}

    def call_tool(
        self, key: str, tool: str, arguments: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        """Call a discovered tool through the centralized, non-retrying path."""

        return self.connections.call_tool(key, tool, arguments or {}).to_dict()

    _extract_tool_result = staticmethod(_extract_result)


__all__ = [
    "CLIENTS",
    "MCPManager",
    "client_config",
    "connection_prompt",
    "ConnectionResult",
]
