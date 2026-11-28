from __future__ import annotations

import asyncio
import json
import tomllib
from datetime import datetime, timedelta, timezone

import pytest

from repopilot.db import Database
from repopilot.mcp.manager import CLIENTS, client_config
from repopilot.mcp.service import (
    MCPAuthorizationError,
    MCPDisabledError,
    MCPService,
    MCPToolError,
    audit_arguments,
    redact_text,
)
from repopilot.projects.indexer import ProjectIndexer


def make_project(tmp_path):
    root = tmp_path / "fixture"
    root.mkdir()
    (root / "main.py").write_text(
        "def greet(name):\n"
        "    return f'Hello {name}'\n\n"
        "def dangerous(value):\n"
        "    return eval(value)\n",
        encoding="utf-8",
    )
    (root / "test_main.py").write_text(
        "from main import greet\n\n"
        "def test_greet():\n"
        "    assert greet('world') == 'Hello world'\n",
        encoding="utf-8",
    )
    (root / "pyproject.toml").write_text("[tool.pytest.ini_options]\n", encoding="utf-8")
    (root / ".env").write_text("API_KEY=should-never-be-read\n", encoding="utf-8")
    db = Database(tmp_path / "repopilot.db")
    project = ProjectIndexer(db).scan(str(root))
    db.set_settings(
        {
            "mcp_enabled": "1",
            "mcp_allowed_project_ids": project["id"],
            "mcp_http_port": "8765",
        }
    )
    return db, project


def test_project_access_is_authorized_and_guarded(tmp_path):
    db, project = make_project(tmp_path)
    service = MCPService(db)
    info = service.project_info(project["id"])
    assert info["project"]["id"] == project["id"]
    assert "Python" in [item["name"] for item in info["languages"]]

    read = service.read_file(project["id"], "main.py", max_chars=10_000)
    assert "def greet" in read["content"]
    with pytest.raises(MCPToolError):
        service.read_file(project["id"], "../outside.py")
    with pytest.raises(MCPToolError):
        service.read_file(project["id"], ".env")

    other_root = tmp_path / "other"
    other_root.mkdir()
    (other_root / "x.py").write_text("x = 1\n", encoding="utf-8")
    other = ProjectIndexer(db).scan(str(other_root))
    with pytest.raises(MCPAuthorizationError):
        service.project_info(other["id"])

    db.set_settings({"mcp_enabled": "0"})
    with pytest.raises(MCPDisabledError):
        service.project_info(project["id"])


def test_search_and_static_tools(tmp_path):
    db, project = make_project(tmp_path)
    service = MCPService(db)
    result = service.search_files(project["id"], "greet", limit=10)
    assert any(item["path"] == "main.py" and item["match"] == "content" for item in result["matches"])

    review = asyncio.run(service.review_code(project["id"], ["security"], max_files=20))
    assert review["status"] == "ok"
    assert review["model_used"] is False
    assert any("eval" in finding["title"].lower() for finding in review["findings"])

    bugs = asyncio.run(service.find_bugs(project["id"]))
    assert all(
        finding["category"] in {"bugs", "logic", "error_handling", "security"}
        for finding in bugs["findings"]
    )

    report = asyncio.run(service.generate_report(project["id"]))
    assert report["filename"].endswith(".md")
    assert report["markdown"].startswith("# RepoPilot report:")
    assert "No file was modified" in report["markdown"]


def test_test_runs_require_single_use_approval(tmp_path):
    db, project = make_project(tmp_path)
    service = MCPService(db)
    pending = asyncio.run(service.run_tests(project["id"], plan_id="python-pytest"))
    assert pending["status"] == "approval_required"
    assert pending["command"]
    assert pending["approval_id"]
    assert db.list_test_runs(project["id"]) == []

    approval = db.get_mcp_approval(pending["approval_id"])
    assert approval["status"] == "pending"
    db.decide_mcp_approval(approval["id"], True)
    assert db.consume_mcp_approval(approval["id"]) is True
    assert db.consume_mcp_approval(approval["id"]) is False

    denied = db.create_mcp_approval(
        project["id"],
        "python-pytest",
        "python -m pytest -q",
        (datetime.now(timezone.utc) + timedelta(minutes=15)).isoformat(timespec="seconds"),
    )
    db.decide_mcp_approval(denied["id"], False)
    with pytest.raises(MCPToolError):
        asyncio.run(
            service.run_tests(
                project["id"],
                plan_id="python-pytest",
                approval_id=denied["id"],
                isolated=True,
            )
        )


def test_audit_and_clients_do_not_log_contents_or_secrets(tmp_path):
    db, project = make_project(tmp_path)
    db.record_mcp_audit(
        tool="repopilot_read_file",
        project_id=project["id"],
        args=audit_arguments(
            "repopilot_read_file",
            {"project_id": project["id"], "path": "main.py", "query": "secret value"},
        ),
        status="ok",
        client="test-client",
        message="read",
    )
    rows = db.list_mcp_audit(10)
    assert rows[0]["tool"] == "repopilot_read_file"
    assert rows[0]["args"]["path"] == "main.py"
    assert "secret value" not in str(rows[0]["args"])
    assert rows[0]["args"]["query_length"] == len("secret value")
    db.clear_mcp_audit()
    assert db.list_mcp_audit(10) == []
    assert "secretvalue" not in redact_text("API_KEY=secretvalue")
    assert "secretvalue" not in redact_text('token = "secretvalue"')


def test_client_configs_cover_all_supported_clients_and_transports():
    assert {client["name"] for client in CLIENTS} == {
        "Claude Code",
        "Cursor",
        "Codex",
        "OpenCode",
        "Kilo Code",
    }
    for client in CLIENTS:
        stdio = client_config(client["key"], "stdio", 8765)
        http = client_config(client["key"], "http", 8765)
        assert "repopilot" in stdio
        assert "127.0.0.1:8765/mcp" in http
        assert "API_KEY" not in stdio
        assert "API_KEY" not in http
        for text in (stdio, http):
            if client["key"] == "codex":
                parsed = tomllib.loads(text)
                assert "repopilot" in parsed["mcp_servers"]
            else:
                parsed = json.loads(text)
                assert "repopilot" in json.dumps(parsed)
        if client["key"] == "opencode":
            assert '"enabled"' not in stdio
            assert '"enabled"' not in http
            assert '"oauth": false' in http
