from __future__ import annotations

import asyncio
import json
import tomllib
from datetime import datetime, timedelta, timezone

import pytest

from repopilot.db import Database
from repopilot.mcp.manager import (
    CLIENTS,
    client_config,
    connection_prompt,
    install_client_config,
)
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
    # Attaching a project authorizes it automatically; no button is involved.
    assert service.project_info(other["id"])["project"]["id"] == other["id"]
    with pytest.raises(MCPAuthorizationError):
        service.project_info("not-attached")

    db.set_settings({"mcp_enabled": "0"})
    with pytest.raises(MCPDisabledError):
        service.project_info(project["id"])


def test_allowed_project_ids_auto_sync_from_attached_projects(tmp_path):
    db, project = make_project(tmp_path)
    service = MCPService(db)
    db.set_settings({"mcp_allowed_project_ids": ""})

    assert service.allowed_project_ids() == {project["id"]}
    assert db.get_setting("mcp_allowed_project_ids", "") == project["id"]


def test_blank_project_id_selects_only_attached_project(tmp_path):
    db, project = make_project(tmp_path)

    info = MCPService(db).project_info("")

    assert info["project"]["id"] == project["id"]


def test_blank_project_id_requires_choice_with_multiple_projects(tmp_path):
    db, project = make_project(tmp_path)
    other_root = tmp_path / "other"
    other_root.mkdir()
    (other_root / "x.py").write_text("x = 1\n", encoding="utf-8")
    other = ProjectIndexer(db).scan(str(other_root))
    service = MCPService(db)

    with pytest.raises(MCPToolError) as exc:
        service.project_info("")
    assert exc.value.code == "project_required"
    assert service.project_info(other["id"])["project"]["id"] == other["id"]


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


def test_connection_prompt_includes_http_config_and_status_steps():
    prompt = connection_prompt("codex", "http", 8765, "project-demo")

    assert "http://127.0.0.1:8765/mcp" in prompt
    assert "[mcp_servers.repopilot]" in prompt
    assert 'Use project_id "project-demo".' in prompt
    assert "Report a STATUS line after each step" in prompt
    assert "HANDSHAKE" in prompt and "DISCOVERY" in prompt and "TOOL CALL" in prompt


def test_install_client_config_merges_claude_json(tmp_path):
    target = tmp_path / ".claude.json"
    target.write_text(
        json.dumps({"theme": "dark", "mcpServers": {"other": {"type": "http"}}}),
        encoding="utf-8",
    )

    ok, message = install_client_config("claude", "stdio", 8765, target)

    assert ok, message
    document = json.loads(target.read_text(encoding="utf-8"))
    assert document["theme"] == "dark"
    assert document["mcpServers"]["other"] == {"type": "http"}
    server = document["mcpServers"]["repopilot"]
    assert server["type"] == "stdio"
    assert server["env"]["PYTHONUNBUFFERED"] == "1"


def test_install_client_config_replaces_only_codex_repopilot_table(tmp_path):
    target = tmp_path / "config.toml"
    target.write_text(
        'model = "gpt-5"\n\n[mcp_servers.other]\nurl = "http://127.0.0.1:9999/mcp"\n',
        encoding="utf-8",
    )

    ok, message = install_client_config("codex", "stdio", 8765, target)

    assert ok, message
    text = target.read_text(encoding="utf-8")
    assert 'model = "gpt-5"' in text
    assert "[mcp_servers.other]" in text
    assert "[mcp_servers.repopilot]" in text
    parsed = tomllib.loads(text)
    assert parsed["mcp_servers"]["other"]["url"] == "http://127.0.0.1:9999/mcp"
    assert parsed["mcp_servers"]["repopilot"]["env"]["PYTHONUNBUFFERED"] == "1"
