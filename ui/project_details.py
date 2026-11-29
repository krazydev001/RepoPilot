"""Project details workspace: real files, repository metadata and actions.

The page reads the attached directory directly. Nothing here is fabricated:
file rows come from ``os.scandir``, statistics come from the saved scan index,
and Git details come from the repository itself. Missing or unreadable folders
are reported instead of showing stale content as if it were current.
"""

from __future__ import annotations

import fnmatch
import heapq
import os
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMenu,
    QScrollArea,
    QSplitter,
    QTabWidget,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from repopilot.git import GitError, GitRepo
from repopilot.projects.scanner import DEFAULT_IGNORED_DIRS, DEFAULT_IGNORED_FILES

from . import theme
from .context import AppContext
from .file_browser import FileBrowserDialog
from .file_viewer import FileViewerDialog
from .git_panel import GitPanel
from .icons import icon
from .widgets import (
    badge,
    confirm,
    ghost_button,
    icon_button,
    label,
    muted,
    primary_button,
    section,
    toast_message,
)
from .workers import FunctionTask

CODE_SUFFIXES = {
    ".py",
    ".js",
    ".ts",
    ".tsx",
    ".jsx",
    ".java",
    ".kt",
    ".c",
    ".h",
    ".cpp",
    ".cs",
    ".rs",
    ".go",
    ".rb",
    ".php",
    ".swift",
    ".dart",
    ".lua",
    ".vue",
    ".svelte",
    ".sh",
    ".ps1",
    ".sql",
    ".html",
    ".css",
    ".scss",
}

MAX_DIRECTORY_ENTRIES = 2000
MAX_RECENT_FILES = 18
RECENT_WALK_LIMIT = 25_000


def human_size(size: int | float) -> str:
    value = float(max(0, int(size or 0)))
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if value < 1024 or unit == "TB":
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.1f} TB"


def human_time(timestamp: float) -> str:
    try:
        return datetime.fromtimestamp(float(timestamp)).strftime("%Y-%m-%d %H:%M")
    except (OverflowError, OSError, ValueError):
        return ""


def _is_secret_name(name: str) -> bool:
    lowered = name.lower()
    if lowered in {".env", ".env.local", ".env.production", ".env.development", "id_rsa", "id_ed25519", "credentials.json", "secrets.json"}:
        return True
    return any(lowered.endswith(suffix) for suffix in (".pem", ".key", ".pfx", ".p12", ".crt"))


def _ignored(settings: dict[str, str]) -> tuple[set[str], set[str]]:
    dirs = set(DEFAULT_IGNORED_DIRS)
    dirs.update(
        part.strip().lower()
        for part in str(settings.get("ignored_dirs") or "").split(",")
        if part.strip()
    )
    files = set(DEFAULT_IGNORED_FILES)
    files.update(
        part.strip().lower()
        for part in str(settings.get("ignored_files") or "").split(",")
        if part.strip()
    )
    return dirs, files


def readme_description(root: Path) -> str:
    """Return the first real paragraph of the project README, if any."""

    for name in ("README.md", "readme.md", "README.markdown", "README.rst", "README.txt"):
        target = root / name
        if not target.is_file():
            continue
        try:
            text = target.read_text(encoding="utf-8", errors="replace")[:16_000]
        except OSError:
            continue
        paragraph: list[str] = []
        for raw in text.splitlines():
            line = raw.strip()
            if not line:
                if paragraph:
                    break
                continue
            if line.startswith(("#", "[![", "![", "<", "---", "===", "|")):
                if paragraph:
                    break
                continue
            paragraph.append(line)
        value = " ".join(paragraph).strip()
        if value:
            return value[:320]
    return ""


def folder_count(root: Path, settings: dict[str, str]) -> int:
    """Count the real directories in the project, using the same ignores."""

    ignored_dirs, _ignored_files = _ignored(settings)
    total = 0
    seen = 0
    for _current, dirnames, _filenames in os.walk(root, topdown=True, followlinks=False):
        dirnames[:] = [
            name
            for name in dirnames
            if name.lower() not in ignored_dirs and not name.startswith(".git")
        ]
        total += len(dirnames)
        seen += len(dirnames)
        if seen > RECENT_WALK_LIMIT:
            break
    return total


def recent_files(root: Path, settings: dict[str, str]) -> list[dict[str, Any]]:
    """Return the newest readable files inside the project directory."""

    ignored_dirs, ignored_files = _ignored(settings)
    newest: list[tuple[float, str, int]] = []
    visited = 0
    for current, dirnames, filenames in os.walk(root, topdown=True, followlinks=False):
        dirnames[:] = [
            name for name in dirnames if name.lower() not in ignored_dirs and not name.startswith(".git")
        ]
        for filename in filenames:
            lowered = filename.lower()
            if _is_secret_name(filename) or any(
                fnmatch.fnmatch(lowered, pattern.lower()) for pattern in ignored_files
            ):
                continue
            visited += 1
            if visited > RECENT_WALK_LIMIT:
                break
            target = Path(current) / filename
            try:
                stat = target.stat()
            except OSError:
                continue
            if not target.is_file():
                continue
            relative = target.relative_to(root).as_posix()
            heapq.heappush(newest, (stat.st_mtime, relative, stat.st_size))
            if len(newest) > MAX_RECENT_FILES:
                heapq.heappop(newest)
        if visited > RECENT_WALK_LIMIT:
            break
    return [
        {"path": path, "size": size, "mtime": stamp}
        for stamp, path, size in sorted(newest, key=lambda item: item[0], reverse=True)
    ]


def directory_entries(root: Path, relative: str, settings: dict[str, str]) -> dict[str, Any]:
    """List one real directory, without inventing entries or following links."""

    ignored_dirs, ignored_files = _ignored(settings)
    target = root if not relative else root / relative
    try:
        resolved = target.resolve()
        resolved.relative_to(root.resolve())
    except (OSError, ValueError):
        return {"error": "That folder is outside the attached project.", "entries": []}
    if not resolved.is_dir():
        return {"error": "This folder is no longer available.", "entries": []}
    entries: list[dict[str, Any]] = []
    try:
        with os.scandir(resolved) as iterator:
            for entry in iterator:
                name = entry.name
                lowered = name.lower()
                if lowered in ignored_dirs:
                    continue
                try:
                    is_dir = entry.is_dir(follow_symlinks=False)
                    stat = entry.stat(follow_symlinks=False)
                except OSError:
                    continue
                if not is_dir and (
                    _is_secret_name(name)
                    or any(
                        fnmatch.fnmatch(lowered, pattern.lower())
                        for pattern in ignored_files
                    )
                ):
                    continue
                rel = f"{relative}/{name}".lstrip("/") if relative else name
                entries.append(
                    {
                        "name": name,
                        "path": rel,
                        "is_dir": is_dir,
                        "size": 0 if is_dir else int(stat.st_size),
                        "mtime": float(stat.st_mtime),
                    }
                )
    except OSError as exc:
        return {"error": f"Could not read this folder: {exc}", "entries": []}
    entries.sort(key=lambda item: (not item["is_dir"], item["name"].casefold()))
    truncated = len(entries) > MAX_DIRECTORY_ENTRIES
    return {"error": "", "entries": entries[:MAX_DIRECTORY_ENTRIES], "truncated": truncated}


def _tree_item(values: list[str], kind: str, path: str) -> QTreeWidgetItem:
    item = QTreeWidgetItem(values)
    item.setData(0, Qt.ItemDataRole.UserRole, (kind, path))
    return item


class ProjectDetailsPage(QWidget):
    """A dedicated, repository-style workspace for one attached project."""

    project_removed = Signal(str)
    projects_changed = Signal()
    chat_requested = Signal(str)
    build_requested = Signal(str)
    back_requested = Signal()

    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("ProjectDetails")
        self.ctx = ctx
        self.project_id = ""
        self.project: dict[str, Any] | None = None
        self._relative = ""
        self._available = False
        self._scan_task: FunctionTask | None = None
        self._dir_task: FunctionTask | None = None
        self._activity_task: FunctionTask | None = None
        self._info_collapsed = (
            str(ctx.setting("project_info_collapsed", "false")).strip().lower() == "true"
        )

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        root.addWidget(self._build_header())

        self.body = QSplitter(Qt.Orientation.Horizontal)
        self.body.setObjectName("ProjectSplitter")
        self.body.setChildrenCollapsible(False)
        self.body.setHandleWidth(1)
        self.body.addWidget(self._build_main())
        self.body.addWidget(self._build_info_panel())
        self.body.setStretchFactor(0, 1)
        self.body.setStretchFactor(1, 0)
        self.body.setSizes([900, 310])
        root.addWidget(self.body, 1)

        self.info_button.clicked.connect(self._toggle_info)
        self.back_button.clicked.connect(self.back_requested)
        self.chat_button.clicked.connect(
            lambda: self.project_id and self.chat_requested.emit(self.project_id)
        )
        self.build_button.clicked.connect(
            lambda: self.project_id and self.build_requested.emit(self.project_id)
        )
        self.open_button.clicked.connect(self._open_folder)
        self.terminal_button.clicked.connect(self._open_terminal)
        self.refresh_button.clicked.connect(self.refresh)
        self.more_button.clicked.connect(self._more_menu)
        self.up_button.clicked.connect(self._go_up)
        self.file_tree.itemDoubleClicked.connect(self._entry_activated)
        self.recent_tree.itemDoubleClicked.connect(self._recent_activated)
        self.tabs.currentChanged.connect(self._tab_changed)
        self.info_panel.setVisible(not self._info_collapsed)
        self.info_button.setToolTip("Show project information" if self._info_collapsed else "Hide project information")

    # -- construction -----------------------------------------------------

    def _build_header(self) -> QWidget:
        header = QFrame()
        header.setObjectName("ProjectHeader")
        layout = QVBoxLayout(header)
        layout.setContentsMargins(26, 16, 22, 14)
        layout.setSpacing(8)

        crumb = QHBoxLayout()
        crumb.setSpacing(6)
        self.back_button = icon_button("arrow-left", "Back to projects", button_size=26)
        crumb.addWidget(self.back_button)
        crumb.addWidget(muted("Projects", wrap=False))
        crumb.addWidget(muted("/", wrap=False))
        self.crumb_name = label("Project", "muted")
        crumb.addWidget(self.crumb_name)
        crumb.addStretch(1)
        self.info_button = icon_button("info", "Hide project information", button_size=28)
        crumb.addWidget(self.info_button)
        layout.addLayout(crumb)

        title_row = QHBoxLayout()
        title_row.setSpacing(10)
        self.title_icon = QLabel()
        self.title_icon.setPixmap(icon("folder", theme.ACCENT, 26).pixmap(26, 26))
        self.title_icon.setFixedSize(26, 26)
        title_row.addWidget(self.title_icon)
        self.title_label = label("No project", "title")
        self.title_label.setObjectName("ProjectTitle")
        title_row.addWidget(self.title_label)
        self.status_badge = badge("LOCAL")
        title_row.addWidget(self.status_badge)
        title_row.addStretch(1)
        self.chat_button = primary_button("Start chat", "file-text")
        title_row.addWidget(self.chat_button)
        self.build_button = ghost_button("Start build", "bot")
        title_row.addWidget(self.build_button)
        layout.addLayout(title_row)

        path_row = QHBoxLayout()
        path_row.setSpacing(8)
        path_icon = QLabel()
        path_icon.setPixmap(icon("folder", theme.FAINT, 13).pixmap(13, 13))
        path_icon.setFixedSize(13, 13)
        path_row.addWidget(path_icon)
        self.path_label = muted("", wrap=False)
        self.path_label.setObjectName("ProjectPath")
        path_row.addWidget(self.path_label, 1)
        self.path_row = path_row
        layout.addLayout(path_row)

        self.description_label = muted("", wrap=True)
        self.description_label.setObjectName("ProjectDescription")
        self.description_label.setVisible(False)
        layout.addWidget(self.description_label)

        self.missing_banner = QFrame()
        self.missing_banner.setObjectName("MissingProjectBanner")
        missing_layout = QHBoxLayout(self.missing_banner)
        missing_layout.setContentsMargins(12, 8, 12, 8)
        missing_layout.setSpacing(8)
        warning = QLabel()
        warning.setPixmap(icon("info", theme.WARNING, 15).pixmap(15, 15))
        missing_layout.addWidget(warning)
        self.missing_label = muted("", wrap=True)
        missing_layout.addWidget(self.missing_label, 1)
        self.missing_banner.setVisible(False)
        layout.addWidget(self.missing_banner)

        actions = QHBoxLayout()
        actions.setSpacing(7)
        self.open_button = ghost_button("Open folder", "folder")
        actions.addWidget(self.open_button)
        self.terminal_button = ghost_button("Terminal", "terminal")
        actions.addWidget(self.terminal_button)
        self.refresh_button = ghost_button("Refresh", "refresh")
        actions.addWidget(self.refresh_button)
        actions.addStretch(1)
        self.more_button = icon_button("more", "More project actions", button_size=30)
        actions.addWidget(self.more_button)
        layout.addLayout(actions)
        return header

    def _build_main(self) -> QWidget:
        main = QWidget()
        layout = QVBoxLayout(main)
        layout.setContentsMargins(22, 12, 12, 14)
        layout.setSpacing(8)

        self.tabs = QTabWidget()
        self.tabs.setObjectName("ProjectTabs")
        self.tabs.setDocumentMode(True)

        files = QWidget()
        files_layout = QVBoxLayout(files)
        files_layout.setContentsMargins(0, 8, 0, 0)
        files_layout.setSpacing(6)

        bar = QHBoxLayout()
        bar.setSpacing(6)
        self.up_button = icon_button("arrow-left", "Go up one folder", button_size=28)
        bar.addWidget(self.up_button)
        self.crumb_label = label("", "muted")
        self.crumb_label.setObjectName("ExplorerPath")
        bar.addWidget(self.crumb_label, 1)
        self.entries_label = muted("", wrap=False)
        bar.addWidget(self.entries_label)
        files_layout.addLayout(bar)

        self.file_tree = QTreeWidget()
        self.file_tree.setObjectName("FileTable")
        self.file_tree.setColumnCount(3)
        self.file_tree.setHeaderLabels(["Name", "Size", "Modified"])
        self.file_tree.setRootIsDecorated(False)
        self.file_tree.setUniformRowHeights(True)
        self.file_tree.setIndentation(0)
        self.file_tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.file_tree.header().setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        self.file_tree.header().setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
        self.file_tree.header().resizeSection(1, 92)
        self.file_tree.header().resizeSection(2, 150)
        files_layout.addWidget(self.file_tree, 1)

        self.files_hint = muted(
            "Double-click a folder to browse it, or a file to open a read-only view.",
            wrap=True,
        )
        self.files_hint.setStyleSheet(f"font-size: 8pt; color: {theme.FAINT};")
        files_layout.addWidget(self.files_hint)
        self.tabs.addTab(files, "Files")

        activity = QWidget()
        activity_layout = QVBoxLayout(activity)
        activity_layout.setContentsMargins(0, 8, 0, 0)
        activity_layout.setSpacing(8)
        activity_layout.addWidget(section("Recently modified files"))
        self.recent_tree = QTreeWidget()
        self.recent_tree.setObjectName("FileTable")
        self.recent_tree.setColumnCount(3)
        self.recent_tree.setHeaderLabels(["File", "Modified", "Size"])
        self.recent_tree.setRootIsDecorated(False)
        self.recent_tree.setUniformRowHeights(True)
        self.recent_tree.setIndentation(0)
        self.recent_tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.recent_tree.header().setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        self.recent_tree.header().setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
        self.recent_tree.header().resizeSection(1, 150)
        self.recent_tree.header().resizeSection(2, 92)
        activity_layout.addWidget(self.recent_tree, 2)

        self.commits_section = section("Recent commits")
        activity_layout.addWidget(self.commits_section)
        self.commit_tree = QTreeWidget()
        self.commit_tree.setObjectName("FileTable")
        self.commit_tree.setColumnCount(3)
        self.commit_tree.setHeaderLabels(["Commit", "Date", "Summary"])
        self.commit_tree.setRootIsDecorated(False)
        self.commit_tree.setUniformRowHeights(True)
        self.commit_tree.setIndentation(0)
        self.commit_tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        self.commit_tree.header().setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        self.commit_tree.header().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.commit_tree.header().resizeSection(0, 88)
        self.commit_tree.header().resizeSection(1, 140)
        activity_layout.addWidget(self.commit_tree, 1)
        self.tabs.addTab(activity, "Activity")

        git_page = QWidget()
        git_layout = QVBoxLayout(git_page)
        git_layout.setContentsMargins(0, 8, 0, 0)
        git_layout.setSpacing(8)
        self.git_panel = GitPanel(self.ctx)
        git_layout.addWidget(self.git_panel, 1)
        self.tabs.addTab(git_page, "Git")

        layout.addWidget(self.tabs, 1)
        return main

    def _build_info_panel(self) -> QWidget:
        panel = QFrame()
        panel.setObjectName("ProjectInfo")
        panel.setMinimumWidth(260)
        panel.setMaximumWidth(340)
        outer = QVBoxLayout(panel)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(18, 16, 18, 18)
        layout.setSpacing(8)
        layout.addWidget(section("About"))

        self._info_values: dict[str, QLabel] = {}
        self._info_rows: dict[str, QWidget] = {}
        for key in (
            "Location",
            "Status",
            "Project type",
            "Frameworks",
            "Files",
            "Folders",
            "Size",
            "Last indexed",
            "Configuration",
        ):
            self._add_info_row(layout, key)

        self.git_group = QWidget()
        git_layout = QVBoxLayout(self.git_group)
        git_layout.setContentsMargins(0, 4, 0, 0)
        git_layout.setSpacing(8)
        git_layout.addWidget(section("Git repository"))
        for key in ("Branch", "Latest commit", "Working tree", "Remote"):
            self._add_info_row(git_layout, key, parent=self.git_group)
        layout.addWidget(self.git_group)

        activity_group = QWidget()
        activity_layout = QVBoxLayout(activity_group)
        activity_layout.setContentsMargins(0, 4, 0, 0)
        activity_layout.setSpacing(8)
        activity_layout.addWidget(section("Project activity"))
        self.activity_summary = muted("", wrap=True)
        activity_layout.addWidget(self.activity_summary)
        layout.addWidget(activity_group)

        layout.addStretch(1)
        scroll.setWidget(content)
        outer.addWidget(scroll)
        self.info_panel = panel
        return panel

    def _add_info_row(
        self, layout: QVBoxLayout, key: str, parent: QWidget | None = None
    ) -> None:
        row = QWidget(parent)
        row_layout = QVBoxLayout(row)
        row_layout.setContentsMargins(0, 0, 0, 0)
        row_layout.setSpacing(1)
        name = QLabel(key)
        name.setStyleSheet(f"color: {theme.FAINT}; font-size: 8pt;")
        value = QLabel("")
        value.setWordWrap(True)
        value.setStyleSheet(f"color: {theme.TEXT_SOFT}; font-size: 9pt;")
        row_layout.addWidget(name)
        row_layout.addWidget(value)
        layout.addWidget(row)
        self._info_values[key] = value
        self._info_rows[key] = row
        row.setVisible(False)

    # -- data -------------------------------------------------------------

    def open_project(self, project_id: str) -> None:
        self.project_id = str(project_id)
        self.project = self.ctx.db.get_project(self.project_id)
        self._relative = ""
        if not self.project:
            self.project_id = ""
            toast_message(self, "That project is no longer attached.")
            self.back_requested.emit()
            return
        self.tabs.setCurrentIndex(0)
        self._render_header()
        self._render_index_info()
        self._check_path()
        self.git_panel.set_project(self.project)
        self._load_directory("")
        self._load_activity()

    def set_project(self, project_id: str) -> None:
        self.open_project(project_id)

    def _render_header(self) -> None:
        project = self.project or {}
        name = str(project.get("name") or "Project")
        root = str(project.get("root_path") or "")
        self.crumb_name.setText(name)
        self.title_label.setText(name)
        self.path_label.setText(root)
        prefix = Path(root).name if root else name
        self.crumb_label.setText(prefix)
        self.entries_label.setText("")
        self.description_label.setVisible(False)
        self.recent_tree.clear()
        self.commit_tree.clear()
        self.commits_section.setVisible(False)
        self.commit_tree.setVisible(False)

    def _render_index_info(self) -> None:
        project = self.project or {}
        index = project.get("index") or {}
        stats = index.get("stats") or {}
        languages = index.get("language_stats") or project.get("language_stats") or {}
        documentation = {"Markdown", "Text", "JSON", "YAML", "TOML", "INI", "Config", "Lockfile", "Other", "CSV"}
        top_language = next(
            (name for name in languages if name not in documentation),
            next(iter(languages), ""),
        )
        frameworks = [
            str(item.get("name") if isinstance(item, dict) else item)
            for item in index.get("frameworks") or []
            if item
        ]
        files = index.get("files") or []
        folders = {
            str(Path(str(item.get("path") or "")).parent.as_posix())
            for item in files
            if item.get("path")
        }
        folders.discard(".")
        configs = [str(item) for item in index.get("config_files") or []]
        count = int(stats.get("total_files") or project.get("file_count") or 0)
        self._set_info("Location", str(project.get("root_path") or ""))
        self._set_info("Status", "Available" if self._available else "Folder missing")
        self._set_info("Project type", top_language)
        self._set_info("Frameworks", ", ".join(frameworks[:5]))
        self._set_info("Files", f"{count:,}" if count else "")
        self._set_info("Folders", f"{len(folders):,}" if folders else "")
        self._set_info(
            "Size", human_size(stats.get("total_bytes") or 0) if stats.get("total_bytes") else ""
        )
        generated = str(index.get("generated_at") or "")
        self._set_info("Last indexed", generated.replace("T", " ")[:16] if generated else "")
        self._set_info("Configuration", ", ".join(configs[:8]))
        self.status_badge.setText("LOCAL")

    def _set_info(self, key: str, value: str) -> None:
        value = str(value or "").strip()
        label_widget = self._info_values.get(key)
        row = self._info_rows.get(key)
        if label_widget is None or row is None:
            return
        label_widget.setText(value)
        row.setVisible(bool(value))

    def _check_path(self) -> None:
        root = str((self.project or {}).get("root_path") or "")
        target = Path(root) if root else None
        self._available = bool(target and target.is_dir() and os.access(target, os.R_OK))
        self.missing_banner.setVisible(not self._available)
        self._set_info("Status", "Available" if self._available else "Folder missing")
        if not self._available:
            self.missing_label.setText(
                "This folder is missing or unreadable. The saved index is kept, but files "
                "cannot be listed until the folder is available again."
            )
        for widget in (
            self.open_button,
            self.terminal_button,
            self.chat_button,
            self.build_button,
        ):
            widget.setEnabled(self._available)
        self.up_button.setEnabled(self._available and bool(self._relative))
        self.file_tree.setEnabled(self._available)
        self.recent_tree.setEnabled(self._available)

    def _load_directory(self, relative: str) -> None:
        if not self.project:
            return
        if self._dir_task is not None:
            return
        root = Path(str(self.project.get("root_path") or ""))
        self._relative = relative
        self.crumb_label.setText(self._crumb_text(root, relative))
        self.up_button.setEnabled(bool(relative) and self._available)
        self.file_tree.clear()
        self.entries_label.setText("Reading…")
        settings = self.ctx.db.get_settings()
        task = FunctionTask(directory_entries, root, relative, settings, parent=self)
        task.finished_ok.connect(self._directory_loaded)
        task.failed.connect(self._directory_failed)
        task.finished.connect(lambda: self._finished(task))
        self._dir_task = task
        task.start()

    def _finished(self, task: FunctionTask) -> None:
        if self._dir_task is task:
            self._dir_task = None
        if self._scan_task is task:
            self._scan_task = None
        if self._activity_task is task:
            self._activity_task = None
        task.deleteLater()

    def _directory_loaded(self, payload: dict[str, Any]) -> None:
        self._dir_task = None
        self.file_tree.clear()
        error = str(payload.get("error") or "")
        entries = payload.get("entries") or []
        for entry in entries:
            is_dir = bool(entry.get("is_dir"))
            item = _tree_item(
                [
                    str(entry.get("name") or ""),
                    "" if is_dir else human_size(entry.get("size") or 0),
                    human_time(entry.get("mtime") or 0),
                ],
                "dir" if is_dir else "file",
                str(entry.get("path") or ""),
            )
            item.setIcon(
                0,
                icon(
                    "folder" if is_dir else ("code" if Path(str(entry.get("name"))).suffix.lower() in CODE_SUFFIXES else "file-text"),
                    theme.ACCENT if is_dir else theme.MUTED,
                    15,
                ),
            )
            self.file_tree.addTopLevelItem(item)
        if error:
            self.entries_label.setText("Unavailable")
            self.files_hint.setText(error)
        elif not entries:
            self.entries_label.setText("0 items")
            self.files_hint.setText("This folder is empty.")
        else:
            suffix = " · list truncated" if payload.get("truncated") else ""
            self.entries_label.setText(f"{len(entries)} items{suffix}")
            self.files_hint.setText(
                "Double-click a folder to browse it, or a file to open a read-only view."
            )

    def _directory_failed(self, message: str) -> None:
        self.entries_label.setText("Unavailable")
        self.files_hint.setText(f"Could not list this folder: {message}")

    def _crumb_text(self, root: Path, relative: str) -> str:
        base = root.name or str(root)
        return base if not relative else f"{base} / " + relative.replace("/", " / ")

    def _load_activity(self) -> None:
        if not self.project or self._activity_task is not None:
            return
        root = Path(str(self.project.get("root_path") or ""))
        settings = self.ctx.db.get_settings()
        if not root.is_dir():
            self._apply_activity({"missing": True})
            return

        def load() -> dict[str, Any]:
            description = readme_description(root)
            recent = recent_files(root, settings)
            folders = folder_count(root, settings)
            git: dict[str, Any] | None = None
            try:
                repo = GitRepo(root)
                git = {"status": repo.status(), "log": repo.log(8)}
            except GitError:
                git = None
            except Exception:
                git = None
            return {
                "description": description,
                "recent": recent,
                "folders": folders,
                "git": git,
            }

        task = FunctionTask(load, parent=self)
        task.finished_ok.connect(self._apply_activity)
        task.failed.connect(lambda message: self._apply_activity({"error": message}))
        task.finished.connect(lambda: self._finished(task))
        self._activity_task = task
        task.start()

    def _apply_activity(self, payload: dict[str, Any]) -> None:
        self._activity_task = None
        if payload.get("missing"):
            self.recent_tree.clear()
            self.activity_summary.setText("The project folder is unavailable.")
            self.git_group.setVisible(False)
            return
        if payload.get("error"):
            self.activity_summary.setText(f"Activity could not be read: {payload['error']}")
        if payload.get("folders") is not None:
            self._set_info("Folders", f"{int(payload['folders']):,}")
        description = str(payload.get("description") or "")
        self.description_label.setText(description)
        self.description_label.setVisible(bool(description))

        self.recent_tree.clear()
        recent = payload.get("recent") or []
        for entry in recent:
            item = _tree_item(
                [
                    str(entry.get("path") or ""),
                    human_time(entry.get("mtime") or 0),
                    human_size(entry.get("size") or 0),
                ],
                "file",
                str(entry.get("path") or ""),
            )
            suffix = Path(str(entry.get("path"))).suffix.lower()
            item.setIcon(0, icon("code" if suffix in CODE_SUFFIXES else "file-text", theme.MUTED, 14))
            self.recent_tree.addTopLevelItem(item)

        git = payload.get("git")
        self.commit_tree.clear()
        if not git:
            self.git_group.setVisible(False)
            self.commits_section.setVisible(False)
            self.commit_tree.setVisible(False)
            for key in ("Branch", "Latest commit", "Working tree", "Remote"):
                self._set_info(key, "")
            self.activity_summary.setText(
                f"{len(recent)} files changed recently · Git metadata is not available."
                if recent
                else "No recent file changes were found."
            )
            return

        status = git.get("status") or {}
        commits = git.get("log") or []
        branch = str(status.get("branch") or "")
        self._set_info("Branch", branch)
        if commits:
            latest = commits[0]
            self._set_info(
                "Latest commit",
                f"{latest.get('summary') or ''} · {latest.get('sha') or ''}",
            )
            self.activity_summary.setText(
                f"Latest activity {latest.get('date') or ''} · {latest.get('author') or ''}"
            )
        else:
            self._set_info("Latest commit", "")
            self.activity_summary.setText("This repository has no commits yet.")
        if status.get("clean"):
            working = "Clean"
        else:
            working = (
                f"{len(status.get('staged') or [])} staged · "
                f"{len(status.get('unstaged') or [])} modified · "
                f"{len(status.get('untracked') or [])} untracked"
            )
        self._set_info("Working tree", working)
        remotes = status.get("remotes") or []
        self._set_info("Remote", f"{remotes[0]['name']} → {remotes[0]['url']}" if remotes else "")
        self.git_group.setVisible(True)

        for commit in commits:
            item = _tree_item(
                [
                    str(commit.get("sha") or ""),
                    str(commit.get("date") or ""),
                    str(commit.get("summary") or ""),
                ],
                "commit",
                str(commit.get("sha") or ""),
            )
            item.setToolTip(2, str(commit.get("author") or ""))
            self.commit_tree.addTopLevelItem(item)
        self.commits_section.setVisible(bool(commits))
        self.commit_tree.setVisible(bool(commits))

    # -- actions ----------------------------------------------------------

    def refresh(self) -> None:
        if not self.project or self._scan_task is not None:
            return
        self._check_path()
        if not self._available:
            self._load_activity()
            self._load_directory(self._relative)
            toast_message(self, "The project folder is not available.")
            return
        project_id = self.project_id
        self.refresh_button.setEnabled(False)
        self.files_hint.setText("Refreshing project information…")
        task = FunctionTask(self.ctx.indexer.rescan, project_id, parent=self)
        task.finished_ok.connect(self._refreshed)
        task.failed.connect(self._refresh_failed)
        task.finished.connect(lambda: self._finished(task))
        self._scan_task = task
        task.start()

    def _refreshed(self, project: dict[str, Any]) -> None:
        self.refresh_button.setEnabled(True)
        if not project:
            return
        self.project = project
        self._render_header()
        self._render_index_info()
        self._check_path()
        self.git_panel.set_project(project)
        self._load_directory(self._relative)
        self._load_activity()
        self.projects_changed.emit()
        toast_message(self, "Project information refreshed.")

    def _refresh_failed(self, message: str) -> None:
        self.refresh_button.setEnabled(True)
        self.files_hint.setText(f"Refresh failed: {message}")
        toast_message(self, f"Could not refresh the project: {message}")

    def _go_up(self) -> None:
        if not self._relative:
            return
        parent = str(Path(self._relative).parent.as_posix())
        self._load_directory("" if parent == "." else parent)

    def _entry_activated(self, item: QTreeWidgetItem, _column: int) -> None:
        data = item.data(0, Qt.ItemDataRole.UserRole) or ("", "")
        kind, path = data
        if not path:
            return
        if kind == "dir":
            self._load_directory(str(path))
        else:
            self._open_file(str(path))

    def _recent_activated(self, item: QTreeWidgetItem, _column: int) -> None:
        data = item.data(0, Qt.ItemDataRole.UserRole) or ("", "")
        if data[1]:
            self._open_file(str(data[1]))

    def _open_file(self, relative: str) -> None:
        if not self.project:
            return
        FileViewerDialog(self.project, relative, self).exec()

    def _open_folder(self) -> None:
        root = str((self.project or {}).get("root_path") or "")
        if root and Path(root).is_dir():
            QDesktopServices.openUrl(QUrl.fromLocalFile(root))

    def _open_terminal(self) -> None:
        root = str((self.project or {}).get("root_path") or "")
        if not root or not Path(root).is_dir():
            toast_message(self, "The project folder is not available.")
            return
        try:
            from PySide6.QtCore import QProcess

            if sys.platform.startswith("win"):
                escaped = root.replace("'", "''")
                started = QProcess.startDetached(
                    "powershell.exe",
                    ["-NoExit", "-Command", f"Set-Location -LiteralPath '{escaped}'"],
                )
            elif sys.platform == "darwin":
                started = QProcess.startDetached("open", ["-a", "Terminal", root])
            else:
                started = False
                for terminal in ("x-terminal-emulator", "gnome-terminal", "konsole", "xterm"):
                    if QProcess.startDetached(terminal, ["--working-directory", root]):
                        started = True
                        break
            if not started:
                toast_message(self, "No terminal application could be opened.")
        except Exception as exc:  # pragma: no cover - platform specific
            toast_message(self, f"Could not open a terminal: {exc}")

    def _more_menu(self) -> None:
        if not self.project:
            return
        menu = QMenu(self)
        browse = menu.addAction("Browse indexed files…")
        copy = menu.addAction("Copy project path")
        menu.addSeparator()
        remove = menu.addAction("Remove from RepoPilot…")
        chosen = menu.exec(self.more_button.mapToGlobal(self.more_button.rect().bottomLeft()))
        if chosen is browse:
            FileBrowserDialog(self.project, self).exec()
        elif chosen is copy:
            QApplication.clipboard().setText(str(self.project.get("root_path") or ""))
            toast_message(self, "Project path copied.")
        elif chosen is remove:
            self._remove_project()

    def _remove_project(self) -> None:
        if not self.project:
            return
        if not confirm(
            self,
            "Remove project",
            f"Remove “{self.project.get('name')}” from RepoPilot?\n\n"
            "Only RepoPilot's local index and settings are removed. The folder and every "
            "file on disk stay exactly where they are.",
            "Remove",
            danger=True,
        ):
            return
        project_id = self.project_id
        self.ctx.db.delete_project(project_id)
        self.project = None
        self.project_id = ""
        self.project_removed.emit(project_id)
        toast_message(self, "Project removed from RepoPilot. Files were not touched.")

    def _toggle_info(self) -> None:
        self._info_collapsed = not self._info_collapsed
        self.info_panel.setVisible(not self._info_collapsed)
        self.info_button.setToolTip(
            "Show project information" if self._info_collapsed else "Hide project information"
        )
        self.ctx.db.set_settings(
            {"project_info_collapsed": "true" if self._info_collapsed else "false"}
        )

    def _tab_changed(self, index: int) -> None:
        if index == 1:
            self._load_activity()
        elif index == 2 and self.project:
            self.git_panel.refresh()

    def refresh_if_current(self) -> None:
        if self.project_id:
            self.project = self.ctx.db.get_project(self.project_id)
            if not self.project:
                self.back_requested.emit()
                return
            self._render_header()
            self._render_index_info()
            self._check_path()
            self._load_directory(self._relative)

    def showEvent(self, event) -> None:  # noqa: ANN001 - Qt event
        super().showEvent(event)
        if not self.project_id:
            return
        self._check_path()
        self._load_directory(self._relative)
        self._load_activity()

    def shutdown(self) -> None:
        for task in (self._scan_task, self._dir_task, self._activity_task):
            if task is not None and task.isRunning():
                task.wait(2000)
        self.git_panel.shutdown()
