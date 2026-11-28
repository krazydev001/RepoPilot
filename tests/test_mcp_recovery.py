from __future__ import annotations

import json
import logging
import sqlite3
import subprocess
from pathlib import Path
from types import SimpleNamespace

from repopilot.mcp.connections import (
    ConnectionCategory,
    ConnectorConfig,
    MCPConnectionManager,
)
from repopilot.mcp.logging_utils import classify_exception, log_event, logger


def test_legacy_database_error_is_explained_without_retry():
    category, message, suggestion, retryable = classify_exception(
        "Database is not empty and has no session table"
    )

    assert category is ConnectionCategory.PREFLIGHT
    assert "OpenCode" in message
    assert "did not modify" in suggestion
    assert retryable is False


def test_opencode_preflight_blocks_only_mismatched_cli(monkeypatch, tmp_path):
    database = tmp_path / "opencode.db"
    connection = sqlite3.connect(database)
    connection.execute("CREATE TABLE project (id TEXT PRIMARY KEY)")
    connection.commit()
    connection.close()

    completed = subprocess.CompletedProcess(
        args=["opencode", "--version"],
        returncode=0,
        stdout="opencode/1.19.3 linux/amd64\n",
        stderr="",
    )
    monkeypatch.setattr(
        "repopilot.mcp.connections.subprocess.run", lambda *a, **k: completed
    )

    def unexpected_client(*args, **kwargs):
        raise AssertionError("preflight failure must prevent a connection attempt")

    monkeypatch.setattr("repopilot.mcp.connections.Client", unexpected_client)
    config = ConnectorConfig(
        key="opencode",
        name="OpenCode",
        transport="http",
        url="http://127.0.0.1:19995/mcp",
        retries=3,
        preflight={
            "command": ["opencode", "--version"],
            "version_prefix": "1.",
            "database": str(database),
            "required_tables_any": ["session"],
            "mismatch_message": "OpenCode 1.x cannot open the 2.x database.",
            "suggestion": "Use a matching CLI version.",
        },
    )

    result = MCPConnectionManager.probe(config)

    assert not result.ok
    assert result.category is ConnectionCategory.PREFLIGHT
    assert "1.x" in result.message
    assert "matching CLI" in result.suggestion
    assert result.attempts == 1


def test_matching_cli_version_skips_preflight_and_connects(monkeypatch, tmp_path):
    database = tmp_path / "opencode.db"
    connection = sqlite3.connect(database)
    connection.execute("CREATE TABLE project (id TEXT PRIMARY KEY)")
    connection.commit()
    connection.close()
    completed = subprocess.CompletedProcess(
        args=["opencode", "--version"], returncode=0, stdout="opencode/2.1.0\n", stderr=""
    )
    monkeypatch.setattr(
        "repopilot.mcp.connections.subprocess.run", lambda *a, **k: completed
    )

    class FakeClient:
        def __init__(self, target, **kwargs):
            self.target = target

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def list_tools(self):
            return SimpleNamespace(tools=[SimpleNamespace(name="repopilot_scan_project")])

        protocol_version = "2026-07-28"
        server_info = SimpleNamespace(name="RepoPilot")
        server_capabilities = SimpleNamespace(tools=SimpleNamespace())

    monkeypatch.setattr("repopilot.mcp.connections.Client", FakeClient)
    config = ConnectorConfig(
        key="opencode",
        name="OpenCode",
        transport="http",
        url="http://127.0.0.1:19994/mcp",
        preflight={
            "command": ["opencode", "--version"],
            "version_prefix": "1.",
            "database": str(database),
            "required_tables_any": ["session"],
        },
    )

    assert MCPConnectionManager.probe(config).ok


def test_structured_logs_redact_credentials():
    records: list[logging.LogRecord] = []

    class Capture(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            records.append(record)

    handler = Capture()
    logger.addHandler(handler)
    try:
        log_event(
            "connector_attempt",
            connector="example",
            env={"TOKEN": "super-secret", "SAFE": "value"},
            headers={"Authorization": "Bearer super-secret"},
            detail="token=super-secret",
        )
    finally:
        logger.removeHandler(handler)

    payload = json.loads(records[0].getMessage())
    encoded = json.dumps(payload)
    assert "super-secret" not in encoded
    assert payload["env"]["TOKEN"] == "[set]"
    assert payload["headers"]["Authorization"] == "[set]"


def test_configuration_change_closes_existing_session(monkeypatch):
    exits: list[str] = []

    class FakeClient:
        def __init__(self, target, **kwargs):
            self.target = target

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            exits.append(str(self.target))
            return None

        async def list_tools(self):
            return SimpleNamespace(tools=[])

        protocol_version = "2026-07-28"
        server_info = SimpleNamespace(name="RepoPilot")
        server_capabilities = SimpleNamespace(tools=SimpleNamespace())

    monkeypatch.setattr("repopilot.mcp.connections.Client", FakeClient)
    manager = MCPConnectionManager()
    try:
        manager.register(
            ConnectorConfig(
                key="future",
                name="Future connector",
                transport="http",
                url="http://127.0.0.1:19993/mcp",
            )
        )
        assert manager.connect("future").ok
        manager.register(
            ConnectorConfig(
                key="future",
                name="Future connector",
                transport="http",
                url="http://127.0.0.1:19992/mcp",
            )
        )
        assert manager.state("future").status == "disconnected"
        assert exits
    finally:
        manager.close()


def test_http_connector_supports_environment_references(monkeypatch):
    seen: dict[str, object] = {}

    class FakeClient:
        def __init__(self, target, **kwargs):
            seen["target"] = target
            seen["kwargs"] = kwargs

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def list_tools(self):
            return SimpleNamespace(tools=[])

        protocol_version = "2026-07-28"
        server_info = SimpleNamespace(name="RepoPilot")
        server_capabilities = SimpleNamespace(tools=SimpleNamespace())

    monkeypatch.setattr("repopilot.mcp.connections.Client", FakeClient)
    monkeypatch.setenv("MCP_TEST_TOKEN", "resolved-token")
    result = MCPConnectionManager.probe(
        ConnectorConfig(
            key="auth",
            name="Authenticated connector",
            transport="http",
            url="http://127.0.0.1:19991/mcp",
            headers={"Authorization": "Bearer ${MCP_TEST_TOKEN}"},
        )
    )
    assert result.ok
    assert seen["target"] is not None
