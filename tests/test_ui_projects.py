from __future__ import annotations

import os
import shutil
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


def wait_for(app, predicate, timeout: float = 15.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        app.processEvents()
        if predicate():
            return True
        time.sleep(0.02)
    return False


def make_project(root: Path) -> None:
    (root / "src").mkdir(parents=True)
    (root / "src" / "app.py").write_text("print('hello')\n", encoding="utf-8")
    (root / "README.md").write_text(
        "# Demo\n\nA small project used to verify the details workspace.\n", encoding="utf-8"
    )
    (root / "pyproject.toml").write_text(
        "[project]\nname='demo'\ndependencies=['pytest']\n", encoding="utf-8"
    )
    # These must never appear in the explorer or in metadata.
    (root / ".env").write_text("TOKEN=do-not-show\n", encoding="utf-8")
    (root / "node_modules").mkdir()
    (root / "node_modules" / "left-pad.js").write_text("module.exports = 1\n", encoding="utf-8")


def test_project_details_reads_real_files_and_metadata(qapp, tmp_path):
    from ui.context import build_context
    from ui.project_details import ProjectDetailsPage

    ctx = build_context(tmp_path / "details.db")
    root = tmp_path / "demo"
    make_project(root)
    project = ctx.indexer.scan(str(root))
    page = ProjectDetailsPage(ctx)
    try:
        page.open_project(project["id"])
        assert page.title_label.text() == "demo"
        assert page.path_label.text() == project["root_path"]
        assert [page.tabs.tabText(i) for i in range(page.tabs.count())] == [
            "Files",
            "Activity",
            "Git",
        ]
        assert wait_for(qapp, lambda: page.file_tree.topLevelItemCount() > 0)

        names = [
            page.file_tree.topLevelItem(row).text(0)
            for row in range(page.file_tree.topLevelItemCount())
        ]
        assert names[0] == "src"
        assert "README.md" in names
        assert "pyproject.toml" in names
        assert ".env" not in names
        assert "node_modules" not in names

        src = next(
            page.file_tree.topLevelItem(row)
            for row in range(page.file_tree.topLevelItemCount())
            if page.file_tree.topLevelItem(row).text(0) == "src"
        )
        assert wait_for(qapp, lambda: page._dir_task is None)
        page.file_tree.itemDoubleClicked.emit(src, 0)
        assert wait_for(qapp, lambda: page.crumb_label.text().endswith("src"))
        assert wait_for(qapp, lambda: page.file_tree.topLevelItemCount() == 1)
        assert page.file_tree.topLevelItem(0).text(0) == "app.py"

        page.up_button.click()
        assert wait_for(qapp, lambda: page.file_tree.topLevelItemCount() == 3)

        assert page._info_values["Location"].text() == project["root_path"]
        assert page._info_values["Files"].text() == "3"
        assert page._info_values["Folders"].text() == "1"
        assert page._info_values["Project type"].text() == "Python"
        assert page._info_values["Frameworks"].text() == "pytest"

        assert wait_for(
            qapp,
            lambda: page.description_label.text()
            == "A small project used to verify the details workspace.",
        )
        assert not page.description_label.isHidden()
    finally:
        page.shutdown()
        page.deleteLater()


def test_missing_folder_is_reported_and_removal_keeps_files(qapp, tmp_path, monkeypatch):
    from ui.context import build_context
    from ui.project_details import ProjectDetailsPage

    ctx = build_context(tmp_path / "missing.db")
    root = tmp_path / "demo"
    make_project(root)
    project = ctx.indexer.scan(str(root))
    page = ProjectDetailsPage(ctx)
    try:
        page.open_project(project["id"])
        assert wait_for(qapp, lambda: page.file_tree.topLevelItemCount() > 0)

        moved = tmp_path / "moved-away"
        shutil.move(str(root), str(moved))
        page.open_project(project["id"])
        assert not page.missing_banner.isHidden()
        assert not page.chat_button.isEnabled()
        assert not page.open_button.isEnabled()
        assert not page.file_tree.isEnabled()

        from ui import project_details as details_module

        monkeypatch.setattr(details_module, "confirm", lambda *args, **kwargs: True)
        removed: list[str] = []
        page.project_removed.connect(removed.append)
        page._remove_project()

        assert removed == [project["id"]]
        assert ctx.db.get_project(project["id"]) is None
        assert (moved / "src" / "app.py").read_text(encoding="utf-8") == "print('hello')\n"
        assert (moved / ".env").exists()
    finally:
        page.shutdown()
        page.deleteLater()


def test_projects_page_shows_only_attached_projects(qapp, tmp_path):
    from ui.context import build_context
    from ui.project_panel import ProjectPanel

    ctx = build_context(tmp_path / "panel.db")
    page = ProjectPanel(ctx)
    try:
        assert page.list.count() == 0
        assert page.stack.currentIndex() == 1

        project = ctx.db.create_project(
            {"name": "Attached project", "root_path": str(tmp_path), "file_count": 2}
        )
        page.refresh_projects()
        assert page.list.count() == 1
        assert page.list.item(0).text() == "Attached project"
        assert page.stack.currentIndex() == 0

        opened: list[str] = []
        page.project_open_requested.connect(opened.append)
        page.list.itemClicked.emit(page.list.item(0))
        assert opened == [project["id"]]
    finally:
        page.shutdown()
        page.deleteLater()


def test_reattach_reuses_saved_index_when_auto_scan_is_off(qapp, tmp_path, monkeypatch):
    from ui.context import build_context
    from ui.project_panel import ProjectPanel

    ctx = build_context(tmp_path / "reattach.db")
    root = tmp_path / "demo"
    make_project(root)
    project = ctx.indexer.scan(str(root))
    ctx.db.set_settings({"auto_scan": "false"})
    page = ProjectPanel(ctx)
    try:
        scans: list[str] = []
        monkeypatch.setattr(ctx.indexer, "scan", lambda path: scans.append(path))
        added: list[str] = []
        page.project_added.connect(added.append)
        page.attach_folder_path(str(root))

        assert added == [project["id"]]
        assert scans == []
        assert page._scan_task is None
        assert page.list.count() == 1
    finally:
        page.shutdown()
        page.deleteLater()
