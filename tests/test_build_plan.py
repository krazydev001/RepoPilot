from __future__ import annotations

import json

import pytest

from repopilot.build_plan import (
    BLOCKED,
    COMPLETED,
    PENDING,
    PlanError,
    extract_json,
    final_report_markdown,
    next_action,
    parse_plan,
    phase_report_markdown,
    progress,
)


def _plan_payload() -> dict:
    return {
        "summary": "Two phases",
        "technologies": ["Python"],
        "phases": [
            {
                "name": "Add the model",
                "objective": "Add the data model",
                "requirements": ["Model validates input"],
                "instructions": "Create models.py",
                "dependencies": [],
                "expected_outcomes": ["models.py exists"],
                "completion_criteria": ["tests for the model pass"],
                "testing": ["pytest"],
            },
            {
                "id": "wire-api",
                "name": "Wire the API",
                "objective": "Expose the model",
                "requirements": "Add the route\nSerialize the response",
                "instructions": "Update app.py",
                "dependencies": ["phase-1", "Add the model"],
                "expected_outcomes": ["GET /items works"],
                "completion_criteria": ["request test passes"],
                "testing": ["pytest"],
            },
        ],
    }


def test_extract_json_handles_fences_prose_and_braces_in_strings():
    fenced = "Here you go:\n```json\n{\"a\": 1}\n```"
    assert extract_json(fenced) == {"a": 1}
    prose = 'Plan: {"summary": "use } carefully", "phases": []} trailing'
    assert extract_json(prose)["summary"] == "use } carefully"
    with pytest.raises(PlanError):
        extract_json("no json here")
    with pytest.raises(PlanError):
        extract_json("")


def test_parse_plan_normalizes_fields_and_dependencies():
    plan = parse_plan(json.dumps(_plan_payload()), requested_phase_count=2)

    assert plan["phase_count"] == 2
    assert plan["requested_phase_count"] == 2
    assert plan["phases"][0]["id"] == "phase-1"
    assert plan["phases"][1]["id"] == "wire-api"
    assert plan["phases"][1]["dependencies"] == ["phase-1"]
    assert plan["phases"][1]["requirements"] == ["Add the route", "Serialize the response"]
    assert plan["phases"][0]["status"] == PENDING
    assert plan["technologies"] == ["Python"]
    assert plan["warnings"] == []


def test_parse_plan_drops_unknown_self_and_forward_dependencies():
    payload = _plan_payload()
    payload["phases"][0]["dependencies"] = ["phase-1", "phase-2", "not-a-phase"]
    plan = parse_plan(json.dumps(payload))
    assert plan["phases"][0]["dependencies"] == []
    assert any("unknown dependency" in warning for warning in plan["warnings"])
    assert any("itself" in warning for warning in plan["warnings"])
    assert any("later phase" in warning for warning in plan["warnings"])


def test_parse_plan_rejects_unusable_answers():
    with pytest.raises(PlanError, match="no phases"):
        parse_plan({"phases": []})
    with pytest.raises(PlanError, match="no phases"):
        parse_plan({"summary": "empty"})
    with pytest.raises(PlanError, match="neither an objective nor instructions"):
        parse_plan({"phases": [{"name": "Empty"}]})
    with pytest.raises(PlanError, match="JSON"):
        parse_plan("just prose")


def test_progress_and_next_action_follow_real_statuses():
    plan = parse_plan(json.dumps(_plan_payload()))
    phases = plan["phases"]
    assert progress(phases)["finished"] == 0
    assert next_action(phases)["phase"]["id"] == "phase-1"

    phases[0]["status"] = COMPLETED
    counts = progress(phases)
    assert counts["finished"] == 1
    assert counts["percent"] == 50
    assert next_action(phases)["phase"]["id"] == "wire-api"

    phases[0]["status"] = BLOCKED
    action = next_action(phases)
    assert action["phase"] is None
    assert action["reason"] == "blocked"
    assert action["blocked"] == ["wire-api"]

    phases[0]["status"] = COMPLETED
    phases[1]["status"] = COMPLETED
    assert next_action(phases)["reason"] == "complete"


def test_reports_contain_only_supplied_evidence():
    phase = {
        "id": "phase-1",
        "index": 1,
        "name": "Add the model",
        "objective": "Add the data model",
        "status": COMPLETED,
    }
    result = {
        "summary": "Created models.py",
        "tests": [{"name": "pytest", "result": "ok"}],
        "errors": ["one warning"],
        "remaining": [],
    }
    files = {"created": ["models.py"], "modified": [], "deleted": []}
    verification = {"phase_completed": True, "reason": "evidenced"}

    markdown = phase_report_markdown(phase, result, verification, files)
    assert "Add the model" in markdown
    assert "models.py" in markdown
    assert "one warning" in markdown
    assert "Verification: passed" in markdown

    session = {
        "task": "Build the feature",
        "plan": {"summary": "Two phases", "phases": [phase]},
        "files": files,
        "history": [{"phase_id": "phase-1"}],
        "decisions": ["Kept the public API"],
        "status": COMPLETED,
    }
    final = final_report_markdown(session, {"status": COMPLETED, "summary": "Done"}, {"status": "passed"})
    assert "Build the feature" in final
    assert "Kept the public API" in final
    assert "models.py" in final
    assert "Execution records: 1" in final
