"""File browser dialog: search the indexed tree, open one read-only viewer."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLineEdit,
    QPushButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from .file_viewer import FileViewerDialog
from . import theme
from .icons import icon
from .widgets import ghost_button, label, muted


class FileBrowserDialog(QDialog):
    def __init__(self, project: dict[str, Any], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.project = project
        self.setObjectName("FileBrowserDialog")
        self.setAutoFillBackground(True)
        self.setWindowTitle(f"{project.get('name')} — Files")
        self.resize(900, 660)
        self._items_by_path: dict[str, QTreeWidgetItem] = {}

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(10)

        header = QHBoxLayout()
        title_column = QVBoxLayout()
        title_column.setSpacing(1)
        title = label(str(project.get("name") or "Project"), "subtitle")
        title.setStyleSheet(f"color: {theme.TEXT}; font-size: 12pt; font-weight: 600;")
        title_column.addWidget(title)
        path = muted(str(project.get("root_path") or ""), wrap=False)
        path.setStyleSheet(f"font-size: 8pt; color: {theme.FAINT};")
        title_column.addWidget(path)
        header.addLayout(title_column, 1)
        self.open_button = QPushButton("Open file")
        self.open_button.setProperty("variant", "primary")
        self.open_button.setEnabled(False)
        self.open_button.clicked.connect(self._open_selected)
        header.addWidget(self.open_button)
        close_button = ghost_button("Close")
        close_button.clicked.connect(self.accept)
        header.addWidget(close_button)
        layout.addLayout(header)

        self.search = QLineEdit()
        self.search.setPlaceholderText("Filter by path or file name")
        self.search.setClearButtonEnabled(True)
        self.search.setContentsMargins(0, 4, 0, 0)
        self.search.textChanged.connect(self._filter)
        layout.addWidget(self.search)

        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setColumnCount(1)
        self.tree.setRootIsDecorated(True)
        self.tree.setIndentation(14)
        self.tree.itemDoubleClicked.connect(self._open_item)
        self.tree.currentItemChanged.connect(self._selection_changed)
        layout.addWidget(self.tree, 1)

        hint = muted("Double-click a file to open it read-only. Nothing is edited or run here.")
        hint.setStyleSheet(f"font-size: 8pt; color: {theme.FAINT};")
        layout.addWidget(hint)

        self._build()

    # -- tree -------------------------------------------------------------

    def _build(self) -> None:
        index = self.project.get("index") or {}
        root = index.get("file_tree") or {}
        for child in root.get("children") or []:
            self.tree.addTopLevelItem(self._make_item(child))
        self.tree.expandToDepth(1)

    def _make_item(self, node: dict[str, Any]) -> QTreeWidgetItem:
        item = QTreeWidgetItem([str(node.get("name") or "")])
        path = str(node.get("path") or "")
        if node.get("type") == "directory":
            item.setData(0, Qt.ItemDataRole.UserRole, ("dir", path))
            item.setIcon(0, icon("folder", theme.MUTED, 15))
            for child in node.get("children") or []:
                item.addChild(self._make_item(child))
        else:
            flags = [str(node.get("language") or "File")]
            if node.get("binary"):
                flags.append("binary")
            if node.get("too_large"):
                flags.append("large")
            item.setText(0, f"{node.get('name')}    {' · '.join(flags)}")
            item.setToolTip(0, path)
            item.setData(0, Qt.ItemDataRole.UserRole, ("file", path))
            item.setIcon(0, icon("file-text", theme.MUTED, 15))
            self._items_by_path[path] = item
        return item

    def _filter(self, text: str) -> None:
        needle = (text or "").strip().lower()
        for row in range(self.tree.topLevelItemCount()):
            self._filter_item(self.tree.topLevelItem(row), needle)
        if needle:
            self.tree.expandAll()

    def _filter_item(self, item: QTreeWidgetItem, needle: str) -> bool:
        data = item.data(0, Qt.ItemDataRole.UserRole) or ("", "")
        kind, path = data
        text = str(path) if kind == "dir" else f"{path} {item.text(0)}"
        child_visible = False
        for index in range(item.childCount()):
            if self._filter_item(item.child(index), needle):
                child_visible = True
        visible = (not needle) or (needle in text.lower()) or child_visible
        item.setHidden(not visible)
        return visible

    # -- opening ----------------------------------------------------------

    def _selection_changed(self, current: QTreeWidgetItem | None, _previous) -> None:  # noqa: ANN001
        data = current.data(0, Qt.ItemDataRole.UserRole) if current else None
        self.open_button.setEnabled(bool(data and data[0] == "file"))

    def _open_selected(self) -> None:
        item = self.tree.currentItem()
        if item is not None:
            self._open_item(item, 0)

    def _open_item(self, item: QTreeWidgetItem, _column: int) -> None:
        data = item.data(0, Qt.ItemDataRole.UserRole) or ("", "")
        kind, path = data
        if kind != "file" or not path:
            return
        FileViewerDialog(self.project, str(path), self).exec()
