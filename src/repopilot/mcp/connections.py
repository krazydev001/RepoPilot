"""Centralized MCP connection management for every connector and transport.

One manager owns connector validation, preflight checks, handshake, capability
discovery, persistent sessions, bounded recovery and clean disconnection.
Individual connectors only supply a declarative :class:`ConnectorConfig`; no
connector has its own bespoke connection code.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
import sqlite3
import subprocess
import threading
import time
from contextlib import asynccontextmanager
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any

from mcp import Client, StdioServerParameters

from ..config import APP_VERSION
from .logging_utils import (
    ConnectionCategory,
    classify_exception,
    configure_mcp_logging,
    log_event,
)

if TYPE_CHECKING:  # pragma: no cover - typing only
    from ..db import Database

try:  # pragma: no cover - SDK dependency detail
    from mcp_types import Implementation
except ImportError:  # pragma: no cover
    Implementation = None  # type: ignore[assignment,misc]

ENV_RE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")
KEY_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}$")
SECRET_KEY_RE = re.compile(r"(?i)(token|secret|password|authorization|api[_-]?key)")


def _stamp() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _expand(value: str, environ: dict[str, str] | None = None) -> str:
    """Expand ``${VAR}`` references without ever inventing a credential."""

    env = os.environ if environ is None else environ
    text = str(value or "")

    def replace(match: re.Match[str]) -> str:
        name = match.group(1)
        if name not in env:
            raise ValueError(f"Environment variable {name} is not set for this connector.")
        return str(env[name])

    return ENV_RE.sub(replace, text)


def _safe_value(key: str, value: Any) -> Any:
    if SECRET_KEY_RE.search(str(key)) and value not in (None, ""):
        return "[set]"
    text = str(value or "")
    return text[:400] if len(text) <= 400 else text[:397] + "..."


@dataclass
class ConnectorConfig:
    """Declarative description of any MCP endpoint RepoPilot connects to."""

    key: str
    name: str
    transport: str
    command: str = ""
    args: list[str] = field(default_factory=list)
    cwd: str = ""
    env: dict[str, str] = field(default_factory=dict)
    url: str = ""
    headers: dict[str, str] = field(default_factory=dict)
    timeout_seconds: float = 30.0
    retries: int = 2
    enabled: bool = True
    auto_reconnect: bool = False
    preflight: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.validate()

    def validate(self) -> None:
        if not KEY_RE.match(self.key or ""):
            raise ValueError("Connector key must contain letters, numbers, '-' or '_' only.")
        if not str(self.name or "").strip():
            raise ValueError("Connector name is required.")
        if self.transport not in {"stdio", "http"}:
            raise ValueError("transport must be stdio or http")
        if self.transport == "stdio":
            if not str(self.command or "").strip():
                raise ValueError("stdio connectors require a command")
            if not isinstance(self.args, list) or any(not isinstance(a, str) for a in self.args):
                raise ValueError("stdio args must be a list of strings")
        else:
            parsed = _expand(str(self.url or ""))
            if not re.match(r"^https?://[^/\s]+", parsed):
                raise ValueError("http connectors require a valid url (http:// or https://)")
        if not 1 <= float(self.timeout_seconds) <= 300:
            raise ValueError("timeout_seconds must be between 1 and 300")
        if not 0 <= int(self.retries) <= 4:
            raise ValueError("retries must be between 0 and 4")
        for mapping, label in ((self.env, "env"), (self.headers, "headers")):
            if not isinstance(mapping, dict) or any(
                not isinstance(k, str) or not isinstance(v, str) for k, v in mapping.items()
            ):
                raise ValueError(f"{label} must contain string keys and values")

    def target(self) -> Any:
        self.validate()
        if self.transport == "stdio":
            command = _expand(self.command)
            args = [_expand(item) for item in self.args]
            resolved = command if Path(command).exists() else shutil.which(command)
            if resolved is None:
                raise ValueError(f"Connector command is not available: {command}")
            environ = dict(os.environ)
            environ.update({key: _expand(value) for key, value in self.env.items()})
            return StdioServerParameters(
                command=resolved,
                args=args,
                env=environ,
                cwd=str(Path(_expand(self.cwd)).expanduser()) if self.cwd else None,
            )

        url = _expand(self.url)
        if not self.headers:
            return url
        headers = {key: _expand(value) for key, value in self.headers.items()}
        from mcp.client.streamable_http import create_mcp_http_client, streamable_http_client

        @asynccontextmanager
        async def authenticated_transport():
            client = create_mcp_http_client(headers=headers)
            try:
                async with streamable_http_client(url, http_client=client) as streams:
                    yield streams
            finally:
                await client.aclose()

        return authenticated_transport()

    def safe_config(self) -> dict[str, Any]:
        data = asdict(self)
        data["env"] = {k: _safe_value(k, v) for k, v in self.env.items()}
        data["headers"] = {k: _safe_value(k, v) for k, v in self.headers.items()}
        return data


@dataclass
class ConnectionResult:
    ok: bool
    message: str
    category: ConnectionCategory | None = None
    suggestion: str = ""
    retryable: bool = False
    protocol: str = ""
    server: str = ""
    tools: list[str] = field(default_factory=list)
    tool_schemas: dict[str, Any] = field(default_factory=dict)
    data: Any = None
    attempts: int = 0

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["category"] = self.category.value if self.category else ""
        return payload


@dataclass
class ConnectorState:
    key: str
    status: str = "disconnected"
    result: ConnectionResult | None = None
    tools: list[str] = field(default_factory=list)
    last_success: str = ""
    connected_at: str = ""
    error: str = ""
    attempts: int = 0
    active: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "status": self.status,
            "tools": list(self.tools),
            "last_success": self.last_success,
            "connected_at": self.connected_at,
            "error": self.error,
            "attempts": self.attempts,
            "active": self.active,
            "result": self.result.to_dict() if self.result else None,
        }


@dataclass
class _Runtime:
    config: ConnectorConfig
    client: Any
    stop: asyncio.Event = field(default_factory=asyncio.Event)
    task: asyncio.Task[Any] | None = None
    closed: bool = False
    call_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    close_lock: asyncio.Lock = field(default_factory=asyncio.Lock)


def _parse_tools(response: Any) -> tuple[list[str], dict[str, Any]]:
    raw = getattr(response, "tools", None) or []
    names: list[str] = []
    schemas: dict[str, Any] = {}
    for tool in raw:
        name = str(getattr(tool, "name", "") or "")
        if not name:
            continue
        names.append(name)
        schema = getattr(tool, "inputSchema", None) or getattr(tool, "input_schema", None)
        if hasattr(schema, "model_dump"):
            schema = schema.model_dump()
        schemas[name] = schema if isinstance(schema, dict) else {}
    return names, schemas


def _extract_result(result: Any) -> Any:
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


def _run_preflight(config: ConnectorConfig) -> ConnectionResult | None:
    """Validate external prerequisites without changing them."""

    spec = config.preflight or {}
    if not spec:
        return None
    command = spec.get("command")
    command_output = ""
    if command:
        try:
            arguments = [_expand(str(item)) for item in command]
            completed = subprocess.run(
                arguments,
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
                env=dict(os.environ),
            )
            command_output = "\n".join(
                part for part in (completed.stdout or "", completed.stderr or "") if part
            ).strip()
        except Exception as exc:
            category, message, suggestion, retryable = classify_exception(exc)
            return ConnectionResult(
                False, message, category, suggestion, retryable, attempts=1
            )
        if completed.returncode != 0:
            text = (completed.stdout or "") + (completed.stderr or "")
            category, message, suggestion, retryable = classify_exception(
                text.strip() or f"command exited with code {completed.returncode}"
            )
            return ConnectionResult(
                False, message, category, suggestion, retryable, attempts=1
            )

    database = spec.get("database")
    required = spec.get("required_tables_any") or []
    version_prefix = str(spec.get("version_prefix") or "")
    if version_prefix:
        first_line = command_output.splitlines()[0] if command_output else ""
        expected_major = re.search(r"(\d+)\.", version_prefix)
        actual_major = re.search(r"(?<!\d)(\d+)\.", first_line)
        if expected_major and actual_major:
            if expected_major.group(1) != actual_major.group(1):
                return None
        elif version_prefix not in first_line:
            return None
    if database and required:
        path = Path(_expand(str(database))).expanduser()
        if path.exists():
            try:
                connection = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=3)
                try:
                    rows = connection.execute(
                        "SELECT name FROM sqlite_master WHERE type = 'table'"
                    ).fetchall()
                finally:
                    connection.close()
            except sqlite3.Error as exc:
                return ConnectionResult(
                    False,
                    f"Connector prerequisite database could not be read: {exc}",
                    ConnectionCategory.PREFLIGHT,
                    "Check the external application's database permissions and version.",
                    False,
                    attempts=1,
                )
            tables = {str(row[0]) for row in rows}
            if tables and not tables.intersection({str(name) for name in required}):
                return ConnectionResult(
                    False,
                    str(
                        spec.get("mismatch_message")
                        or "The connector's local database schema is incompatible."
                    ),
                    ConnectionCategory.PREFLIGHT,
                    str(
                        spec.get("suggestion")
                        or "Use matching versions of the external CLI and its database. "
                        "RepoPilot did not modify that database."
                    ),
                    False,
                    attempts=1,
                )
    return None


class MCPConnectionManager:
    """Own connector sessions, with one exclusive coding-agent connection."""

    AGENT_KEYS = frozenset({"claude", "cursor", "codex", "opencode", "kilo"})

    def __init__(
        self, db: "Database | None" = None, log_path: Path | str | None = None
    ) -> None:
        configure_mcp_logging(log_path)
        self.db = db
        self._lock = threading.RLock()
        self._configs: dict[str, ConnectorConfig] = {}
        self._states: dict[str, ConnectorState] = {}
        self._runtimes: dict[str, _Runtime] = {}
        self._active_agent_key = ""
        self._operation_lock = asyncio.Lock()
        self._loop = asyncio.new_event_loop()
        self._closed = False
        self._thread = threading.Thread(
            target=self._run_loop, name="repopilot-mcp-connectors", daemon=True
        )
        self._thread.start()
        self.load_configs()

    # -- registry ---------------------------------------------------------

    def load_configs(self) -> None:
        if self.db is None:
            return
        raw = ""
        try:
            raw = self.db.get_setting("mcp_connector_configs", "")
        except Exception as exc:  # pragma: no cover - defensive startup
            log_event("connector_config_load_failed", error=str(exc))
            return
        if not raw:
            return
        try:
            values = json.loads(raw)
        except (TypeError, ValueError):
            log_event("connector_config_invalid", detail="stored configuration is not JSON")
            return
        for value in values if isinstance(values, list) else []:
            try:
                self.register(ConnectorConfig(**dict(value)), persist=False)
            except Exception as exc:
                log_event("connector_config_skipped", error=str(exc))

    def _persist(self) -> None:
        if self.db is None:
            return
        try:
            self.db.set_settings(
                {
                    "mcp_connector_configs": json.dumps(
                        [asdict(config) for config in self._configs.values()],
                        ensure_ascii=False,
                    )
                }
            )
        except Exception as exc:  # pragma: no cover - defensive persistence
            log_event("connector_config_save_failed", error=str(exc))

    def register(self, config: ConnectorConfig, *, persist: bool = True) -> None:
        config.validate()
        with self._lock:
            existing = self._configs.get(config.key)
            changed = bool(existing and existing != config)
            self._configs[config.key] = config
            state = self._states.setdefault(config.key, ConnectorState(key=config.key))
            if existing and not config.enabled:
                state.status = "disabled"
            elif changed:
                state.status = "disconnecting"
        # Never call into the event loop while holding the registry lock.
        if changed:
            self._call(self._disconnect_managed_async(config.key))
        if persist:
            self._persist()

    def unregister(self, key: str) -> None:
        with self._lock:
            if key not in self._configs:
                return
        disconnected = self._call(self._disconnect_managed_async(key))
        if not disconnected.ok:
            raise RuntimeError(disconnected.message)
        with self._lock:
            self._configs.pop(key, None)
            self._states.pop(key, None)
        self._persist()

    def configs(self) -> list[ConnectorConfig]:
        with self._lock:
            return list(self._configs.values())

    def config(self, key: str) -> ConnectorConfig | None:
        with self._lock:
            return self._configs.get(key)

    def states(self) -> list[dict[str, Any]]:
        with self._lock:
            return [state.to_dict() for state in self._states.values()]

    def state(self, key: str) -> ConnectorState:
        with self._lock:
            state = self._states.get(key)
            if state is None:
                raise KeyError(f"Unknown MCP connector: {key}")
            return state

    # -- event loop -------------------------------------------------------

    def _run_loop(self) -> None:
        asyncio.set_event_loop(self._loop)
        self._loop.run_forever()

    def _call(self, coroutine: Any, timeout: float = 120.0) -> Any:
        if self._closed or not self._thread.is_alive() or self._loop.is_closed():
            # Never leave a coroutine un-awaited on a stopped loop.
            close = getattr(coroutine, "close", None)
            if callable(close):
                close()
            raise RuntimeError("The MCP connection manager is closed.")
        future = asyncio.run_coroutine_threadsafe(coroutine, self._loop)
        return future.result(timeout=timeout)

    def close(self) -> None:
        """Stop every connector session and the event-loop thread.

        Idempotent: application shutdown calls this from more than one place
        (window close and context teardown). Scheduling work on a loop that is
        already stopped leaves an un-awaited coroutine behind, which surfaces
        as a ``RuntimeWarning`` and leaks the session. Guard the whole path.
        """

        if self._closed:
            return
        self._closed = True
        if self._thread.is_alive() and not self._loop.is_closed():
            try:
                # Schedule directly: _call() refuses work on a closing manager.
                future = asyncio.run_coroutine_threadsafe(
                    self._close_all_async(), self._loop
                )
                future.result(timeout=10.0)
            except Exception as exc:  # pragma: no cover - shutdown best effort
                log_event("connector_shutdown_warning", error=str(exc))
        try:
            if self._thread.is_alive() and not self._loop.is_closed():
                self._loop.call_soon_threadsafe(self._loop.stop)
            self._thread.join(timeout=5)
            if not self._loop.is_closed():
                self._loop.close()
        except Exception:  # pragma: no cover
            pass

    async def _close_all_async(self) -> None:
        async with self._operation_lock:
            for key in list(self._runtimes):
                closed = await self._stop_runtime(key, "application shutdown")
                if not closed:
                    state = self._states.get(key)
                    if state is not None:
                        state.status = "failed"
                        state.active = False
                        state.error = "Session cleanup failed during application shutdown."
            self._active_agent_key = ""

    # -- public operations ------------------------------------------------

    def connect(self, key: str) -> ConnectionResult:
        return self._call(self._connect_managed_async(key))

    def disconnect(self, key: str) -> ConnectionResult:
        return self._call(self._disconnect_managed_async(key))

    def reconnect(self, key: str) -> ConnectionResult:
        return self._call(self._reconnect_managed_async(key))

    async def _connect_managed_async(self, key: str) -> ConnectionResult:
        async with self._operation_lock:
            if key in self.AGENT_KEYS:
                current = self._runtimes.get(key)
                if current is not None and not current.closed and self.state(key).status == "connected":
                    self._active_agent_key = key
                    self.state(key).active = True
                    return self.state(key).result or ConnectionResult(True, f"{key} is connected.")
                # Clean every stale agent runtime before creating another. The
                # first disconnect failure aborts the switch and keeps the old
                # runtime registered, so the manager never lies about cleanup.
                for old_key in sorted(self.AGENT_KEYS):
                    if old_key == key:
                        continue
                    state = self._states.get(old_key)
                    if old_key not in self._runtimes and not (state and state.status in {"connected", "connecting", "reconnecting", "disconnecting"}):
                        continue
                    cleaned = await self._disconnect_async(old_key)
                    if not cleaned.ok or old_key in self._runtimes:
                        return ConnectionResult(
                            False,
                            f"Could not verify that {old_key} disconnected; {key} was not started.",
                            ConnectionCategory.UNKNOWN,
                            "Retry disconnecting the current coding agent before switching.",
                            False,
                        )
                self._active_agent_key = ""
                for agent_key in self.AGENT_KEYS:
                    state = self._states.get(agent_key)
                    if state:
                        state.active = False

            result = await self._connect_async(key)
            if key in self.AGENT_KEYS:
                state = self._states.get(key)
                if result.ok and key in self._runtimes and state and state.status == "connected":
                    self._active_agent_key = key
                    state.active = True
                elif state:
                    still_live = key in self._runtimes and not self._runtimes[key].closed
                    self._active_agent_key = key if still_live else ""
                    state.active = still_live
            return result

    async def _disconnect_managed_async(self, key: str) -> ConnectionResult:
        async with self._operation_lock:
            return await self._disconnect_async(key)

    async def _reconnect_managed_async(self, key: str) -> ConnectionResult:
        async with self._operation_lock:
            if self.config(key) is None:
                return ConnectionResult(
                    False,
                    f"Unknown MCP connector: {key}.",
                    ConnectionCategory.CONFIGURATION,
                    "Register the connector before reconnecting.",
                    False,
                )
            disconnected = await self._disconnect_async(key, announce=False)
            if not disconnected.ok:
                return disconnected
            state = self.state(key)
            state.status = "reconnecting"
            # Reuse the serialized switch path without taking the lock twice.
            if key in self.AGENT_KEYS:
                for old_key in sorted(self.AGENT_KEYS):
                    if old_key != key and old_key in self._runtimes:
                        cleaned = await self._disconnect_async(old_key)
                        if not cleaned.ok or old_key in self._runtimes:
                            return cleaned
            result = await self._connect_async(key)
            if key in self.AGENT_KEYS:
                state.active = bool(result.ok and key in self._runtimes)
                self._active_agent_key = key if state.active else ""
            return result

    def test(self, key: str) -> ConnectionResult:
        return self._call(self._test_async(key))

    def call_tool(self, key: str, name: str, arguments: dict[str, Any] | None = None) -> ConnectionResult:
        return self._call(self._call_tool_async(key, name, arguments or {}))

    @staticmethod
    def probe(config: ConnectorConfig) -> ConnectionResult:
        """One-shot handshake/tool discovery used by server health checks."""

        config.validate()

        async def run() -> ConnectionResult:
            return await MCPConnectionManager._probe_async(config)

        return asyncio.run(run())

    # -- async implementation -------------------------------------------

    @staticmethod
    def _client(config: ConnectorConfig) -> Any:
        target = config.target()
        client_info = None
        if Implementation is not None:
            client_info = Implementation(name="RepoPilot", version=APP_VERSION)
        return Client(
            target,
            read_timeout_seconds=float(config.timeout_seconds),
            client_info=client_info,
        )

    @staticmethod
    async def _probe_async(config: ConnectorConfig) -> ConnectionResult:
        preflight = await asyncio.to_thread(_run_preflight, config)
        if preflight is not None and not preflight.ok:
            return preflight
        client = None
        entered = False
        try:
            client = MCPConnectionManager._client(config)
            await client.__aenter__()
            entered = True
            tools = await client.list_tools()
            names, schemas = _parse_tools(tools)
            result = ConnectionResult(
                True,
                f"MCP handshake OK · {len(names)} tools discovered.",
                protocol=str(getattr(client, "protocol_version", "") or ""),
                server=str(
                    getattr(getattr(client, "server_info", None), "name", "") or "MCP server"
                ),
                tools=names,
                tool_schemas=schemas,
                attempts=1,
            )
            log_event(
                "connector_probe_ok",
                connector=config.key,
                transport=config.transport,
                tools=len(names),
                protocol=result.protocol,
            )
            return result
        except Exception as exc:
            category, message, suggestion, retryable = classify_exception(exc)
            log_event(
                "connector_probe_failed",
                connector=config.key,
                transport=config.transport,
                category=category.value,
                error=message,
            )
            return ConnectionResult(False, message, category, suggestion, retryable, attempts=1)
        finally:
            if entered and client is not None:
                try:
                    await client.__aexit__(None, None, None)
                except Exception:  # pragma: no cover - cleanup best effort
                    pass

    async def _connect_async(self, key: str) -> ConnectionResult:
        config = self.config(key)
        if config is None:
            return ConnectionResult(
                False,
                f"Unknown MCP connector: {key}.",
                ConnectionCategory.CONFIGURATION,
                "Register the connector before connecting.",
                False,
            )
        state = self.state(key)
        if not config.enabled:
            state.status = "disabled"
            return ConnectionResult(
                False,
                f"Connector {config.name} is disabled.",
                ConnectionCategory.CONFIGURATION,
                "Enable the connector first.",
                False,
            )

        preflight = await asyncio.to_thread(_run_preflight, config)
        if preflight is not None and not preflight.ok:
            state.status = "failed"
            state.error = preflight.message
            state.result = preflight
            log_event(
                "connector_preflight_failed",
                connector=key,
                transport=config.transport,
                category=preflight.category.value if preflight.category else "",
                error=preflight.message,
            )
            return preflight

        cleaned = await self._disconnect_async(key, announce=False)
        if not cleaned.ok or key in self._runtimes:
            return cleaned
        state = self.state(key)
        attempts_allowed = int(config.retries) + 1
        for attempt in range(1, attempts_allowed + 1):
            state.status = "connecting" if attempt == 1 else "reconnecting"
            state.attempts = attempt
            state.error = ""
            log_event(
                "connector_attempt",
                connector=key,
                name=config.name,
                transport=config.transport,
                attempt=attempt,
                max_attempts=attempts_allowed,
                config=config.safe_config(),
            )
            client = None
            entered = False
            try:
                client = self._client(config)
                await client.__aenter__()
                entered = True
                tools = await client.list_tools()
                names, schemas = _parse_tools(tools)
                runtime = _Runtime(config=config, client=client)
                self._runtimes[key] = runtime
                runtime.task = asyncio.create_task(self._watch(key, runtime))
                result = ConnectionResult(
                    True,
                    f"Connected · MCP handshake OK · {len(names)} tools discovered.",
                    protocol=str(getattr(client, "protocol_version", "") or ""),
                    server=str(
                        getattr(getattr(client, "server_info", None), "name", "") or "MCP server"
                    ),
                    tools=names,
                    tool_schemas=schemas,
                    attempts=attempt,
                )
                stamp = _stamp()
                state.status = "connected"
                state.result = result
                state.tools = names
                state.last_success = stamp
                state.connected_at = stamp
                state.error = ""
                log_event(
                    "connector_connected",
                    connector=key,
                    transport=config.transport,
                    attempt=attempt,
                    tools=len(names),
                    protocol=result.protocol,
                    handshake="ok",
                    discovery="ok",
                )
                return result
            except Exception as exc:
                if entered and client is not None:
                    try:
                        await client.__aexit__(None, None, None)
                    except Exception:  # pragma: no cover
                        pass
                category, message, suggestion, retryable = classify_exception(exc)
                result = ConnectionResult(
                    False,
                    message,
                    category,
                    suggestion,
                    retryable,
                    attempts=attempt,
                )
                log_event(
                    "connector_failed",
                    connector=key,
                    transport=config.transport,
                    attempt=attempt,
                    category=category.value,
                    error=message,
                    retryable=retryable,
                )
                if retryable and attempt < attempts_allowed:
                    await asyncio.sleep(min(2.0, 0.5 * (2 ** (attempt - 1))))
                    continue
                state.status = "failed"
                state.error = message
                state.result = result
                return result

        return ConnectionResult(False, "Connection could not be established.", attempts=attempts_allowed)

    async def _disconnect_async(self, key: str, *, announce: bool = True) -> ConnectionResult:
        with self._lock:
            state = self._states.get(key)
            config = self._configs.get(key)
        if state is None:
            closed = await self._stop_runtime(key, "connector removed")
            if not closed or key in self._runtimes:
                return ConnectionResult(
                    False,
                    f"Could not verify that {key} disconnected.",
                    ConnectionCategory.UNKNOWN,
                    "Retry cleanup before removing this connector.",
                    False,
                )
            return ConnectionResult(True, f"{key} disconnected.")
        if announce:
            state.status = "disconnecting"
        closed = await self._stop_runtime(key, "user disconnect" if announce else "reconnecting")
        if not closed or key in self._runtimes:
            state.status = "failed"
            state.active = key == self._active_agent_key
            state.error = f"Could not verify that {config.name if config else key} disconnected."
            return ConnectionResult(
                False,
                state.error,
                ConnectionCategory.UNKNOWN,
                "The current session is still registered. Retry disconnecting before switching agents.",
                False,
            )
        state.status = "disabled" if config and not config.enabled else "disconnected"
        state.active = False
        if key == self._active_agent_key:
            self._active_agent_key = ""
        if announce:
            log_event("connector_disconnected", connector=key, reason="user disconnect")
        return ConnectionResult(True, f"{config.name if config else key} disconnected.")

    async def _stop_runtime(self, key: str, reason: str) -> bool:
        runtime = self._runtimes.get(key)
        if runtime is None:
            return True
        runtime.stop.set()
        if runtime.task is not None:
            try:
                await asyncio.wait_for(runtime.task, timeout=5)
            except (asyncio.TimeoutError, asyncio.CancelledError):
                runtime.task.cancel()
        async with runtime.call_lock:
            closed = runtime.closed or await self._close_runtime(runtime, reason)
        if closed:
            self._runtimes.pop(key, None)
        return closed

    async def _close_runtime(self, runtime: _Runtime, reason: str) -> bool:
        async with runtime.close_lock:
            if runtime.closed:
                return True
            try:
                await runtime.client.__aexit__(None, None, None)
            except Exception as exc:
                log_event(
                    "connector_session_close_failed",
                    connector=runtime.config.key,
                    transport=runtime.config.transport,
                    reason=reason,
                    error=str(exc),
                )
                return False
            runtime.closed = True
        log_event(
            "connector_session_closed",
            connector=runtime.config.key,
            transport=runtime.config.transport,
            reason=reason,
        )
        return True

    async def _watch(self, key: str, runtime: _Runtime) -> None:
        try:
            await runtime.stop.wait()
        except asyncio.CancelledError:  # pragma: no cover - task cleanup
            pass
        finally:
            async with runtime.call_lock:
                closed = runtime.closed or await self._close_runtime(runtime, "session stopped")
            with self._lock:
                state = self._states.get(key)
            if state is not None and not closed:
                state.status = "failed"
                state.active = key == self._active_agent_key
                state.error = "MCP session cleanup failed; switching is blocked until cleanup succeeds."
            elif state is not None and state.status in {"connected", "reconnecting"}:
                state.status = "disconnected"
                state.active = False
                if key == self._active_agent_key:
                    self._active_agent_key = ""

    async def _test_async(self, key: str) -> ConnectionResult:
        config = self.config(key)
        if config is None:
            return ConnectionResult(
                False,
                f"Unknown MCP connector: {key}.",
                ConnectionCategory.CONFIGURATION,
                "Register the connector before testing.",
                False,
            )
        state = self.state(key)
        if not config.enabled:
            state.status = "disabled"
            return ConnectionResult(
                False,
                f"Connector {config.name} is disabled.",
                ConnectionCategory.CONFIGURATION,
                "Enable the connector first.",
                False,
            )
        state.status = "connecting" if state.status == "disconnected" else state.status
        result = await self._probe_async(config)
        if result.ok:
            state.last_success = _stamp()
            state.error = ""
        else:
            state.error = result.message
        if state.status == "connecting":
            state.status = "disconnected"
        state.result = result
        return result

    async def _call_tool_async(
        self, key: str, name: str, arguments: dict[str, Any]
    ) -> ConnectionResult:
        # Tool calls are never retried: an action may already have happened.
        runtime = self._runtimes.get(key)
        state = self.state(key)
        if runtime is None or state.status != "connected":
            return ConnectionResult(
                False,
                f"Connector {key} is not connected.",
                ConnectionCategory.DISCONNECTED,
                "Connect the connector before calling tools.",
                False,
            )
        try:
            async with runtime.call_lock:
                if runtime.closed or state.status != "connected" or self._runtimes.get(key) is not runtime:
                    return ConnectionResult(
                        False,
                        f"Connector {key} began disconnecting before the tool call started.",
                        ConnectionCategory.DISCONNECTED,
                        "The request was not sent. Connect the agent again before continuing.",
                        False,
                    )
                response = await runtime.client.call_tool(name, arguments)
            if bool(getattr(response, "is_error", False)):
                return ConnectionResult(
                    False,
                    f"Tool {name} returned an error.",
                    ConnectionCategory.INVALID_RESPONSE,
                    "Check the tool result and MCP audit log.",
                    False,
                    data=_extract_result(response),
                )
            return ConnectionResult(True, f"Tool {name} succeeded.", data=_extract_result(response))
        except Exception as exc:
            category, message, suggestion, retryable = classify_exception(exc)
            state.status = "failed"
            state.error = message
            state.active = False
            if key == self._active_agent_key:
                self._active_agent_key = ""
            await self._stop_runtime(key, f"tool call failed: {message}")
            log_event(
                "connector_tool_failed",
                connector=key,
                tool=name,
                category=category.value,
                error=message,
                retried=False,
            )
            return ConnectionResult(False, message, category, suggestion, False)


ConnectionCategoryAlias = ConnectionCategory

__all__ = [
    "ConnectionCategory",
    "ConnectionResult",
    "ConnectorConfig",
    "ConnectorState",
    "MCPConnectionManager",
    "_extract_result",
]
