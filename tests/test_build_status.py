from __future__ import annotations

from datetime import datetime, timedelta, timezone

from ui.build_status import (
    controls_state,
    event_entry,
    headline,
    is_stale,
    phase_entries,
    progress_line,
    progress_summary,
    session_note,
    status_label,
    tone,
)


def session(status: str = "running", **overrides) -> dict:
    data = {
        "session_id": "build-1",
        "conversation_id": "c1",
        "status": status,
        "current_phase": "phase-2",
        "created_at": (datetime.now(timezone.utc) - timedelta(minutes=3)).isoformat(),
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "plan": {
            "summary": "Two phases",
            "phases": [
                {
                    "id": "phase-1",
                    "index": 1,
                    "name": "Model",
                    "objective": "Add the model",
                    "status": "completed",
                    "attempts": 1,
                    "dependencies": [],
                },
                {
                    "id": "phase-2",
                    "index": 2,
                    "name": "API",
                    "objective": "Expose it",
                    "status": "running",
                    "attempts": 2,
                    "dependencies": ["phase-1"],
                },
            ],
        },
        "log": [],
        "config": {"planner_model": "test-model"},
        "verification": {},
    }
    data.update(overrides)
    return data


def test_status_label_and_tone_cover_every_final_state():
    assert status_label("") == "Ready to plan"
    assert status_label("completed_with_issues") == "Completed with issues"
    assert tone({"status": "completed"}) == "completed"
    assert tone({"status": "failed"}) == "failed"
    assert tone({"status": "paused"}) == "paused"
    assert tone(None) == "idle"
    assert headline({"status": "running"}) == "Build running"
    assert headline(None) == "Build not started"


def test_progress_uses_only_stored_phase_statuses():
    summary = progress_summary(session())

    assert summary["total"] == 2
    assert summary["finished"] == 1
    assert summary["percent"] == 50
    assert summary["current_name"] == "API"
    assert summary["attempt"] == 2
    assert summary["line"] == "1 of 2 phases done · 50%"
    assert "Phase 2 · API" in progress_line(session())

    entries = phase_entries(session())
    assert [entry["label"] for entry in entries] == ["done", "running"]
    assert entries[1]["current"] is True


def test_progress_reports_failed_and_blocked_phases():
    data = session(status="failed")
    data["plan"]["phases"][1]["status"] = "blocked"
    summary = progress_summary(data)

    assert summary["failed"] == 1
    assert "1 failed/blocked" in summary["line"]


def test_controls_disable_unsafe_actions_while_running():
    running = controls_state(session(status="running"), running=True)
    assert running["pause"] is True
    assert running["stop"] is True
    assert running["resume"] is False
    assert running["retry"] is False
    assert running["details"] is True

    paused = controls_state(session(status="paused"), running=False)
    assert paused["pause"] is False
    assert paused["resume"] is True
    assert paused["stop"] is False


def test_retry_is_enabled_only_after_a_failed_or_blocked_phase():
    clean = controls_state(session(status="completed"), running=False)
    assert clean["retry"] is False

    failed = session(status="failed")
    failed["plan"]["phases"][1]["status"] = "failed"
    assert controls_state(failed, running=False)["retry"] is True


def test_stale_detection_flags_a_running_session_with_no_recent_state():
    fresh = session(status="running")
    assert is_stale(fresh) is False

    old = session(
        status="running",
        updated_at=(datetime.now(timezone.utc) - timedelta(minutes=30)).isoformat(),
    )
    assert is_stale(old) is True
    assert "Resume" in session_note(old, running=False)

    finished = session(
        status="completed",
        updated_at=(datetime.now(timezone.utc) - timedelta(days=1)).isoformat(),
    )
    assert is_stale(finished) is False


def test_event_mapping_covers_every_engine_event():
    mapped = {
        kind: event_entry(kind, data)
        for kind, data in (
            ("status", {"status": "running", "detail": "Phase 1"}),
            ("plan", {"phase_count": 2, "warnings": ["x"]}),
            ("phase", {"index": 2, "total": 3, "name": "API", "status": "completed", "attempt": 1}),
            ("progress", {"finished": 1, "total": 3, "percent": 33}),
            ("prompt", {"phase_id": "phase-1", "attempt": 1}),
            ("agent", {"name": "OpenCode", "status": "connected"}),
            ("log", {"level": "error", "message": "Apply rejected"}),
            ("files", {"created": ["a.py"], "modified": ["b.py"], "deleted": []}),
            ("verification", {"ok": False, "final": True, "status": "failed", "reason": "tests"}),
            ("report", {"kind": "final"}),
            ("error", {"message": "Planner unavailable"}),
            ("done", {"status": "failed", "summary": "One phase failed"}),
        )
    }

    assert all(mapped.values())
    assert "Phase 1" in mapped["status"]["text"]
    assert mapped["plan"]["level"] == "warn"
    assert mapped["phase"]["level"] == "success"
    assert mapped["progress"]["text"] == "Progress 1/3 (33%)"
    assert mapped["agent"]["text"].startswith("Agent OpenCode")
    assert mapped["log"]["level"] == "error"
    assert "1 created" in mapped["files"]["text"]
    assert mapped["verification"]["text"].startswith("Final verification")
    assert mapped["report"]["text"] == "Final report ready"
    assert mapped["error"]["level"] == "error"
    assert mapped["done"]["level"] == "error"
    assert event_entry("unknown", {}) is None


def test_event_mapping_adds_a_clock_stamp_when_available():
    entry = event_entry("error", {"message": "boom"}, "2026-01-01T10:11:12+00:00")

    assert entry is not None
    assert len(entry["at"]) == 8
    assert entry["text"] == "boom"
