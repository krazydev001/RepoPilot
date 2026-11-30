"""Inline build process block rendered inside a chat transcript.

The block is a view over the persisted build session; it never owns build state
or starts work.  The chat page feeds it ``BuildWorker`` events and the latest
session snapshot, and the same session drives the full Build workspace.
"""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QProgressBar,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from . import motion, theme
from .build_status import (
    activity_state,
    clock,
    controls_state,
    elapsed_label,
    event_entry,
    headline,
    phase_entries,
    progress_line,
    progress_summary,
    session_note,
    status_label,
    tone,
)
from .icons import icon
from .widgets import icon_button, mono_font, muted, process_button

LEVEL_COLORS = {
    "error": "DANGER",
    "success": "SUCCESS",
    "warn": "WARNING",
    "planner": "MUTED",
    "agent": "MUTED",
    "info": "MUTED",
}


class BuildProcessBlock(QFrame):
    """A collapsible, live shell-style panel for one build session."""

    pause_requested = Signal()
    resume_requested = Signal()
    stop_requested = Signal()
    retry_requested = Signal()
    details_requested = Signal()
    open_requested = Signal()
    configure_requested = Signal()

    MAX_LOG_LINES = 300

    def __init__(
        self,
        conversation_id: str = "",
        session: dict[str, Any] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("ProcessBlock")
        self.setProperty("processState", "idle")
        self.conversation_id = conversation_id
        self._session = dict(session or {}) if session else None
        self._running = False
        self._stale = False
        self._collapsed = False
        self._session_id = str((session or {}).get("session_id") or "")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)

        root = QVBoxLayout(self)
        root.setContentsMargins(14, 12, 14, 12)
        root.setSpacing(8)

        header = QHBoxLayout()
        header.setSpacing(9)
        self.icon_label = QLabel()
        self.icon_label.setFixedSize(26, 26)
        self.icon_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        header.addWidget(self.icon_label)

        title_column = QVBoxLayout()
        title_column.setSpacing(1)
        self.title_label = QLabel("Build not started")
        self.title_label.setObjectName("ProcessTitle")
        title_column.addWidget(self.title_label)
        self.meta_label = QLabel("No plan yet")
        self.meta_label.setObjectName("ProcessMeta")
        self.meta_label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.meta_label.setMinimumWidth(0)
        title_column.addWidget(self.meta_label)
        header.addLayout(title_column, 1)

        self.status_chip = QLabel("Idle")
        self.status_chip.setObjectName("StatusChip")
        header.addWidget(self.status_chip, 0)

        self.collapse_button = icon_button("chevron-up", "Collapse build details", size=15, button_size=26)
        self.collapse_button.clicked.connect(self.toggle_collapsed)
        header.addWidget(self.collapse_button)
        root.addLayout(header)

        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 1)
        self.progress_bar.setValue(0)
        self.progress_bar.setTextVisible(False)
        self.progress_bar.setFixedHeight(5)
        root.addWidget(self.progress_bar)

        self.progress_label = QLabel("No plan yet.")
        self.progress_label.setObjectName("ProcessMeta")
        self.progress_label.setWordWrap(True)
        root.addWidget(self.progress_label)

        self.activity_label = QLabel("")
        self.activity_label.setObjectName("ProcessMeta")
        self.activity_label.setWordWrap(True)
        self.activity_label.setVisible(False)
        root.addWidget(self.activity_label)

        self.body = QWidget()
        body_layout = QVBoxLayout(self.body)
        body_layout.setContentsMargins(0, 2, 0, 0)
        body_layout.setSpacing(8)

        self.phases_label = QLabel("")
        self.phases_label.setObjectName("ProcessPhaseLine")
        self.phases_label.setWordWrap(True)
        self.phases_label.setVisible(False)
        body_layout.addWidget(self.phases_label)

        self.log_view = QPlainTextEdit()
        self.log_view.setObjectName("ProcessLog")
        self.log_view.setReadOnly(True)
        self.log_view.setFont(mono_font(8))
        self.log_view.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.log_view.setMinimumHeight(72)
        self.log_view.setMaximumHeight(150)
        self.log_view.setVisible(False)
        body_layout.addWidget(self.log_view)

        self.error_label = QLabel("")
        self.error_label.setProperty("role", "error")
        self.error_label.setWordWrap(True)
        self.error_label.setVisible(False)
        body_layout.addWidget(self.error_label)

        self.note_label = muted("", wrap=True)
        body_layout.addWidget(self.note_label)

        controls = QHBoxLayout()
        controls.setSpacing(5)
        self.pause_button = process_button("Pause", "pause")
        self.pause_button.clicked.connect(self.pause_requested)
        controls.addWidget(self.pause_button)
        self.resume_button = process_button("Resume", "play")
        self.resume_button.clicked.connect(self.resume_requested)
        controls.addWidget(self.resume_button)
        self.stop_button = process_button("Stop", "stop")
        self.stop_button.clicked.connect(self.stop_requested)
        controls.addWidget(self.stop_button)
        self.retry_button = process_button("Retry phase", "refresh")
        self.retry_button.clicked.connect(self.retry_requested)
        controls.addWidget(self.retry_button)
        self.details_button = process_button("Details", "file-text")
        self.details_button.clicked.connect(self.details_requested)
        controls.addWidget(self.details_button)
        controls.addStretch(1)
        self.open_button = process_button("Open build", "workflow")
        self.open_button.clicked.connect(self.open_requested)
        controls.addWidget(self.open_button)
        body_layout.addLayout(controls)

        root.addWidget(self.body)
        self._apply_session()
        self.refresh_theme()

    # -- session rendering ------------------------------------------------

    def session(self) -> dict[str, Any] | None:
        return self._session

    def set_running(self, running: bool) -> None:
        self._running = bool(running)
        self._apply_session()

    def set_stale(self, stale: bool) -> None:
        self._stale = bool(stale)
        self._apply_session()

    def set_session(self, session: dict[str, Any] | None) -> None:
        previous_session_id = self._session_id
        self._session = dict(session or {}) if session else None
        identifier = str((session or {}).get("session_id") or "")
        if identifier != previous_session_id:
            self._session_id = identifier
            self.log_view.clear()
            self._load_log_from_session()
        self._apply_session()

    def _load_log_from_session(self) -> None:
        entries = list((self._session or {}).get("log") or [])[-40:]
        for entry in entries:
            mapped = event_entry(
                "log",
                {"message": entry.get("message"), "level": entry.get("level")},
                entry.get("at"),
            )
            if mapped:
                self.push_line(mapped["level"], mapped["text"], mapped["at"])

    def _apply_session(self) -> None:
        session = self._session
        status = str((session or {}).get("status") or "")
        state_tone = tone(session)
        label = status_label(status) if session else "Idle"
        if self._running and status in {"queued", "initializing", "analyzing", "planning", "running", "executing", "verifying", "completing", "waiting", "retrying", "recovering"}:
            label = f"{label}…"
        self.status_chip.setText(label)
        color = theme.state_color(state_tone)
        self.status_chip.setStyleSheet(
            "QLabel#StatusChip {"
            f" color: {color};"
            f" border: 1px solid {theme.mix(theme.BORDER, color, 0.42)};"
            f" background-color: {theme.with_alpha(color, 26)};"
            " border-radius: 8px; padding: 2px 8px; font-size: 8pt; font-weight: 600;"
            "}"
        )
        self.title_label.setText(headline(session, self._running))
        self.setProperty(
            "processState",
            "failed"
            if state_tone in {"failed", "blocked"}
            else "completed"
            if state_tone == "completed"
            else "running"
            if state_tone in {"running", "planning", "processing"}
            else "idle",
        )
        theme.refresh_styles(self)

        meta_parts: list[str] = []
        if session:
            updated = clock(session.get("updated_at"))
            if updated:
                meta_parts.append(f"updated {updated}")
            elapsed = elapsed_label(session)
            if elapsed:
                meta_parts.append(elapsed)
            config = session.get("config") or {}
            if config.get("planner_model"):
                meta_parts.append(str(config["planner_model"]))
        if self._stale:
            meta_parts.append("no active worker")
        self.meta_label.setText(" · ".join(meta_parts) or "No plan yet")
        self.meta_label.setToolTip(self.meta_label.text())

        summary = progress_summary(session)
        total = max(1, int(summary.get("total") or 0))
        self.progress_bar.setRange(0, total)
        self.progress_bar.setValue(int(summary.get("finished") or 0))
        self.progress_bar.setVisible(bool(summary.get("total")) or bool(self._running))
        motion.animate_progress(self.progress_bar, int(summary.get("finished") or 0))
        self.progress_label.setText(progress_line(session))
        activity = activity_state(session)
        if activity["message"]:
            detail = activity["message"]
            if activity["tool"]:
                detail += f" · {activity['tool']}"
            if activity["files"]:
                detail += " · " + ", ".join(activity["files"][:2])
            self.activity_label.setText(detail)
            self.activity_label.setVisible(True)
        else:
            self.activity_label.setVisible(False)
        if self._stale:
            self.progress_label.setText(f"{self.progress_label.text()} · stopped responding")

        entries = phase_entries(session)
        self.phases_label.setVisible(bool(entries))
        if entries:
            parts = []
            for entry in entries:
                color = theme.state_color(
                    "running"
                    if entry["status"] == "running"
                    else "completed"
                    if entry["status"] == "completed"
                    else "failed"
                    if entry["status"] in {"failed", "blocked"}
                    else "idle"
                )
                parts.append(
                    f"<span style='color:{color}'>{entry['index']}. {entry['name']}</span>"
                    f" <span style='color:{theme.FAINT}'>{entry['label']}</span>"
                )
            self.phases_label.setText(" &nbsp;·&nbsp; ".join(parts))

        self.log_view.setVisible(self.log_view.document().blockCount() > 1)
        note = session_note(session, self._running)
        if self._stale:
            note = (
                "No worker is running for this build and its state has not changed. "
                "Resume continues from the last verified checkpoint."
            )
        self.note_label.setText(note)
        error = str((session or {}).get("error") or "")
        self.error_label.setVisible(
            bool(error) and str((session or {}).get("status")) in {"failed", "blocked"}
        )
        self.error_label.setText(error[:600])

        controls = controls_state(session, self._running)
        self.pause_button.setVisible(controls["pause"] or self._running)
        self.pause_button.setEnabled(controls["pause"])
        self.resume_button.setVisible(not self._running and bool(session))
        self.resume_button.setEnabled(bool(controls["resume"]) or self._stale)
        self.stop_button.setVisible(self._running)
        self.stop_button.setEnabled(controls["stop"])
        self.retry_button.setVisible(bool(session) and not self._running)
        self.retry_button.setEnabled(controls["retry"])
        self.details_button.setVisible(bool(session))
        self.details_button.setEnabled(controls["details"])
        self.open_button.setText("Open build" if session else "Configure build")
        self.open_button.setIcon(
            icon("workflow" if session else "settings", theme.MUTED, 13)
        )
        self.open_button.setToolTip(
            "Open this build in the Build workspace"
            if session
            else "Choose a planner, coding agent and project, then start building"
        )

    # -- live events ------------------------------------------------------

    def apply_event(self, kind: str, data: dict[str, Any] | None = None) -> None:
        """Append one real engine event; the caller also refreshes the session."""

        mapped = event_entry(kind, data)
        if mapped is None:
            return
        self.push_line(mapped["level"], mapped["text"], mapped["at"])

    def push_line(self, level: str, text: str, at: str = "") -> None:
        color = theme.state_color(
            {"error": "failed", "success": "success", "warn": "paused"}.get(level, "idle")
        )
        if level in {"planner", "agent", "info"}:
            color = theme.MUTED
        escaped = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        stamp = f"<span style='color:{theme.FAINT}'>{at} </span>" if at else ""
        self.log_view.appendHtml(f"{stamp}<span style='color:{color}'>{escaped}</span>")
        while self.log_view.document().blockCount() > self.MAX_LOG_LINES:
            cursor = self.log_view.textCursor()
            cursor.movePosition(QTextCursor.MoveOperation.Start)
            cursor.select(QTextCursor.SelectionType.BlockUnderCursor)
            cursor.removeSelectedText()
            cursor.deleteChar()
        self.log_view.setVisible(True)
        bar = self.log_view.verticalScrollBar()
        bar.setValue(bar.maximum())

    # -- collapse ---------------------------------------------------------

    def is_collapsed(self) -> bool:
        return self._collapsed

    def set_collapsed(self, collapsed: bool) -> None:
        self._collapsed = bool(collapsed)
        self.body.setVisible(not self._collapsed)
        self.collapse_button.setIcon(
            icon("chevron-down" if self._collapsed else "chevron-up", theme.MUTED, 15)
        )
        self.collapse_button.setToolTip(
            "Expand build details" if self._collapsed else "Collapse build details"
        )

    def toggle_collapsed(self) -> None:
        self.set_collapsed(not self._collapsed)

    # -- appearance -------------------------------------------------------

    def refresh_theme(self) -> None:
        self.icon_label.setStyleSheet(
            f"background-color: {theme.with_alpha(theme.accent(), 28)};"
            f" border: 1px solid {theme.with_alpha(theme.accent(), 70)};"
            " border-radius: 7px;"
        )
        self.icon_label.setPixmap(icon("bot", theme.accent(), 15).pixmap(15, 15))
        self.collapse_button.setIcon(
            icon("chevron-down" if self._collapsed else "chevron-up", theme.MUTED, 15)
        )
        self.log_view.setFont(mono_font(8))
        self._apply_session()
        self.update()
