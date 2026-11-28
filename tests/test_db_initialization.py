from __future__ import annotations

import sqlite3
from concurrent.futures import ThreadPoolExecutor

import pytest

from repopilot.db import (
    Database,
    DatabaseCorruptError,
    DatabaseIncompatibleError,
    DatabaseInitializationError,
)


def test_fresh_database_is_initialized_and_reopening_preserves_data(tmp_path):
    path = tmp_path / "fresh" / "repopilot.db"
    db = Database(path)
    db.set_settings({"mcp_http_port": "9123", "custom_setting": "kept"})

    reopened = Database(path)

    assert reopened.get_setting("mcp_http_port") == "9123"
    assert reopened.get_setting("custom_setting") == "kept"
    assert reopened.query_one("PRAGMA user_version")["user_version"] == 4


def test_version_four_with_legacy_columns_is_repaired_without_data_loss(tmp_path):
    path = tmp_path / "legacy-v4.db"
    connection = sqlite3.connect(path)
    connection.executescript(
        """
        PRAGMA user_version = 4;
        CREATE TABLE conversations (
            id TEXT PRIMARY KEY,
            title TEXT NOT NULL DEFAULT 'New chat',
            agent_id TEXT,
            project_id TEXT,
            pinned INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        INSERT INTO conversations (id, title, created_at, updated_at)
            VALUES ('legacy', 'Keep me', '2024-01-01', '2024-01-01');
        """
    )
    connection.commit()
    connection.close()

    db = Database(path)

    columns = {row["name"] for row in db.query("PRAGMA table_info(conversations)")}
    assert {"provider_id", "model_override", "mode"} <= columns
    assert "agent_id" not in columns
    assert db.get_conversation("legacy")["title"] == "Keep me"


def test_future_schema_version_is_not_downgraded(tmp_path):
    path = tmp_path / "future.db"
    connection = sqlite3.connect(path)
    connection.execute("PRAGMA user_version = 99")
    connection.commit()
    connection.close()

    with pytest.raises(DatabaseIncompatibleError) as exc:
        Database(path)

    assert "99" in str(exc.value)
    connection = sqlite3.connect(path)
    assert connection.execute("PRAGMA user_version").fetchone()[0] == 99
    connection.close()


def test_interrupted_v4_rebuild_recovers_rows(tmp_path):
    path = tmp_path / "interrupted.db"
    connection = sqlite3.connect(path)
    connection.executescript(
        """
        PRAGMA user_version = 4;
        CREATE TABLE conversations (
            id TEXT PRIMARY KEY,
            title TEXT NOT NULL DEFAULT 'New chat',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE TABLE conversations_v4 (
            id TEXT PRIMARY KEY,
            title TEXT NOT NULL DEFAULT 'New chat',
            provider_id TEXT,
            project_id TEXT,
            model_override TEXT NOT NULL DEFAULT '',
            mode TEXT NOT NULL DEFAULT 'manual',
            pinned INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        INSERT INTO conversations_v4 (id, title, created_at, updated_at)
            VALUES ('recovered', 'Recovered chat', '2024-01-01', '2024-01-01');
        """
    )
    connection.commit()
    connection.close()

    db = Database(path)

    assert db.get_conversation("recovered") is not None
    tables = {row["name"] for row in db.query("SELECT name FROM sqlite_master WHERE type = 'table'")}
    assert "conversations_v4" not in tables


def test_corrupt_database_is_reported_without_reset(tmp_path):
    path = tmp_path / "corrupt.db"
    original = b"this is not a sqlite database"
    path.write_bytes(original)

    with pytest.raises(DatabaseCorruptError) as exc:
        Database(path)

    assert str(path) in str(exc.value)
    assert path.read_bytes() == original


def test_empty_file_is_initialized_as_a_fresh_database(tmp_path):
    path = tmp_path / "empty.db"
    path.touch()

    db = Database(path)

    assert db.get_setting("mcp_transport") == "stdio"
    assert db.query_one("PRAGMA user_version")["user_version"] == 4


def test_unrelated_sqlite_file_is_not_modified(tmp_path):
    path = tmp_path / "foreign.db"
    connection = sqlite3.connect(path)
    connection.execute("CREATE TABLE session (id TEXT PRIMARY KEY)")
    connection.execute("INSERT INTO session (id) VALUES ('keep')")
    connection.commit()
    connection.close()
    original = path.read_bytes()

    with pytest.raises(DatabaseInitializationError) as exc:
        Database(path)

    assert "not a RepoPilot database" in str(exc.value)
    assert "did not modify" in str(exc.value)
    assert path.read_bytes() == original


def test_concurrent_initialization_preserves_writes(tmp_path):
    path = tmp_path / "concurrent" / "repopilot.db"

    def open_and_write(value: str) -> str:
        db = Database(path)
        db.set_settings({"concurrent_key": value})
        return db.get_setting("concurrent_key")

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(open_and_write, ["first", "second"]))

    assert sorted(results) == ["first", "second"]
    assert Database(path).get_setting("concurrent_key") == "second"
