"""Projects: only folders the user attached, with a direct path into details."""

from __future__ import annotations

import os
from typing import Any

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import (
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QMessageBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from . import theme
from .context import AppContext
from .icons import icon
from .widgets import (
    confirm,
    ghost_button,
    icon_button,
    label,
    muted,
    primary_button,
    toast_message,
)
from .workers import FunctionTask


class ProjectPanel(QWidget):
    project_added = Signal(str)
    projects_changed = Signal()
    project_open_requested = Signal(str)
    back_requested = Signal()

    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self.project: dict[str, Any] | None = None
        self._scan_task: FunctionTask | None = None
        self._projects: list[dict[str, Any]] = []

        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 22, 28, 22)
        layout.setSpacing(14)

        head = QHBoxLayout()
        self.back_button = icon_button("arrow-left", "Back to chat", size=16)
        self.back_button.clicked.connect(self.back_requested.emit)
        head.addWidget(self.back_button, 0, Qt.AlignmentFlag.AlignTop)
        title_column = QVBoxLayout()
        title_column.setSpacing(2)
        title_column.addWidget(label("Projects", "title"))
        title_column.addWidget(
            muted(
                "Only folders you attach appear here. RepoPilot indexes them locally; "
                "your files never leave this machine.",
                wrap=True,
            )
        )
        head.addLayout(title_column, 1)
        self.attach_button = primary_button("Attach folder", "plus")
        self.attach_button.setMinimumHeight(34)
        self.attach_button.clicked.connect(self.attach_folder)
        head.addWidget(self.attach_button, 0, Qt.AlignmentFlag.AlignTop)
        layout.addLayout(head)

        filter_row = QHBoxLayout()
        filter_row.setSpacing(10)
        self.filter_edit = QLineEdit()
        self.filter_edit.setPlaceholderText("Filter attached projects")
        self.filter_edit.setClearButtonEnabled(True)
        self.filter_edit.setMaximumWidth(360)
        self.filter_edit.textChanged.connect(self._apply_filter)
        filter_row.addWidget(self.filter_edit)
        self.count_label = muted("", wrap=False)
        filter_row.addWidget(self.count_label, 1)
        layout.addLayout(filter_row)

        self.stack = QStackedWidget()
        layout.addWidget(self.stack, 1)

        self.list = QListWidget()
        self.list.setObjectName("ProjectGridList")
        self.list.setSpacing(2)
        self.list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self._context_menu)
        self.list.itemClicked.connect(self._open_item)
        self.list.itemActivated.connect(self._open_item)
        self.stack.addWidget(self.list)

        empty = QWidget()
        empty_layout = QVBoxLayout(empty)
        empty_layout.setContentsMargins(20, 30, 20, 30)
        empty_layout.setSpacing(10)
        empty_layout.addStretch(1)
        empty_icon = QLabel()
        empty_icon.setPixmap(icon("folder-plus", theme.FAINT, 34).pixmap(34, 34))
        empty_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_layout.addWidget(empty_icon)
        empty_title = QLabel("No projects attached")
        empty_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_title.setStyleSheet(f"color: {theme.TEXT}; font-size: 13pt; font-weight: 600;")
        empty_layout.addWidget(empty_title)
        empty_hint = muted(
            "Attach a folder to browse its files, inspect Git activity and start a "
            "chat or build from it.",
            wrap=True,
        )
        empty_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_hint.setMaximumWidth(420)
        holder = QHBoxLayout()
        holder.addStretch(1)
        holder.addWidget(empty_hint)
        holder.addStretch(1)
        empty_layout.addLayout(holder)
        empty_actions = QHBoxLayout()
        empty_actions.addStretch(1)
        self.empty_attach_button = primary_button("Attach folder", "plus")
        self.empty_attach_button.clicked.connect(self.attach_folder)
        empty_actions.addWidget(self.empty_attach_button)
        empty_actions.addStretch(1)
        empty_layout.addLayout(empty_actions)
        empty_layout.addStretch(2)
        self.stack.addWidget(empty)

        self.status_label = muted("")
        layout.addWidget(self.status_label)

        self.refresh_projects()

    # -- listing ----------------------------------------------------------

    def refresh_projects(self, select: str = "") -> None:
        self._projects = self.ctx.db.list_projects()
        current = select or str(self.project["id"] if self.project else "")
        self.list.blockSignals(True)
        self.list.clear()
        for project in self._projects:
            count = int(project.get("file_count") or 0)
            item = QListWidgetItem(
                icon("folder", theme.ACCENT, 18),
                str(project.get("name") or "Untitled project"),
            )
            item.setData(Qt.ItemDataRole.UserRole, str(project.get("id") or ""))
            item.setToolTip(
                f"{project.get('root_path') or ''}\n{count} indexed files · click to open"
            )
            item.setSizeHint(QSize(0, 48))
            self.list.addItem(item)
        self.list.blockSignals(False)
        self.project = self.ctx.db.get_project(current) if current else None
        if self.project is None and self._projects:
            self.project = self.ctx.db.get_project(str(self._projects[0]["id"]))
        self.count_label.setText(
            f"{len(self._projects)} project{'s' if len(self._projects) != 1 else ''}"
            if self._projects
            else ""
        )
        self._apply_filter(self.filter_edit.text())
        self.stack.setCurrentIndex(0 if self._projects else 1)

    def _apply_filter(self, text: str) -> None:
        needle = (text or "").strip().casefold()
        for row in range(self.list.count()):
            item = self.list.item(row)
            item.setHidden(bool(needle) and needle not in item.text().casefold())

    def _open_item(self, item: QListWidgetItem) -> None:
        project_id = str(item.data(Qt.ItemDataRole.UserRole) or "")
        if project_id:
            self.project = self.ctx.db.get_project(project_id)
            self.project_open_requested.emit(project_id)

    def _context_menu(self, position) -> None:
        item = self.list.itemAt(position)
        if item is None:
            return
        project_id = str(item.data(Qt.ItemDataRole.UserRole) or "")
        if not project_id:
            return
        menu = QMenu(self)
        open_action = menu.addAction("Open project")
        refresh_action = menu.addAction("Refresh project information")
        menu.addSeparator()
        remove_action = menu.addAction("Remove from RepoPilot…")
        chosen = menu.exec(self.list.mapToGlobal(position))
        if chosen is open_action:
            self._open_item(item)
        elif chosen is refresh_action:
            self.rescan_project(project_id)
        elif chosen is remove_action:
            self._remove(project_id)

    def _remove(self, project_id: str) -> None:
        project = self.ctx.db.get_project(project_id)
        if not project:
            return
        if not confirm(
            self,
            "Remove project",
            f"Remove “{project.get('name')}” from RepoPilot?\n\n"
            "Only RepoPilot's local index and settings are removed. The folder and "
            "every file on disk stay exactly where they are.",
            "Remove",
            danger=True,
        ):
            return
        self.ctx.db.delete_project(project_id)
        if self.project and str(self.project.get("id")) == project_id:
            self.project = None
        self.refresh_projects()
        self.projects_changed.emit()
        toast_message(self, "Project removed from RepoPilot. Files were not touched.")

    # -- scanning ---------------------------------------------------------

    def attach_folder(self) -> None:
        path = QFileDialog.getExistingDirectory(self, "Attach a project folder")
        if path:
            self.attach_folder_path(path)

    def _attached_for(self, path: str) -> dict[str, Any] | None:
        target = os.path.normcase(os.path.abspath(path))
        for project in self.ctx.db.list_projects():
            root = str(project.get("root_path") or "")
            if root and os.path.normcase(os.path.abspath(root)) == target:
                return project
        return None

    def attach_folder_path(self, path: str) -> None:
        if self._scan_task is not None:
            toast_message(self, "A scan is already running.")
            return
        auto_scan = self.ctx.setting("auto_scan", "true").strip().lower() == "true"
        existing = None if auto_scan else self._attached_for(path)
        if existing:
            self.project = existing
            self.refresh_projects(str(existing["id"]))
            self.status_label.setText(f"Using the saved index for {existing['name']}.")
            self.project_added.emit(str(existing["id"]))
            toast_message(self, f"{existing['name']} uses its saved index.")
            return
        self.attach_button.setEnabled(False)
        self.empty_attach_button.setEnabled(False)
        self.status_label.setText(f"Scanning {path}…")
        task = FunctionTask(self.ctx.indexer.scan, path, parent=self)
        task.finished_ok.connect(self._scan_done)
        task.failed.connect(self._scan_failed)
        task.finished.connect(lambda: self._scan_finished(task))
        self._scan_task = task
        task.start()

    def _scan_finished(self, task: FunctionTask) -> None:
        task.deleteLater()
        self._scan_task = None
        self.attach_button.setEnabled(True)
        self.empty_attach_button.setEnabled(True)

    def _scan_done(self, project: dict[str, Any]) -> None:
        self.project = project
        self.refresh_projects(str(project["id"]))
        self.status_label.setText(
            f"Attached {project['name']} · {project.get('file_count', 0)} files indexed."
        )
        self.project_added.emit(str(project["id"]))
        self.projects_changed.emit()
        toast_message(self, f"Attached {project['name']}.")

    def _scan_failed(self, message: str) -> None:
        self.status_label.setText(f"Scan failed: {message}")
        QMessageBox.warning(self, "Could not scan the folder", message)

    def rescan_project(self, project_id: str) -> None:
        if self._scan_task:
            return
        project = self.ctx.db.get_project(project_id)
        if not project:
            return
        self.attach_button.setEnabled(False)
        self.status_label.setText(f"Refreshing {project['name']}…")
        task = FunctionTask(self.ctx.indexer.rescan, project_id, parent=self)
        task.finished_ok.connect(lambda updated: self._rescan_done(updated, project_id))
        task.failed.connect(self._scan_failed)
        task.finished.connect(lambda: self._scan_finished(task))
        self._scan_task = task
        task.start()

    def _rescan_done(self, project: dict[str, Any], project_id: str) -> None:
        self.refresh_projects(project_id)
        self.status_label.setText(
            f"Refreshed {project['name']} · {project.get('file_count', 0)} files indexed."
        )
        self.projects_changed.emit()
        self.project_added.emit(project_id)

    def small_summary(self, project_id: str) -> dict[str, Any] | None:
        return self.ctx.db.get_project(project_id)

    def shutdown(self) -> None:
        if self._scan_task is not None:
            self._scan_task.wait(2000)
