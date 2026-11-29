from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

pytest.importorskip("PySide6.QtWidgets")

from PySide6.QtWidgets import QLabel

from repopilot.build import BUILD_MODE, BuildConfigError, available_agents


@pytest.fixture(scope="module")
def qapp():
    from PySide6.QtWidgets import QApplication

    from ui.theme import apply_theme

    app = QApplication.instance() or QApplication([])
    apply_theme(app)
    yield app


def seeded_context(tmp_path):
    from ui.context import build_context

    ctx = build_context(tmp_path / "build-ui.db")
    provider = ctx.db.create_provider(
        {
            "id": "planner-provider",
            "name": "Planner provider",
            "kind": "custom",
            "base_url": "http://127.0.0.1:9/v1",
            "enabled": True,
            "config": {"key_optional": True, "default_model": "planner-model"},
        }
    )
    ctx.db.set_selected_model(provider["id"], "planner-model")
    project = ctx.db.create_project(
        {"id": "project-1", "name": "Demo project", "root_path": str(tmp_path / "demo")}
    )
    return ctx, provider, project


def valid_config(project_id: str = "project-1") -> dict:
    return {
        "planner_provider_id": "planner-provider",
        "planner_model": "planner-model",
        "coding_agent": "opencode",
        "project_id": project_id,
        "generate_reports": True,
        "report_frequency": "phase",
        "customize_phases": True,
        "phase_count": 7,
    }


def test_build_config_dialog_uses_real_data_and_validates(qapp, tmp_path):
    from ui.build_config_dialog import BuildConfigDialog

    ctx, _provider, _project = seeded_context(tmp_path)
    dialog = BuildConfigDialog(ctx)
    try:
        assert dialog.provider_combo.count() == 1
        assert dialog.project_combo.findData("project-1") >= 0
        assert dialog.agent_combo.count() == len(available_agents())

        dialog.project_combo.setCurrentIndex(dialog.project_combo.findData("project-1"))
        dialog.reports_check.setChecked(True)
        dialog._report_buttons["phase"].setChecked(True)
        dialog.phases_check.setChecked(True)
        dialog.phase_spin.setValue(7)
        result = dialog.config()
        assert result["planner_model"] == "planner-model"
        assert result["report_frequency"] == "phase"
        assert result["phase_count"] == 7

        dialog.project_combo.setCurrentIndex(0)
        with pytest.raises(BuildConfigError, match="project"):
            dialog.config()
    finally:
        dialog.deleteLater()


def test_build_page_persists_config_task_and_empty_future_slots(qapp, tmp_path):
    from ui.build_page import BuildPage

    ctx, _provider, _project = seeded_context(tmp_path)
    page = BuildPage(ctx)
    try:
        page.apply_config(valid_config())
        conversation_id = page.conversation_id
        assert conversation_id
        saved = ctx.db.get_conversation(conversation_id)
        assert saved["workspace_mode"] == BUILD_MODE
        assert saved["provider_id"] == "planner-provider"
        assert ctx.db.get_build_config(conversation_id)["phase_count"] == 7

        assert "After every phase" in page._summary_fields["reports"].text()
        assert "7 phases" in page._summary_fields["phases"].text()
        assert "No phases yet" in [label.text() for label in page.findChildren(QLabel)]
        assert "No agent activity yet" in [label.text() for label in page.findChildren(QLabel)]

        page.task_edit.setPlainText("Implement the billing flow")
        page.save_task()
        messages = ctx.db.list_messages(conversation_id)
        assert [message["role"] for message in messages] == ["user"]
        assert messages[0]["meta"]["kind"] == "build_task"
        assert ctx.db.get_conversation(conversation_id)["title"] == "Implement the billing flow"

        page.new_build()
        page.open_conversation(conversation_id)
        assert page.task_edit.toPlainText() == "Implement the billing flow"
        assert page._summary_fields["planner"].text().startswith("Planner provider")
    finally:
        page.deleteLater()


def test_main_window_routes_build_and_chat_conversations(qapp, tmp_path, monkeypatch):
    from ui.context import build_context
    from ui.main_window import MainWindow

    ctx, _provider, project = seeded_context(tmp_path)
    build = ctx.db.create_conversation(
        "Build session", provider_id="planner-provider", project_id=project["id"], workspace_mode=BUILD_MODE
    )
    ctx.db.save_build_config(build["id"], valid_config())
    ctx.db.add_message(build["id"], "user", "Original build task")
    chat = ctx.db.create_conversation("Plain chat")

    window = MainWindow(ctx)
    try:
        window.open_conversation(build["id"])
        assert window.stack.currentWidget() is window.build_page
        assert window.build_page.title_label.text() == "Build session"
        assert window.chat_page.workspace_switch.current_mode() == BUILD_MODE
        assert window.icon_rail._nav_buttons["build"].isChecked()

        window.chat_page.workspace_switch.buttons["chat"].click()
        assert window.stack.currentWidget() is window.chat_page
        assert ctx.db.get_setting("workspace_mode") == "chat"

        window.icon_rail._nav_buttons["build"].click()
        assert window.stack.currentWidget() is window.build_page

        window.open_conversation(chat["id"])
        assert window.stack.currentWidget() is window.chat_page
        assert window.chat_page.conversation_id == chat["id"]

        monkeypatch.setattr(window, "open_build_config", lambda: None)
        window.new_build()
        assert window.stack.currentWidget() is window.build_page
        assert window.build_page.conversation_id is None
        assert ctx.db.get_setting("workspace_mode") == BUILD_MODE
    finally:
        window.close()


def test_sidebar_project_click_opens_project_without_hiding_chats(qapp, tmp_path):
    from ui.sidebar import Sidebar

    ctx, _provider, project = seeded_context(tmp_path)
    linked = ctx.db.create_conversation("Linked chat", project_id=project["id"])
    other = ctx.db.create_conversation("Other chat")
    sidebar = Sidebar()
    try:
        sidebar.set_projects(ctx.db.list_projects())
        sidebar.set_conversations(
            [
                {"id": linked["id"], "title": "Linked chat", "project_id": project["id"]},
                {"id": other["id"], "title": "Other chat", "project_id": None},
            ]
        )
        opened: list[str] = []
        sidebar.project_opened.connect(opened.append)
        assert sidebar.list.count() == 2
        sidebar.project_list.itemClicked.emit(sidebar.project_list.item(0))
        assert opened == [project["id"]]
        items = [sidebar.list.item(row) for row in range(sidebar.list.count())]
        assert all(not item.isHidden() for item in items)
    finally:
        sidebar.deleteLater()


def test_build_page_renders_a_saved_plan_progress_and_controls(qapp, tmp_path):
    from ui.build_page import BuildPage

    ctx, _provider, _project = seeded_context(tmp_path)
    page = BuildPage(ctx)
    try:
        page.apply_config(valid_config())
        assert page.conversation_id
        session = {
            "session_id": "build-test",
            "conversation_id": page.conversation_id,
            "status": "paused",
            "current_phase": "phase-2",
            "plan": {
                "summary": "Two phases",
                "phases": [
                    {
                        "id": "phase-1",
                        "index": 1,
                        "name": "Add the model",
                        "objective": "Create models.py",
                        "status": "completed",
                        "attempts": 1,
                        "dependencies": [],
                    },
                    {
                        "id": "phase-2",
                        "index": 2,
                        "name": "Wire the API",
                        "objective": "Expose the model",
                        "status": "running",
                        "attempts": 1,
                        "dependencies": ["phase-1"],
                    },
                ],
            },
            "history": [],
            "files": {"created": ["models.py"], "modified": ["app.py"], "deleted": []},
            "log": [
                {
                    "at": "2026-01-01T00:00:00+00:00",
                    "level": "planner",
                    "message": "Plan ready with 2 phases.",
                }
            ],
            "agent": {
                "name": "OpenCode",
                "status": "connected",
                "capabilities": {"read": True, "write": False, "prompt": False},
            },
            "reports": [],
            "retry_counts": {},
        }
        ctx.db.save_build_session(page.conversation_id, session)
        page.open_conversation(page.conversation_id)

        assert page.status_pill.text() == "Paused"
        assert page.progress_bar.maximum() == 2
        assert page.progress_bar.value() == 1
        assert "1 of 2 phases verified" in page.progress_label.text()
        assert page.phase_state.isHidden()
        assert not page.phase_list.isHidden()
        assert "models.py" in page.files_summary.text()
        assert not page.log_view.isHidden()
        assert "Plan ready" in page.log_view.toPlainText()
        assert "workspace adapter" in page.activity_summary.text()
        assert page.resume_button.isEnabled()
        assert not page.pause_button.isEnabled()
        assert page.details_button.isEnabled()
        assert "Wire the API" in page.current_title.text()

        session["plan"]["phases"][0]["status"] = "failed"
        ctx.db.save_build_session(page.conversation_id, session)
        page.open_conversation(page.conversation_id)
        assert page.retry_button.isEnabled()
    finally:
        page.deleteLater()
