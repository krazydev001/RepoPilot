from __future__ import annotations

import sqlite3

from repopilot.db import Database


def test_migration_adds_model_override_to_existing_database(tmp_path):
    path = tmp_path / "legacy.db"
    connection = sqlite3.connect(path)
    connection.executescript(
        """
        CREATE TABLE conversations (
            id TEXT PRIMARY KEY,
            title TEXT NOT NULL DEFAULT 'New chat',
            agent_id TEXT,
            project_id TEXT,
            pinned INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        """
    )
    connection.commit()
    connection.close()

    db = Database(path)
    columns = {row["name"] for row in db.query("PRAGMA table_info(conversations)")}
    assert "model_override" in columns
    assert db.query_one("PRAGMA user_version")["user_version"] == 3
    tables = {row["name"] for row in db.query("SELECT name FROM sqlite_master WHERE type = 'table'")}
    assert {"mcp_audit", "mcp_approvals"} <= tables

    conversation = db.create_conversation("Migrated")
    db.update_conversation(conversation["id"], {"model_override": "model-x"})
    assert db.get_conversation(conversation["id"])["model_override"] == "model-x"
