"""Standalone Code Reviews and Testing pages with a project selector."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QVBoxLayout,
    QWidget,
)

from .context import AppContext
from .review_report import ReviewReportWidget
from .test_dashboard import TestDashboardWidget
from .widgets import label, muted


class ProjectToolPage(QWidget):
    """Shared shell for review and test tools, kept out of the chat screen."""

    def __init__(
        self,
        ctx: AppContext,
        kind: str,
        title: str,
        subtitle: str,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self.kind = kind
        self.project_id = ""

        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 22, 28, 20)
        layout.setSpacing(12)

        head = QHBoxLayout()
        title_column = QVBoxLayout()
        title_column.setSpacing(2)
        title_column.addWidget(label(title, "title"))
        title_column.addWidget(muted(subtitle, wrap=True))
        head.addLayout(title_column, 1)

        self.project_combo = QComboBox()
        self.project_combo.setMinimumWidth(260)
        self.project_combo.setMaximumWidth(340)
        self.project_combo.currentIndexChanged.connect(self._project_changed)
        head.addWidget(self.project_combo, 0, Qt.AlignmentFlag.AlignTop)
        layout.addLayout(head)

        if kind == "reviews":
            self.widget = ReviewReportWidget(ctx)
        else:
            self.widget = TestDashboardWidget(ctx)
        layout.addWidget(self.widget, 1)

        self.refresh_projects()

    def refresh_projects(self, select: str | None = None) -> None:
        projects = self.ctx.db.list_projects()
        current = select if select is not None else self.project_id
        self.project_combo.blockSignals(True)
        self.project_combo.clear()
        if not projects:
            self.project_combo.addItem("No projects attached", "")
        for project in projects:
            self.project_combo.addItem(str(project["name"]), str(project["id"]))
        index = self.project_combo.findData(current)
        self.project_combo.setCurrentIndex(max(0, index))
        self.project_combo.blockSignals(False)
        self._project_changed(self.project_combo.currentIndex())

    def set_project(self, project_id: str) -> None:
        project = self.ctx.db.get_project(project_id)
        if not project:
            return
        index = self.project_combo.findData(project_id)
        if index >= 0:
            self.project_combo.blockSignals(True)
            self.project_combo.setCurrentIndex(index)
            self.project_combo.blockSignals(False)
        self.project_id = project_id
        self.widget.set_project(project)

    def _project_changed(self, _index: int) -> None:
        project_id = str(self.project_combo.currentData() or "")
        project = self.ctx.db.get_project(project_id) if project_id else None
        self.project_id = project_id if project else ""
        self.widget.set_project(project)

    def refresh_models(self) -> None:
        """Refresh provider/model controls if the current tool exposes them."""

        refresh = getattr(self.widget, "refresh_models", None)
        if callable(refresh):
            refresh()

    def shutdown(self) -> None:
        widget: Any = self.widget
        if hasattr(widget, "shutdown"):
            widget.shutdown()
