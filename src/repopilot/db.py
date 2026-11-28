"""SQLite persistence.

The database stores configuration, conversations, project indexes, reviews and
test reports. It never stores API keys. Every write goes through a short-lived
connection so the app stays usable while a stream or a test run is active.
"""

from __future__ import annotations

import json
import sqlite3
import threading
import uuid
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from .defaults import DEFAULT_AGENTS, DEFAULT_PROVIDERS, DEFAULT_SETTINGS


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def new_id(prefix: str = "") -> str:
    value = uuid.uuid4().hex
    return f"{prefix}{value}" if prefix else value


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False)


def _load(value: str | None, default: Any) -> Any:
    if not value:
        return default
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return default


SCHEMA = """
CREATE TABLE IF NOT EXISTS providers (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    kind TEXT NOT NULL,
    base_url TEXT NOT NULL DEFAULT '',
    enabled INTEGER NOT NULL DEFAULT 0,
    config_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS agents (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    provider_id TEXT,
    model TEXT NOT NULL DEFAULT '',
    system_prompt TEXT NOT NULL DEFAULT '',
    agent_type TEXT NOT NULL DEFAULT 'general',
    tools_json TEXT NOT NULL DEFAULT '[]',
    permissions_json TEXT NOT NULL DEFAULT '{}',
    temperature REAL,
    max_tokens INTEGER,
    enabled INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY (provider_id) REFERENCES providers(id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS projects (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    root_path TEXT NOT NULL UNIQUE,
    summary TEXT NOT NULL DEFAULT '',
    index_json TEXT NOT NULL DEFAULT '{}',
    language_stats_json TEXT NOT NULL DEFAULT '{}',
    file_count INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS conversations (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL DEFAULT 'New chat',
    agent_id TEXT,
    project_id TEXT,
    model_override TEXT NOT NULL DEFAULT '',
    pinned INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY (agent_id) REFERENCES agents(id) ON DELETE SET NULL,
    FOREIGN KEY (project_id) REFERENCES projects(id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS messages (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    id TEXT NOT NULL UNIQUE,
    conversation_id TEXT NOT NULL,
    role TEXT NOT NULL,
    content TEXT NOT NULL DEFAULT '',
    meta_json TEXT NOT NULL DEFAULT '{}',
    attachments_json TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL,
    FOREIGN KEY (conversation_id) REFERENCES conversations(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_messages_conversation ON messages(conversation_id, seq);

CREATE TABLE IF NOT EXISTS reviews (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL,
    conversation_id TEXT,
    agent_id TEXT,
    report_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    FOREIGN KEY (project_id) REFERENCES projects(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS test_runs (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL,
    command TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'running',
    report_json TEXT NOT NULL DEFAULT '{}',
    output TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    finished_at TEXT,
    FOREIGN KEY (project_id) REFERENCES projects(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS mcp_audit (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    tool TEXT NOT NULL,
    project_id TEXT,
    args_json TEXT NOT NULL DEFAULT '{}',
    status TEXT NOT NULL,
    message TEXT NOT NULL DEFAULT '',
    duration_ms INTEGER NOT NULL DEFAULT 0,
    client TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_mcp_audit_created ON mcp_audit(created_at DESC);

CREATE TABLE IF NOT EXISTS mcp_approvals (
    id TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    project_id TEXT NOT NULL,
    plan_id TEXT NOT NULL,
    command TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    decided_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_mcp_approvals_status ON mcp_approvals(status, created_at DESC);
"""

# Bump when a migration block is added below. Existing databases are upgraded in
# place; new databases get the current schema from SCHEMA above.
SCHEMA_VERSION = 3


def _migrate(connection: sqlite3.Connection) -> None:
    version = int(connection.execute("PRAGMA user_version").fetchone()[0] or 0)
    if version < 2:
        columns = {
            row[1] for row in connection.execute("PRAGMA table_info(conversations)")
        }
        if "model_override" not in columns:
            connection.execute(
                "ALTER TABLE conversations "
                "ADD COLUMN model_override TEXT NOT NULL DEFAULT ''"
            )
    if version != SCHEMA_VERSION:
        connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
    connection.commit()


class Database:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self.init()

    def connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path, timeout=30)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA journal_mode = WAL")
        return connection

    def init(self) -> None:
        with self._lock, closing(self.connect()) as connection:
            connection.executescript(SCHEMA)
            connection.commit()
            _migrate(connection)
            self._seed(connection)

    def _seed(self, connection: sqlite3.Connection) -> None:
        if connection.execute("SELECT COUNT(*) FROM providers").fetchone()[0] == 0:
            stamp = now_iso()
            for provider in DEFAULT_PROVIDERS:
                connection.execute(
                    """INSERT INTO providers
                    (id, name, kind, base_url, enabled, config_json, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        provider["id"],
                        provider["name"],
                        provider["kind"],
                        provider["base_url"],
                        int(provider["enabled"]),
                        _json(provider["config"]),
                        stamp,
                        stamp,
                    ),
                )
        if connection.execute("SELECT COUNT(*) FROM agents").fetchone()[0] == 0:
            stamp = now_iso()
            for agent in DEFAULT_AGENTS:
                connection.execute(
                    """INSERT INTO agents
                    (id, name, description, provider_id, model, system_prompt,
                     agent_type, tools_json, permissions_json, temperature,
                     max_tokens, enabled, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        agent["id"],
                        agent["name"],
                        agent["description"],
                        agent["provider_id"],
                        agent["model"],
                        agent["system_prompt"],
                        agent["agent_type"],
                        _json(agent["tools"]),
                        _json(agent["permissions"]),
                        agent["temperature"],
                        agent["max_tokens"],
                        int(agent["enabled"]),
                        stamp,
                        stamp,
                    ),
                )
        for key, value in DEFAULT_SETTINGS.items():
            connection.execute(
                "INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)",
                (key, value),
            )
        connection.commit()

    # -- generic helpers -------------------------------------------------

    def execute(self, sql: str, params: Iterable[Any] = ()) -> int:
        with self._lock, closing(self.connect()) as connection:
            with connection:
                cursor = connection.execute(sql, tuple(params))
                return int(cursor.lastrowid or 0)

    def query(self, sql: str, params: Iterable[Any] = ()) -> list[dict[str, Any]]:
        with self._lock, closing(self.connect()) as connection:
            rows = connection.execute(sql, tuple(params)).fetchall()
            return [dict(row) for row in rows]

    def query_one(
        self, sql: str, params: Iterable[Any] = ()
    ) -> dict[str, Any] | None:
        rows = self.query(sql, params)
        return rows[0] if rows else None

    def update_row(self, table: str, row_id: str, values: dict[str, Any]) -> bool:
        if not values:
            return False
        columns = ", ".join(f"{key} = ?" for key in values)
        params = list(values.values()) + [row_id]
        with self._lock, closing(self.connect()) as connection:
            with connection:
                cursor = connection.execute(
                    f"UPDATE {table} SET {columns} WHERE id = ?", params
                )
                return cursor.rowcount > 0

    # -- providers -------------------------------------------------------

    def _provider(self, row: dict[str, Any]) -> dict[str, Any]:
        row["enabled"] = bool(row["enabled"])
        row["config"] = _load(row.pop("config_json", "{}"), {})
        return row

    def list_providers(self) -> list[dict[str, Any]]:
        rows = self.query("SELECT * FROM providers ORDER BY name")
        return [self._provider(row) for row in rows]

    def get_provider(self, provider_id: str) -> dict[str, Any] | None:
        row = self.query_one("SELECT * FROM providers WHERE id = ?", (provider_id,))
        return self._provider(row) if row else None

    def create_provider(self, data: dict[str, Any]) -> dict[str, Any]:
        provider_id = data.get("id") or new_id("provider-")
        stamp = now_iso()
        self.execute(
            """INSERT INTO providers
            (id, name, kind, base_url, enabled, config_json, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                provider_id,
                data["name"],
                data["kind"],
                data.get("base_url", ""),
                int(data.get("enabled", 0)),
                _json(data.get("config", {})),
                stamp,
                stamp,
            ),
        )
        return self.get_provider(provider_id)  # type: ignore[return-value]

    def update_provider(self, provider_id: str, data: dict[str, Any]) -> dict[str, Any] | None:
        values: dict[str, Any] = {}
        for key in ("name", "kind", "base_url"):
            if key in data and data[key] is not None:
                values[key] = data[key]
        if "enabled" in data and data["enabled"] is not None:
            values["enabled"] = int(bool(data["enabled"]))
        if "config" in data and data["config"] is not None:
            values["config_json"] = _json(data["config"])
        values["updated_at"] = now_iso()
        self.update_row("providers", provider_id, values)
        return self.get_provider(provider_id)

    def delete_provider(self, provider_id: str) -> None:
        self.execute("DELETE FROM providers WHERE id = ?", (provider_id,))

    # -- agents ----------------------------------------------------------

    def _agent(self, row: dict[str, Any]) -> dict[str, Any]:
        row["enabled"] = bool(row["enabled"])
        row["tools"] = _load(row.pop("tools_json", "[]"), [])
        row["permissions"] = _load(row.pop("permissions_json", "{}"), {})
        return row

    def list_agents(self, enabled_only: bool = False) -> list[dict[str, Any]]:
        sql = "SELECT * FROM agents"
        if enabled_only:
            sql += " WHERE enabled = 1"
        sql += " ORDER BY name"
        return [self._agent(row) for row in self.query(sql)]

    def get_agent(self, agent_id: str) -> dict[str, Any] | None:
        row = self.query_one("SELECT * FROM agents WHERE id = ?", (agent_id,))
        return self._agent(row) if row else None

    def create_agent(self, data: dict[str, Any]) -> dict[str, Any]:
        agent_id = data.get("id") or new_id("agent-")
        stamp = now_iso()
        self.execute(
            """INSERT INTO agents
            (id, name, description, provider_id, model, system_prompt, agent_type,
             tools_json, permissions_json, temperature, max_tokens, enabled,
             created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                agent_id,
                data["name"],
                data.get("description", ""),
                data.get("provider_id"),
                data.get("model", ""),
                data.get("system_prompt", ""),
                data.get("agent_type", "general"),
                _json(data.get("tools", ["chat", "project_read", "file_search"])),
                _json(
                    data.get(
                        "permissions",
                        {
                            "project_read": True,
                            "run_tests": False,
                            "install_deps": False,
                            "write_files": False,
                        },
                    )
                ),
                data.get("temperature"),
                data.get("max_tokens"),
                int(bool(data.get("enabled", True))),
                stamp,
                stamp,
            ),
        )
        return self.get_agent(agent_id)  # type: ignore[return-value]

    def update_agent(self, agent_id: str, data: dict[str, Any]) -> dict[str, Any] | None:
        values: dict[str, Any] = {}
        for key in ("name", "description", "provider_id", "model", "system_prompt", "agent_type"):
            if key in data and data[key] is not None:
                values[key] = data[key]
        if "tools" in data and data["tools"] is not None:
            values["tools_json"] = _json(data["tools"])
        if "permissions" in data and data["permissions"] is not None:
            values["permissions_json"] = _json(data["permissions"])
        if "temperature" in data:
            values["temperature"] = data["temperature"]
        if "max_tokens" in data:
            values["max_tokens"] = data["max_tokens"]
        if "enabled" in data and data["enabled"] is not None:
            values["enabled"] = int(bool(data["enabled"]))
        values["updated_at"] = now_iso()
        self.update_row("agents", agent_id, values)
        return self.get_agent(agent_id)

    def delete_agent(self, agent_id: str) -> None:
        self.execute("DELETE FROM agents WHERE id = ?", (agent_id,))

    # -- projects --------------------------------------------------------

    def _project(self, row: dict[str, Any]) -> dict[str, Any]:
        row["index"] = _load(row.pop("index_json", "{}"), {})
        row["language_stats"] = _load(row.pop("language_stats_json", "{}"), {})
        return row

    def list_projects(self) -> list[dict[str, Any]]:
        return [self._project(row) for row in self.query("SELECT * FROM projects ORDER BY updated_at DESC")]

    def get_project(self, project_id: str) -> dict[str, Any] | None:
        row = self.query_one("SELECT * FROM projects WHERE id = ?", (project_id,))
        return self._project(row) if row else None

    def find_project_by_path(self, root_path: str) -> dict[str, Any] | None:
        row = self.query_one("SELECT * FROM projects WHERE root_path = ?", (root_path,))
        return self._project(row) if row else None

    def create_project(self, data: dict[str, Any]) -> dict[str, Any]:
        project_id = data.get("id") or new_id("project-")
        stamp = now_iso()
        self.execute(
            """INSERT INTO projects
            (id, name, root_path, summary, index_json, language_stats_json,
             file_count, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                project_id,
                data["name"],
                data["root_path"],
                data.get("summary", ""),
                _json(data.get("index", {})),
                _json(data.get("language_stats", {})),
                int(data.get("file_count", 0)),
                stamp,
                stamp,
            ),
        )
        return self.get_project(project_id)  # type: ignore[return-value]

    def update_project(self, project_id: str, data: dict[str, Any]) -> dict[str, Any] | None:
        values: dict[str, Any] = {}
        for key in ("name", "root_path", "summary"):
            if key in data and data[key] is not None:
                values[key] = data[key]
        if "index" in data and data["index"] is not None:
            values["index_json"] = _json(data["index"])
        if "language_stats" in data and data["language_stats"] is not None:
            values["language_stats_json"] = _json(data["language_stats"])
        if "file_count" in data and data["file_count"] is not None:
            values["file_count"] = int(data["file_count"])
        values["updated_at"] = now_iso()
        self.update_row("projects", project_id, values)
        return self.get_project(project_id)

    def delete_project(self, project_id: str) -> None:
        self.execute("DELETE FROM projects WHERE id = ?", (project_id,))

    # -- conversations ---------------------------------------------------

    def _conversation(self, row: dict[str, Any]) -> dict[str, Any]:
        row["pinned"] = bool(row["pinned"])
        return row

    def list_conversations(self, query: str | None = None) -> list[dict[str, Any]]:
        sql = """
            SELECT c.*,
                   (SELECT COUNT(*) FROM messages m WHERE m.conversation_id = c.id) AS message_count
            FROM conversations c
        """
        params: list[Any] = []
        if query:
            sql += """
                WHERE c.title LIKE ?
                   OR EXISTS (
                       SELECT 1 FROM messages m
                       WHERE m.conversation_id = c.id AND m.content LIKE ?
                   )
            """
            like = f"%{query}%"
            params.extend([like, like])
        sql += " ORDER BY c.pinned DESC, c.updated_at DESC"
        return [self._conversation(row) for row in self.query(sql, params)]

    def get_conversation(self, conversation_id: str) -> dict[str, Any] | None:
        row = self.query_one(
            """SELECT c.*,
                      (SELECT COUNT(*) FROM messages m WHERE m.conversation_id = c.id) AS message_count
               FROM conversations c WHERE c.id = ?""",
            (conversation_id,),
        )
        return self._conversation(row) if row else None

    def create_conversation(
        self, title: str = "New chat", agent_id: str | None = None, project_id: str | None = None
    ) -> dict[str, Any]:
        conversation_id = new_id("conv-")
        stamp = now_iso()
        self.execute(
            """INSERT INTO conversations
            (id, title, agent_id, project_id, pinned, created_at, updated_at)
            VALUES (?, ?, ?, ?, 0, ?, ?)""",
            (conversation_id, title, agent_id, project_id, stamp, stamp),
        )
        return self.get_conversation(conversation_id)  # type: ignore[return-value]

    def update_conversation(self, conversation_id: str, data: dict[str, Any]) -> dict[str, Any] | None:
        values: dict[str, Any] = {}
        for key in ("title", "agent_id", "project_id", "model_override"):
            if key in data:
                values[key] = data[key]
        if "pinned" in data and data["pinned"] is not None:
            values["pinned"] = int(bool(data["pinned"]))
        values["updated_at"] = now_iso()
        self.update_row("conversations", conversation_id, values)
        return self.get_conversation(conversation_id)

    def touch_conversation(self, conversation_id: str) -> None:
        self.execute(
            "UPDATE conversations SET updated_at = ? WHERE id = ?",
            (now_iso(), conversation_id),
        )

    def delete_conversation(self, conversation_id: str) -> None:
        self.execute("DELETE FROM conversations WHERE id = ?", (conversation_id,))

    # -- messages --------------------------------------------------------

    def _message(self, row: dict[str, Any]) -> dict[str, Any]:
        row["meta"] = _load(row.pop("meta_json", "{}"), {})
        row["attachments"] = _load(row.pop("attachments_json", "[]"), [])
        return row

    def list_messages(self, conversation_id: str) -> list[dict[str, Any]]:
        rows = self.query(
            "SELECT * FROM messages WHERE conversation_id = ? ORDER BY seq",
            (conversation_id,),
        )
        return [self._message(row) for row in rows]

    def get_message(self, message_id: str) -> dict[str, Any] | None:
        row = self.query_one("SELECT * FROM messages WHERE id = ?", (message_id,))
        return self._message(row) if row else None

    def add_message(
        self,
        conversation_id: str,
        role: str,
        content: str,
        meta: dict[str, Any] | None = None,
        attachments: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        message_id = new_id("msg-")
        stamp = now_iso()
        self.execute(
            """INSERT INTO messages
            (id, conversation_id, role, content, meta_json, attachments_json, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (
                message_id,
                conversation_id,
                role,
                content,
                _json(meta or {}),
                _json(attachments or []),
                stamp,
            ),
        )
        self.touch_conversation(conversation_id)
        return self.get_message(message_id)  # type: ignore[return-value]

    def update_message(
        self,
        message_id: str,
        content: str | None = None,
        meta: dict[str, Any] | None = None,
    ) -> dict[str, Any] | None:
        values: dict[str, Any] = {}
        if content is not None:
            values["content"] = content
        if meta is not None:
            values["meta_json"] = _json(meta)
        self.update_row("messages", message_id, values)
        return self.get_message(message_id)

    def delete_message(self, message_id: str) -> None:
        self.execute("DELETE FROM messages WHERE id = ?", (message_id,))

    def delete_messages_after(self, conversation_id: str, seq: int) -> int:
        with self._lock, closing(self.connect()) as connection:
            with connection:
                cursor = connection.execute(
                    "DELETE FROM messages WHERE conversation_id = ? AND seq > ?",
                    (conversation_id, seq),
                )
                return cursor.rowcount

    def clear_conversation(self, conversation_id: str) -> None:
        self.execute("DELETE FROM messages WHERE conversation_id = ?", (conversation_id,))

    # -- reviews ---------------------------------------------------------

    def create_review(
        self,
        project_id: str,
        report: dict[str, Any],
        conversation_id: str | None = None,
        agent_id: str | None = None,
    ) -> dict[str, Any]:
        review_id = new_id("review-")
        self.execute(
            """INSERT INTO reviews
            (id, project_id, conversation_id, agent_id, report_json, created_at)
            VALUES (?, ?, ?, ?, ?, ?)""",
            (review_id, project_id, conversation_id, agent_id, _json(report), now_iso()),
        )
        return self.get_review(review_id)  # type: ignore[return-value]

    def get_review(self, review_id: str) -> dict[str, Any] | None:
        row = self.query_one("SELECT * FROM reviews WHERE id = ?", (review_id,))
        if row:
            row["report"] = _load(row.pop("report_json", "{}"), {})
        return row

    def list_reviews(self, project_id: str) -> list[dict[str, Any]]:
        rows = self.query(
            "SELECT * FROM reviews WHERE project_id = ? ORDER BY created_at DESC",
            (project_id,),
        )
        for row in rows:
            row["report"] = _load(row.pop("report_json", "{}"), {})
        return rows

    # -- test runs -------------------------------------------------------

    def create_test_run(self, project_id: str, command: str) -> dict[str, Any]:
        run_id = new_id("test-")
        self.execute(
            """INSERT INTO test_runs
            (id, project_id, command, status, report_json, output, created_at)
            VALUES (?, ?, ?, 'running', '{}', '', ?)""",
            (run_id, project_id, command, now_iso()),
        )
        return self.get_test_run(run_id)  # type: ignore[return-value]

    def update_test_run(
        self,
        run_id: str,
        status: str | None = None,
        report: dict[str, Any] | None = None,
        output: str | None = None,
        finished: bool = False,
    ) -> dict[str, Any] | None:
        values: dict[str, Any] = {}
        if status is not None:
            values["status"] = status
        if report is not None:
            values["report_json"] = _json(report)
        if output is not None:
            values["output"] = output
        if finished:
            values["finished_at"] = now_iso()
        self.update_row("test_runs", run_id, values)
        return self.get_test_run(run_id)

    def get_test_run(self, run_id: str) -> dict[str, Any] | None:
        row = self.query_one("SELECT * FROM test_runs WHERE id = ?", (run_id,))
        if row:
            row["report"] = _load(row.pop("report_json", "{}"), {})
        return row

    def list_test_runs(self, project_id: str) -> list[dict[str, Any]]:
        rows = self.query(
            "SELECT * FROM test_runs WHERE project_id = ? ORDER BY created_at DESC",
            (project_id,),
        )
        for row in rows:
            row["report"] = _load(row.pop("report_json", "{}"), {})
        return rows

    # -- MCP audit and approvals -----------------------------------------

    def record_mcp_audit(
        self,
        tool: str,
        args: dict[str, Any] | None = None,
        status: str = "ok",
        message: str = "",
        duration_ms: int = 0,
        client: str = "",
        project_id: str | None = None,
    ) -> dict[str, Any]:
        stamp = now_iso()
        self.execute(
            """INSERT INTO mcp_audit
            (created_at, tool, project_id, args_json, status, message, duration_ms, client)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                stamp,
                str(tool)[:100],
                (str(project_id)[:100] if project_id else None),
                _json(args or {}),
                str(status)[:60],
                str(message or "")[:1000],
                max(0, int(duration_ms)),
                str(client or "")[:200],
            ),
        )
        row = self.query_one(
            "SELECT * FROM mcp_audit ORDER BY id DESC LIMIT 1"
        ) or {}
        if row:
            row["args"] = _load(row.pop("args_json", "{}"), {})
        return row

    def list_mcp_audit(self, limit: int = 100) -> list[dict[str, Any]]:
        rows = self.query(
            "SELECT * FROM mcp_audit ORDER BY id DESC LIMIT ?",
            (max(1, min(int(limit), 500)),),
        )
        for row in rows:
            row["args"] = _load(row.pop("args_json", "{}"), {})
        return rows

    def clear_mcp_audit(self) -> None:
        self.execute("DELETE FROM mcp_audit")

    def create_mcp_approval(
        self,
        project_id: str,
        plan_id: str,
        command: str,
        expires_at: str,
    ) -> dict[str, Any]:
        approval_id = new_id("approval-")
        self.execute(
            """INSERT INTO mcp_approvals
            (id, created_at, expires_at, project_id, plan_id, command, status)
            VALUES (?, ?, ?, ?, ?, ?, 'pending')""",
            (
                approval_id,
                now_iso(),
                expires_at,
                project_id,
                plan_id,
                command,
            ),
        )
        return self.get_mcp_approval(approval_id)  # type: ignore[return-value]

    def get_mcp_approval(self, approval_id: str) -> dict[str, Any] | None:
        return self.query_one(
            "SELECT * FROM mcp_approvals WHERE id = ?", (approval_id,)
        )

    def list_mcp_approvals(
        self, status: str | None = None, limit: int = 100
    ) -> list[dict[str, Any]]:
        self.expire_mcp_approvals()
        if status:
            return self.query(
                "SELECT * FROM mcp_approvals WHERE status = ? "
                "ORDER BY created_at DESC LIMIT ?",
                (status, max(1, min(int(limit), 500))),
            )
        return self.query(
            "SELECT * FROM mcp_approvals ORDER BY created_at DESC LIMIT ?",
            (max(1, min(int(limit), 500)),),
        )

    def expire_mcp_approvals(self) -> None:
        self.execute(
            "UPDATE mcp_approvals SET status = 'expired' "
            "WHERE status = 'pending' AND expires_at < ?",
            (now_iso(),),
        )

    def decide_mcp_approval(self, approval_id: str, approved: bool) -> dict[str, Any] | None:
        self.execute(
            "UPDATE mcp_approvals SET status = ?, decided_at = ? "
            "WHERE id = ? AND status = 'pending' AND expires_at >= ?",
            (
                "approved" if approved else "denied",
                now_iso(),
                approval_id,
                now_iso(),
            ),
        )
        return self.get_mcp_approval(approval_id)

    def mark_mcp_approval_used(self, approval_id: str) -> None:
        self.execute(
            "UPDATE mcp_approvals SET status = 'used' "
            "WHERE id = ? AND status = 'approved'",
            (approval_id,),
        )

    def consume_mcp_approval(self, approval_id: str) -> bool:
        """Atomically consume an approved, unexpired approval."""
        with self._lock, closing(self.connect()) as connection:
            with connection:
                cursor = connection.execute(
                    "UPDATE mcp_approvals SET status = 'used' "
                    "WHERE id = ? AND status = 'approved' AND expires_at >= ?",
                    (approval_id, now_iso()),
                )
                return cursor.rowcount > 0

    # -- settings --------------------------------------------------------

    def get_settings(self) -> dict[str, str]:
        rows = self.query("SELECT key, value FROM settings")
        return {row["key"]: row["value"] for row in rows}

    def get_setting(self, key: str, default: str = "") -> str:
        row = self.query_one("SELECT value FROM settings WHERE key = ?", (key,))
        return str(row["value"]) if row else default

    def set_settings(self, values: dict[str, Any]) -> dict[str, str]:
        with self._lock, closing(self.connect()) as connection:
            with connection:
                for key, value in values.items():
                    connection.execute(
                        "INSERT INTO settings (key, value) VALUES (?, ?) "
                        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                        (str(key), str(value)),
                    )
        return self.get_settings()
