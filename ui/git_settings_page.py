"""Git integration settings: repository diagnostics, with a link to the Git panel."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QVBoxLayout,
    QWidget,
)

from repopilot.git import GitRepo

from .context import AppContext
from .widgets import (
    ghost_button,
    label,
    muted,
    primary_button,
    section,
    surface,
)
from .workers import FunctionTask


class GitSettingsPage(QWidget):
    open_git_requested = Signal(str)

    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self.project_id = ""
        self._task: FunctionTask | None = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 22, 28, 22)
        layout.setSpacing(12)

        layout.addWidget(label("Git Integration", "title"))
        layout.addWidget(
            muted(
                "RepoPilot stages, commits and syncs with your normal user rights. It never "
                "force-pushes, resets, or discards working changes, and it blocks commits that "
                "contain secret-looking files.",
                wrap=True,
            )
        )

        row = QHBoxLayout()
        row.setSpacing(8)
        self.project_combo = QComboBox()
        self.project_combo.setMinimumWidth(280)
        self.project_combo.currentIndexChanged.connect(self._project_changed)
        row.addWidget(self.project_combo, 1)
        self.refresh_button = ghost_button("Refresh", "refresh")
        self.refresh_button.clicked.connect(self.load_status)
        row.addWidget(self.refresh_button)
        self.open_button = primary_button("Open Git panel")
        self.open_button.setEnabled(False)
        self.open_button.clicked.connect(self._open_panel)
        row.addWidget(self.open_button)
        layout.addLayout(row)

        body = surface()
        body_layout = QVBoxLayout(body)
        body_layout.setContentsMargins(18, 16, 18, 18)
        body_layout.setSpacing(8)
        body_layout.addWidget(section("Repository"))
        self.repo_label = label("No project selected", "subtitle")
        body_layout.addWidget(self.repo_label)
        self.branch_label = muted("")
        body_layout.addWidget(self.branch_label)
        self.remote_label = muted("")
        body_layout.addWidget(self.remote_label)
        self.state_label = muted("")
        body_layout.addWidget(self.state_label)
        self.version_label = muted("")
        body_layout.addWidget(self.version_label)
        self.identity_label = muted("")
        body_layout.addWidget(self.identity_label)
        layout.addWidget(body)

        self.status_label = muted("")
        layout.addWidget(self.status_label)
        layout.addStretch(1)

        self.reload_projects()

    # -- projects ---------------------------------------------------------

    def reload_projects(self) -> None:
        current = self.project_id or str(self.project_combo.currentData() or "")
        self.project_combo.blockSignals(True)
        self.project_combo.clear()
        projects = self.ctx.db.list_projects()
        if not projects:
            self.project_combo.addItem("No projects attached", "")
        for project in projects:
            self.project_combo.addItem(str(project["name"]), str(project["id"]))
        index = self.project_combo.findData(current)
        self.project_combo.setCurrentIndex(max(0, index))
        self.project_combo.blockSignals(False)
        self._project_changed(self.project_combo.currentIndex())

    def _project_changed(self, _index: int) -> None:
        project_id = str(self.project_combo.currentData() or "")
        self.project_id = project_id
        self.load_status()

    def _project(self) -> dict[str, Any] | None:
        return self.ctx.db.get_project(self.project_id) if self.project_id else None

    # -- diagnostics ------------------------------------------------------

    def load_status(self) -> None:
        project = self._project()
        if not project:
            self.repo_label.setText("No project selected")
            for widget in (
                self.branch_label,
                self.remote_label,
                self.state_label,
                self.version_label,
                self.identity_label,
                self.status_label,
            ):
                widget.setText("")
            self.open_button.setEnabled(False)
            return
        if self._task is not None:
            return
        root = str(project["root_path"])
        self.repo_label.setText(str(project["name"]))
        self.status_label.setText("Reading repository…")
        self.open_button.setEnabled(True)

        def read() -> dict[str, Any]:
            repo = GitRepo(root)
            return {
                "status": repo.status(),
                "version": repo.version(),
                "identity": repo.identity(),
            }

        task = FunctionTask(read, parent=self)
        task.finished_ok.connect(self._loaded)
        task.failed.connect(self._failed)
        task.finished.connect(lambda: self._finished(task))
        self._task = task
        task.start()

    def _finished(self, task: FunctionTask) -> None:
        task.deleteLater()
        self._task = None

    def _loaded(self, payload: dict[str, Any]) -> None:
        status = payload.get("status") or {}
        branch = str(status.get("branch") or "unknown")
        head = status.get("head")
        self.branch_label.setText(
            f"Branch: {branch}" + (f" · {head}" if head else "")
        )
        remotes = status.get("remotes") or []
        self.remote_label.setText(
            "Remote: " + (f"{remotes[0]['name']} → {remotes[0]['url']}" if remotes else "none configured")
        )
        staged = len(status.get("staged") or [])
        unstaged = len(status.get("unstaged") or [])
        untracked = len(status.get("untracked") or [])
        self.state_label.setText(
            "Working tree clean."
            if status.get("clean")
            else f"Changes: {staged} staged · {unstaged} modified · {untracked} untracked"
        )
        self.version_label.setText(f"Git: {payload.get('version') or 'available'}")
        identity = payload.get("identity") or {}
        name = identity.get("name") or "not configured"
        email = identity.get("email") or "not configured"
        self.identity_label.setText(f"Commit identity: {name} <{email}>")
        self.status_label.setText("")

    def _failed(self, message: str) -> None:
        self.branch_label.setText("")
        self.remote_label.setText("")
        self.state_label.setText("Not a Git repository, or Git is unavailable.")
        self.version_label.setText("")
        self.identity_label.setText("")
        self.status_label.setText(message)
        self.open_button.setEnabled(False)

    def _open_panel(self) -> None:
        if self.project_id:
            self.open_git_requested.emit(self.project_id)
