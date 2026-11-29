"""Message composer: provider/model selectors, task modes and a rounded input."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QEvent, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPen
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from . import theme
from .icons import icon
from .mode_selector import ModeSelector
from .widgets import icon_button, round_button

MODE_PLACEHOLDERS = {
    "research": "Investigate the code and explain what you find — no changes.",
    "manual": "Describe the issue or change. Proposed fixes stay in draft for your review.",
    "autonomous": "Describe the outcome. Get a complete fix plan with verification steps.",
}

BUILD_PLACEHOLDER = (
    "Describe the build task. It runs as a verifiable build and streams into this chat."
)
INTENTS = ("chat", "build")


class _Input(QPlainTextEdit):
    """Enter sends, Shift+Enter inserts a newline, auto-grows up to a limit."""

    submitted = Signal()
    focus_changed = Signal(bool)
    height_changed = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("ComposerInput")
        self.setPlaceholderText(MODE_PLACEHOLDERS["manual"])
        self.setTabChangesFocus(True)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.document().setDocumentMargin(4)
        self.setFixedHeight(34)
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

    def focusInEvent(self, event) -> None:  # noqa: ANN001 - Qt event
        super().focusInEvent(event)
        self.focus_changed.emit(True)

    def focusOutEvent(self, event) -> None:  # noqa: ANN001 - Qt event
        super().focusOutEvent(event)
        self.focus_changed.emit(False)

    def _placeholder_height(self) -> int:
        """Empty input height, accounting for a placeholder that wraps."""

        if self.toPlainText().strip():
            return 34
        metrics = self.fontMetrics()
        available = max(80, self.viewport().width() - 8)
        rect = metrics.boundingRect(
            QRect(0, 0, available, 400),
            Qt.TextFlag.TextWordWrap,
            self.placeholderText(),
        )
        return max(34, rect.height() + 14)

    def _auto_grow(self) -> None:
        height = max(
            self._placeholder_height(), int(self.document().size().height()) + 12
        )
        target = max(34, min(168, height))
        if self.height() != target:
            self.setFixedHeight(target)
            self.height_changed.emit()

    def resizeEvent(self, event) -> None:  # noqa: ANN001 - Qt event
        super().resizeEvent(event)
        self._auto_grow()


class ComposerShell(QFrame):
    """Rounded surface with a gradient hairline edge, as in the reference."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._focused = False

    def set_focused(self, focused: bool) -> None:
        self._focused = bool(focused)
        self.update()

    def paintEvent(self, event) -> None:  # noqa: ANN001 - Qt event
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(self.rect()).adjusted(0.9, 0.9, -0.9, -0.9)
        pen = QPen(QColor(theme.accent() if self._focused else theme.BORDER_STRONG), 1.2)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(rect, 13.0, 13.0)
        painter.end()


class _ElidedLabel(QLabel):
    """Label that shortens attachment names instead of overflowing the row."""

    def __init__(self, text: str, parent: QWidget | None = None) -> None:
        super().__init__(text, parent)
        self._full_text = text
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setMinimumWidth(0)
        self.setToolTip(text)
        self._elide()

    def setText(self, text: str) -> None:  # noqa: N802 - Qt API
        self._full_text = text
        self.setToolTip(text)
        self._elide()

    def resizeEvent(self, event) -> None:  # noqa: ANN001 - Qt event
        super().resizeEvent(event)
        self._elide()

    def _elide(self) -> None:
        metrics = QFontMetrics(self.font())
        QLabel.setText(
            self,
            metrics.elidedText(self._full_text, Qt.TextElideMode.ElideMiddle, max(20, self.width())),
        )


class AttachmentChip(QWidget):
    removed = Signal(int)

    def __init__(self, index: int, name: str, size: int, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(9, 3, 3, 3)
        layout.setSpacing(5)
        self.setMaximumWidth(260)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.setStyleSheet(
            f"background-color: {theme.SURFACE_RAISED}; border: 1px solid {theme.BORDER};"
            " border-radius: 9px;"
        )
        text = _ElidedLabel(f"{name}  ·  {size / 1024:.1f} KB")
        text.setStyleSheet(
            f"color: {theme.MUTED}; font-size: 8pt; background: transparent;"
        )
        layout.addWidget(text, 1)
        remove = QPushButton()
        remove.setProperty("variant", "icon")
        remove.setIcon(icon("x", theme.FAINT, 12))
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
    provider_changed = Signal(str)
    model_changed = Signal(str)
    mode_changed = Signal(str)
    intent_changed = Signal(str)
    refresh_models_requested = Signal()
    model_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("Composer")
        self._attachments: list[dict[str, Any]] = []
        self._streaming = False
        self._mode = "manual"
        self._intent = "chat"
        self._locked = False
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        shell = ComposerShell()
        shell.setObjectName("ComposerShell")
        shell.setProperty("focused", False)
        self.shell = shell
        shell_layout = QVBoxLayout(shell)
        shell_layout.setContentsMargins(15, 12, 12, 10)
        shell_layout.setSpacing(8)

        self._chips_scroll = QScrollArea()
        self._chips_scroll.setObjectName("AttachmentStrip")
        self._chips_scroll.setWidgetResizable(True)
        self._chips_scroll.setFixedHeight(34)
        self._chips_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._chips_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self._chips_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._chips_scroll.setStyleSheet("QScrollArea#AttachmentStrip { background: transparent; border: none; }")
        self._chips_row = QHBoxLayout()
        self._chips_row.setContentsMargins(0, 0, 0, 0)
        self._chips_row.setSpacing(6)
        self._chips_row.addStretch(1)
        self._chips_host = QWidget()
        self._chips_host.setLayout(self._chips_row)
        self._chips_scroll.setWidget(self._chips_host)
        self._chips_scroll.hide()
        shell_layout.addWidget(self._chips_scroll)

        self.input = _Input(shell)
        self.input.submitted.connect(self._submit)
        self.input.textChanged.connect(self._update_send_state)
        self.input.textChanged.connect(self._sync_height)
        self.input.height_changed.connect(self._sync_height)
        self.input.focus_changed.connect(self._set_focused)
        shell_layout.addWidget(self.input)

        self.mode_selector = ModeSelector(shell)
        self.mode_selector.mode_changed.connect(self._mode_selected)
        # The header already carries the active mode description; the composer
        # stays to a single, quiet mode row like the reference design.
        self.mode_selector.description.setVisible(False)
        shell_layout.addWidget(self.mode_selector)

        controls = QHBoxLayout()
        controls.setSpacing(4)

        # Chat vs Build is a first-class choice where the user actually types, so
        # a build can be started from chat without hunting for another page.
        self.intent_button = QPushButton("Build")
        self.intent_button.setObjectName("IntentButton")
        self.intent_button.setProperty("variant", "intent")
        self.intent_button.setCheckable(True)
        self.intent_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.intent_button.setIcon(icon("bot", theme.MUTED, 14))
        self.intent_button.setIconSize(QSize(14, 14))
        self.intent_button.setToolTip(
            "Run this task as a build: plan phases, execute them and verify the result "
            "inside this chat."
        )
        self.intent_button.toggled.connect(self._intent_toggled)
        controls.addWidget(self.intent_button)

        self.attach_file_button = icon_button("paperclip", "Attach files", button_size=29)
        self.attach_file_button.clicked.connect(self.attach_files_requested)
        controls.addWidget(self.attach_file_button)

        self.attach_folder_button = icon_button(
            "folder-plus", "Attach a project folder", button_size=29
        )
        self.attach_folder_button.clicked.connect(self.attach_folder_requested)
        controls.addWidget(self.attach_folder_button)

        self.api_model_button = QPushButton("Model")
        self.api_model_button.setObjectName("ApiModelButton")
        self.api_model_button.setIcon(icon("layers", theme.accent(), 15))
        self.api_model_button.setIconSize(QSize(15, 15))
        self.api_model_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.api_model_button.setToolTip("Choose the API provider and model for this chat")
        self.api_model_button.setMaximumWidth(170)
        self.api_model_button.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.api_model_button.clicked.connect(self.model_requested)
        controls.addWidget(self.api_model_button, 1)

        controls.addSpacing(5)

        # Provider and model live in the header pill; hiding the duplicated
        # controls keeps the composer to one quiet row.
        self.provider_combo = QComboBox()
        self.provider_combo.setObjectName("ComposerSelect")
        self.provider_combo.setMinimumWidth(112)
        self.provider_combo.setMaximumWidth(190)
        self.provider_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        self.provider_combo.setToolTip("Active provider")
        self.provider_combo.currentIndexChanged.connect(self._provider_index_changed)
        self.provider_combo.hide()
        controls.addWidget(self.provider_combo)

        self.model_combo = QComboBox()
        self.model_combo.setObjectName("ComposerSelect")
        self.model_combo.setEditable(True)
        self.model_combo.setMinimumWidth(160)
        self.model_combo.setMaximumWidth(280)
        self.model_combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.model_combo.setToolTip("Model for the active provider")
        self.model_combo.currentTextChanged.connect(self._model_text_changed)
        self.model_combo.hide()
        controls.addWidget(self.model_combo, 1)

        self.refresh_models_button = icon_button(
            "refresh", "Discover models for this provider", button_size=27
        )
        self.refresh_models_button.clicked.connect(self.refresh_models_requested)
        self.refresh_models_button.hide()
        controls.addWidget(self.refresh_models_button)

        controls.addStretch(1)

        self.send_button = round_button("arrow-up", "Send (Enter)", icon_color=theme.TEXT)
        self.send_button.clicked.connect(self._submit)
        controls.addWidget(self.send_button)

        self.stop_button = round_button(
            "stop", "Stop generating", variant="stop", icon_color=theme.BACKGROUND
        )
        self.stop_button.hide()
        self.stop_button.clicked.connect(self.stop_requested)
        controls.addWidget(self.stop_button)

        shell_layout.addLayout(controls)
        outer.addWidget(shell)
        self._sync_height()
        self._update_send_state()

    # -- attachments -----------------------------------------------------

    def refresh_theme(self) -> None:
        """Re-colour the send/stop icons after a palette change."""

        self.send_button.setIcon(icon("play" if self.build_intent else "arrow-up", theme.TEXT, 17))
        self.stop_button.setIcon(icon("stop", theme.BACKGROUND, 17))
        self.refresh_models_button.setIcon(icon("refresh", theme.MUTED, 16))
        self.api_model_button.setIcon(icon("layers", theme.accent(), 15))
        self.intent_button.setIcon(
            icon("bot", theme.TEXT if self.build_intent else theme.MUTED, 14)
        )
        self.update()

    def set_model_label(self, text: str) -> None:
        """Keep the compact API/model affordance in sync with the header."""

        label_text = " ".join(str(text or "").split()) or "Model"
        self.api_model_button.setToolTip(f"Active model: {label_text}")
        self.api_model_button.setText(
            label_text if len(label_text) <= 22 else label_text[:21] + "…"
        )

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
        self._chips_host.adjustSize()
        self._chips_scroll.setVisible(bool(self._attachments))
        self._sync_height()

    def _remove_attachment(self, index: int) -> None:
        if 0 <= index < len(self._attachments):
            self._attachments.pop(index)
        self._rebuild_chips()
        self._update_send_state()

    # -- providers and models --------------------------------------------

    def set_providers(self, providers: list[dict[str, Any]], current_id: str = "") -> None:
        previous = self.current_provider_id()
        self.provider_combo.blockSignals(True)
        self.provider_combo.clear()
        for provider in providers:
            name = str(provider.get("name") or "Provider")
            if not provider.get("enabled", True):
                name += " (off)"
            self.provider_combo.addItem(name, provider.get("id"))
        if current_id:
            index = self.provider_combo.findData(current_id)
            if index >= 0:
                self.provider_combo.setCurrentIndex(index)
        elif self.provider_combo.count():
            self.provider_combo.setCurrentIndex(0)
        self.provider_combo.blockSignals(False)
        current = self.current_provider_id()
        self.provider_combo.setToolTip(
            f"Active provider: {self.provider_combo.currentText() or 'none'}"
        )
        self.refresh_models_button.setEnabled(bool(current) and not self._streaming)
        if current and current != previous:
            self.provider_changed.emit(current)

    def current_provider_id(self) -> str:
        data = self.provider_combo.currentData()
        return str(data) if data else ""

    def set_provider_id(self, provider_id: str) -> None:
        index = self.provider_combo.findData(provider_id)
        if index >= 0:
            self.provider_combo.blockSignals(True)
            self.provider_combo.setCurrentIndex(index)
            self.provider_combo.blockSignals(False)
            self.provider_combo.setToolTip(
                f"Active provider: {self.provider_combo.currentText()}"
            )
        self.refresh_models_button.setEnabled(bool(self.current_provider_id()) and not self._streaming)
        self._update_send_state()

    def set_models(self, models: list[str], current: str = "") -> None:
        self.model_combo.blockSignals(True)
        self.model_combo.clear()
        self.model_combo.addItems(models)
        editor = self.model_combo.lineEdit()
        chosen = current or (models[0] if models else "")
        if editor is not None:
            editor.setText(chosen)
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

    def _provider_index_changed(self, _index: int) -> None:
        provider_id = self.current_provider_id()
        self.provider_combo.setToolTip(
            f"Active provider: {self.provider_combo.currentText() or 'none'}"
        )
        self.refresh_models_button.setEnabled(bool(provider_id) and not self._streaming)
        self._update_send_state()
        if provider_id:
            self.provider_changed.emit(provider_id)

    def _model_text_changed(self, text: str) -> None:
        if text.strip():
            self.model_changed.emit(text.strip())

    # -- chat / build intent ----------------------------------------------

    @property
    def build_intent(self) -> bool:
        return self._intent == "build"

    def current_intent(self) -> str:
        return self._intent

    def set_intent(self, intent: str, announce: bool = False) -> None:
        selected = str(intent) if str(intent) in INTENTS else "chat"
        changed = selected != self._intent
        self._intent = selected
        self.intent_button.blockSignals(True)
        self.intent_button.setChecked(selected == "build")
        self.intent_button.blockSignals(False)
        self.intent_button.setText("Build")
        self.intent_button.setToolTip(
            "Build mode is on: this task will run as a verifiable build in this chat."
            if selected == "build"
            else "Run this task as a build: plan phases, execute them and verify the result "
            "inside this chat."
        )
        self.send_button.setIcon(icon("play" if selected == "build" else "arrow-up", theme.TEXT, 17))
        self.send_button.setToolTip(
            "Start build (Enter)" if selected == "build" else "Send (Enter)"
        )
        self.intent_button.setIcon(
            icon("bot", theme.TEXT if selected == "build" else theme.MUTED, 14)
        )
        self.input.setPlaceholderText(
            BUILD_PLACEHOLDER
            if selected == "build"
            else MODE_PLACEHOLDERS.get(self._mode, MODE_PLACEHOLDERS["manual"])
        )
        if announce and changed:
            self.intent_changed.emit(selected)

    def _intent_toggled(self, checked: bool) -> None:
        self.set_intent("build" if checked else "chat", announce=True)

    # -- modes ------------------------------------------------------------

    def current_mode(self) -> str:
        return self.mode_selector.current_mode()

    def set_mode(self, mode: str) -> None:
        self._mode = str(mode) if str(mode) in MODE_PLACEHOLDERS else "manual"
        self.mode_selector.set_mode(self._mode, announce=False)
        self.input.setPlaceholderText(
            BUILD_PLACEHOLDER if self.build_intent else MODE_PLACEHOLDERS[self._mode]
        )

    def _mode_selected(self, mode: str) -> None:
        self._mode = mode
        self.input.setPlaceholderText(
            BUILD_PLACEHOLDER
            if self.build_intent
            else MODE_PLACEHOLDERS.get(mode, MODE_PLACEHOLDERS["manual"])
        )
        self.mode_changed.emit(mode)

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
        self.input.setFixedHeight(34)
        self._sync_height()

    def set_locked(self, locked: bool) -> None:
        """Disable input while a build controls the conversation.

        Unlike :meth:`set_streaming` this keeps the send button visible, so the
        composer looks busy rather than like it mid-response.
        """

        self._locked = bool(locked)
        self.input.setReadOnly(self._locked)
        self.input.setEnabled(not self._locked)
        self.attach_file_button.setEnabled(not self._locked)
        self.attach_folder_button.setEnabled(not self._locked)
        self.intent_button.setEnabled(not self._locked)
        self.provider_combo.setEnabled(not self._locked)
        self.model_combo.setEnabled(not self._locked)
        self.refresh_models_button.setEnabled(
            bool(self.current_provider_id()) and not self._locked and not self._streaming
        )
        self.send_button.setToolTip(
            "A build is running in this chat · use the process block to pause or stop it"
            if self._locked
            else "Start build (Enter)"
            if self.build_intent
            else "Send (Enter)"
        )
        self._update_send_state()

    def is_locked(self) -> bool:
        return self._locked

    def set_streaming(self, streaming: bool) -> None:
        was_streaming = self._streaming
        self._streaming = streaming
        self.send_button.setVisible(not streaming)
        self.stop_button.setVisible(streaming)
        if was_streaming != streaming:
            from . import motion

            motion.fade_in(self.stop_button if streaming else self.send_button)
        self.attach_file_button.setEnabled(not streaming)
        self.attach_folder_button.setEnabled(not streaming)
        self.refresh_models_button.setEnabled(bool(self.current_provider_id()) and not streaming)
        self.provider_combo.setEnabled(not streaming)
        self.model_combo.setEnabled(not streaming)
        self.intent_button.setEnabled(not streaming)
        self._update_send_state()

    def _update_send_state(self) -> None:
        has_content = bool(self.input.toPlainText().strip()) or bool(self._attachments)
        self.send_button.setEnabled(
            has_content and not self._streaming and not self._locked
        )

    def _sync_height(self) -> None:
        # The shell layout owns the height; forcing a pixel value clipped the
        # attachment strip when filenames wrapped or several files were added.
        self.updateGeometry()
        self.shell.layout().activate()

    def focus_input(self) -> None:
        self.input.setFocus()

    def _set_focused(self, focused: bool) -> None:
        self.shell.setProperty("focused", bool(focused))
        if isinstance(self.shell, ComposerShell):
            self.shell.set_focused(bool(focused))
        theme.refresh_styles(self.shell)

    def changeEvent(self, event) -> None:  # noqa: ANN001 - Qt event
        super().changeEvent(event)
        if event.type() == QEvent.Type.EnabledChange and not self.isEnabled():
            self.send_button.setEnabled(False)


def set_composer_font(composer: Composer, point_size: int) -> None:
    composer.input.setFont(QFont("Segoe UI", point_size))
