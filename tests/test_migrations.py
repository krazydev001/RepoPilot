from __future__ import annotations

import sqlite3

from repopilot.db import Database


def test_migration_removes_agents_and_preserves_provider_model(tmp_path):
    path = tmp_path / "legacy.db"
    connection = sqlite3.connect(path)
    connection.executescript(
        """
        PRAGMA user_version = 3;
        CREATE TABLE providers (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            kind TEXT NOT NULL DEFAULT 'custom',
            base_url TEXT NOT NULL DEFAULT '',
            enabled INTEGER NOT NULL DEFAULT 0,
            config_json TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL DEFAULT '2024-01-01',
            updated_at TEXT NOT NULL DEFAULT '2024-01-01'
        );
        CREATE TABLE agents (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            provider_id TEXT,
            model TEXT
        );
        CREATE TABLE settings (
            key TEXT PRIMARY KEY,
            value TEXT
        );
        CREATE TABLE conversations (
            id TEXT PRIMARY KEY,
            title TEXT NOT NULL DEFAULT 'New chat',
            agent_id TEXT,
            project_id TEXT,
            pinned INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        INSERT INTO providers (id, name, enabled)
            VALUES ('legacy-provider', 'Legacy Provider', 1);
        INSERT INTO agents (id, name, provider_id, model)
            VALUES ('legacy-agent', 'Legacy Agent', 'legacy-provider', 'legacy-model');
        INSERT INTO settings (key, value) VALUES ('default_agent_id', 'legacy-agent');
        INSERT INTO conversations (id, title, agent_id, created_at, updated_at)
            VALUES ('legacy-conv', 'Legacy chat', 'legacy-agent', '2024-01-01', '2024-01-01');
        """
    )
    connection.commit()
    connection.close()

    db = Database(path)
    columns = {row["name"] for row in db.query("PRAGMA table_info(conversations)")}
    assert "model_override" in columns
    assert "provider_id" in columns
    assert "agent_id" not in columns
    assert db.query_one("PRAGMA user_version")["user_version"] == 4

    conversation = db.get_conversation("legacy-conv")
    assert conversation["provider_id"] == "legacy-provider"
    assert conversation["model_override"] == "legacy-model"
    assert db.selected_model() == ("legacy-provider", "legacy-model")

    tables = {row["name"] for row in db.query("SELECT name FROM sqlite_master WHERE type = 'table'")}
    assert "agents" not in tables
    assert {"mcp_audit", "mcp_approvals"} <= tables

    created = db.create_conversation("Migrated")
    db.update_conversation(created["id"], {"model_override": "model-x"})
    assert db.get_conversation(created["id"])["model_override"] == "model-x"
