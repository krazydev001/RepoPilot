"""Custom Local Apps: registry, token handling and authenticated HTTP MCP."""

from __future__ import annotations

import socket
import threading
import time

import httpx
import pytest

from repopilot.db import Database
from repopilot.mcp.connections import ConnectorConfig, MCPConnectionManager
from repopilot.mcp.local_apps import LocalAppAuthMiddleware, LocalAppStore
from repopilot.mcp.server import build_server


def _store(tmp_path) -> LocalAppStore:
    return LocalAppStore(Database(tmp_path / "local-apps.db"))


def test_token_is_hashed_and_shown_once(tmp_path):
    store = _store(tmp_path)
    app, token = store.add("My Python Agent", "http", 8791)
    assert len(token) >= 32
    assert app["status"] == "waiting"
    assert store.require_token() is True
    row = store.get(app["id"])
    assert row is not None
    assert "token_hash" in row and token not in row["token_hash"]
    assert row["token_hash"] != token
    assert store.authenticate(token)["id"] == app["id"]


def test_disable_rotation_and_removal_revoke_access(tmp_path):
    store = _store(tmp_path)
    app, token = store.add("Agent", "http", 8792)
    store.set_enabled(app["id"], False)
    assert store.authenticate(token) is None
    store.set_enabled(app["id"], True)
    assert store.authenticate(token) is not None
    _, replacement = store.rotate_token(app["id"])
    assert store.authenticate(token) is None
    assert store.authenticate(replacement) is not None
    store.remove(app["id"])
    assert store.authenticate(replacement) is None
    assert store.list() == []


def test_invalid_configuration_is_rejected(tmp_path):
    store = _store(tmp_path)
    with pytest.raises(ValueError):
        store.add("", "http", 8793)
    with pytest.raises(ValueError):
        store.add("Name", "carrier-pigeon", 8793)
    with pytest.raises(ValueError):
        store.add("Name", "http", 80)


def test_generated_configuration_uses_loopback_and_bearer(tmp_path):
    store = _store(tmp_path)
    app, token = store.add("Agent", "http", 8794)
    text = store.config_text(app, token)
    assert "http://127.0.0.1:8794/mcp" in text
    assert "Bearer " in text
    assert "0.0.0.0" not in text
    examples = store.connection_examples(app, token)
    assert "from mcp import Client" in examples
    assert "McpClientFactory" in examples
    stdio_app, _ = store.add("Stdio Agent", "stdio", 8795)
    assert "stdio" in store.config_text(stdio_app)


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


def _serve(db: Database, store: LocalAppStore, port: int):
    import uvicorn

    asgi = build_server(db).streamable_http_app(streamable_http_path="/mcp")
    config = uvicorn.Config(
        LocalAppAuthMiddleware(asgi, store),
        host="127.0.0.1",
        port=port,
        log_level="warning",
    )
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.time() + 20
    while time.time() < deadline and not server.started:
        time.sleep(0.1)
    assert server.started, "auth-protected MCP server did not start"
    return server, thread


def test_http_endpoint_rejects_missing_or_wrong_token(tmp_path):
    store = _store(tmp_path)
    port = _free_port()
    server, _thread = _serve(store.db, store, port)
    try:
        with httpx.Client(timeout=5) as client:
            missing = client.post(f"http://127.0.0.1:{port}/mcp", json={})
            wrong = client.post(
                f"http://127.0.0.1:{port}/mcp",
                json={},
                headers={"Authorization": "Bearer " + "z" * 40},
            )
        assert missing.status_code == 401
        assert wrong.status_code == 401
        assert missing.json()["error"] == "unauthorized"
    finally:
        server.should_exit = True


def test_mcp_page_lists_local_apps_and_token_requirement(tmp_path, monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    from ui.context import build_context
    from ui.mcp_page import MCPPage

    app = QApplication.instance() or QApplication([])
    ctx = build_context(tmp_path / "ui.db")
    page = MCPPage(ctx)
    try:
        assert page.local_badge.text() == "0 applications"
        ctx.mcp.local_apps.add("UI Agent", "http", 8797)
        page._local_signature = None
        page._refresh_local_apps()
        assert page.local_badge.text() == "1 application"
        assert page.require_token_box.isChecked()
        assert page.local_apps_box.count() == 1
    finally:
        page.deleteLater()
        app.processEvents()


def test_http_endpoint_accepts_registered_application_token(tmp_path):
    store = _store(tmp_path)
    app, token = store.add("Local C# Agent", "http", 0 + 8796)
    port = _free_port()
    store.set_enabled(app["id"], False)
    server, _thread = _serve(store.db, store, port)
    try:
        disabled = MCPConnectionManager.probe(
            ConnectorConfig(
                key="disabled",
                name="Disabled",
                transport="http",
                url=f"http://127.0.0.1:{port}/mcp",
                headers={"Authorization": f"Bearer {token}"},
                retries=0,
            )
        )
        assert disabled.ok is False

        store.set_enabled(app["id"], True)
        accepted = MCPConnectionManager.probe(
            ConnectorConfig(
                key="local",
                name="Local",
                transport="http",
                url=f"http://127.0.0.1:{port}/mcp",
                headers={"Authorization": f"Bearer {token}"},
                retries=0,
            )
        )
        assert accepted.ok is True, accepted.message
        assert len(accepted.tools) == 9
        assert store.get(app["id"])["last_seen"]
    finally:
        server.should_exit = True
