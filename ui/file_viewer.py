"""Read-only code viewer for project files."""

from __future__ import annotations

from typing import Any

from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QHBoxLayout,
    QPlainTextEdit,
    QToolTip,
    QVBoxLayout,
    QWidget,
)

from repopilot.projects.scanner import ProjectScanError, read_project_file

from .highlighter import CodeHighlighter, language_for_path
from .widgets import badge, ghost_button, label, muted

MAX_VIEWER_CHARS = 400_000


class FileViewerDialog(QDialog):
    def __init__(
        self,
        project: dict[str, Any],
        relative_path: str,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("FileViewerDialog")
        self.setAutoFillBackground(True)
        self.setWindowTitle(relative_path)
        self.resize(980, 720)
        self._content = ""

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(10)

        header = QHBoxLayout()
        header.setSpacing(8)
        header.addWidget(label(relative_path, "subtitle"), 1)
        language = language_for_path(relative_path) or "text"
        header.addWidget(badge(language))
        self.copy_button = ghost_button("Copy contents")
        self.copy_button.clicked.connect(self._copy)
        header.addWidget(self.copy_button)
        close_button = ghost_button("Close")
        close_button.clicked.connect(self.accept)
        header.addWidget(close_button)
        layout.addLayout(header)

        self.info = muted("")
        layout.addWidget(self.info)

        self.editor = QPlainTextEdit()
        self.editor.setReadOnly(True)
        self.editor.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.editor.setObjectName("CodeView")
        self.editor.setFont(QFont("Consolas", 10))
        self._highlighter = CodeHighlighter(self.editor.document(), language_for_path(relative_path))
        layout.addWidget(self.editor, 1)

        try:
            payload = read_project_file(project, relative_path, max_chars=MAX_VIEWER_CHARS)
        except ProjectScanError as exc:
            self.info.setText(str(exc))
            self.editor.setPlainText("")
            self.copy_button.setEnabled(False)
            return
        self._content = str(payload["content"])
        self.editor.setPlainText(self._content)
        size_kb = payload["size"] / 1024
        self.info.setText(
            f"{payload['language']} · {payload['lines']} lines · {size_kb:.1f} KB"
            + (" · truncated for display" if payload.get("truncated") else "")
        )

    def _copy(self) -> None:
        QApplication.clipboard().setText(self._content)
        QToolTip.showText(self.mapToGlobal(self.rect().topRight()), "File contents copied")
