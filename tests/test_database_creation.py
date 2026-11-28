from __future__ import annotations

import sqlite3

import pytest

from repopilot.db import (
    REQUIRED_TABLES,
    SCHEMA_VERSION,
    Database,
    DatabaseInitializationError,
    create_database,
)


def test_create_database_seeds_schema(tmp_path):
    path = tmp_path / "nested" / "repopilot.db"

    result = create_database(path)

    assert result["path"] == str(path)
    assert result["backup"] == ""
    assert result["schema_version"] == SCHEMA_VERSION
    assert REQUIRED_TABLES.issubset(set(result["tables"]))
    assert result["providers"] > 0
    assert result["size_bytes"] > 0
    assert path.exists()


def test_create_database_keeps_existing_file_as_backup(tmp_path):
    path = tmp_path / "repopilot.db"
    create_database(path)
    database = Database(path)
    conversation = database.create_conversation("Keep me")
    database.set_settings({"accent": "#14B8A6"})

    result = create_database(path)

    backup = result["backup"]
    assert backup
    assert result["schema_version"] == SCHEMA_VERSION
    fresh = Database(path)
    assert fresh.get_conversation(conversation["id"]) is None
    kept = Database(backup)
    assert kept.get_conversation(conversation["id"]) is not None
    assert kept.get_setting("accent") == "#14B8A6"


def test_create_database_refuses_without_backup_permission(tmp_path):
    path = tmp_path / "repopilot.db"
    create_database(path)

    with pytest.raises(DatabaseInitializationError):
        create_database(path, backup_existing=False)

    with sqlite3.connect(path) as connection:
        count = connection.execute("SELECT COUNT(*) FROM providers").fetchone()[0]
    assert count > 0
