"""Projects: attach a folder, inspect the index, browse files and use Git."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import (
    QFileDialog,
    QHBoxLayout,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QSplitter,
    QTabWidget,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from . import theme
from .context import AppContext
from .file_browser import FileBrowserDialog
from .git_panel import GitPanel
from .markdown import render_markdown
from .widgets import (
    confirm,
    danger_button,
    ghost_button,
    label,
    muted,
    primary_button,
    section,
    toast_message,
)
from .workers import FunctionTask


class ProjectPanel(QWidget):
    project_added = Signal(str)
    projects_changed = Signal()

    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self.project: dict[str, Any] | None = None
        self._scan_task: FunctionTask | None = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 22, 28, 22)
        layout.setSpacing(14)

        head = QHBoxLayout()
        title_column = QVBoxLayout()
        title_column.setSpacing(2)
        title_column.addWidget(label("Projects", "title"))
        title_column.addWidget(
            muted(
                "Attach a folder once. RepoPilot indexes it locally and selects relevant files "
                "for each question. Files never leave this machine.",
                wrap=True,
            )
        )
        head.addLayout(title_column, 1)
        self.attach_button = primary_button("Attach folder", "plus")
        self.attach_button.setMinimumHeight(34)
        self.attach_button.clicked.connect(self.attach_folder)
        head.addWidget(self.attach_button, 0, Qt.AlignmentFlag.AlignTop)
        layout.addLayout(head)

        body = QSplitter(Qt.Orientation.Horizontal)
        body.setChildrenCollapsible(False)
        layout.addWidget(body, 1)

        # -- project list -------------------------------------------------
        left = QWidget()
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(0, 4, 10, 0)
        left_layout.setSpacing(8)
        left_layout.addWidget(section("Attached folders"))
        self.list = QListWidget()
        self.list.setObjectName("ConversationList")
        self.list.setMinimumWidth(190)
        self.list.currentRowChanged.connect(self._list_changed)
        left_layout.addWidget(self.list, 1)
        self.empty_hint = muted("No projects yet.\nAttach a folder to begin.", wrap=True)
        self.empty_hint.setStyleSheet(f"font-size: 8pt; color: {theme.FAINT};")
        left_layout.addWidget(self.empty_hint)
        body.addWidget(left)

        # -- project detail -----------------------------------------------
        right = QWidget()
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(8, 0, 0, 0)
        right_layout.setSpacing(10)

        detail_head = QHBoxLayout()
        detail_column = QVBoxLayout()
        detail_column.setSpacing(2)
        self.name_label = label("No project selected", "subtitle")
        self.name_label.setStyleSheet("font-size: 14pt; font-weight: 650;")
        detail_column.addWidget(self.name_label)
        self.path_label = muted("")
        self.path_label.setStyleSheet(f"font-size: 8pt; color: {theme.FAINT};")
        detail_column.addWidget(self.path_label)
        detail_head.addLayout(detail_column, 1)

        self.browse_button = ghost_button("Browse files", "file-text")
        self.browse_button.clicked.connect(self.browse_files)
        detail_head.addWidget(self.browse_button)
        self.rescan_button = ghost_button("Rescan", "refresh")
        self.rescan_button.clicked.connect(self.rescan)
        detail_head.addWidget(self.rescan_button)
        self.remove_button = danger_button("Remove")
        self.remove_button.clicked.connect(self.remove_project)
        detail_head.addWidget(self.remove_button)
        right_layout.addLayout(detail_head)

        self.status_label = muted("No project attached.")
        self.status_label.setStyleSheet(f"font-size: 9pt; color: {theme.MUTED};")
        right_layout.addWidget(self.status_label)

        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        self.overview = QTextBrowser()
        self.overview.setOpenExternalLinks(True)
        self.overview.setStyleSheet(
            "QTextBrowser { background: transparent; border: none; padding: 4px 2px; }"
        )
        self.overview.setHtml(
            f'<p style="color:{theme.MUTED};">Attach a project folder to see its summary, '
            "structure, dependencies and indexed files.</p>"
        )
        self.tabs.addTab(self.overview, "Overview")
        self.git_tab = GitPanel(ctx)
        self.tabs.addTab(self.git_tab, "Git")
        right_layout.addWidget(self.tabs, 1)
        body.addWidget(right)
        body.setSizes([220, 820])
        body.setStretchFactor(1, 1)

        self.refresh_projects()

    # -- project list -----------------------------------------------------

    def refresh_projects(self, select: str = "") -> None:
        projects = self.ctx.db.list_projects()
        current = select or str(self.project["id"] if self.project else "")
        self.list.blockSignals(True)
        self.list.clear()
        for project in projects:
            item = QListWidgetItem(str(project.get("name") or "Project"))
            item.setData(Qt.ItemDataRole.UserRole, project["id"])
            item.setToolTip(
                f"{project.get('file_count', 0)} files\n{project.get('root_path')}"
            )
            item.setSizeHint(QSize(0, 40))
            self.list.addItem(item)
        self.list.blockSignals(False)
        self.empty_hint.setVisible(not projects)
        if projects:
            row = 0
            for index in range(self.list.count()):
                if self.list.item(index).data(Qt.ItemDataRole.UserRole) == current:
                    row = index
                    break
            self.list.setCurrentRow(row)
        else:
            self._apply_project(None)

    def _list_changed(self, row: int) -> None:
        item = self.list.item(row)
        project_id = item.data(Qt.ItemDataRole.UserRole) if item else None
        project = self.ctx.db.get_project(str(project_id)) if project_id else None
        self._apply_project(project)

    def _apply_project(self, project: dict[str, Any] | None) -> None:
        self.project = project
        has_project = project is not None
        for widget in (
            self.browse_button,
            self.rescan_button,
            self.remove_button,
        ):
            widget.setEnabled(has_project)
        self.git_tab.set_project(project)
        if not project:
            self.name_label.setText("No project selected")
            self.path_label.setText("")
            self.status_label.setText("No project attached.")
            self.overview.setHtml(
                f'<p style="color:{theme.MUTED};">No project attached. Use “Attach folder” '
                "to index one.</p>"
            )
            return
        self.name_label.setText(str(project["name"]))
        self.path_label.setText(str(project.get("root_path") or ""))
        stats = (project.get("index") or {}).get("stats") or {}
        self.status_label.setText(
            f"{project.get('file_count', stats.get('total_files', 0))} files indexed · "
            f"{stats.get('total_lines', 0):,} lines · local only"
        )
        self.overview.setHtml(self._overview_html(project))
        self.overview.verticalScrollBar().setValue(0)

    # -- scanning --------------------------------------------------------

    def attach_folder(self) -> None:
        path = QFileDialog.getExistingDirectory(self, "Attach a project folder")
        if path:
            self.attach_folder_path(path)

    def attach_folder_path(self, path: str) -> None:
        if self._scan_task is not None:
            toast_message(self, "A scan is already running.")
            return
        self.attach_button.setEnabled(False)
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

    def _scan_done(self, project: dict[str, Any]) -> None:
        self.refresh_projects(str(project["id"]))
        self.status_label.setText(
            f"Indexed {project.get('file_count', 0)} files in {project['name']}."
        )
        self.project_added.emit(str(project["id"]))
        self.projects_changed.emit()
        toast_message(self, f"Attached {project['name']}.")

    def _scan_failed(self, message: str) -> None:
        self.status_label.setText(f"Scan failed: {message}")
        QMessageBox.warning(self, "Could not scan the folder", message)

    def rescan(self) -> None:
        if self.project:
            self.rescan_project(str(self.project["id"]))

    def rescan_project(self, project_id: str) -> None:
        if self._scan_task:
            return
        project = self.ctx.db.get_project(project_id)
        if not project:
            return
        self.refresh_projects(project_id)
        self.attach_button.setEnabled(False)
        self.rescan_button.setEnabled(False)
        self.status_label.setText(f"Rescanning {project['name']}…")
        task = FunctionTask(self.ctx.indexer.rescan, project_id, parent=self)
        task.finished_ok.connect(lambda updated: self._rescan_done(updated, project_id))
        task.failed.connect(self._scan_failed)
        task.finished.connect(lambda: self._scan_finished(task))
        self._scan_task = task
        task.start()

    def _rescan_done(self, project: dict[str, Any], project_id: str) -> None:
        self.refresh_projects(project_id)
        self.rescan_button.setEnabled(True)
        self.status_label.setText(
            f"Rescanned {project['name']} · {project.get('file_count', 0)} files."
        )
        self.projects_changed.emit()
        self.project_added.emit(project_id)

    def remove_project(self) -> None:
        if not self.project:
            return
        if not confirm(
            self,
            "Remove project",
            f"Remove “{self.project['name']}” from RepoPilot?\n\n"
            "Only the saved index is deleted. Files on disk are never touched.",
            "Remove",
            danger=True,
        ):
            return
        self.ctx.db.delete_project(str(self.project["id"]))
        self.project = None
        self.refresh_projects()
        self.projects_changed.emit()
        toast_message(self, "Project removed from RepoPilot.")

    def browse_files(self) -> None:
        if self.project:
            FileBrowserDialog(self.project, self).exec()

    def small_summary(self, project_id: str) -> dict[str, Any] | None:
        return self.ctx.db.get_project(project_id)

    # -- overview --------------------------------------------------------

    def _overview_html(self, project: dict[str, Any]) -> str:
        index = project.get("index") or {}
        summary = str(index.get("summary") or project.get("summary") or "").strip()
        heading = f"# Project: {project['name']}"
        if summary.startswith(heading):
            summary = summary[len(heading):].lstrip()
        lines = [summary] if summary else ["No index summary is available yet."]
        errors = index.get("errors") or []
        if errors:
            lines += ["", "## Scan warnings", ""]
            for error in errors[:10]:
                lines.append(f"- `{error.get('path')}` — {error.get('error')}")
        html, _ = render_markdown("\n".join(lines))
        return html

    def shutdown(self) -> None:
        if self._scan_task is not None:
            self._scan_task.wait(2000)
