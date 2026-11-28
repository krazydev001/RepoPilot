"""Custom local MCP applications.

RepoPilot is a Model Context Protocol server. Established coding clients
(Claude Code, Cursor, Codex, OpenCode, Kilo Code) use it, and so can an
application you build yourself. This module owns the registry of those local
applications, their hashed bearer tokens and the ready-to-paste client
configuration.

Security model:

* HTTP is bound to loopback only (see :mod:`repopilot.mcp.server`).
* Tokens are random, shown once, and stored as SHA-256 digests. RepoPilot can
  never display a token again, only issue a replacement.
* An application can be disabled or removed at any time; removal invalidates
  its token immediately.
* Tokens never grant filesystem access. Every tool still requires a project
  that a human authorized in RepoPilot, and test execution still needs a
  single-use approval.
"""

from __future__ import annotations

import hashlib
import json
import secrets
from contextlib import closing
from datetime import datetime, timezone
from typing import Any

from ..config import APP_NAME, MCP_DEFAULT_PORT, MCP_ENDPOINT, MCP_HOST, valid_mcp_port
from ..db import Database

SCHEMA = """
CREATE TABLE IF NOT EXISTS mcp_local_apps (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    transport TEXT NOT NULL DEFAULT 'http',
    port INTEGER NOT NULL DEFAULT 8765,
    token_hash TEXT NOT NULL,
    token_hint TEXT NOT NULL DEFAULT '',
    enabled INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    last_seen TEXT NOT NULL DEFAULT ''
);
"""

AUTH_SETTING = "mcp_require_local_app_token"
TRANSPORTS = {"http": "Streamable HTTP", "stdio": "STDIO"}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def hash_token(token: str) -> str:
    return hashlib.sha256(str(token or "").encode("utf-8")).hexdigest()


def new_token() -> str:
    return secrets.token_urlsafe(32)


def _loopback_url(port: int) -> str:
    host = MCP_HOST if MCP_HOST in {"127.0.0.1", "::1", "localhost"} else "127.0.0.1"
    return f"http://{host}:{port}{MCP_ENDPOINT}"


class LocalAppStore:
    """Registry of custom local MCP client applications."""

    def __init__(self, db: Database) -> None:
        self.db = db
        self._ensure_schema()

    # -- storage ----------------------------------------------------------

    def _ensure_schema(self) -> None:
        with closing(self.db.connect()) as connection, connection:
            connection.executescript(SCHEMA)

    def require_token(self) -> bool:
        return self.db.get_setting(AUTH_SETTING, "0") == "1"

    def set_require_token(self, required: bool) -> None:
        self.db.set_settings({AUTH_SETTING: "1" if required else "0"})

    def list(self) -> list[dict[str, Any]]:
        with closing(self.db.connect()) as connection, connection:
            rows = connection.execute(
                "SELECT id, name, transport, port, token_hint, enabled, created_at,"
                " updated_at, last_seen FROM mcp_local_apps ORDER BY created_at ASC"
            ).fetchall()
        return [self._public(dict(row)) for row in rows]

    def get(self, app_id: str) -> dict[str, Any] | None:
        with closing(self.db.connect()) as connection, connection:
            row = connection.execute(
                "SELECT * FROM mcp_local_apps WHERE id = ?", (str(app_id),)
            ).fetchone()
        return dict(row) if row else None

    @staticmethod
    def _public(row: dict[str, Any]) -> dict[str, Any]:
        status = "disabled"
        if row.get("enabled"):
            status = "connected" if row.get("last_seen") else "waiting"
        return {
            "id": row.get("id"),
            "name": row.get("name"),
            "transport": row.get("transport"),
            "port": int(row.get("port") or MCP_DEFAULT_PORT),
            "token_hint": row.get("token_hint") or "",
            "enabled": bool(row.get("enabled")),
            "status": status,
            "created_at": row.get("created_at") or "",
            "last_seen": row.get("last_seen") or "",
        }

    def add(
        self, name: str, transport: str = "http", port: int = MCP_DEFAULT_PORT
    ) -> tuple[dict[str, Any], str]:
        label = " ".join(str(name or "").split())
        if not label or len(label) > 80:
            raise ValueError("Application name must be 1-80 characters.")
        mode = str(transport or "http").lower()
        if mode not in TRANSPORTS:
            raise ValueError("Transport must be http or stdio.")
        chosen_port = int(port or MCP_DEFAULT_PORT)
        if mode == "http" and not valid_mcp_port(chosen_port):
            raise ValueError("Port must be between 1024 and 65535.")
        token = new_token()
        stamp = _now()
        app_id = secrets.token_hex(8)
        with closing(self.db.connect()) as connection, connection:
            connection.execute(
                "INSERT INTO mcp_local_apps"
                " (id, name, transport, port, token_hash, token_hint, enabled,"
                "  created_at, updated_at, last_seen)"
                " VALUES (?, ?, ?, ?, ?, ?, 1, ?, ?, '')",
                (
                    app_id,
                    label,
                    mode,
                    chosen_port,
                    hash_token(token),
                    token[-4:],
                    stamp,
                    stamp,
                ),
            )
        # Adding an application implies local tokens should be enforced.
        self.set_require_token(True)
        row = self.get(app_id)
        assert row is not None
        return self._public(row), token

    def rotate_token(self, app_id: str) -> tuple[dict[str, Any], str]:
        token = new_token()
        with closing(self.db.connect()) as connection, connection:
            cursor = connection.execute(
                "UPDATE mcp_local_apps SET token_hash = ?, token_hint = ?, updated_at = ?"
                " WHERE id = ?",
                (hash_token(token), token[-4:], _now(), str(app_id)),
            )
            if cursor.rowcount == 0:
                raise KeyError(app_id)
        row = self.get(app_id)
        assert row is not None
        self.set_require_token(True)
        return self._public(row), token

    def set_enabled(self, app_id: str, enabled: bool) -> None:
        with closing(self.db.connect()) as connection, connection:
            connection.execute(
                "UPDATE mcp_local_apps SET enabled = ?, updated_at = ? WHERE id = ?",
                (1 if enabled else 0, _now(), str(app_id)),
            )

    def remove(self, app_id: str) -> None:
        with closing(self.db.connect()) as connection, connection:
            connection.execute(
                "DELETE FROM mcp_local_apps WHERE id = ?", (str(app_id),)
            )

    # -- authentication ---------------------------------------------------

    def authenticate(self, token: str) -> dict[str, Any] | None:
        """Return the enabled application for a token, or None.

        Comparison is on SHA-256 digests so a partial token never matches, and
        disabled applications are rejected even when the token is correct.
        """

        if not token or len(token) < 16:
            return None
        digest = hash_token(token)
        with closing(self.db.connect()) as connection, connection:
            rows = connection.execute(
                "SELECT * FROM mcp_local_apps WHERE enabled = 1"
            ).fetchall()
            for row in rows:
                stored = str(row["token_hash"] or "")
                if stored and secrets.compare_digest(stored, digest):
                    connection.execute(
                        "UPDATE mcp_local_apps SET last_seen = ? WHERE id = ?",
                        (_now(), row["id"]),
                    )
                    return dict(row)
        return None

    def enabled_http_apps(self) -> list[dict[str, Any]]:
        return [
            app
            for app in self.list()
            if app["enabled"] and app["transport"] == "http"
        ]

    # -- configuration text ----------------------------------------------

    def http_url(self, app: dict[str, Any]) -> str:
        return _loopback_url(int(app.get("port") or MCP_DEFAULT_PORT))

    def config_payload(self, app: dict[str, Any], token: str = "") -> dict[str, Any]:
        """MCP client JSON for the application (token included only if given)."""

        server: dict[str, Any]
        if app.get("transport") == "stdio":
            import sys

            server = {
                "type": "stdio",
                "command": sys.executable,
                "args": ["-m", "repopilot.mcp.server", "--transport", "stdio"],
                "env": {"REPOPILOT_DATA_DIR": str(self.db.path.parent)},
            }
        else:
            server = {"type": "http", "url": self.http_url(app)}
            if token:
                server["headers"] = {"Authorization": f"Bearer {token}"}
        return {"mcpServers": {"repopilot": server}}

    def config_text(self, app: dict[str, Any], token: str = "") -> str:
        return json.dumps(self.config_payload(app, token), indent=2)

    def connection_examples(self, app: dict[str, Any], token: str = "") -> str:
        """Copyable client snippets for a custom Python or C# application."""

        credential = token or "<TOKEN>"
        if app.get("transport") == "stdio":
            python = (
                "from mcp import Client, StdioServerParameters\n\n"
                "params = StdioServerParameters(\n"
                f"    command={__import__('sys').executable!r},\n"
                "    args=['-m', 'repopilot.mcp.server', '--transport', 'stdio'],\n"
                f"    env={{'REPOPILOT_DATA_DIR': {str(self.db.path.parent)!r}}},\n"
                ")\n\n"
                "async with Client(params) as client:\n"
                "    tools = await client.list_tools()\n"
            )
            csharp = (
                "// NuGet: ModelContextProtocol\n"
                "var transport = new StdioClientTransport(new StdioClientTransportOptions\n"
                "{\n"
                f"    Command = @\"{__import__('sys').executable}\",\n"
                "    Arguments = new[] { \"-m\", \"repopilot.mcp.server\", \"--transport\", \"stdio\" },\n"
                "});\n"
                "await using var client = await McpClientFactory.CreateAsync(transport);\n"
            )
        else:
            python = (
                "from mcp import Client\n\n"
                f"URL = {self.http_url(app)!r}\n"
                f"HEADERS = {{'Authorization': 'Bearer {credential}'}}\n\n"
                "# The official client accepts an httpx.AsyncClient for headers.\n"
                "import httpx\n"
                "from mcp.client.streamable_http import streamable_http_client\n\n"
                "async with httpx.AsyncClient(headers=HEADERS) as http:\n"
                "    async with streamable_http_client(URL, http_client=http) as (read, write, _):\n"
                "        async with Client(read, write) as client:\n"
                "            tools = await client.list_tools()\n"
            )
            csharp = (
                "// NuGet: ModelContextProtocol\n"
                "var http = new HttpClient();\n"
                f"http.DefaultRequestHeaders.Authorization =\n"
                f"    new AuthenticationHeaderValue(\"Bearer\", \"{credential}\");\n"
                "var transport = new HttpClientTransport(\n"
                f"    new HttpClientTransportOptions {{ Endpoint = new Uri(\"{self.http_url(app)}\") }},\n"
                "    http);\n"
                "await using var client = await McpClientFactory.CreateAsync(transport);\n"
            )
        return (
            f"{APP_NAME} MCP client example · {app.get('name')}\n\n"
            "Python\n------\n"
            f"{python}\n"
            "C#\n--\n"
            f"{csharp}"
        )


class LocalAppAuthMiddleware:
    """ASGI middleware enforcing per-application bearer tokens."""

    def __init__(self, app, store: LocalAppStore) -> None:
        self.app = app
        self.store = store

    async def __call__(self, scope, receive, send) -> None:  # noqa: ANN001 - ASGI
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return
        headers = {
            key.decode("latin-1").lower(): value.decode("latin-1")
            for key, value in scope.get("headers") or []
        }
        authorization = headers.get("authorization", "").strip()
        token = ""
        if authorization.lower().startswith("bearer "):
            token = authorization[7:].strip()
        application = self.store.authenticate(token) if token else None
        if application is None:
            body = json.dumps(
                {
                    "error": "unauthorized",
                    "message": (
                        "A valid local application token is required. Create or rotate one in "
                        "RepoPilot → Settings → MCP Server → Local Apps."
                    ),
                }
            ).encode("utf-8")
            await send(
                {
                    "type": "http.response.start",
                    "status": 401,
                    "headers": [
                        (b"content-type", b"application/json"),
                        (b"www-authenticate", b'Bearer realm="repopilot"'),
                        (b"content-length", str(len(body)).encode("ascii")),
                    ],
                }
            )
            await send({"type": "http.response.body", "body": body})
            return
        scope["repopilot_local_app"] = application.get("id")
        await self.app(scope, receive, send)
