from __future__ import annotations

from repopilot.db import Database
from repopilot.mcp.detection import detect_installed_clients
from repopilot.mcp.manager import MCPManager


def test_detection_reports_installed_configured_and_missing(tmp_path):
    (tmp_path / ".claude.json").write_text("{}", encoding="utf-8")

    def which(name: str):
        return "C:/Tools/opencode.exe" if name == "opencode" else None

    rows = {
        row["key"]: row
        for row in detect_installed_clients(home=tmp_path, which=which, environ={})
    }

    assert rows["claude"]["status"] == "configured"
    assert rows["claude"]["installed"] is False
    assert rows["opencode"]["status"] == "installed"
    assert rows["opencode"]["evidence"] == "C:/Tools/opencode.exe"
    assert rows["codex"]["status"] == "missing"
    assert rows["codex"]["installed"] is False


def test_detection_finds_a_desktop_app_without_a_path_command(tmp_path):
    app = tmp_path / "Programs" / "cursor" / "Cursor.exe"
    app.parent.mkdir(parents=True)
    app.write_text("stub", encoding="utf-8")

    rows = {
        row["key"]: row
        for row in detect_installed_clients(
            home=tmp_path,
            which=lambda _name: None,
            environ={"LOCALAPPDATA": str(tmp_path)},
        )
    }

    assert rows["cursor"]["installed"] is True
    assert rows["cursor"]["evidence"] == str(app)
    assert rows["cursor"]["detail"] == "Desktop application found"


def test_manager_keeps_client_names_and_icons_with_detection(tmp_path):
    (tmp_path / ".claude.json").write_text("{}", encoding="utf-8")
    manager = MCPManager(Database(tmp_path / "detection.db"))

    rows = {
        row["key"]: row
        for row in manager.detected_clients(
            home=tmp_path, which=lambda _name: None, environ={}
        )
    }

    assert set(rows) == {"claude", "cursor", "codex", "opencode", "kilo"}
    assert rows["claude"]["name"] == "Claude Code"
    assert rows["claude"]["icon"] == "claude.png"
    assert rows["claude"]["status"] == "configured"
    assert rows["codex"]["status"] == "missing"
    manager.close()
