from __future__ import annotations

import sqlite3

import pytest

from repopilot.build import (
    BUILD_MODE,
    BuildConfigError,
    BuildService,
    available_agents,
    default_config,
    normalize_build_config,
)
from repopilot.db import Database


def _config(**overrides):
    values = {
        "planner_provider_id": "planner",
        "planner_model": "planner-model",
        "coding_agent": "opencode",
        "generate_reports": False,
        "report_frequency": "",
        "customize_phases": False,
        "phase_count": 0,
    }
    values.update(overrides)
    return values


def test_fresh_database_has_chat_and_build_schema(tmp_path):
    db = Database(tmp_path / "build.db")
    columns = {row["name"] for row in db.query("PRAGMA table_info(conversations)")}
    tables = {row["name"] for row in db.query("SELECT name FROM sqlite_master WHERE type = 'table'")}

    assert "workspace_mode" in columns
    assert "build_configs" in tables

    chat = db.create_conversation("Chat")
    build = db.create_conversation("Build", workspace_mode=BUILD_MODE)
    assert chat["workspace_mode"] == "chat"
    assert build["workspace_mode"] == "build"
    assert db.get_build_config(chat["id"]) is None


def test_build_config_is_saved_updated_and_deleted_with_conversation(tmp_path):
    db = Database(tmp_path / "config.db")
    conversation = db.create_conversation("Build", workspace_mode=BUILD_MODE)

    saved = db.save_build_config(conversation["id"], _config())
    assert saved["coding_agent"] == "opencode"
    assert saved["generate_reports"] is False
    assert saved["phase_count"] == 0

    db.save_build_config(
        conversation["id"],
        _config(generate_reports=True, report_frequency="phase", customize_phases=True, phase_count=8),
    )
    updated = db.get_build_config(conversation["id"])
    assert updated["report_frequency"] == "phase"
    assert updated["customize_phases"] is True
    assert updated["phase_count"] == 8

    db.delete_conversation(conversation["id"])
    assert db.get_build_config(conversation["id"]) is None


def test_build_config_can_reference_an_existing_project(tmp_path):
    db = Database(tmp_path / "project-config.db")
    db.create_project({"id": "project-1", "name": "RepoPilot", "root_path": str(tmp_path)})
    conversation = db.create_conversation("Build", workspace_mode=BUILD_MODE)

    saved = db.save_build_config(conversation["id"], _config(project_id="project-1"))
    assert saved["project_id"] == "project-1"


def test_legacy_database_gains_workspace_mode_and_build_table(tmp_path):
    path = tmp_path / "legacy-v4.db"
    connection = sqlite3.connect(path)
    connection.executescript(
        """
        PRAGMA user_version = 4;
        CREATE TABLE conversations (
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
        INSERT INTO conversations (id, title, created_at, updated_at)
            VALUES ('legacy', 'Saved chat', '2024-01-01', '2024-01-01');
        """
    )
    connection.commit()
    connection.close()

    db = Database(path)
    conversation = db.get_conversation("legacy")
    assert conversation["title"] == "Saved chat"
    assert conversation["workspace_mode"] == "chat"
    assert db.query_one("PRAGMA user_version")["user_version"] == 4
    assert db.get_build_config("legacy") is None
    assert db.save_build_config("legacy", _config())["coding_agent"] == "opencode"
    assert db.get_build_session("legacy") is None
    saved = db.save_build_session(
        "legacy", {"session_id": "build-legacy", "status": "paused", "plan": {"phases": []}}
    )
    assert saved["state"]["session_id"] == "build-legacy"
    assert saved["status"] == "paused"


def test_build_session_is_removed_with_its_conversation(tmp_path):
    db = Database(tmp_path / "session.db")
    conversation = db.create_conversation("Build", workspace_mode=BUILD_MODE)
    db.save_build_session(
        conversation["id"],
        {
            "session_id": "build-1",
            "status": "paused",
            "current_phase": "phase-2",
            "plan": {"summary": "s", "phases": []},
        },
    )
    row = db.get_build_session(conversation["id"])
    assert row["current_phase"] == "phase-2"
    assert row["state"]["status"] == "paused"

    db.delete_conversation(conversation["id"])
    assert db.get_build_session(conversation["id"]) is None


def test_normalize_build_config_validates_user_choices():
    assert normalize_build_config(_config())["generate_reports"] is False
    assert normalize_build_config(
        _config(generate_reports=True, report_frequency="final", customize_phases=True, phase_count=3)
    )["phase_count"] == 3
    # Reports disabled clears an irrelevant frequency.
    assert normalize_build_config(_config(report_frequency="phase"))["report_frequency"] == ""

    with pytest.raises(BuildConfigError, match="coding agent"):
        normalize_build_config(_config(coding_agent=""))
    with pytest.raises(BuildConfigError, match="planner API"):
        normalize_build_config(_config(planner_provider_id=""))
    with pytest.raises(BuildConfigError, match="planner model"):
        normalize_build_config(_config(planner_model=""))
    with pytest.raises(BuildConfigError, match="when reports"):
        normalize_build_config(_config(generate_reports=True, report_frequency=""))
    with pytest.raises(BuildConfigError, match="(?i)phase count"):
        normalize_build_config(_config(customize_phases=True, phase_count=99))


def test_available_agents_reports_real_detection(tmp_path, monkeypatch):
    (tmp_path / ".claude.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr("repopilot.build.shutil.which", lambda name: "/usr/bin/opencode" if name == "opencode" else None)

    agents = {agent["id"]: agent for agent in available_agents(home=tmp_path)}
    assert agents["claude"]["status"] == "configured"
    assert agents["opencode"]["status"] == "detected"
    assert agents["codex"]["status"] == "available"
    assert agents["codex"]["detected"] is False


def test_build_service_reads_defaults_and_saved_task(tmp_path):
    db = Database(tmp_path / "service.db")
    service = BuildService(db)
    conversation = db.create_conversation("Build", workspace_mode=BUILD_MODE)

    config = service.get_or_default(conversation["id"], "provider", "model", "project")
    assert config["planner_model"] == "model"
    assert config["project_id"] == "project"

    service.save(conversation["id"], _config())
    assert service.get(conversation["id"])["coding_agent"] == "opencode"

    assert service.task(conversation["id"]) == ""
    db.add_message(conversation["id"], "user", "Build the thing")
    assert service.task(conversation["id"]) == "Build the thing"


def test_default_config_prefers_detected_agent(monkeypatch):
    monkeypatch.setattr(
        "repopilot.build.available_agents",
        lambda: [{"id": "claude", "detected": True}, {"id": "codex", "detected": False}],
    )
    assert default_config("p", "m", "project")["coding_agent"] == "claude"
