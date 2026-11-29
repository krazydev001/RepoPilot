"""Integrated terminal: run one command at a time with live output and stop."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QKeyEvent, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from repopilot.terminal import DEFAULT_TIMEOUT, CommandError, CommandResult, resolve_cwd
from repopilot.workspace import WorkspaceError

from . import motion, theme
from .context import AppContext
from .icons import icon
from .terminal_worker import TerminalWorker
from .widgets import (
    chip_button,
    icon_button,
    mono_font,
    muted,
    page_header,
    primary_button,
    toast_message,
)

HISTORY_SETTING = "terminal_history"
HISTORY_LIMIT = 30


class _CommandInput(QLineEdit):
    """Command box with Up/Down history, matching a familiar terminal."""

    history_previous = Signal()
    history_next = Signal()

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802 - Qt API
        if event.key() == Qt.Key.Key_Up:
            event.accept()
            self.history_previous.emit()
            return
        if event.key() == Qt.Key.Key_Down:
            event.accept()
            self.history_next.emit()
            return
        super().keyPressEvent(event)


class TerminalPage(QWidget):
    """A native, non-interactive command terminal for the active project."""

    open_page_requested = Signal(str)
    activity_changed = Signal(str, str)
    back_requested = Signal()

    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("TerminalPage")
        self.ctx = ctx
        self._worker: TerminalWorker | None = None
        self._history: list[str] = []
        self._history_index = 0
        self._draft = ""
        self._custom_cwd = ""
        self._last_result: CommandResult | None = None
        self._activity_state = ""

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        header = QFrame()
        header.setObjectName("PageHeader")
        header_layout = QHBoxLayout(header)
        header_layout.setContentsMargins(24, 14, 20, 12)
        header_layout.setSpacing(10)
        self.back_button = icon_button("arrow-left", "Back to chat", size=16)
        self.back_button.clicked.connect(self.back_requested.emit)
        header_layout.addWidget(self.back_button, 0)
        head, self.title_label, self.subtitle_label = page_header(
            "Terminal",
            "Run commands inside a project folder. Output is read-only and one command runs at a time.",
        )
        header_layout.addWidget(head, 1)
        self.folder_combo = QComboBox()
        self.folder_combo.setObjectName("ComposerSelect")
        self.folder_combo.setMinimumWidth(180)
        self.folder_combo.setMaximumWidth(260)
        self.folder_combo.setToolTip("Working directory for the next command")
        self.folder_combo.currentIndexChanged.connect(self._folder_changed)
        header_layout.addWidget(self.folder_combo)
        self.browse_button = icon_button("folder-open", "Choose a working folder", size=16)
        self.browse_button.clicked.connect(self.choose_folder)
        header_layout.addWidget(self.browse_button)
        layout.addWidget(header)

        body = QWidget()
        body_layout = QVBoxLayout(body)
        body_layout.setContentsMargins(24, 14, 24, 20)
        body_layout.setSpacing(10)

        toolbar = QHBoxLayout()
        toolbar.setSpacing(8)
        self.path_label = QLabel()
        self.path_label.setObjectName("TerminalPath")
        self.path_label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.path_label.setMinimumWidth(0)
        toolbar.addWidget(self.path_label, 1)
        self.status_chip = QLabel("Ready")
        self.status_chip.setObjectName("StatusChip")
        toolbar.addWidget(self.status_chip, 0)
        self.clear_button = icon_button("trash", "Clear the terminal output", size=15, button_size=28)
        self.clear_button.clicked.connect(self.clear_output)
        toolbar.addWidget(self.clear_button)
        self.copy_button = icon_button("copy", "Copy the output", size=15, button_size=28)
        self.copy_button.clicked.connect(self.copy_output)
        toolbar.addWidget(self.copy_button)
        body_layout.addLayout(toolbar)

        self.output = QPlainTextEdit()
        self.output.setObjectName("TerminalOutput")
        self.output.setReadOnly(True)
        self.output.setFont(mono_font(9))
        self.output.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.output.setMinimumHeight(220)
        body_layout.addWidget(self.output, 1)

        command_row = QHBoxLayout()
        command_row.setSpacing(8)
        prompt = QLabel("$")
        prompt.setObjectName("TerminalPrompt")
        prompt.setFont(mono_font(11))
        command_row.addWidget(prompt)
        self.input = _CommandInput()
        self.input.setObjectName("TerminalInput")
        self.input.setFont(mono_font(9))
        self.input.setPlaceholderText("Enter a command, for example: python -m pytest -q")
        self.input.returnPressed.connect(self.run_current)
        self.input.history_previous.connect(self._history_previous)
        self.input.history_next.connect(self._history_next)
        self.input.textEdited.connect(self._remember_draft)
        command_row.addWidget(self.input, 1)
        self.stop_button = chip_button("Stop", "stop")
        self.stop_button.setEnabled(False)
        self.stop_button.clicked.connect(self.stop_current)
        command_row.addWidget(self.stop_button)
        self.run_button = primary_button("Run", "play")
        self.run_button.setToolTip("Run the command (Enter)")
        self.run_button.clicked.connect(self.run_current)
        command_row.addWidget(self.run_button)
        body_layout.addLayout(command_row)

        self.hint_label = muted(
            "Commands run without a shell wrapper (shell=False) in the folder shown above. "
            "Up/Down recall history; Ctrl+L clears the output.",
            wrap=True,
        )
        body_layout.addWidget(self.hint_label)

        layout.addWidget(body, 1)

        QShortcut(QKeySequence("Ctrl+L"), self, activated=self.clear_output)
        self._load_history()
        self.refresh_projects()
        self._write_banner()
        self._set_status("ready", "Ready")
        self._update_running(False)

    # -- data -------------------------------------------------------------

    def _load_history(self) -> None:
        raw = self.ctx.db.get_setting(HISTORY_SETTING, "")
        if not raw:
            return
        try:
            values = json.loads(raw)
        except ValueError:
            return
        if isinstance(values, list):
            self._history = [str(item) for item in values if str(item).strip()][-HISTORY_LIMIT:]
            self._history_index = len(self._history)

    def _save_history(self, command: str) -> None:
        if not command:
            return
        if not self._history or self._history[-1] != command:
            self._history.append(command)
        self._history = self._history[-HISTORY_LIMIT:]
        self._history_index = len(self._history)
        try:
            self.ctx.db.set_settings({HISTORY_SETTING: json.dumps(self._history)})
        except Exception:  # persistence is a convenience, never a blocker
            pass

    def refresh_projects(self) -> None:
        current = self.current_cwd()
        projects = self.ctx.db.list_projects()
        self.folder_combo.blockSignals(True)
        self.folder_combo.clear()
        for project in projects:
            self.folder_combo.addItem(
                f"{project['name']}", str(project.get("root_path") or "")
            )
        if self._custom_cwd:
            self.folder_combo.addItem("Chosen folder", self._custom_cwd)
        self.folder_combo.blockSignals(False)
        if projects or self._custom_cwd:
            index = self.folder_combo.findData(current)
            if index < 0:
                index = self.folder_combo.findData(str((projects[0] if projects else {}).get("root_path") or ""))
            self.folder_combo.blockSignals(True)
            self.folder_combo.setCurrentIndex(max(0, index))
            self.folder_combo.blockSignals(False)
        self._update_path()

    def current_cwd(self) -> str:
        data = self.folder_combo.currentData()
        if data:
            return str(data)
        return self._custom_cwd or str(Path.cwd())

    def choose_folder(self) -> None:
        path = QFileDialog.getExistingDirectory(self, "Choose a working folder")
        if not path:
            return
        try:
            self._custom_cwd = resolve_cwd(path)
        except CommandError as exc:
            toast_message(self, str(exc))
            return
        self.refresh_projects()
        index = self.folder_combo.findData(self._custom_cwd)
        if index >= 0:
            self.folder_combo.setCurrentIndex(index)
        self._append_line(f"Working folder set to {self._custom_cwd}", theme.MUTED)

    def _folder_changed(self, _index: int) -> None:
        self._update_path()

    def _update_path(self) -> None:
        cwd = self.current_cwd()
        self.path_label.setText(cwd)
        self.path_label.setToolTip(cwd)
        self.folder_combo.setToolTip(f"Working directory: {cwd}")

    # -- output -----------------------------------------------------------

    def _write_banner(self) -> None:
        cwd = self.current_cwd()
        self._append_line("RepoPilot terminal", theme.TEXT, bold=True)
        self._append_line(f"Folder: {cwd}", theme.MUTED)
        self._append_line("Runs one command per line · shell=False · output is read-only", theme.FAINT)
        self._append_line("", theme.FAINT)

    def _append_line(self, text: str, color: str | None = None, bold: bool = False) -> None:
        if not text:
            self.output.appendPlainText("")
            return
        style = f"color:{color or theme.TEXT_SOFT};"
        if bold:
            style += "font-weight:600;"
        escaped = (
            text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        )
        self.output.appendHtml(f"<span style='{style}'>{escaped}</span>")
        bar = self.output.verticalScrollBar()
        bar.setValue(bar.maximum())

    def append_output(self, line: str) -> None:
        self._append_line(line, theme.TEXT_SOFT)

    def clear_output(self) -> None:
        self.output.clear()

    def copy_output(self) -> None:
        text = self.output.toPlainText()
        if not text:
            return
        from PySide6.QtWidgets import QApplication

        QApplication.clipboard().setText(text)
        toast_message(self, "Terminal output copied.")

    # -- running ----------------------------------------------------------

    def _update_running(self, running: bool) -> None:
        self.run_button.setEnabled(not running)
        self.stop_button.setEnabled(running)
        self.folder_combo.setEnabled(not running)
        self.browse_button.setEnabled(not running)
        self.input.setEnabled(not running)
        self.clear_button.setEnabled(not running)

    def _set_status(self, state: str, text: str) -> None:
        color = theme.state_color(state)
        self.status_chip.setText(text)
        self.status_chip.setStyleSheet(
            "QLabel#StatusChip {"
            f" color: {color};"
            f" border: 1px solid {theme.mix(theme.BORDER, color, 0.4)};"
            f" background-color: {theme.with_alpha(color, 24)};"
            " border-radius: 8px; padding: 2px 8px; font-size: 8pt; font-weight: 600;"
            "}"
        )
        self._emit_activity(state if state in {"error", "success", "stopped"} else "thinking", text)

    def _emit_activity(self, state: str, detail: str) -> None:
        if state == self._activity_state and detail == getattr(self, "_activity_detail", ""):
            return
        self._activity_state = state
        self._activity_detail = detail
        self.activity_changed.emit(state, detail)

    def run_current(self) -> None:
        if self._worker is not None:
            toast_message(self, "A command is already running. Stop it first.")
            return
        command = self.input.text().strip()
        if not command:
            return
        try:
            cwd = resolve_cwd(self.current_cwd())
        except CommandError as exc:
            self._append_line(f"error: {exc}", theme.DANGER)
            self._set_status("error", "No folder")
            return
        self._append_line("")
        self._append_line(f"$ {command}", theme.accent(), bold=True)
        self._save_history(command)
        self.input.clear()
        worker = TerminalWorker(command, cwd, timeout=self._timeout())
        worker.line.connect(self.append_output)
        worker.completed.connect(self._finished)
        worker.failed.connect(self._failed)
        worker.finished.connect(self._worker_thread_done)
        self._worker = worker
        self._update_running(True)
        self._set_status("running", "Running…")
        worker.start()

    def _timeout(self) -> float:
        try:
            return float(self.ctx.setting_int("terminal_timeout", int(DEFAULT_TIMEOUT)))
        except (TypeError, ValueError):
            return float(DEFAULT_TIMEOUT)

    def stop_current(self) -> None:
        if self._worker is None:
            return
        self._worker.stop()
        self.stop_button.setEnabled(False)
        self._set_status("stopped", "Stopping…")

    def _finished(self, result: object) -> None:
        if not isinstance(result, CommandResult):
            return
        self._last_result = result
        state = result.state()
        color = {
            "completed": theme.SUCCESS,
            "failed": theme.DANGER,
            "stopped": theme.WARNING,
            "timed_out": theme.WARNING,
        }.get(state, theme.MUTED)
        self._append_line(result.summary(), color, bold=True)
        label = {
            "completed": "Ready",
            "failed": f"Failed · exit {result.exit_code}",
            "stopped": "Stopped",
            "timed_out": "Timed out",
        }.get(state, "Ready")
        self._set_status("success" if state == "completed" else state if state in {"stopped", "error"} else "error", label)

    def _failed(self, message: str) -> None:
        self._append_line(f"error: {message}", theme.DANGER)
        self._set_status("error", "Command failed to start")
        toast_message(self, message)

    def _worker_thread_done(self) -> None:
        worker = self._worker
        self._worker = None
        if worker is not None:
            worker.deleteLater()
        self._update_running(False)
        self.status_chip.setText(self.status_chip.text() or "Ready")
        self.input.setFocus()
        if self._last_result is None:
            self._set_status("ready", "Ready")

    # -- history ----------------------------------------------------------

    def _remember_draft(self, text: str) -> None:
        if self._history_index >= len(self._history):
            self._draft = text

    def _history_previous(self) -> None:
        if not self._history:
            return
        self._history_index = max(0, self._history_index - 1)
        self.input.setText(self._history[self._history_index])
        self.input.setCursorPosition(len(self.input.text()))

    def _history_next(self) -> None:
        if not self._history:
            return
        self._history_index = min(len(self._history), self._history_index + 1)
        if self._history_index >= len(self._history):
            self.input.setText(self._draft)
        else:
            self.input.setText(self._history[self._history_index])
        self.input.setCursorPosition(len(self.input.text()))

    # -- lifecycle --------------------------------------------------------

    def focus_input(self) -> None:
        self.input.setFocus()

    def shutdown(self) -> None:
        worker = self._worker
        if worker is None:
            return
        worker.stop()
        worker.wait(8000)
        self._worker = None

    # -- appearance -------------------------------------------------------

    def refresh_theme(self) -> None:
        self.browse_button.setIcon(icon("folder-open", theme.MUTED, 16))
        self.clear_button.setIcon(icon("trash", theme.MUTED, 15))
        self.copy_button.setIcon(icon("copy", theme.MUTED, 15))
        self.run_button.setIcon(icon("play", "#FFFFFF", 15))
        self.stop_button.setIcon(icon("stop", theme.MUTED, 12))
        self.output.setFont(mono_font(9))
        self.input.setFont(mono_font(9))
        self.path_label.setStyleSheet(f"color: {theme.FAINT}; font-size: 8pt;")
        self._set_status(self._activity_state or "ready", self.status_chip.text() or "Ready")
        self.update()
