from __future__ import annotations

import os
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

pytest.importorskip("PySide6.QtWidgets")


@pytest.fixture(scope="module")
def qapp():
    from PySide6.QtWidgets import QApplication

    from ui.theme import apply_theme

    app = QApplication.instance() or QApplication([])
    apply_theme(app)
    yield app


def wait_for(app, predicate, timeout: float = 20.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        app.processEvents()
        if predicate():
            return True
        time.sleep(0.02)
    return False


def make_project(root: Path) -> None:
    (root / "src").mkdir()
    (root / "src" / "app.py").write_text(
        "from fastapi import FastAPI\n\napp = FastAPI()\n\n"
        "def handler(value):\n    return eval(value)\n",
        encoding="utf-8",
    )
    (root / "tests").mkdir()
    (root / "tests" / "test_app.py").write_text(
        "def test_ok():\n    assert True\n", encoding="utf-8"
    )
    (root / "pyproject.toml").write_text(
        "[project]\nname='sample'\ndependencies=['fastapi', 'pytest']\n", encoding="utf-8"
    )
    git = pytest.importorskip("git")
    repo = git.Repo.init(root)
    with repo.config_writer() as config:
        config.set_value("user", "name", "RepoPilot Test")
        config.set_value("user", "email", "test@example.com")
    repo.index.add(["src/app.py", "tests/test_app.py", "pyproject.toml"])
    repo.index.commit("Initial project")


def test_attach_scan_and_pages_update(qapp, tmp_path):
    from ui.context import build_context
    from ui.main_window import MainWindow

    project_path = tmp_path / "workspace"
    project_path.mkdir()
    make_project(project_path)

    ctx = build_context(tmp_path / "workflow.db")
    window = MainWindow(ctx)
    try:
        window.projects_page.attach_folder_path(str(project_path))
        assert wait_for(qapp, lambda: window.projects_page.project is not None)
        assert wait_for(qapp, lambda: window.projects_page._scan_task is None)

        project = window.projects_page.project
        assert project is not None
        assert project["file_count"] >= 3
        assert window.projects_page.list.count() == 1
        assert "workspace" in window.projects_page.overview.toHtml()

        assert window.chat_page.project_id == project["id"]
        assert window.chat_page.project_button.text().startswith("Project:")
        assert window.review_page.widget.project["id"] == project["id"]
        assert window.testing_page.widget.project["id"] == project["id"]
        assert window.projects_page.git_tab.project["id"] == project["id"]

        testing = window.testing_page.widget
        assert wait_for(qapp, lambda: testing.plan_combo.count() > 0)
        plan_text = testing.plan_combo.currentText()
        assert "pytest" in plan_text.lower()

        git_panel = window.projects_page.git_tab
        assert wait_for(qapp, lambda: git_panel.branch_badge.text() != "")
        assert git_panel._status.get("branch")

        # Reviews render real static findings for the fixture code.
        review = window.review_page.widget
        review.run_review()
        assert wait_for(qapp, lambda: review._report is not None)
        report = review._report
        assert report["project_id"] == project["id"]
        assert any(finding["rule"] == "py-eval" for finding in report["findings"])

        # The welcome suggestions route to real pages.
        window.chat_page.new_chat()
        window.chat_page.set_project(project["id"])
        window.chat_page._suggestion("review")
        assert window.stack.currentWidget() is window.review_page
    finally:
        window.close()


def test_conversation_opens_in_transcript(qapp, tmp_path):
    from ui.context import build_context
    from ui.main_window import MainWindow

    ctx = build_context(tmp_path / "history.db")
    provider = ctx.db.list_providers()[0]
    ctx.db.set_selected_model(provider["id"], "saved-model")
    conversation = ctx.db.create_conversation("Saved chat", provider_id=provider["id"])
    ctx.db.add_message(conversation["id"], "user", "What does this project do?")
    ctx.db.add_message(
        conversation["id"],
        "assistant",
        "It is a sample project.",
        meta={"provider_name": provider["name"], "model": "saved-model"},
    )

    window = MainWindow(ctx)
    try:
        window.open_conversation(str(conversation["id"]))
        assert window.chat_page.conversation_id == conversation["id"]
        assert window.chat_page.title_label.text() == "Saved chat"
        assert window.sidebar.list.count() == 1
        # Two message rows plus the trailing stretch.
        assert window.chat_page.transcript._layout.count() >= 3

        window.rename_conversation(str(conversation["id"]), "Renamed chat")
        assert window.chat_page.title_label.text() == "Renamed chat"
        assert window.sidebar.list.item(0).text() == "Renamed chat"

        window.sidebar.search.setText("zzzz")
        assert window.sidebar.list.item(0).isHidden()
        window.sidebar.search.setText("renamed")
        assert not window.sidebar.list.item(0).isHidden()
    finally:
        window.close()
