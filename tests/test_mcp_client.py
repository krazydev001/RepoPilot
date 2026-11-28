"""End-to-end tests with the official MCP Python client.

These tests matter: they prove the server is a real MCP implementation, not a
set of HTTP endpoints with MCP-shaped names. Both transports are exercised.
"""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest

from repopilot.db import Database
from repopilot.projects.indexer import ProjectIndexer

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"


def make_fixture(base: Path):
    data = base / "data"
    data.mkdir()
    project_root = base / "fixture"
    project_root.mkdir()
    (project_root / "main.py").write_text(
        "def greet(name):\n    return f'Hello {name}'\n", encoding="utf-8"
    )
    (project_root / "test_main.py").write_text(
        "from main import greet\n\n"
        "def test_greet():\n"
        "    assert greet('world') == 'Hello world'\n",
        encoding="utf-8",
    )
    (project_root / "pyproject.toml").write_text("[tool.pytest.ini_options]\n", encoding="utf-8")
    (project_root / ".env").write_text("TOKEN=do-not-expose\n", encoding="utf-8")
    db = Database(data / "repopilot.db")
    project = ProjectIndexer(db).scan(str(project_root))
    db.set_settings(
        {
            "mcp_enabled": "1",
            "mcp_allowed_project_ids": project["id"],
            "mcp_http_port": "8765",
            "test_timeout": "60",
        }
    )
    return db, project, project_root, data


def server_env(data: Path) -> dict[str, str]:
    env = dict(os.environ)
    env.update(
        {
            "PYTHONPATH": str(SRC),
            "REPOPILOT_DATA_DIR": str(data),
            "PYTHONUTF8": "1",
            "PYTHONUNBUFFERED": "1",
        }
    )
    return env


def payload(result) -> dict:
    structured = getattr(result, "structured_content", None)
    if isinstance(structured, dict):
        return structured
    for item in getattr(result, "content", []) or []:
        text = getattr(item, "text", None)
        if text:
            try:
                return json.loads(text)
            except ValueError:
                return {"text": text}
    return {}


def error_text(result) -> str:
    return " ".join(
        str(getattr(item, "text", "") or "") for item in getattr(result, "content", []) or []
    )


@pytest.mark.asyncio
async def test_stdio_mcp_client_all_tools_and_approval(tmp_path):
    from mcp import Client, StdioServerParameters

    db, project, project_root, data = make_fixture(tmp_path)
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "repopilot.mcp.server", "--transport", "stdio"],
        env=server_env(data),
        cwd=str(ROOT),
    )
    async with Client(params, read_timeout_seconds=90) as client:
        listing = await client.list_tools()
        names = {tool.name for tool in listing.tools}
        assert names == {
            "repopilot_scan_project",
            "repopilot_review_code",
            "repopilot_find_bugs",
            "repopilot_run_tests",
            "repopilot_get_project_info",
            "repopilot_search_files",
            "repopilot_read_file",
            "repopilot_git_status",
            "repopilot_generate_report",
        }
        assert client.protocol_version

        info = payload(
            await client.call_tool(
                "repopilot_get_project_info", {"project_id": project["id"]}
            )
        )
        assert info["status"] == "ok"
        assert info["project"]["id"] == project["id"]

        auto = payload(await client.call_tool("repopilot_get_project_info", {}))
        assert auto["project"]["id"] == project["id"]

        scan = payload(
            await client.call_tool(
                "repopilot_scan_project", {"project_id": project["id"]}
            )
        )
        assert scan["status"] == "ok"

        search = payload(
            await client.call_tool(
                "repopilot_search_files",
                {"project_id": project["id"], "query": "greet"},
            )
        )
        assert any(item["path"] == "main.py" for item in search["matches"])

        read = payload(
            await client.call_tool(
                "repopilot_read_file",
                {"project_id": project["id"], "path": "main.py"},
            )
        )
        assert "def greet" in read["content"]

        blocked = await client.call_tool(
            "repopilot_read_file",
            {"project_id": project["id"], "path": "../outside.py"},
        )
        assert blocked.is_error
        assert "traversal" in error_text(blocked)

        review = payload(
            await client.call_tool(
                "repopilot_review_code",
                {"project_id": project["id"], "categories": ["security"]},
            )
        )
        assert review["status"] == "ok"
        bugs = payload(
            await client.call_tool("repopilot_find_bugs", {"project_id": project["id"]})
        )
        assert bugs["status"] == "ok"
        report = payload(
            await client.call_tool(
                "repopilot_generate_report", {"project_id": project["id"]}
            )
        )
        assert report["markdown"].startswith("# RepoPilot report:")

        # The fixture is not a Git repository; this must be a clean tool error,
        # not a crashed server.
        git_result = await client.call_tool(
            "repopilot_git_status", {"project_id": project["id"]}
        )
        assert git_result.is_error
        assert "not a Git repository" in error_text(git_result)

        first_run = payload(
            await client.call_tool(
                "repopilot_run_tests",
                {"project_id": project["id"], "plan_id": "python-pytest"},
            )
        )
        assert first_run["status"] == "approval_required"
        assert db.list_test_runs(project["id"]) == []
        approval = db.get_mcp_approval(first_run["approval_id"])
        db.decide_mcp_approval(approval["id"], True)
        completed = payload(
            await client.call_tool(
                "repopilot_run_tests",
                {
                    "project_id": project["id"],
                    "plan_id": "python-pytest",
                    "approval_id": approval["id"],
                    "isolated": True,
                    "timeout_seconds": 60,
                },
            )
        )
        assert completed["test_status"] == "passed"
        assert completed["counts"]["passed"] == 1
        assert project_root.is_dir()

        # Every call lands in the audit log without file contents or secrets.
        audit = db.list_mcp_audit(100)
        assert audit
        assert all("do-not-expose" not in json.dumps(row) for row in audit)
        assert any(row["tool"] == "repopilot_run_tests" for row in audit)
        assert any(str(row.get("client") or "").endswith("· stdio") for row in audit)


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


@pytest.mark.asyncio
async def test_streamable_http_mcp_client(tmp_path):
    from mcp import Client

    _db, project, _project_root, data = make_fixture(tmp_path)
    port = free_port()
    log = (tmp_path / "http.log").open("wb")
    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "repopilot.mcp.server",
            "--transport",
            "streamable-http",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
        ],
        cwd=str(ROOT),
        env=server_env(data),
        stdout=log,
        stderr=subprocess.STDOUT,
    )
    try:
        deadline = time.time() + 15
        ready = False
        while time.time() < deadline:
            if proc.poll() is not None:
                break
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=0.3):
                    ready = True
                    break
            except OSError:
                time.sleep(0.15)
        assert ready, (tmp_path / "http.log").read_text(encoding="utf-8", errors="replace")

        async with Client(f"http://127.0.0.1:{port}/mcp", read_timeout_seconds=30) as client:
            listing = await client.list_tools()
            assert len(listing.tools) == 9
            result = payload(
                await client.call_tool(
                    "repopilot_get_project_info", {"project_id": project["id"]}
                )
            )
            assert result["status"] == "ok"
            assert client.protocol_version
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)
        log.close()
