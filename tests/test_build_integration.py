"""End-to-end Build run over the real OpenAI-compatible streaming adapter.

A local HTTP server stands in for the provider endpoint, so this exercises the
real httpx/SSE adapter, the orchestrator, the workspace adapter and the project
filesystem together. No production code is mocked.
"""

from __future__ import annotations

import asyncio
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from repopilot.build_engine import BuildControls, BuildEngine
from repopilot.build_prompts import EXECUTOR_RULES, VERIFIER_RULES
from repopilot.db import Database
from repopilot.projects.indexer import ProjectIndexer
from repopilot.testing import TestRunner as _TestRunner

PLAN = {
    "summary": "Set the value to 2.",
    "phases": [
        {
            "name": "Set the value",
            "objective": "Change VALUE to 2 in app.py",
            "requirements": ["VALUE must be 2"],
            "instructions": "Patch app.py.",
            "dependencies": [],
            "expected_outcomes": ["VALUE = 2"],
            "completion_criteria": ["app.py contains VALUE = 2"],
            "testing": [],
        }
    ],
}


def _answer(system: str, prompt: str) -> str:
    if system == EXECUTOR_RULES:
        return json.dumps(
            {
                "status": "completed",
                "summary": "Patched app.py",
                "changes": [
                    {
                        "op": "patch",
                        "path": "app.py",
                        "edits": [{"search": "VALUE = 1", "replace": "VALUE = 2"}],
                    }
                ],
                "commands": [],
                "tests": [],
                "errors": [],
                "unresolved": [],
                "remaining": [],
                "decisions": ["Normalised the module value"],
            }
        )
    if system == VERIFIER_RULES:
        if "## Final evidence" in prompt:
            return json.dumps(
                {
                    "status": "completed",
                    "summary": "The value is updated.",
                    "incomplete_requirements": [],
                    "integration_notes": [],
                    "errors": [],
                    "recommendations": [],
                }
            )
        return json.dumps(
            {
                "phase_completed": True,
                "requirements_followed": True,
                "changes_confirmed": ["app.py"],
                "changes_missing": [],
                "tests_passed": None,
                "unresolved_errors": [],
                "can_continue": True,
                "reason": "Evidence confirms the patch.",
                "plan_adjustments": [],
            }
        )
    if "## Phase count rule" in prompt:
        return json.dumps(PLAN)
    return json.dumps(
        {
            "prompt": "Implement this phase only: set VALUE to 2 in app.py.",
            "files_in_scope": ["app.py"],
            "must_not_change": [".env"],
            "validation_steps": ["Read app.py back"],
        }
    )


class _Handler(BaseHTTPRequestHandler):
    def do_POST(self) -> None:  # noqa: N802 - http.server API
        length = int(self.headers.get("Content-Length") or 0)
        payload = json.loads(self.rfile.read(length) or b"{}")
        messages = payload.get("messages") or []
        system = next(
            (str(item.get("content") or "") for item in messages if item.get("role") == "system"),
            "",
        )
        prompt = str((messages[-1] if messages else {}).get("content") or "")
        text = _answer(system, prompt)
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Connection", "close")
        self.end_headers()
        midpoint = max(1, len(text) // 2)
        for piece in (text[:midpoint], text[midpoint:]):
            frame = json.dumps({"choices": [{"delta": {"content": piece}}]})
            self.wfile.write(f"data: {frame}\n\n".encode("utf-8"))
        self.wfile.write(b"data: [DONE]\n\n")

    def log_message(self, *args) -> None:  # noqa: ANN002 - silence test server
        return


class _Secrets:
    def get_key(self, provider_id: str):
        return "local-test-key"


def test_build_runs_through_the_real_provider_adapter(tmp_path):
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        port = server.server_address[1]
        db = Database(tmp_path / "integration.db")
        provider = db.create_provider(
            {
                "id": "local",
                "name": "Local test endpoint",
                "kind": "custom",
                "base_url": f"http://127.0.0.1:{port}/v1",
                "enabled": True,
                "config": {"default_model": "local-model"},
            }
        )
        root = tmp_path / "app"
        root.mkdir()
        (root / "app.py").write_text("VALUE = 1\n", encoding="utf-8")
        indexer = ProjectIndexer(db)
        project = indexer.scan(str(root))
        conversation = db.create_conversation(
            "Build", provider_id=provider["id"], project_id=project["id"], workspace_mode="build"
        )
        db.add_message(conversation["id"], "user", "Set VALUE to 2")
        db.save_build_config(
            conversation["id"],
            {
                "planner_provider_id": provider["id"],
                "planner_model": "local-model",
                "coding_agent": "opencode",
                "project_id": project["id"],
                "generate_reports": False,
                "report_frequency": "",
                "customize_phases": False,
                "phase_count": 0,
            },
        )
        engine = BuildEngine(
            db,
            _Secrets(),
            None,
            indexer,
            test_runner=_TestRunner(db),
            auto_run_tests=False,
        )

        async def run():
            events = []
            async for event in engine.run(conversation["id"], BuildControls()):
                events.append(event)
            return events

        events = asyncio.run(run())
        assert events[-1].type == "done"
        session = engine.session(conversation["id"])
        assert session["status"] == "completed"
        assert session["plan"]["phase_count"] == 1
        assert session["history"][0]["executed_by"] == "repopilot-workspace"
        assert (root / "app.py").read_text(encoding="utf-8") == "VALUE = 2\n"
        assert session["files"]["modified"] == ["app.py"]
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
