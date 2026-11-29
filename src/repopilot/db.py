"""SQLite persistence.

The database stores configuration, conversations, project indexes, reviews and
test reports. It never stores API keys. Every write goes through a short-lived
connection so the app stays usable while a stream or a test run is active.
"""

from __future__ import annotations

import json
import os
import sqlite3
import threading
import time
import uuid
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Iterator

from .defaults import DEFAULT_PROVIDERS, DEFAULT_SETTINGS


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


class DatabaseInitializationError(RuntimeError):
    """A safe, actionable failure raised before any destructive repair happens."""

    def __init__(
        self,
        path: Path,
        reason: str,
        *,
        detail: str = "",
        suggestion: str = "",
    ) -> None:
        self.path = Path(path)
        self.reason = str(reason)
        self.detail = str(detail)
        self.suggestion = str(suggestion)
        message = f"{reason} (database: {self.path})"
        if detail:
            message += f"\n{detail}"
        if suggestion:
            message += f"\nRecovery: {suggestion}"
        super().__init__(message)


class DatabaseCorruptError(DatabaseInitializationError):
    """The file exists but is not a usable SQLite database."""

    def __init__(self, path: Path, detail: str = "") -> None:
        super().__init__(
            path,
            "The database file is not a valid SQLite database.",
            detail=detail,
            suggestion=(
                "Do not delete the file. Restore it from a backup, or rename it and "
                "let RepoPilot create a fresh database; the old file will be kept."
            ),
        )


class DatabaseIncompatibleError(DatabaseInitializationError):
    """The database is newer than this RepoPilot build understands."""

    def __init__(self, path: Path, version: int) -> None:
        super().__init__(
            path,
            f"The database schema version {version} is newer than this app supports "
            f"({SCHEMA_VERSION}).",
            detail="RepoPilot did not downgrade or modify the file.",
            suggestion="Update RepoPilot, or open the database with a matching version.",
        )


SQLITE_HEADER = b"SQLite format 3\x00"
LOCK_TIMEOUT_SECONDS = 30
_FILE_LOCKS: dict[str, threading.Lock] = {}
_FILE_LOCKS_GUARD = threading.Lock()


def _thread_lock_for(path: Path) -> threading.Lock:
    with _FILE_LOCKS_GUARD:
        return _FILE_LOCKS.setdefault(str(path), threading.Lock())


@contextmanager
def _database_file_lock(path: Path) -> Iterator[None]:
    """Serialize first-open migrations across threads and GUI/MCP processes."""

    lock_path = path.with_name(path.name + ".init.lock")
    with _thread_lock_for(lock_path):
        handle = lock_path.open("a+b")
        deadline = time.monotonic() + LOCK_TIMEOUT_SECONDS
        acquired = False
        try:
            handle.seek(0)
            if handle.read(1) == b"":
                handle.write(b"0")
                handle.flush()
            handle.seek(0)
            while not acquired:
                try:
                    if os.name == "nt":
                        import msvcrt

                        msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                    else:  # pragma: no cover - POSIX branch
                        import fcntl

                        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                    acquired = True
                except OSError:
                    if time.monotonic() >= deadline:
                        raise DatabaseInitializationError(
                            path,
                            "Another process is initializing the database.",
                            suggestion="Wait for the other RepoPilot process to finish, then retry.",
                        ) from None
                    time.sleep(0.05)
            yield
        finally:
            if acquired:
                try:
                    handle.seek(0)
                    if os.name == "nt":
                        import msvcrt

                        msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
                    else:  # pragma: no cover - POSIX branch
                        import fcntl

                        fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
                except OSError:
                    pass
            handle.close()


# Build sessions keep their own configuration so chat conversations are never
# given agent/report/phase settings they do not use.
BUILD_CONFIG_DDL = """
CREATE TABLE IF NOT EXISTS build_configs (
    conversation_id TEXT PRIMARY KEY,
    planner_provider_id TEXT NOT NULL DEFAULT '',
    planner_model TEXT NOT NULL DEFAULT '',
    coding_agent TEXT NOT NULL DEFAULT '',
    project_id TEXT,
    generate_reports INTEGER NOT NULL DEFAULT 0,
    report_frequency TEXT NOT NULL DEFAULT '',
    customize_phases INTEGER NOT NULL DEFAULT 0,
    phase_count INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY (conversation_id) REFERENCES conversations(id) ON DELETE CASCADE,
    FOREIGN KEY (project_id) REFERENCES projects(id) ON DELETE SET NULL
);
"""

# One row per build conversation: the complete plan, phase statuses, execution
# history, file ledger, reports and checkpoint. Kept as JSON so the orchestration
# engine can evolve without a migration for every new field.
BUILD_SESSION_DDL = """
CREATE TABLE IF NOT EXISTS build_sessions (
    conversation_id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'idle',
    current_phase TEXT NOT NULL DEFAULT '',
    state_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY (conversation_id) REFERENCES conversations(id) ON DELETE CASCADE
);
"""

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
    provider_id TEXT,
    project_id TEXT,
    model_override TEXT NOT NULL DEFAULT '',
    mode TEXT NOT NULL DEFAULT 'manual',
    workspace_mode TEXT NOT NULL DEFAULT 'chat',
    pinned INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY (provider_id) REFERENCES providers(id) ON DELETE SET NULL,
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
    provider_id TEXT,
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
SCHEMA += "\n" + BUILD_CONFIG_DDL + BUILD_SESSION_DDL

# Bump when a migration block is added below. Existing databases are upgraded in
# place; new databases get the current schema from SCHEMA above.
SCHEMA_VERSION = 4

REQUIRED_TABLES = {
    "providers",
    "projects",
    "conversations",
    "messages",
    "reviews",
    "test_runs",
    "settings",
    "mcp_audit",
    "mcp_approvals",
    "build_configs",
    "build_sessions",
}
REQUIRED_COLUMNS = {
    "providers": {"id", "name", "kind", "config_json", "enabled"},
    "projects": {"id", "name", "root_path", "index_json"},
    "conversations": {
        "id",
        "title",
        "provider_id",
        "project_id",
        "model_override",
        "mode",
        "workspace_mode",
        "created_at",
        "updated_at",
    },
    "build_configs": {
        "conversation_id",
        "planner_provider_id",
        "planner_model",
        "coding_agent",
        "generate_reports",
        "customize_phases",
    },
    "messages": {"id", "conversation_id", "role", "content", "meta_json"},
    "reviews": {"id", "project_id", "provider_id", "report_json", "created_at"},
    "test_runs": {"id", "project_id", "command", "status", "report_json"},
    "settings": {"key", "value"},
    "mcp_audit": {"id", "tool", "status", "args_json", "created_at"},
    "mcp_approvals": {"id", "project_id", "command", "status", "expires_at"},
    "build_sessions": {"conversation_id", "session_id", "status", "state_json"},
}

CONVERSATIONS_V4_DDL = """
CREATE TABLE conversations_v4_new (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL DEFAULT 'New chat',
    provider_id TEXT,
    project_id TEXT,
    model_override TEXT NOT NULL DEFAULT '',
    mode TEXT NOT NULL DEFAULT 'manual',
    pinned INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY (provider_id) REFERENCES providers(id) ON DELETE SET NULL,
    FOREIGN KEY (project_id) REFERENCES projects(id) ON DELETE SET NULL
)
"""
REVIEWS_V4_DDL = """
CREATE TABLE reviews_v4_new (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL,
    conversation_id TEXT,
    provider_id TEXT,
    report_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    FOREIGN KEY (project_id) REFERENCES projects(id) ON DELETE CASCADE
)
"""


def _columns(connection: sqlite3.Connection, table: str) -> set[str]:
    return {str(row[1]) for row in connection.execute(f"PRAGMA table_info({table})")}


def _tables(connection: sqlite3.Connection) -> set[str]:
    return {
        str(row[0])
        for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
        )
    }


def _user_version(connection: sqlite3.Connection) -> int:
    return int(connection.execute("PRAGMA user_version").fetchone()[0] or 0)


def _execute_script(connection: sqlite3.Connection, script: str) -> None:
    """Execute a schema script inside an existing explicit transaction."""

    statement = ""
    for line in script.splitlines(keepends=True):
        statement += line
        if sqlite3.complete_statement(statement):
            if statement.strip():
                connection.execute(statement)
            statement = ""
    if statement.strip():
        connection.execute(statement)


def _add_columns(
    connection: sqlite3.Connection, table: str, definitions: dict[str, str]
) -> None:
    existing = _columns(connection, table)
    for name, definition in definitions.items():
        if name not in existing:
            connection.execute(f"ALTER TABLE {table} ADD COLUMN {name} {definition}")


def _recover_interrupted(connection: sqlite3.Connection) -> None:
    """Restore data left in a half-finished v4 table rebuild."""

    for temporary, target in (
        ("conversations_v4", "conversations"),
        ("reviews_v4", "reviews"),
    ):
        tables = _tables(connection)
        if temporary not in tables:
            continue
        if target not in tables:
            connection.execute(f'ALTER TABLE "{temporary}" RENAME TO "{target}"')
            continue
        temporary_rows = int(
            connection.execute(f'SELECT COUNT(*) FROM "{temporary}"').fetchone()[0]
        )
        target_rows = int(
            connection.execute(f'SELECT COUNT(*) FROM "{target}"').fetchone()[0]
        )
        if temporary_rows and not target_rows:
            shared = sorted(_columns(connection, temporary) & _columns(connection, target))
            if not shared:
                continue
            names = ", ".join(f'"{name}"' for name in shared)
            connection.execute(
                f'INSERT INTO "{target}" ({names}) SELECT {names} FROM "{temporary}"'
            )
        if temporary_rows and target_rows:
            # Keep the orphan table for manual review; never silently discard data.
            continue
        connection.execute(f'DROP TABLE IF EXISTS "{temporary}"')


def _rebuild_table(
    connection: sqlite3.Connection,
    *,
    table: str,
    ddl: str,
    copy_sql: str,
) -> None:
    """Replace a legacy table transactionally, preserving every selected row."""

    temporary = f"{table}_v4_new"
    connection.execute(f'DROP TABLE IF EXISTS "{temporary}"')
    connection.execute(ddl)
    connection.execute(copy_sql)
    connection.execute(f'DROP TABLE "{table}"')
    connection.execute(f'ALTER TABLE "{temporary}" RENAME TO "{table}"')


def _migrate(connection: sqlite3.Connection, version: int) -> None:
    """Upgrade legacy databases in place, preserving provider/model history.

    Migration is column-driven rather than version-driven: a database that claims
    version 4 but still has legacy columns is still repaired. The caller holds an
    exclusive database lock and an open transaction, so an interruption rolls
    the whole upgrade back.
    """

    tables = _tables(connection)
    if "conversations" in tables:
        _add_columns(
            connection,
            "conversations",
            {
                "model_override": "TEXT NOT NULL DEFAULT ''",
                "provider_id": "TEXT",
                "project_id": "TEXT",
                "mode": "TEXT NOT NULL DEFAULT 'manual'",
                "pinned": "INTEGER NOT NULL DEFAULT 0",
                "title": "TEXT NOT NULL DEFAULT 'New chat'",
                "created_at": "TEXT NOT NULL DEFAULT ''",
                "updated_at": "TEXT NOT NULL DEFAULT ''",
            },
        )
    if "reviews" in tables:
        _add_columns(
            connection,
            "reviews",
            {
                "provider_id": "TEXT",
                "conversation_id": "TEXT",
                "project_id": "TEXT NOT NULL DEFAULT ''",
                "report_json": "TEXT NOT NULL DEFAULT '{}'",
                "created_at": "TEXT NOT NULL DEFAULT ''",
            },
        )

    tables = _tables(connection)
    conv_columns = _columns(connection, "conversations") if "conversations" in tables else set()
    review_columns = _columns(connection, "reviews") if "reviews" in tables else set()

    # Resolve legacy agent references into plain provider/model values.
    if "agents" in tables and "agent_id" in conv_columns:
        agents = {
            str(row["id"]): (row["provider_id"], row["model"])
            for row in connection.execute("SELECT id, provider_id, model FROM agents")
        }
        for row in connection.execute(
            "SELECT id, agent_id, model_override FROM conversations"
        ).fetchall():
            provider_id, model = agents.get(str(row["agent_id"]), (None, ""))
            override = str(row["model_override"] or "")
            if not override and model:
                override = str(model)
            connection.execute(
                "UPDATE conversations SET provider_id = ?, model_override = ? WHERE id = ?",
                (provider_id, override, row["id"]),
            )
    if "agents" in tables and "agent_id" in review_columns:
        agents = {
            str(row["id"]): row["provider_id"]
            for row in connection.execute("SELECT id, provider_id FROM agents")
        }
        for row in connection.execute("SELECT id, agent_id FROM reviews").fetchall():
            connection.execute(
                "UPDATE reviews SET provider_id = ? WHERE id = ?",
                (agents.get(str(row["agent_id"])), row["id"]),
            )

    if "settings" in tables:
        default_agent = connection.execute(
            "SELECT value FROM settings WHERE key = 'default_agent_id'"
        ).fetchone()
        if default_agent:
            agent_id = str(default_agent[0] or "")
            if "agents" in tables and agent_id:
                row = connection.execute(
                    "SELECT provider_id, model FROM agents WHERE id = ?", (agent_id,)
                ).fetchone()
                if row:
                    connection.execute(
                        "INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)",
                        ("selected_provider_id", str(row[0] or "")),
                    )
                    connection.execute(
                        "INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)",
                        ("selected_model", str(row[1] or "")),
                    )
            connection.execute("DELETE FROM settings WHERE key = 'default_agent_id'")

    if "agent_id" in conv_columns:
        _rebuild_table(
            connection,
            table="conversations",
            ddl=CONVERSATIONS_V4_DDL,
            copy_sql="""
                INSERT INTO conversations_v4_new
                    (id, title, provider_id, project_id, model_override, mode,
                     pinned, created_at, updated_at)
                SELECT id, title, provider_id, project_id,
                       COALESCE(model_override, ''), COALESCE(mode, 'manual'),
                       pinned, created_at, updated_at FROM conversations
            """,
        )
    if "agent_id" in review_columns:
        _rebuild_table(
            connection,
            table="reviews",
            ddl=REVIEWS_V4_DDL,
            copy_sql="""
                INSERT INTO reviews_v4_new
                    (id, project_id, conversation_id, provider_id, report_json, created_at)
                SELECT id, project_id, conversation_id, provider_id, report_json, created_at
                FROM reviews
            """,
        )

    tables = _tables(connection)
    if "agents" in tables:
        connection.execute("DROP TABLE IF EXISTS agents")

    # Chat and build sessions live side by side. Existing conversations are
    # chat sessions; adding the column here keeps every legacy row intact.
    if "conversations" in _tables(connection):
        _add_columns(
            connection,
            "conversations",
            {"workspace_mode": "TEXT NOT NULL DEFAULT 'chat'"},
        )
    _execute_script(connection, BUILD_CONFIG_DDL)
    _execute_script(connection, BUILD_SESSION_DDL)

    if version < SCHEMA_VERSION:
        connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")


def _validate_schema(connection: sqlite3.Connection) -> tuple[set[str], dict[str, set[str]]]:
    tables = _tables(connection)
    missing_tables = REQUIRED_TABLES - tables
    missing_columns: dict[str, set[str]] = {}
    for table in sorted(REQUIRED_TABLES & tables):
        missing = REQUIRED_COLUMNS.get(table, set()) - _columns(connection, table)
        if missing:
            missing_columns[table] = missing
    return missing_tables, missing_columns


def _check_header(path: Path) -> None:
    if not path.exists() or path.stat().st_size == 0:
        return
    with path.open("rb") as handle:
        header = handle.read(len(SQLITE_HEADER))
    if header != SQLITE_HEADER:
        raise DatabaseCorruptError(
            path, f"Expected SQLite header {SQLITE_HEADER!r}, found {header!r}."
        )


def create_database(path: str | Path, *, backup_existing: bool = True) -> dict[str, Any]:
    """Create a fresh RepoPilot database at ``path`` and seed it.

    An existing database is never deleted: it is renamed to
    ``<name>-backup-<timestamp>.db`` (together with its WAL files) before the new
    one is written, and the backup path is returned. Pass
    ``backup_existing=False`` to refuse instead of replacing a database.
    """

    target = Path(path).expanduser()
    target.parent.mkdir(parents=True, exist_ok=True)
    _check_header(target)
    backup: Path | None = None
    if target.exists() and target.stat().st_size > 0:
        if not backup_existing:
            raise DatabaseInitializationError(
                target,
                "A database already exists at this path.",
                suggestion="Choose another path, or let RepoPilot back it up first.",
            )
        backup = _backup_path(target)
        target.replace(backup)
        for suffix in ("-wal", "-shm"):
            sidecar = Path(str(target) + suffix)
            if sidecar.exists():
                sidecar.replace(Path(str(backup) + suffix))

    database = Database(target)
    with closing(database.connect()) as connection:
        tables = _tables(connection)
        version = _user_version(connection)
        providers = int(connection.execute("SELECT COUNT(*) FROM providers").fetchone()[0])
    return {
        "path": str(target),
        "backup": str(backup) if backup else "",
        "schema_version": version,
        "tables": sorted(tables),
        "providers": providers,
        "size_bytes": int(target.stat().st_size),
    }


def _backup_path(path: Path) -> Path:
    """Return a backup file name that does not collide with an existing file."""

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    candidate = path.with_name(f"{path.stem}-backup-{stamp}{path.suffix}")
    counter = 1
    while candidate.exists():
        candidate = path.with_name(
            f"{path.stem}-backup-{stamp}-{counter}{path.suffix}"
        )
        counter += 1
    return candidate


class Database:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._settings_cache: dict[str, str] = {}
        self.init()

    def connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path, timeout=30)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA busy_timeout = 30000")
        return connection

    def init(self) -> None:
        with self._lock, _database_file_lock(self.path):
            _check_header(self.path)
            existed_with_data = self.path.exists() and self.path.stat().st_size > 0
            with closing(self.connect()) as connection:
                try:
                    version = _user_version(connection)
                    if version > SCHEMA_VERSION:
                        raise DatabaseIncompatibleError(self.path, version)
                    if existed_with_data and version == 0:
                        tables = _tables(connection)
                        if not (REQUIRED_TABLES & tables):
                            raise DatabaseInitializationError(
                                self.path,
                                "This SQLite file is not a RepoPilot database.",
                                detail="No RepoPilot tables were found and its schema version is 0.",
                                suggestion=(
                                    "Point RepoPilot at its own database, or restore the correct "
                                    "file. RepoPilot did not modify this one."
                                ),
                            )
                    connection.execute("PRAGMA journal_mode = WAL")

                    # Rebuilding parent tables must not cascade-delete messages.
                    connection.execute("PRAGMA foreign_keys = OFF")
                    connection.execute("BEGIN IMMEDIATE")
                    _recover_interrupted(connection)
                    _execute_script(connection, SCHEMA)
                    _migrate(connection, version)
                    missing_tables, missing_columns = _validate_schema(connection)
                    if missing_tables or missing_columns:
                        raise DatabaseInitializationError(
                            self.path,
                            "The database schema is incomplete.",
                            detail=(
                                f"Missing tables: {sorted(missing_tables)}; "
                                f"missing columns: {missing_columns}"
                            ),
                            suggestion=(
                                "Restore the database from a backup. RepoPilot left the file "
                                "unchanged rather than resetting your data."
                            ),
                        )
                    self._seed(connection)
                    connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
                    connection.commit()
                except sqlite3.DatabaseError as exc:
                    connection.rollback()
                    raise DatabaseCorruptError(self.path, str(exc)) from None
                except Exception:
                    connection.rollback()
                    raise
                finally:
                    connection.execute("PRAGMA foreign_keys = ON")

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
        for key, value in DEFAULT_SETTINGS.items():
            connection.execute(
                "INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)",
                (key, value),
            )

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

    # -- models ----------------------------------------------------------

    def selected_model(self) -> tuple[str, str]:
        """Return the one active provider id and model, or empty strings."""

        provider_id = str(self.get_setting("selected_provider_id", "") or "")
        model = str(self.get_setting("selected_model", "") or "")
        if provider_id:
            provider = self.get_provider(provider_id)
            if not provider or not provider.get("enabled"):
                return "", ""
            if not model:
                model = str((provider.get("config") or {}).get("default_model") or "")
        return provider_id, model

    def set_selected_model(self, provider_id: str, model: str) -> None:
        self.set_settings(
            {
                "selected_provider_id": str(provider_id or ""),
                "selected_model": str(model or ""),
            }
        )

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
        self,
        title: str = "New chat",
        provider_id: str | None = None,
        project_id: str | None = None,
        mode: str = "manual",
        workspace_mode: str = "chat",
    ) -> dict[str, Any]:
        conversation_id = new_id("conv-")
        stamp = now_iso()
        self.execute(
            """INSERT INTO conversations
            (id, title, provider_id, project_id, mode, workspace_mode, pinned, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, 0, ?, ?)""",
            (
                conversation_id,
                title,
                provider_id,
                project_id,
                mode,
                workspace_mode if workspace_mode in {"chat", "build"} else "chat",
                stamp,
                stamp,
            ),
        )
        return self.get_conversation(conversation_id)  # type: ignore[return-value]

    def update_conversation(self, conversation_id: str, data: dict[str, Any]) -> dict[str, Any] | None:
        values: dict[str, Any] = {}
        for key in ("title", "provider_id", "project_id", "model_override", "mode", "workspace_mode"):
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

    # -- build session configuration ------------------------------------

    def get_build_config(self, conversation_id: str) -> dict[str, Any] | None:
        row = self.query_one(
            "SELECT * FROM build_configs WHERE conversation_id = ?", (conversation_id,)
        )
        if not row:
            return None
        row["generate_reports"] = bool(row["generate_reports"])
        row["customize_phases"] = bool(row["customize_phases"])
        return row

    def save_build_config(self, conversation_id: str, config: dict[str, Any]) -> dict[str, Any]:
        """Insert or replace the configuration belonging to one build session."""

        stamp = now_iso()
        self.execute(
            """INSERT INTO build_configs (
                conversation_id, planner_provider_id, planner_model, coding_agent,
                project_id, generate_reports, report_frequency, customize_phases,
                phase_count, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(conversation_id) DO UPDATE SET
                planner_provider_id = excluded.planner_provider_id,
                planner_model = excluded.planner_model,
                coding_agent = excluded.coding_agent,
                project_id = excluded.project_id,
                generate_reports = excluded.generate_reports,
                report_frequency = excluded.report_frequency,
                customize_phases = excluded.customize_phases,
                phase_count = excluded.phase_count,
                updated_at = excluded.updated_at""",
            (
                conversation_id,
                str(config.get("planner_provider_id") or ""),
                str(config.get("planner_model") or ""),
                str(config.get("coding_agent") or ""),
                config.get("project_id") or None,
                int(bool(config.get("generate_reports"))),
                str(config.get("report_frequency") or ""),
                int(bool(config.get("customize_phases"))),
                int(config.get("phase_count") or 0),
                stamp,
                stamp,
            ),
        )
        return self.get_build_config(conversation_id)  # type: ignore[return-value]

    # -- build sessions --------------------------------------------------

    def get_build_session(self, conversation_id: str) -> dict[str, Any] | None:
        """Return the persisted orchestration state for one build conversation."""

        row = self.query_one(
            "SELECT * FROM build_sessions WHERE conversation_id = ?", (conversation_id,)
        )
        if not row:
            return None
        state = _load(row.pop("state_json", "{}"), {})
        if not isinstance(state, dict):
            state = {}
        state.setdefault("session_id", row.get("session_id") or "")
        state.setdefault("status", row.get("status") or "idle")
        state.setdefault("conversation_id", conversation_id)
        row["state"] = state
        return row

    def save_build_session(self, conversation_id: str, state: dict[str, Any]) -> dict[str, Any]:
        """Insert or replace a build session, keeping its checkpoint current."""

        stamp = now_iso()
        payload = dict(state or {})
        payload["conversation_id"] = conversation_id
        self.execute(
            """INSERT INTO build_sessions
            (conversation_id, session_id, status, current_phase, state_json,
             created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(conversation_id) DO UPDATE SET
                session_id = excluded.session_id,
                status = excluded.status,
                current_phase = excluded.current_phase,
                state_json = excluded.state_json,
                updated_at = excluded.updated_at""",
            (
                conversation_id,
                str(payload.get("session_id") or ""),
                str(payload.get("status") or "idle"),
                str(payload.get("current_phase") or ""),
                _json(payload),
                str(payload.get("created_at") or stamp),
                stamp,
            ),
        )
        return self.get_build_session(conversation_id)  # type: ignore[return-value]

    def delete_build_session(self, conversation_id: str) -> None:
        self.execute("DELETE FROM build_sessions WHERE conversation_id = ?", (conversation_id,))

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
        provider_id: str | None = None,
    ) -> dict[str, Any]:
        review_id = new_id("review-")
        self.execute(
            """INSERT INTO reviews
            (id, project_id, conversation_id, provider_id, report_json, created_at)
            VALUES (?, ?, ?, ?, ?, ?)""",
            (review_id, project_id, conversation_id, provider_id, _json(report), now_iso()),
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
        with self._lock:
            if key in self._settings_cache:
                return self._settings_cache[key]
        row = self.query_one("SELECT value FROM settings WHERE key = ?", (key,))
        value = str(row["value"]) if row else default
        with self._lock:
            self._settings_cache[key] = value
        return value

    def set_settings(self, values: dict[str, Any]) -> dict[str, str]:
        with self._lock, closing(self.connect()) as connection:
            with connection:
                for key, value in values.items():
                    connection.execute(
                        "INSERT INTO settings (key, value) VALUES (?, ?) "
                        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                        (str(key), str(value)),
                    )
        # Update the in-memory cache so this instance reads its own writes
        # even under concurrent access from other instances.
        with self._lock:
            for key, value in values.items():
                self._settings_cache[str(key)] = str(value)
        return self.get_settings()
