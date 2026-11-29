"""Git panel: status, staging, commits, history and confirmed remote operations."""

from __future__ import annotations

from typing import Any, Callable

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QHBoxLayout,
    QFileDialog,
    QInputDialog,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from repopilot.git import GitError, GitRepo, clone_repo

from . import theme
from .context import AppContext
from .widgets import (
    badge,
    card,
    confirm,
    ghost_button,
    label,
    muted,
    primary_button,
    section,
    toast_message,
)
from .workers import FunctionTask


class GitPanel(QWidget):
    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self.project: dict[str, Any] | None = None
        self._status: dict[str, Any] = {}
        self._task: FunctionTask | None = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)

        top = QHBoxLayout()
        top.setSpacing(8)
        self.repo_label = label("No project attached", "subtitle")
        top.addWidget(self.repo_label)
        self.branch_badge = badge("")
        top.addWidget(self.branch_badge)
        self.remote_label = muted("")
        top.addWidget(self.remote_label)
        top.addStretch(1)
        self.clone_button = ghost_button("Clone…")
        self.clone_button.clicked.connect(self.clone_repo_dialog)
        top.addWidget(self.clone_button)
        self.refresh_button = ghost_button("Refresh")
        self.refresh_button.clicked.connect(self.refresh)
        top.addWidget(self.refresh_button)
        self.pull_button = ghost_button("Pull")
        self.pull_button.clicked.connect(self.pull)
        top.addWidget(self.pull_button)
        self.push_button = ghost_button("Push")
        self.push_button.clicked.connect(self.push)
        top.addWidget(self.push_button)
        layout.addLayout(top)

        self.status_label = muted("Attach a project to inspect its repository.")
        layout.addWidget(self.status_label)

        body = QHBoxLayout()
        body.setSpacing(10)

        changes = card()
        changes_layout = QVBoxLayout(changes)
        changes_layout.setContentsMargins(12, 10, 12, 12)
        changes_layout.setSpacing(6)
        changes_layout.addWidget(section("Unstaged changes"))
        self.unstaged = QListWidget()
        self.unstaged.setSelectionMode(QListWidget.SelectionMode.ExtendedSelection)
        changes_layout.addWidget(self.unstaged, 1)
        stage_row = QHBoxLayout()
        stage_row.addStretch(1)
        self.stage_button = ghost_button("Stage selected")
        self.stage_button.clicked.connect(self.stage_selected)
        stage_row.addWidget(self.stage_button)
        changes_layout.addLayout(stage_row)

        changes_layout.addWidget(section("Staged changes"))
        self.staged = QListWidget()
        self.staged.setSelectionMode(QListWidget.SelectionMode.ExtendedSelection)
        changes_layout.addWidget(self.staged, 1)
        unstage_row = QHBoxLayout()
        unstage_row.addStretch(1)
        self.unstage_button = ghost_button("Unstage selected")
        self.unstage_button.clicked.connect(self.unstage_selected)
        unstage_row.addWidget(self.unstage_button)
        changes_layout.addLayout(unstage_row)
        body.addWidget(changes, 2)

        commit_card = card()
        commit_layout = QVBoxLayout(commit_card)
        commit_layout.setContentsMargins(12, 10, 12, 12)
        commit_layout.setSpacing(6)
        commit_layout.addWidget(section("Commit message"))
        self.message_edit = QPlainTextEdit()
        self.message_edit.setPlaceholderText("Describe the change")
        self.message_edit.setMinimumHeight(90)
        commit_layout.addWidget(self.message_edit)
        self.commit_button = primary_button("Commit staged changes")
        self.commit_button.clicked.connect(self.commit)
        commit_layout.addWidget(self.commit_button)
        self.output_view = QPlainTextEdit()
        self.output_view.setReadOnly(True)
        self.output_view.setObjectName("Output")
        self.output_view.setFont(QFont("Consolas", 9))
        self.output_view.setPlaceholderText("Git output and errors appear here.")
        commit_layout.addWidget(self.output_view, 1)
        body.addWidget(commit_card, 2)
        layout.addLayout(body, 3)

        history_card = card()
        history_layout = QVBoxLayout(history_card)
        history_layout.setContentsMargins(12, 10, 12, 12)
        history_layout.setSpacing(6)
        history_layout.addWidget(section("Commit history"))
        self.history = QTreeWidget()
        self.history.setColumnCount(3)
        self.history.setHeaderLabels(["Commit", "Date", "Summary"])
        self.history.header().setStretchLastSection(True)
        self.history.setRootIsDecorated(False)
        self.history.itemDoubleClicked.connect(self._show_commit)
        history_layout.addWidget(self.history, 1)
        layout.addWidget(history_card, 2)

        self._set_enabled(False)

    # -- helpers ---------------------------------------------------------

    def _set_enabled(self, enabled: bool) -> None:
        for widget in (
            self.clone_button,
            self.refresh_button,
            self.stage_button,
            self.unstage_button,
            self.commit_button,
            self.push_button,
            self.pull_button,
        ):
            widget.setEnabled(enabled)
        self.message_edit.setEnabled(enabled)
        self.unstaged.setEnabled(enabled)
        self.staged.setEnabled(enabled)

    def set_project(self, project: dict[str, Any] | None) -> None:
        self.project = project
        if project is None:
            self.repo_label.setText("No project attached")
            self.branch_badge.setText("")
            self.remote_label.setText("")
            self.status_label.setText("Attach a project to inspect its repository.")
            self.unstaged.clear()
            self.staged.clear()
            self.history.clear()
            self._set_enabled(False)
            return
        self.repo_label.setText(str(project["name"]))
        self._set_enabled(False)
        self.refresh()

    def _root(self) -> str:
        if not self.project:
            raise GitError("No project attached.")
        return str(self.project["root_path"])

    def _run(
        self,
        label_text: str,
        function: Callable[[], Any],
        on_done: Callable[[Any], None] | None = None,
    ) -> None:
        if self._task is not None:
            return
        self.status_label.setText(label_text)
        task = FunctionTask(function, parent=self)
        task.finished_ok.connect(lambda result: self._done(result, on_done))
        task.failed.connect(self._failed)
        task.finished.connect(lambda: self._task_finished(task))
        self._task = task
        task.start()

    def _task_finished(self, task: FunctionTask) -> None:
        task.deleteLater()
        self._task = None

    def _done(self, result: Any, on_done: Callable[[Any], None] | None) -> None:
        if on_done is not None:
            on_done(result)

    def _failed(self, message: str) -> None:
        self.status_label.setText(f"Git: {message}")
        self.status_label.setStyleSheet(f"color: {theme.DANGER};")
        self.output_view.setPlainText(message)

    # -- loading ---------------------------------------------------------

    def refresh(self) -> None:
        if not self.project:
            return
        root = self._root()

        def load() -> tuple[dict[str, Any], list[dict[str, str]]]:
            repo = GitRepo(root)
            return repo.status(), repo.log(30)

        self._run("Reading Git status…", load, self._apply)

    def _apply(self, payload: tuple[dict[str, Any], list[dict[str, str]]]) -> None:
        status, log = payload
        self._status = status
        self.branch_badge.setText(status.get("branch") or "(no branch)")
        remotes = status.get("remotes") or []
        self.remote_label.setText(
            f"→ {remotes[0]['name']}: {remotes[0]['url']}" if remotes else "no remote configured"
        )
        self.status_label.setStyleSheet(f"color: {theme.MUTED};")
        if status.get("clean"):
            self.status_label.setText("Working tree clean.")
        else:
            counts = (
                f"{len(status.get('staged') or [])} staged · "
                f"{len(status.get('unstaged') or [])} modified · "
                f"{len(status.get('untracked') or [])} untracked"
            )
            self.status_label.setText(counts)

        self.unstaged.clear()
        for entry in list(status.get("unstaged") or []) + list(status.get("untracked") or []):
            item = QListWidgetItem(f"{entry['label']}: {entry['path']}")
            item.setData(Qt.ItemDataRole.UserRole, entry["path"])
            self.unstaged.addItem(item)
        self.staged.clear()
        for entry in status.get("staged") or []:
            item = QListWidgetItem(f"{entry['label']}: {entry['path']}")
            item.setData(Qt.ItemDataRole.UserRole, entry["path"])
            self.staged.addItem(item)

        self.history.clear()
        for commit in log:
            item = QTreeWidgetItem([commit["sha"], commit["date"], commit["summary"]])
            item.setToolTip(2, commit.get("author") or "")
            item.setData(0, Qt.ItemDataRole.UserRole, commit["sha"])
            self.history.addTopLevelItem(item)
        self._set_enabled(True)

    # -- staging ---------------------------------------------------------

    def _selected_paths(self, widget: QListWidget) -> list[str]:
        return [
            str(item.data(Qt.ItemDataRole.UserRole))
            for item in widget.selectedItems()
            if item.data(Qt.ItemDataRole.UserRole)
        ]

    def stage_selected(self) -> None:
        paths = self._selected_paths(self.unstaged)
        if not paths:
            toast_message(self, "Select files to stage first.")
            return
        root = self._root()
        self._run(
            f"Staging {len(paths)} file(s)…",
            lambda: GitRepo(root).stage(paths),
            lambda _: self._after_change("Staged files."),
        )

    def unstage_selected(self) -> None:
        paths = self._selected_paths(self.staged)
        if not paths:
            toast_message(self, "Select staged files to unstage first.")
            return
        root = self._root()
        self._run(
            f"Unstaging {len(paths)} file(s)…",
            lambda: GitRepo(root).unstage(paths),
            lambda _: self._after_change("Unstaged files."),
        )

    # -- commit ----------------------------------------------------------

    def commit(self) -> None:
        message = self.message_edit.toPlainText().strip()
        if not message:
            QMessageBox.information(self, "Commit message", "Enter a commit message first.")
            return
        root = self._root()
        self.commit_button.setEnabled(False)

        def do_commit() -> dict[str, str]:
            return GitRepo(root).commit(message)

        self._run("Committing staged changes…", do_commit, self._commit_done)

    def _commit_done(self, result: dict[str, str]) -> None:
        self.message_edit.clear()
        self.output_view.setPlainText(
            f"Committed {result.get('sha')}: {result.get('summary')}"
        )
        self.status_label.setStyleSheet(f"color: {theme.SUCCESS};")
        self.status_label.setText("Commit created.")
        self._set_enabled(True)
        self.refresh()
        toast_message(self, f"Committed {result.get('sha')}.")

    def _after_change(self, message: str) -> None:
        self.status_label.setStyleSheet(f"color: {theme.MUTED};")
        self.status_label.setText(message)
        self.refresh()

    # -- remote ----------------------------------------------------------

    def push(self) -> None:
        remotes = self._status.get("remotes") or []
        if not remotes:
            QMessageBox.warning(self, "No remote", "This repository has no remote to push to.")
            return
        branch = self._status.get("branch") or "the current branch"
        if not confirm(
            self,
            "Push changes",
            f"Push “{branch}” to {remotes[0]['name']} ({remotes[0]['url']})?\n\n"
            "This publishes commits to the remote. Nothing is force-pushed.",
            "Push",
        ):
            return
        root = self._root()
        self._run("Pushing…", lambda: GitRepo(root).push(), self._push_done)

    def _push_done(self, output: str) -> None:
        up_to_date = "Everything up-to-date" in str(output)
        self.output_view.setPlainText(str(output) or "Push completed.")
        self.status_label.setStyleSheet(f"color: {theme.SUCCESS};")
        self.status_label.setText("Already up to date." if up_to_date else "Push completed.")
        self.refresh()

    def pull(self) -> None:
        remotes = self._status.get("remotes") or []
        if not remotes:
            QMessageBox.warning(self, "No remote", "This repository has no remote to pull from.")
            return
        if not confirm(
            self,
            "Pull changes",
            "Pull from the remote into the current branch?\n\n"
            "RepoPilot never resets or discards your working changes; Git will stop on conflicts.",
            "Pull",
        ):
            return
        root = self._root()
        self._run("Pulling…", lambda: GitRepo(root).pull(), self._pull_done)

    def _pull_done(self, output: str) -> None:
        self.output_view.setPlainText(str(output) or "Pull completed.")
        self.status_label.setStyleSheet(f"color: {theme.SUCCESS};")
        self.status_label.setText("Pull completed.")
        self.refresh()

    # -- history ---------------------------------------------------------

    def shutdown(self) -> None:
        if self._task is not None and self._task.isRunning():
            self._task.wait(2000)

    def _show_commit(self, item: QTreeWidgetItem, _column: int) -> None:
        sha = item.data(0, Qt.ItemDataRole.UserRole)
        if not sha:
            return
        root = self._root()
        self._run(f"Loading {sha}…", lambda: GitRepo(root).show(str(sha)), self.output_view.setPlainText)

    def clone_repo_dialog(self) -> None:
        url, ok = QInputDialog.getText(self, "Clone Git repository", "Repository URL (https:// or git@):")
        if not ok or not url.strip():
            return
        url = url.strip()
        # Suggest repo folder name from URL
        default_name = url.rstrip("/").split("/")[-1]
        if default_name.endswith(".git"):
            default_name = default_name[:-4]
        parent = QFileDialog.getExistingDirectory(self, "Choose parent folder (repo will be created inside)")
        if not parent:
            return
        from pathlib import Path
        dest = str(Path(parent) / default_name)
        # Ask if auth might be needed
        need_auth = QMessageBox.question(
            self,
            "Authentication",
            "Does this repository require authentication (username/token)?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        username, token = "", ""
        if need_auth == QMessageBox.StandardButton.Yes:
            username, ok1 = QInputDialog.getText(self, "Git username", "Username (or leave blank for token-only):")
            if not ok1:
                return
            username = (username or "").strip()
            token, ok2 = QInputDialog.getText(self, "Git token/password", "Personal access token or password:", QLineEdit.EchoMode.Password)
            if not ok2:
                return
            token = (token or "").strip()
            if not token:
                QMessageBox.warning(self, "Missing token", "A token/password is required for authentication.")
                return
        try:
            result = clone_repo(url, dest, username=username, token=token)
            QMessageBox.information(self, "Clone complete", f"Cloned into:\n{result}\n\nYou can attach this folder as a project.")
            self.output_view.setPlainText(f"Cloned {url} into {result}")
        except GitError as e:
            QMessageBox.critical(self, "Clone failed", str(e))
        except Exception as e:
            QMessageBox.critical(self, "Clone failed", str(e))
