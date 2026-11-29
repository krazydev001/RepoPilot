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

        assert window.chat_page.project_id == project["id"]
        assert window.chat_page.project_button.text().startswith("Project:")
        assert not hasattr(window, "testing_page")
        assert "testing" not in window._pages
        assert "testing" not in window.icon_rail._nav_buttons
        assert "testing" not in window.sidebar._nav_buttons

        # Clicking the attached project opens its dedicated details workspace.
        window.projects_page.list.itemClicked.emit(window.projects_page.list.item(0))
        assert window.stack.currentWidget() is window.project_details
        assert window.project_details.project["id"] == project["id"]
        assert wait_for(qapp, lambda: window.project_details.file_tree.topLevelItemCount() > 0)
        names = [
            window.project_details.file_tree.topLevelItem(row).text(0)
            for row in range(window.project_details.file_tree.topLevelItemCount())
        ]
        assert "src" in names
        assert "pyproject.toml" in names
        assert wait_for(qapp, lambda: bool(window.project_details._info_values["Branch"].text()))

        # Standalone Testing has no navigation, page, or welcome entry point.
        from ui.chat_view import WelcomeView

        assert all(key != "tests" for key, _text, _icon in WelcomeView.SUGGESTIONS)
        window.show_page("chat")
        window.chat_page.new_chat()
        window.chat_page.set_project(project["id"])
        window.chat_page._suggestion("tests")
        assert window.stack.currentWidget() is window.chat_page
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
