from __future__ import annotations

import asyncio
import json

import pytest

from repopilot.build_agent import MCPAgentError, analyze_tools
from repopilot.build_engine import BuildControls, BuildEngine
from repopilot.build_prompts import EXECUTOR_RULES, VERIFIER_RULES
from repopilot.db import Database
from repopilot.mcp.connections import ConnectionResult
from repopilot.mcp.logging_utils import ConnectionCategory
from repopilot.projects.indexer import ProjectIndexer
from repopilot.providers.base import StreamChunk
from repopilot.testing import TestRunner as _TestRunner

PLAN_TWO_PHASES = {
    "summary": "Update the value, then add a helper.",
    "technologies": ["Python"],
    "decisions": ["Keep the module importable"],
    "phases": [
        {
            "name": "Update the value",
            "objective": "Change VALUE to 2 in app.py",
            "requirements": ["VALUE must be 2"],
            "instructions": "Patch app.py so VALUE = 2.",
            "dependencies": [],
            "expected_outcomes": ["app.py contains VALUE = 2"],
            "completion_criteria": ["app.py contains VALUE = 2"],
            "testing": ["pytest"],
        },
        {
            "name": "Add the helper",
            "objective": "Create helper.py",
            "requirements": ["helper.py exists"],
            "instructions": "Create helper.py with a helper function.",
            "dependencies": ["phase-1"],
            "expected_outcomes": ["helper.py exists"],
            "completion_criteria": ["helper.py defines helper"],
            "testing": [],
        },
    ],
}

PLAN_ONE_PHASE = {
    "summary": "One small phase.",
    "phases": [
        {
            "name": "Update the value",
            "objective": "Change VALUE to 2",
            "requirements": ["VALUE must be 2"],
            "instructions": "Patch app.py.",
            "dependencies": [],
            "expected_outcomes": ["VALUE = 2"],
            "completion_criteria": ["VALUE is 2"],
            "testing": [],
        }
    ],
}


class _Secrets:
    def get_key(self, provider_id: str):  # noqa: ANN001
        return "test-key"


class ScriptedAdapter:
    """Test double for a provider adapter: returns deterministic JSON answers."""

    def __init__(self, responder) -> None:
        self.responder = responder

    async def stream_chat(
        self, model, messages, system="", temperature=None, max_tokens=None
    ):  # noqa: ANN001
        text = self.responder(system, messages[-1]["content"])
        yield StreamChunk("delta", text=text)
        yield StreamChunk("done")


class HealthAdapter:
    """Provider double used only by the preflight tests."""

    def __init__(self, ok: bool = True, message: str = "provider reachable") -> None:
        self.ok = ok
        self.message = message

    async def test_connection(self, model=None):  # noqa: ANN001
        return {"ok": self.ok, "message": self.message}


class _FakeState:
    def __init__(self, result: ConnectionResult | None) -> None:
        self.status = "connected" if result and result.ok else "disconnected"
        self.result = result


class _FakeConfig:
    enabled = True
    name = "Fake coding agent"
    transport = "stdio"


class _FakeConnections:
    def __init__(self, result: ConnectionResult | None, answer: str = "") -> None:
        self.result = result
        self.answer = answer
        self.calls: list[tuple[str, str, dict]] = []

    def config(self, key: str):  # noqa: ANN001
        return _FakeConfig()

    def state(self, key: str):  # noqa: ANN001
        return _FakeState(self.result)

    def connect(self, key: str) -> ConnectionResult:  # noqa: ANN001
        return self.result or ConnectionResult(False, "connector unavailable")

    def call_tool(
        self, key: str, name: str, arguments: dict
    ) -> ConnectionResult:  # noqa: ANN001
        self.calls.append((key, name, arguments))
        return ConnectionResult(True, "ok", data=self.answer)

    def reconnect(self, key: str) -> ConnectionResult:  # noqa: ANN001
        self.reconnect_calls = getattr(self, "reconnect_calls", 0) + 1
        return ConnectionResult(True, "reconnected", tools=["agent_prompt"])


class _FakeMCP:
    def __init__(self, result: ConnectionResult | None = None, answer: str = "") -> None:
        self.connections = _FakeConnections(result, answer)


def _phase_execution(phase_marker: str) -> dict:
    if "phase-2" in phase_marker:
        return {
            "status": "completed",
            "summary": "Created helper.py",
            "changes": [
                {
                    "op": "create",
                    "path": "helper.py",
                    "content": "def helper():\n    return 2\n",
                }
            ],
            "commands": [],
            "tests": [{"name": "manual check", "result": "helper returns 2", "passed": True}],
            "errors": [],
            "unresolved": [],
            "remaining": [],
            "decisions": ["Helper kept pure"],
        }
    return {
        "status": "completed",
        "summary": "Updated VALUE to 2",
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
        "decisions": ["Preserved the module name"],
    }


def _responder(plan_payload: dict, *, execution=None):
    def respond(system: str, prompt: str) -> str:
        if system == EXECUTOR_RULES:
            if execution is not None:
                return json.dumps(execution(prompt))
            if "phase-2 ·" in prompt:
                return json.dumps(_phase_execution("phase-2"))
            return json.dumps(_phase_execution("phase-1"))
        if system == VERIFIER_RULES:
            if "## Final evidence" in prompt:
                return json.dumps(
                    {
                        "status": "completed",
                        "summary": "The requested change is in place.",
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
                    "changes_confirmed": [],
                    "changes_missing": [],
                    "tests_passed": None,
                    "unresolved_errors": [],
                    "can_continue": True,
                    "reason": "Reported change matches the evidence.",
                    "plan_adjustments": [],
                }
            )
        if "## Phase count rule" in prompt:
            return json.dumps(plan_payload)
        if "Rewrite the execution prompt" in prompt:
            return json.dumps(
                {
                    "prompt": "Retry the phase and use only valid project paths.",
                    "files_in_scope": ["app.py"],
                    "must_not_change": [".env"],
                    "validation_steps": ["Read the file back"],
                    "reason": "The previous change was outside the project.",
                }
            )
        if "## Write the execution prompt" in prompt:
            return json.dumps(
                {
                    "prompt": "Implement this phase only. Change the files named below.",
                    "files_in_scope": ["app.py", "helper.py"],
                    "must_not_change": [".env", "requirements.txt"],
                    "validation_steps": ["Read the file back"],
                }
            )
        if "Write a compact Markdown phase report" in prompt:
            return json.dumps({"markdown": "## Phase report\n\nReal evidence only."})
        if "Write the final Markdown build report" in prompt:
            return json.dumps({"markdown": "# Build report\n\nReal evidence only."})
        return json.dumps({"prompt": "Continue."})

    return respond


def _setup(
    tmp_path,
    *,
    plan_payload: dict | None = None,
    mcp=None,
    auto_run_tests: bool = False,
    max_attempts: int = 2,
    report_frequency: str = "phase",
    execution=None,
    test_files: dict[str, str] | None = None,
):
    db = Database(tmp_path / "engine.db")
    provider = db.create_provider(
        {
            "id": "planner",
            "name": "Planner",
            "kind": "custom",
            "base_url": "http://127.0.0.1:9/v1",
            "enabled": True,
            "config": {"key_optional": True, "default_model": "test-model"},
        }
    )
    root = tmp_path / "project"
    root.mkdir()
    (root / "app.py").write_text("VALUE = 1\n", encoding="utf-8")
    for name, content in (test_files or {}).items():
        (root / name).write_text(content, encoding="utf-8")
    indexer = ProjectIndexer(db)
    project = indexer.scan(str(root))
    conversation = db.create_conversation(
        "Build",
        provider_id=provider["id"],
        project_id=project["id"],
        workspace_mode="build",
    )
    db.add_message(conversation["id"], "user", "Update VALUE and add a helper")
    db.save_build_config(
        conversation["id"],
        {
            "planner_provider_id": provider["id"],
            "planner_model": "test-model",
            "coding_agent": "opencode",
            "project_id": project["id"],
            "generate_reports": True,
            "report_frequency": report_frequency,
            "customize_phases": False,
            "phase_count": 0,
        },
    )
    responder = _responder(plan_payload or PLAN_TWO_PHASES, execution=execution)
    engine = BuildEngine(
        db,
        _Secrets(),
        mcp or _FakeMCP(),
        indexer,
        test_runner=_TestRunner(db),
        adapter_factory=lambda provider, key: ScriptedAdapter(responder),
        max_attempts=max_attempts,
        auto_run_tests=auto_run_tests,
    )
    return db, engine, conversation, root, project


def _run(engine: BuildEngine, conversation_id: str, controls=None):
    async def collect():
        events = []
        async for event in engine.run(conversation_id, controls or BuildControls()):
            events.append(event)
        return events

    return asyncio.run(collect())


def test_engine_plans_executes_verifies_and_reports_real_changes(tmp_path):
    db, engine, conversation, root, _project = _setup(tmp_path)
    events = _run(engine, conversation["id"])

    kinds = [event.type for event in events]
    assert "plan" in kinds
    assert "phase" in kinds
    assert "verification" in kinds
    assert "report" in kinds
    assert kinds[-1] == "done"

    session = engine.session(conversation["id"])
    assert session["status"] == "completed"
    assert [phase["status"] for phase in session["plan"]["phases"]] == ["completed", "completed"]
    assert len(session["history"]) == 2
    assert session["history"][0]["executed_by"] == "repopilot-workspace"
    assert session["decisions"] == ["Preserved the module name", "Helper kept pure"]
    assert session["files"]["created"] == ["helper.py"]
    assert session["files"]["modified"] == ["app.py"]
    assert len(session["reports"]) == 2
    assert session["reports"][0]["kind"] == "phase"
    assert session["verification"]["status"] == "completed"

    # Real files on disk, not a simulated ledger.
    assert (root / "app.py").read_text(encoding="utf-8") == "VALUE = 2\n"
    assert (root / "helper.py").read_text(encoding="utf-8") == "def helper():\n    return 2\n"

    # The plan was generated by the planner, not synthesised locally.
    plan_event = next(event for event in events if event.type == "plan")
    assert plan_event.data["phase_count"] == 2


def test_engine_retries_then_blocks_when_changes_are_rejected(tmp_path):
    def bad_execution(prompt: str) -> dict:
        return {
            "status": "completed",
            "summary": "Wrote configuration",
            "changes": [{"op": "create", "path": ".env", "content": "SECRET=1\n"}],
            "commands": [],
            "tests": [],
            "errors": [],
            "unresolved": [],
            "remaining": [],
            "decisions": [],
        }

    db, engine, conversation, root, _project = _setup(
        tmp_path, plan_payload=PLAN_ONE_PHASE, execution=bad_execution
    )
    _run(engine, conversation["id"])

    session = engine.session(conversation["id"])
    phase = session["plan"]["phases"][0]
    assert phase["status"] == "blocked"
    assert phase["attempts"] == 2
    assert session["retry_counts"]["phase-1"] == 1
    assert len(session["history"]) == 2
    assert not (root / ".env").exists()
    assert session["files"]["created"] == []
    assert session["status"] == "failed"
    assert any("secret" in error.lower() for error in session["known_errors"])


def test_engine_pauses_after_a_verified_phase_and_resumes_without_repeating_it(tmp_path):
    db, engine, conversation, root, _project = _setup(
        tmp_path, report_frequency="final"
    )
    control = {"pause": False}

    async def first_run():
        events = []
        async for event in engine.run(
            conversation["id"], BuildControls(pause=lambda: control["pause"])
        ):
            events.append(event)
            if event.type == "phase" and event.data.get("status") == "completed":
                control["pause"] = True
        return events

    first = asyncio.run(first_run())
    assert first[-1].data["status"] == "paused"

    session = engine.session(conversation["id"])
    assert session["status"] == "paused"
    assert session["plan"]["phases"][0]["status"] == "completed"
    assert session["plan"]["phases"][1]["status"] == "pending"
    assert len(session["history"]) == 1
    assert session["checkpoint"]["phase_id"] == "phase-1"

    _run(engine, conversation["id"])
    resumed = engine.session(conversation["id"])
    assert resumed["status"] == "completed"
    assert [phase["status"] for phase in resumed["plan"]["phases"]] == ["completed", "completed"]
    phase_one_records = [
        record for record in resumed["history"] if record["phase_id"] == "phase-1"
    ]
    assert len(phase_one_records) == 1
    assert (root / "app.py").read_text(encoding="utf-8") == "VALUE = 2\n"


def test_engine_uses_the_agent_prompt_tool_when_the_connector_exposes_one(tmp_path):
    answer = json.dumps(_phase_execution("phase-1"))
    mcp = _FakeMCP(
        result=ConnectionResult(
            True,
            "connected",
            tools=["agent_prompt"],
            tool_schemas={"agent_prompt": {"properties": {"prompt": {"type": "string"}}}},
        ),
        answer=answer,
    )
    db, engine, conversation, root, _project = _setup(
        tmp_path, plan_payload=PLAN_ONE_PHASE, mcp=mcp
    )
    _run(engine, conversation["id"])

    session = engine.session(conversation["id"])
    assert session["history"][0]["executed_by"] == "mcp:opencode"
    assert session["agent"]["capabilities"]["prompt"] is True
    calls = mcp.connections.calls
    assert calls and calls[0][1] == "agent_prompt"
    assert "Implement this phase only" in calls[0][2]["prompt"]
    assert (root / "app.py").read_text(encoding="utf-8") == "VALUE = 2\n"


def test_engine_runs_detected_project_tests_and_persists_their_result(tmp_path):
    db, engine, conversation, _root, _project = _setup(
        tmp_path,
        plan_payload=PLAN_ONE_PHASE,
        auto_run_tests=True,
        test_files={
            "pytest.ini": "[pytest]\ntestpaths = .\n",
            "test_sample.py": "def test_true():\n    assert True\n",
        },
        execution=lambda prompt: {
            "status": "completed",
            "summary": "Validated without changes",
            "changes": [],
            "commands": [],
            "tests": [],
            "errors": [],
            "unresolved": [],
            "remaining": [],
            "decisions": [],
        },
    )
    _run(engine, conversation["id"])

    session = engine.session(conversation["id"])
    tests = session["verification"]["tests"]
    assert tests["status"] == "passed", tests
    assert tests["command"] == "python -m pytest -q"
    assert session["status"] == "completed"
    runs = db.list_test_runs(_project["id"])
    assert runs and runs[0]["status"] == "passed"


def test_agent_capabilities_come_from_real_tool_names():
    repopilot = analyze_tools(
        ["repopilot_read_file", "repopilot_search_files", "repopilot_run_tests"]
    )
    assert repopilot.read and repopilot.search and repopilot.test
    assert not repopilot.write and not repopilot.prompt and not repopilot.execute

    agent = analyze_tools(
        ["read_file", "write_file", "apply_patch", "run_command", "agent_prompt"]
    )
    assert agent.read and agent.write and agent.delete is False
    assert agent.execute and agent.prompt
    assert agent.write_tools == ["write_file", "apply_patch"]
    assert agent.prompt_tools == ["agent_prompt"]


def test_mcp_disconnect_recovers_without_replaying_prompt(tmp_path):
    class InterruptedMCP(_FakeMCP):
        def __init__(self):
            super().__init__(ConnectionResult(True, "connected"))

            def interrupted(key, name, arguments):
                self.connections.calls.append((key, name, arguments))
                return ConnectionResult(
                    False,
                    "The MCP connection was closed.",
                    ConnectionCategory.DISCONNECTED,
                    retryable=False,
                )

            self.connections.call_tool = interrupted

    mcp = InterruptedMCP()
    db, engine, conversation, _root, project = _setup(
        tmp_path, mcp=mcp, plan_payload=PLAN_ONE_PHASE
    )
    state = engine.create_session(conversation["id"])
    phase = {**PLAN_ONE_PHASE["phases"][0], "id": "phase-1", "attempts": 1}
    profile = {
        "key": "opencode",
        "available": True,
        "can_prompt": True,
        "capabilities": {"prompt_tools": ["agent_prompt"]},
        "tool_schemas": {"agent_prompt": {"properties": {"prompt": {"type": "string"}}}},
    }

    async def execute():
        return await engine._execute_prompt(
            state,
            phase,
            "continue the task",
            profile,
            db.get_provider("planner"),
            "test-model",
            project,
        )

    source, text = asyncio.run(execute())
    assert source == "repopilot-workspace"
    assert json.loads(text)["status"] == "completed"
    assert len(mcp.connections.calls) == 1  # ambiguous MCP request is never replayed
    assert mcp.connections.reconnect_calls == 1
    assert any("Continuing this phase" in event.data.get("message", "") for event in engine._take_retry_events())


def test_build_completes_after_mcp_interruption_without_manual_phase_retry(tmp_path):
    class RecoveringConnections(_FakeConnections):
        def __init__(self):
            super().__init__(ConnectionResult(True, "connected"))
            self.reconnect_calls = 0

        def state(self, key):
            result = ConnectionResult(
                True,
                "connected",
                tools=["agent_prompt"],
                tool_schemas={"agent_prompt": {"properties": {"prompt": {"type": "string"}}}},
            )
            return _FakeState(result)

        def call_tool(self, key, name, arguments):
            self.calls.append((key, name, arguments))
            return ConnectionResult(
                False,
                "The MCP connection was closed.",
                ConnectionCategory.DISCONNECTED,
            )

        def reconnect(self, key):
            self.reconnect_calls += 1
            return ConnectionResult(True, "reconnected", tools=["agent_prompt"])

    mcp = _FakeMCP()
    mcp.connections = RecoveringConnections()
    db, engine, conversation, _root, _project = _setup(
        tmp_path, mcp=mcp, plan_payload=PLAN_ONE_PHASE, max_attempts=1
    )

    events = _run(engine, conversation["id"])
    session = engine.session(conversation["id"])

    assert events[-1].type == "done"
    assert events[-1].data["status"] == "completed"
    assert session["status"] == "completed"
    assert session["plan"]["phases"][0]["status"] == "completed"
    assert mcp.connections.reconnect_calls == 1
    assert len(mcp.connections.calls) == 1
    assert any("MCP reconnected" in row["message"] for row in session["log"])


def test_explicit_mcp_permission_block_is_not_routed_around(tmp_path):
    class BlockedMCP(_FakeMCP):
        def __init__(self):
            super().__init__(ConnectionResult(True, "connected"))
            self.connections.call_tool = lambda *args: ConnectionResult(
                False,
                "Permission denied by policy",
                ConnectionCategory.INVALID_RESPONSE,
            )

    db, engine, conversation, _root, project = _setup(
        tmp_path, mcp=BlockedMCP(), plan_payload=PLAN_ONE_PHASE
    )
    state = engine.create_session(conversation["id"])
    phase = {**PLAN_ONE_PHASE["phases"][0], "id": "phase-1", "attempts": 1}
    profile = {
        "key": "opencode",
        "available": True,
        "can_prompt": True,
        "capabilities": {"prompt_tools": ["agent_prompt"]},
        "tool_schemas": {},
    }

    async def execute():
        return await engine._execute_prompt(
            state,
            phase,
            "continue the task",
            profile,
            db.get_provider("planner"),
            "test-model",
            project,
        )

    with pytest.raises(MCPAgentError, match="Permission denied"):
        asyncio.run(execute())


def test_engine_recovers_a_stopped_build_in_a_new_engine_instance(tmp_path):
    """A stored checkpoint is enough for a fresh engine to continue safely."""

    calls: list[str] = []

    def counting_responder(system: str, prompt: str) -> str:
        if system == EXECUTOR_RULES:
            calls.append("phase-2" if "phase-2 ·" in prompt else "phase-1")
        return _responder(PLAN_TWO_PHASES)(system, prompt)

    db, engine, conversation, root, _project = _setup(tmp_path)
    control = {"stop": False}

    async def interrupted_run():
        events = []
        async for event in engine.run(
            conversation["id"], BuildControls(stop=lambda: control["stop"])
        ):
            events.append(event)
            if event.type == "phase" and event.data.get("status") == "completed":
                control["stop"] = True
        return events

    first = asyncio.run(interrupted_run())
    assert first[-1].type == "done"
    assert first[-1].data["status"] == "stopped"

    stored = engine.session(conversation["id"])
    assert stored["status"] == "stopped"
    assert stored["plan"]["phases"][0]["status"] == "completed"
    assert stored["plan"]["phases"][1]["status"] == "pending"
    assert stored["checkpoint"]["phase_id"] == "phase-1"
    assert len(stored["history"]) == 1

    # A new process only has the database: rebuild the engine from scratch.
    resumed_engine = BuildEngine(
        db,
        _Secrets(),
        _FakeMCP(),
        engine.indexer,
        test_runner=_TestRunner(db),
        adapter_factory=lambda provider, key: ScriptedAdapter(counting_responder),
        max_attempts=2,
        auto_run_tests=False,
    )
    events = _run(resumed_engine, conversation["id"])

    resumed = resumed_engine.session(conversation["id"])
    assert resumed["status"] == "completed"
    assert [phase["status"] for phase in resumed["plan"]["phases"]] == ["completed", "completed"]
    # The verified phase was not executed again, and its file change was kept.
    assert calls == ["phase-2"]
    assert (root / "app.py").read_text(encoding="utf-8") == "VALUE = 2\n"
    assert (root / "helper.py").exists()
    assert [record["phase_id"] for record in resumed["history"]].count("phase-1") == 1
    assert any(event.type == "plan" for event in events)
    # The checkpoint is cleared only once final verification has finished.
    assert resumed["checkpoint"]["phase_id"] == ""
    assert resumed["checkpoint"]["status"] == "completed"


def test_activity_contains_real_phase_file_tool_and_retry_state(tmp_path):
    db, engine, conversation, root, _project = _setup(tmp_path)
    events = _run(engine, conversation["id"])

    session = engine.session(conversation["id"])
    activity = session["activity"]
    assert activity["message"]
    assert activity["action"] in {"finished", "completed", "file_change"}
    assert activity["status"] in {"completed", "running"}
    assert activity["started_at"]
    assert activity["updated_at"]
    assert any(
        event.type == "activity" and event.data.get("files")
        for event in events
    )
    assert any(
        event.type == "activity" and event.data.get("tool")
        for event in events
    )
    assert any(
        event.type == "activity" and event.data.get("action") == "file_change"
        for event in events
    )
    assert (root / "app.py").read_text(encoding="utf-8") == "VALUE = 2\n"


def test_blocked_dependency_is_continued_automatically_once(tmp_path):
    attempts = {"phase-1": 0}

    def flaky_execution(prompt: str) -> dict:
        if "phase-1 ·" in prompt:
            attempts["phase-1"] += 1
            if attempts["phase-1"] == 1:
                return {
                    "status": "completed",
                    "summary": "Incorrect write",
                    "changes": [{"op": "create", "path": ".env", "content": "SECRET=1\n"}],
                    "commands": [],
                    "tests": [],
                    "errors": [],
                    "unresolved": [],
                    "remaining": [],
                    "decisions": [],
                }
        return _phase_execution("phase-2" if "phase-2 ·" in prompt else "phase-1")

    db, engine, conversation, root, _project = _setup(
        tmp_path,
        execution=flaky_execution,
        max_attempts=1,
        report_frequency="final",
    )
    events = _run(engine, conversation["id"])
    session = engine.session(conversation["id"])

    assert session["status"] == "completed"
    assert [phase["status"] for phase in session["plan"]["phases"]] == [
        "completed",
        "completed",
    ]
    assert session["continuation_rounds"] == 1
    assert any(event.type == "status" and event.data.get("status") == "recovering" for event in events)
    assert any(
        event.type == "activity" and event.data.get("action") == "recovering"
        for event in events
    )
    assert not (root / ".env").exists()
    assert (root / "helper.py").exists()


def test_unfinished_dependency_reports_blocked_not_false_partial(tmp_path):
    plan = {
        **PLAN_TWO_PHASES,
        "phases": [
            *PLAN_TWO_PHASES["phases"],
            {
                "name": "Finish the integration",
                "objective": "Use the helper",
                "requirements": ["helper is imported"],
                "instructions": "Import helper.",
                "dependencies": ["phase-2"],
                "expected_outcomes": ["helper imported"],
                "completion_criteria": ["import exists"],
                "testing": [],
            },
        ],
    }

    def blocked_execution(prompt: str) -> dict:
        if "phase-1 ·" in prompt:
            return _phase_execution("phase-1")
        return {
            "status": "completed",
            "summary": "Incorrect write",
            "changes": [{"op": "create", "path": ".env", "content": "SECRET=1\n"}],
            "commands": [],
            "tests": [],
            "errors": [],
            "unresolved": [],
            "remaining": [],
            "decisions": [],
        }

    db, engine, conversation, _root, _project = _setup(
        tmp_path,
        plan_payload=plan,
        execution=blocked_execution,
        max_attempts=1,
        report_frequency="final",
    )
    _run(engine, conversation["id"])
    session = engine.session(conversation["id"])

    assert session["status"] == "blocked"  # not partially_completed
    assert session["continuation_rounds"] == 2
    assert session["plan"]["phases"][0]["status"] == "completed"
    assert session["plan"]["phases"][1]["status"] == "blocked"
    assert session["plan"]["phases"][2]["status"] == "pending"
    assert session["error"]
    assert any(
        "pending" in item or "phase-3" in item
        for item in session["verification"]["incomplete_requirements"]
    )


def test_preflight_blocks_without_a_live_mcp_agent(tmp_path):
    db, engine, conversation, _root, _project = _setup(tmp_path)
    engine.model_executor.adapter_factory = lambda provider, key: HealthAdapter(True)
    result = asyncio.run(engine.preflight(conversation["id"]))

    assert result["status"] == "blocked"
    assert any("MCP" in item or "connector" in item for item in result["missing"])
    assert any(action["category"] == "mcp" for action in result["actions"])


def test_preflight_warns_when_agent_has_no_tools_but_allows_start(tmp_path):
    mcp = _FakeMCP(ConnectionResult(True, "connected", tools=[]))
    db, engine, conversation, _root, _project = _setup(tmp_path, mcp=mcp)
    engine.model_executor.adapter_factory = lambda provider, key: HealthAdapter(True)
    result = asyncio.run(engine.preflight(conversation["id"]))

    assert result["status"] == "warning"
    assert result["warnings"]
    assert not result["missing"]


def test_preflight_blocks_a_provider_that_is_not_reachable(tmp_path):
    mcp = _FakeMCP(ConnectionResult(True, "connected", tools=["agent_prompt"]))
    db, engine, conversation, _root, _project = _setup(tmp_path, mcp=mcp)
    engine.model_executor.adapter_factory = lambda provider, key: HealthAdapter(
        False, "Connection refused"
    )
    result = asyncio.run(engine.preflight(conversation["id"]))

    assert result["status"] == "blocked"
    assert any("Connection refused" in item for item in result["missing"])
    assert any(action["category"] == "providers" for action in result["actions"])


def test_preflight_is_ready_with_live_provider_and_mcp_tools(tmp_path):
    mcp = _FakeMCP(ConnectionResult(True, "connected", tools=["agent_prompt"]))
    db, engine, conversation, _root, _project = _setup(tmp_path, mcp=mcp)
    engine.model_executor.adapter_factory = lambda provider, key: HealthAdapter(True)
    result = asyncio.run(engine.preflight(conversation["id"]))

    assert result["status"] == "ready"
    assert not result["missing"]
    assert any(check["key"] == "provider-health" for check in result["checks"])
    assert any(check["key"] == "agent-health" for check in result["checks"])

