from __future__ import annotations

import os
from types import SimpleNamespace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6.QtWidgets")

from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QDialog

from ui.context import build_context
from ui.mcp_page import MCPConnectorWorker, MCPPage


@pytest.fixture(scope="module")
def qapp():
    from PySide6.QtWidgets import QApplication

    from ui.theme import apply_theme

    app = QApplication.instance() or QApplication([])
    apply_theme(app)
    yield app


def test_connector_table_reports_real_statuses(qapp, tmp_path, monkeypatch):
    ctx = build_context(tmp_path / "mcp-ui.db")
    ctx.mcp.set_enabled(True)
    monkeypatch.setattr(
        ctx.mcp,
        "connector_configs",
        lambda: [
            {"key": "good", "name": "Good connector"},
            {"key": "bad", "name": "Bad connector"},
        ],
    )
    monkeypatch.setattr(
        ctx.mcp,
        "connector_states",
        lambda: [
            {
                "key": "good",
                "status": "connected",
                "tools": ["repopilot_scan_project", "repopilot_read_file"],
                "last_success": "2026-11-28T10:00:00+00:00",
                "error": "",
                "result": {"message": "Connected · MCP handshake OK", "suggestion": ""},
            },
            {
                "key": "bad",
                "status": "failed",
                "tools": [],
                "last_success": "",
                "error": "Connection refused",
                "result": {
                    "message": "The MCP server refused the connection.",
                    "suggestion": "Start the RepoPilot HTTP server.",
                },
            },
        ],
    )

    page = MCPPage(ctx)
    try:
        assert page.connectors_box.count() == 2
        good = page._connector_labels["good"]
        bad = page._connector_labels["bad"]
        assert good["name"].text() == "Good connector"
        assert good["status"].text() == "Connected"
        assert good["meta"].text().startswith("2 tools")
        assert bad["status"].text() == "Failed"
        assert "refused" in bad["detail"].text().lower()
        assert page.connector_badge.text() == "1 connected"
        assert page._connector_buttons["good"]["disconnect"].isEnabled()
        assert page._connector_buttons["bad"]["connect"].isEnabled()
    finally:
        page.deleteLater()
        ctx.mcp.close()


def test_detected_apps_show_install_status_and_gate_test(qapp, tmp_path, monkeypatch):
    ctx = build_context(tmp_path / "detected-apps.db")
    ctx.mcp.set_enabled(True)

    def row(key, status, installed, configured, evidence, detail):
        return {
            "key": key,
            "status": status,
            "installed": installed,
            "configured": configured,
            "evidence": evidence,
            "detail": detail,
        }

    monkeypatch.setattr(
        ctx.mcp,
        "detected_clients",
        lambda: [
            row(
                "claude",
                "installed",
                True,
                False,
                "C:/Tools/claude.exe",
                "claude found on PATH",
            ),
            row(
                "codex",
                "configured",
                False,
                True,
                "C:/Users/me/.codex/config.toml",
                "Configuration found, but the app or CLI was not found",
            ),
            row(
                "cursor",
                "missing",
                False,
                False,
                "",
                "No app, CLI or configuration was found on this computer",
            ),
        ],
    )

    page = MCPPage(ctx)
    try:
        assert page.installed_badge.text() == "1 installed · 1 config only"
        assert "Installed" in page._connector_labels["claude"]["detected"].text()
        assert "Config found" in page._connector_labels["codex"]["detected"].text()
        assert "Not installed" in page._connector_labels["cursor"]["detected"].text()
        assert page._connector_buttons["claude"]["test"].isEnabled()
        assert not page._connector_buttons["codex"]["test"].isEnabled()
        assert not page._connector_buttons["cursor"]["test"].isEnabled()
    finally:
        page.deleteLater()
        ctx.mcp.close()


def test_connector_worker_reports_action_result(qapp):
    class FakeMCP:
        def connector_test(self, key):
            return {"ok": True, "message": f"tested {key}", "suggestion": ""}

    ctx = SimpleNamespace(mcp=FakeMCP())
    worker = MCPConnectorWorker(ctx, "claude", "test")
    captured = []
    worker.done.connect(lambda key, action, result: captured.append((key, action, result)))

    worker.run()

    assert captured == [
        ("claude", "test", {"ok": True, "message": "tested claude", "suggestion": ""})
    ]


def test_connect_button_prompt_is_copied_and_shown(qapp, tmp_path, monkeypatch):
    ctx = build_context(tmp_path / "prompt-ui.db")
    page = MCPPage(ctx)
    monkeypatch.setattr(QDialog, "exec", lambda self: None)
    try:
        page._show_connect_prompt("claude")
        clipboard = QGuiApplication.clipboard().text()
        assert "http://127.0.0.1:8765/mcp" in clipboard
        assert "Report a STATUS line after each step" in clipboard
    finally:
        page.deleteLater()
        ctx.mcp.close()
