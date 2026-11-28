"""Floating message composer: rounded shell, attachments, selectors, send/stop."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QEvent, QSize, Qt, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from . import theme
from .icons import icon
from .widgets import icon_button, round_button


class _Input(QPlainTextEdit):
    """Enter sends, Shift+Enter inserts a newline, auto-grows up to a limit."""

    submitted = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("ComposerInput")
        self.setPlaceholderText("Message RepoPilot")
        self.setTabChangesFocus(True)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.document().setDocumentMargin(4)
        self.setFixedHeight(30)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.textChanged.connect(self._auto_grow)

    def keyPressEvent(self, event) -> None:  # noqa: ANN001 - Qt event
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
                super().keyPressEvent(event)
                return
            event.accept()
            self.submitted.emit()
            return
        super().keyPressEvent(event)

    def _auto_grow(self) -> None:
        height = int(self.document().size().height()) + 12
        self.setFixedHeight(max(30, min(168, height)))


class AttachmentChip(QWidget):
    removed = Signal(int)

    def __init__(self, index: int, name: str, size: int, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(9, 3, 3, 3)
        layout.setSpacing(5)
        self.setStyleSheet("background-color: #2E2E2E; border-radius: 9px;")
        text = QLabel(f"{name}  ·  {size / 1024:.1f} KB")
        text.setStyleSheet("color: #C9C9CF; font-size: 8pt; background: transparent;")
        layout.addWidget(text)
        remove = QPushButton()
        remove.setProperty("variant", "icon")
        remove.setIcon(icon("x", theme.MUTED, 12))
        remove.setIconSize(QSize(12, 12))
        remove.setFixedSize(20, 20)
        remove.setCursor(Qt.CursorShape.PointingHandCursor)
        remove.setToolTip("Remove attachment")
        remove.clicked.connect(lambda: self.removed.emit(index))
        layout.addWidget(remove)


class Composer(QWidget):
    send_requested = Signal(str)
    stop_requested = Signal()
    attach_files_requested = Signal()
    attach_folder_requested = Signal()
    agent_changed = Signal(str)
    model_changed = Signal(str)
    refresh_models_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("Composer")
        self._attachments: list[dict[str, Any]] = []
        self._streaming = False
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        shell = QFrame()
        shell.setObjectName("ComposerShell")
        self.shell = shell
        shell_layout = QVBoxLayout(shell)
        shell_layout.setContentsMargins(12, 10, 10, 10)
        shell_layout.setSpacing(6)

        self._chips_row = QHBoxLayout()
        self._chips_row.setSpacing(6)
        self._chips_row.addStretch(1)
        self._chips_host = QWidget()
        self._chips_host.setLayout(self._chips_row)
        self._chips_host.hide()
        shell_layout.addWidget(self._chips_host)

        self.input = _Input(shell)
        self.input.submitted.connect(self._submit)
        self.input.textChanged.connect(self._update_send_state)
        self.input.textChanged.connect(self._sync_height)
        shell_layout.addWidget(self.input)

        controls = QHBoxLayout()
        controls.setSpacing(4)

        self.attach_file_button = icon_button(
            "paperclip", "Attach files", button_size=30
        )
        self.attach_file_button.clicked.connect(self.attach_files_requested)
        controls.addWidget(self.attach_file_button)

        self.attach_folder_button = icon_button(
            "folder-plus", "Attach a project folder", button_size=30
        )
        self.attach_folder_button.clicked.connect(self.attach_folder_requested)
        controls.addWidget(self.attach_folder_button)

        controls.addSpacing(4)
        self.agent_combo = QComboBox()
        self.agent_combo.setObjectName("ComposerSelect")
        self.agent_combo.setMinimumWidth(110)
        self.agent_combo.setMaximumWidth(190)
        self.agent_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        self.agent_combo.setToolTip("Agent")
        self.agent_combo.currentIndexChanged.connect(self._agent_index_changed)
        controls.addWidget(self.agent_combo)

        self.model_combo = QComboBox()
        self.model_combo.setObjectName("ComposerSelect")
        self.model_combo.setEditable(True)
        self.model_combo.setMinimumWidth(200)
        self.model_combo.setMaximumWidth(300)
        self.model_combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.model_combo.setToolTip("Model")
        self.model_combo.currentTextChanged.connect(self._model_text_changed)
        controls.addWidget(self.model_combo, 1)

        self.refresh_models_button = icon_button(
            "refresh", "Discover models for this provider", button_size=28
        )
        self.refresh_models_button.clicked.connect(self.refresh_models_requested)
        controls.addWidget(self.refresh_models_button)

        controls.addStretch(1)

        self.send_button = round_button("arrow-up", "Send (Enter)")
        self.send_button.clicked.connect(self._submit)
        controls.addWidget(self.send_button)

        self.stop_button = round_button("stop", "Stop generating", variant="stop", icon_color="#0B0B0B")
        self.stop_button.hide()
        self.stop_button.clicked.connect(self.stop_requested)
        controls.addWidget(self.stop_button)

        shell_layout.addLayout(controls)
        outer.addWidget(shell)
        self._sync_height()
        self._update_send_state()

    # -- attachments -----------------------------------------------------

    def attachments(self) -> list[dict[str, Any]]:
        return list(self._attachments)

    def add_attachment(self, attachment: dict[str, Any]) -> None:
        self._attachments.append(attachment)
        self._rebuild_chips()
        self._update_send_state()

    def clear_attachments(self) -> None:
        self._attachments.clear()
        self._rebuild_chips()
        self._update_send_state()

    def _rebuild_chips(self) -> None:
        while self._chips_row.count():
            item = self._chips_row.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        for index, attachment in enumerate(self._attachments):
            chip = AttachmentChip(
                index,
                str(attachment.get("name") or "file"),
                int(attachment.get("size") or 0),
            )
            chip.removed.connect(self._remove_attachment)
            self._chips_row.addWidget(chip)
        self._chips_row.addStretch(1)
        self._chips_host.setVisible(bool(self._attachments))
        self._sync_height()

    def _remove_attachment(self, index: int) -> None:
        if 0 <= index < len(self._attachments):
            self._attachments.pop(index)
        self._rebuild_chips()
        self._update_send_state()

    # -- selectors -------------------------------------------------------

    def set_agents(self, agents: list[dict[str, Any]], current_id: str = "") -> None:
        self.agent_combo.blockSignals(True)
        self.agent_combo.clear()
        for agent in agents:
            name = str(agent.get("name") or "Agent")
            if not agent.get("enabled", True):
                name += " (off)"
            self.agent_combo.addItem(name, agent.get("id"))
        if current_id:
            index = self.agent_combo.findData(current_id)
            if index >= 0:
                self.agent_combo.setCurrentIndex(index)
        self.agent_combo.blockSignals(False)
        self.agent_combo.setToolTip(
            "Agent: " + (self.agent_combo.currentText() or "none")
        )

    def current_agent_id(self) -> str:
        data = self.agent_combo.currentData()
        return str(data) if data else ""

    def set_agent_id(self, agent_id: str) -> None:
        index = self.agent_combo.findData(agent_id)
        if index >= 0:
            self.agent_combo.blockSignals(True)
            self.agent_combo.setCurrentIndex(index)
            self.agent_combo.blockSignals(False)
            self.agent_combo.setToolTip("Agent: " + self.agent_combo.currentText())

    def set_models(self, models: list[str], current: str = "") -> None:
        self.model_combo.blockSignals(True)
        self.model_combo.clear()
        self.model_combo.addItems(models)
        editor = self.model_combo.lineEdit()
        if current and editor is not None:
            editor.setText(current)
            editor.setCursorPosition(0)
        self.model_combo.blockSignals(False)
        self._align_model_text()
        self._update_send_state()

    def current_model(self) -> str:
        return self.model_combo.currentText().strip()

    def set_model_text(self, model: str) -> None:
        self.model_combo.blockSignals(True)
        editor = self.model_combo.lineEdit()
        if editor is not None:
            editor.setText(model)
            editor.setCursorPosition(0)
        else:
            self.model_combo.setCurrentText(model)
        self.model_combo.blockSignals(False)
        self._align_model_text()

    def _align_model_text(self) -> None:
        editor = self.model_combo.lineEdit()
        if editor is not None:
            editor.setAlignment(Qt.AlignmentFlag.AlignLeft)
            editor.setCursorPosition(0)

    def _agent_index_changed(self, _index: int) -> None:
        agent_id = self.current_agent_id()
        self.agent_combo.setToolTip("Agent: " + self.agent_combo.currentText())
        if agent_id:
            self.agent_changed.emit(agent_id)

    def _model_text_changed(self, text: str) -> None:
        if text.strip():
            self.model_changed.emit(text.strip())

    # -- submission ------------------------------------------------------

    def _submit(self) -> None:
        if self._streaming:
            return
        text = self.input.toPlainText().strip()
        if not text and not self._attachments:
            return
        self.send_requested.emit(text)

    def consume_input(self) -> None:
        self.input.clear()
        self.input.setFixedHeight(30)

    def set_streaming(self, streaming: bool) -> None:
        self._streaming = streaming
        self.send_button.setVisible(not streaming)
        self.stop_button.setVisible(streaming)
        self.attach_file_button.setEnabled(not streaming)
        self.attach_folder_button.setEnabled(not streaming)
        self.refresh_models_button.setEnabled(not streaming)
        self.agent_combo.setEnabled(not streaming)
        self.model_combo.setEnabled(not streaming)
        self._update_send_state()

    def _update_send_state(self) -> None:
        has_content = bool(self.input.toPlainText().strip()) or bool(self._attachments)
        self.send_button.setEnabled(has_content and not self._streaming)

    def _sync_height(self) -> None:
        chips = 32 if self._attachments else 0
        self.setFixedHeight(20 + self.input.height() + 6 + 36 + chips)

    def focus_input(self) -> None:
        self.input.setFocus()

    def changeEvent(self, event) -> None:  # noqa: ANN001 - Qt event
        super().changeEvent(event)
        if event.type() == QEvent.Type.EnabledChange and not self.isEnabled():
            self.send_button.setEnabled(False)


def set_composer_font(composer: Composer, point_size: int) -> None:
    composer.input.setFont(QFont("Segoe UI", point_size))
