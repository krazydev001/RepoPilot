"""Project settings: attach, rename, rescan and remove indexed folders."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFileDialog,
    QHBoxLayout,
    QInputDialog,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from .context import AppContext
from .widgets import (
    confirm,
    danger_button,
    ghost_button,
    label,
    muted,
    primary_button,
    section,
    surface,
    toast_message,
)
from .workers import FunctionTask


class ProjectSettingsPage(QWidget):
    projects_changed = Signal()

    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self.project: dict[str, Any] | None = None
        self._task: FunctionTask | None = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 22, 28, 22)
        layout.setSpacing(12)

        head = QHBoxLayout()
        title_column = QVBoxLayout()
        title_column.setSpacing(2)
        title_column.addWidget(label("Project Settings", "title"))
        title_column.addWidget(
            muted(
                "Projects are local indexes. Removing one deletes only RepoPilot's index — "
                "your files stay exactly where they are.",
                wrap=True,
            )
        )
        head.addLayout(title_column, 1)
        self.attach_button = primary_button("Attach folder", "plus")
        self.attach_button.clicked.connect(self.attach)
        head.addWidget(self.attach_button, 0, Qt.AlignmentFlag.AlignTop)
        layout.addLayout(head)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        layout.addWidget(splitter, 1)

        left = QWidget()
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(0, 0, 10, 0)
        left_layout.setSpacing(8)
        left_layout.addWidget(section("Projects"))
        self.list = QListWidget()
        self.list.setObjectName("ConversationList")
        self.list.currentRowChanged.connect(self._selected)
        left_layout.addWidget(self.list, 1)
        splitter.addWidget(left)

        detail = surface()
        detail_layout = QVBoxLayout(detail)
        detail_layout.setContentsMargins(18, 16, 18, 18)
        detail_layout.setSpacing(8)
        self.name_label = label("No project selected", "subtitle")
        detail_layout.addWidget(self.name_label)
        self.path_label = muted("")
        detail_layout.addWidget(self.path_label)
        self.stats_label = muted("")
        detail_layout.addWidget(self.stats_label)
        detail_layout.addSpacing(8)
        actions = QHBoxLayout()
        actions.setSpacing(8)
        self.rename_button = ghost_button("Rename")
        self.rename_button.clicked.connect(self.rename)
        actions.addWidget(self.rename_button)
        self.rescan_button = ghost_button("Rescan", "refresh")
        self.rescan_button.clicked.connect(self.rescan)
        actions.addWidget(self.rescan_button)
        actions.addStretch(1)
        self.remove_button = danger_button("Remove project")
        self.remove_button.clicked.connect(self.remove)
        actions.addWidget(self.remove_button)
        detail_layout.addLayout(actions)
        detail_layout.addStretch(1)
        splitter.addWidget(detail)
        splitter.setSizes([260, 620])

        self.status_label = muted("")
        layout.addWidget(self.status_label)

        self.reload()

    # -- listing ----------------------------------------------------------

    def reload(self, select: str = "") -> None:
        projects = self.ctx.db.list_projects()
        current = select or str(self.project["id"] if self.project else "")
        self.list.blockSignals(True)
        self.list.clear()
        for project in projects:
            item = QListWidgetItem(str(project["name"]))
            item.setData(Qt.ItemDataRole.UserRole, str(project["id"]))
            item.setToolTip(str(project.get("root_path") or ""))
            self.list.addItem(item)
        self.list.blockSignals(False)
        if not projects:
            self._show(None)
            return
        row = 0
        for index in range(self.list.count()):
            if self.list.item(index).data(Qt.ItemDataRole.UserRole) == current:
                row = index
                break
        self.list.setCurrentRow(row)

    def _selected(self, row: int) -> None:
        item = self.list.item(row)
        project_id = item.data(Qt.ItemDataRole.UserRole) if item else None
        self._show(self.ctx.db.get_project(str(project_id)) if project_id else None)

    def _show(self, project: dict[str, Any] | None) -> None:
        self.project = project
        enabled = project is not None
        for button in (self.rename_button, self.rescan_button, self.remove_button):
            button.setEnabled(enabled)
        if not project:
            self.name_label.setText("No project selected")
            self.path_label.setText("")
            self.stats_label.setText("")
            return
        self.name_label.setText(str(project["name"]))
        self.path_label.setText(str(project.get("root_path") or ""))
        self.stats_label.setText(f"{project.get('file_count', 0)} files indexed · local only")

    # -- actions ----------------------------------------------------------

    def attach(self) -> None:
        path = QFileDialog.getExistingDirectory(self, "Attach a project folder")
        if not path:
            return
        if self._task is not None:
            toast_message(self, "A scan is already running.")
            return
        self.attach_button.setEnabled(False)
        self.status_label.setText(f"Scanning {path}…")
        task = FunctionTask(self.ctx.indexer.scan, path, parent=self)
        task.finished_ok.connect(self._scanned)
        task.failed.connect(self._failed)
        task.finished.connect(lambda: self._finished(task))
        self._task = task
        task.start()

    def _finished(self, task: FunctionTask) -> None:
        task.deleteLater()
        self._task = None
        self.attach_button.setEnabled(True)

    def _scanned(self, project: dict[str, Any]) -> None:
        self.reload(str(project["id"]))
        self.status_label.setText(f"Attached {project['name']}.")
        self.projects_changed.emit()
        toast_message(self, f"Attached {project['name']}.")

    def _failed(self, message: str) -> None:
        self.status_label.setText(f"Failed: {message}")
        QMessageBox.warning(self, "Scan failed", message)

    def rescan(self) -> None:
        if not self.project or self._task is not None:
            return
        project_id = str(self.project["id"])
        self.rescan_button.setEnabled(False)
        self.status_label.setText(f"Rescanning {self.project['name']}…")
        task = FunctionTask(self.ctx.indexer.rescan, project_id, parent=self)
        task.finished_ok.connect(lambda project: self._rescanned(project))
        task.failed.connect(self._failed)
        task.finished.connect(lambda: self._finished(task))
        self._task = task
        task.start()

    def _rescanned(self, project: dict[str, Any]) -> None:
        self.reload(str(project["id"]))
        self.status_label.setText(f"Rescanned {project['name']}.")
        self.projects_changed.emit()

    def rename(self) -> None:
        if not self.project:
            return
        name, accepted = QInputDialog.getText(
            self, "Rename project", "Name", text=str(self.project["name"])
        )
        if not accepted or not name.strip() or name.strip() == self.project["name"]:
            return
        self.ctx.db.update_project(str(self.project["id"]), {"name": name.strip()})
        self.reload(str(self.project["id"]))
        self.projects_changed.emit()
        toast_message(self, "Project renamed.")

    def remove(self) -> None:
        if not self.project:
            return
        if not confirm(
            self,
            "Remove project",
            f"Remove “{self.project['name']}” from RepoPilot?\n\nFiles on disk are never touched.",
            "Remove",
            danger=True,
        ):
            return
        self.ctx.db.delete_project(str(self.project["id"]))
        self.project = None
        self.reload()
        self.projects_changed.emit()
        toast_message(self, "Project removed.")
