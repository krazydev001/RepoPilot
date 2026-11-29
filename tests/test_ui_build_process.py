from __future__ import annotations

import os
import time
from datetime import datetime, timedelta, timezone

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

pytest.importorskip("PySide6.QtWidgets")

from repopilot.build_engine import BuildEvent
from ui.build_process import BuildProcessBlock


@pytest.fixture(scope="module")
def qapp():
    from PySide6.QtWidgets import QApplication

    from ui.theme import apply_theme

    app = QApplication.instance() or QApplication([])
    apply_theme(app)
    yield app


def iso(minutes_ago: float = 0) -> str:
    return (datetime.now(timezone.utc) - timedelta(minutes=minutes_ago)).isoformat()


def session(status: str = "running", *, updated_minutes_ago: float = 0, **overrides) -> dict:
    phases = [
        {
            "id": "phase-1",
            "index": 1,
            "name": "Write the model",
            "objective": "",
            "status": "completed",
            "attempts": 1,
            "dependencies": [],
        },
        {
            "id": "phase-2",
            "index": 2,
            "name": "Expose the API",
            "objective": "",
            "status": "running" if status in {"running", "planning"} else "failed",
            "attempts": 2,
            "dependencies": ["phase-1"],
            "last_error": "tests failed",
        },
    ]
    data = {
        "session_id": "build-test",
        "conversation_id": "conv-1",
        "status": status,
        "current_phase": "phase-2",
        "created_at": iso(10),
        "updated_at": iso(updated_minutes_ago),
        "plan": {"summary": "Test plan", "phases": phases},
        "log": [],
        "config": {"planner_model": "test-model"},
        "verification": {},
        "error": "",
    }
    data.update(overrides)
    return data


def test_process_block_renders_status_progress_and_phases(qapp):
    block = BuildProcessBlock("conv-1", session("running"))

    assert block.title_label.text() == "Build running"
    assert "1 of 2 phases done" in block.progress_label.text()
    assert "Phase 2" in block.progress_label.text()
    assert "Write the model" in block.phases_label.text()
    assert block.progress_bar.maximum() == 2
    assert block.progress_bar.value() == 1
    assert "test-model" in block.meta_label.text()


def test_process_block_controls_match_the_real_state(qapp):
    running = BuildProcessBlock("conv-1", session("running"))
    running.set_running(True)
    assert running.pause_button.isEnabled() is True
    assert running.stop_button.isVisibleTo(running) is True
    assert running.resume_button.isEnabled() is False

    paused = BuildProcessBlock("conv-1", session("paused"))
    assert paused.resume_button.isEnabled() is True
    assert paused.pause_button.isEnabled() is False
    assert paused.stop_button.isVisibleTo(paused) is False

    failed = BuildProcessBlock("conv-1", session("failed", error="tests failed"))
    assert failed.retry_button.isEnabled() is True
    assert failed.error_label.isVisibleTo(failed) is True
    assert "tests failed" in failed.error_label.text()


def test_process_block_streams_events_into_its_log(qapp):
    block = BuildProcessBlock("conv-1", session("running"))
    block.set_running(True)

    block.apply_event("status", {"status": "running", "detail": "Planning"})
    block.apply_event("phase", {"index": 1, "total": 2, "name": "Write", "status": "running"})
    block.apply_event("log", {"level": "error", "message": "Apply rejected"})
    block.apply_event("done", {"status": "completed", "summary": "All good"})

    text = block.log_view.toPlainText()
    assert "Status: Running · Planning" in text
    assert "Phase 1/2" in text
    assert "Apply rejected" in text
    assert "Build finished · Completed" in text
    assert block.log_view.isVisibleTo(block) is True


def test_process_block_collapse_round_trip(qapp):
    block = BuildProcessBlock("conv-1", session("running"))

    assert block.is_collapsed() is False
    block.toggle_collapsed()
    assert block.is_collapsed() is True
    assert block.body.isVisibleTo(block) is False
    block.toggle_collapsed()
    assert block.body.isVisibleTo(block) is True


def test_process_block_marks_a_stale_session_actionable(qapp):
    block = BuildProcessBlock("conv-1", session("running", updated_minutes_ago=40))
    block.set_stale(True)

    assert block.resume_button.isEnabled() is True
    assert block.status_chip.text() == "Running"
    assert "No worker is running" in block.note_label.text()
    assert "stopped responding" in block.progress_label.text()


class _FakeEngine:
    """A deterministic engine used to exercise the real chat build lifecycle."""

    def __init__(self, ctx):
        self.ctx = ctx
        self.run_count = 0

    def create_session(self, conversation_id: str) -> dict:
        state = {
            "session_id": "build-fake",
            "conversation_id": conversation_id,
            "status": "idle",
            "current_phase": "",
            "plan": None,
            "log": [],
            "files": {},
            "created_at": iso(),
            "updated_at": iso(),
            "config": {"planner_model": "fake-model"},
            "verification": {},
        }
        self.ctx.db.save_build_session(conversation_id, state)
        return state

    def _state(self, conversation_id: str) -> dict:
        row = self.ctx.db.get_build_session(conversation_id)
        return row["state"]

    async def run(self, conversation_id: str, controls=None):
        self.run_count += 1
        state = self._state(conversation_id)
        state["status"] = "running"
        state["current_phase"] = "phase-1"
        state["plan"] = {
            "summary": "Fake plan",
            "phases": [
                {
                    "id": "phase-1",
                    "index": 1,
                    "name": "Write the file",
                    "objective": "",
                    "status": "running",
                    "attempts": 1,
                    "dependencies": [],
                }
            ],
        }
        state["updated_at"] = iso()
        self.ctx.db.save_build_session(conversation_id, state)
        yield BuildEvent("status", {"status": "running", "detail": "Planning"})
        yield BuildEvent(
            "phase", {"index": 1, "total": 1, "name": "Write the file", "status": "running"}
        )

        state = self._state(conversation_id)
        state["status"] = "completed"
        state["current_phase"] = ""
        state["plan"]["phases"][0]["status"] = "completed"
        state["verification"] = {"status": "completed", "summary": "Verified", "ok": True}
        state["updated_at"] = iso()
        self.ctx.db.save_build_session(conversation_id, state)
        yield BuildEvent(
            "verification",
            {"ok": True, "final": True, "status": "completed", "summary": "Verified"},
        )
        yield BuildEvent("done", {"status": "completed", "summary": "Verified"})

    def reset_phase(self, conversation_id: str) -> None:
        return None

    def fail_session(self, conversation_id: str, message: str, phase_id: str = ""):
        state = self._state(conversation_id)
        state["status"] = "failed"
        state["error"] = message
        state["current_phase"] = ""
        self.ctx.db.save_build_session(conversation_id, state)
        return state


@pytest.fixture
def build_env(qapp, tmp_path, monkeypatch):
    from ui.chat_page import ChatPage
    from ui.context import build_context

    ctx = build_context(tmp_path / "build.db")
    provider = ctx.db.create_provider(
        {
            "name": "Provider",
            "kind": "openai",
            "base_url": "https://example.invalid/v1",
            "enabled": True,
            "config": {"key_optional": True, "default_model": "fake-model"},
        }
    )
    project_root = tmp_path / "project"
    project_root.mkdir()
    (project_root / "app.py").write_text("print('hi')\n", encoding="utf-8")
    project = ctx.db.create_project(
        {"name": "Project", "root_path": str(project_root), "file_count": 1}
    )
    engine = _FakeEngine(ctx)
    monkeypatch.setattr(ctx, "build_engine", lambda: engine)
    monkeypatch.setattr(
        "ui.chat_page.available_agents",
        lambda: [{"id": "opencode", "name": "OpenCode", "detected": True}],
    )
    page = ChatPage(ctx)
    page.set_project(str(project["id"]))
    page.composer.set_intent("build")
    return ctx, provider, project, engine, page


def _wait_for(predicate, timeout: float = 15.0) -> bool:
    from PySide6.QtWidgets import QApplication

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        QApplication.processEvents()
        if predicate():
            return True
        time.sleep(0.02)
    QApplication.processEvents()
    return predicate()


def test_a_build_started_in_chat_renders_a_live_process_block(build_env):
    ctx, provider, project, engine, page = build_env
    try:
        page.start_build_task("Write the file")

        assert _wait_for(lambda: page._build_worker is None)
        assert engine.run_count == 1
        assert page.conversation_id is not None
        assert isinstance(page._build_block, BuildProcessBlock)
        block = page._build_block
        assert "Completed" in block.status_chip.text()
        assert block.log_view.toPlainText()
        assert page.composer.is_locked() is False
        session = ctx.db.get_build_session(page.conversation_id)["state"]
        assert session["status"] == "completed"
    finally:
        page.deleteLater()


def test_a_failed_build_worker_never_leaves_a_running_session(build_env):
    ctx, provider, project, engine, page = build_env
    try:
        page.start_build_task("Write the file")
        assert _wait_for(lambda: page._build_worker is None)
        conversation_id = page.conversation_id

        state = ctx.db.get_build_session(conversation_id)["state"]
        state["status"] = "running"
        ctx.db.save_build_session(conversation_id, state)

        page._on_build_failed("The worker crashed")

        stored = ctx.db.get_build_session(conversation_id)["state"]
        assert stored["status"] == "failed"
        assert "The worker crashed" in stored["error"]
        assert page._build_block is not None
        assert page._build_block.status_chip.text() == "Failed"
        assert page.composer.is_locked() is False
    finally:
        page.deleteLater()


def test_reopening_a_stale_build_marks_it_interrupted(build_env):
    ctx, provider, project, engine, page = build_env
    try:
        conversation = ctx.db.create_conversation(
            "Stale build", provider_id=str(provider["id"]), project_id=str(project["id"])
        )
        conversation_id = str(conversation["id"])
        state = session("running", updated_minutes_ago=90)
        state["conversation_id"] = conversation_id
        ctx.db.save_build_session(conversation_id, state)

        page.open_conversation(conversation_id)

        block = page._build_block
        assert block is not None
        assert block._stale is True
        assert block.resume_button.isEnabled() is True
        assert "No worker is running" in block.note_label.text()
    finally:
        page.deleteLater()
