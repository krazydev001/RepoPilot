"""Testing dashboard: detect frameworks, approve a command, run and inspect."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QHBoxLayout,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from repopilot.testing import detect_test_plans

from . import theme
from .context import AppContext
from .widgets import (
    badge,
    card,
    ghost_button,
    muted,
    primary_button,
    section,
)
from .workers import FunctionTask


class TestDashboardWidget(QWidget):
    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self.project: dict[str, Any] | None = None
        self._plans: list[dict[str, Any]] = []
        self._worker = None
        self._detect_task: FunctionTask | None = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)

        layout.addWidget(
            muted(
                "RepoPilot detects your framework and prepares a command. Nothing runs until you "
                "review the exact command and approve it. Commands never run with administrator "
                "rights.",
                wrap=True,
            )
        )

        controls = QHBoxLayout()
        controls.setSpacing(8)
        controls.addWidget(muted("Framework", wrap=False))
        self.plan_combo = QComboBox()
        self.plan_combo.setMinimumWidth(300)
        self.plan_combo.setMaximumWidth(480)
        self.plan_combo.currentIndexChanged.connect(self._plan_changed)
        controls.addWidget(self.plan_combo, 0)
        controls.addStretch(1)
        self.detect_button = ghost_button("Detect")
        self.detect_button.clicked.connect(self.detect_plans)
        controls.addWidget(self.detect_button)
        self.run_button = primary_button("Run tests")
        self.run_button.clicked.connect(self.run_plan)
        self.run_button.setEnabled(False)
        controls.addWidget(self.run_button)
        self.stop_button = primary_button("Stop")
        self.stop_button.setProperty("variant", "danger")
        self.stop_button.setVisible(False)
        self.stop_button.clicked.connect(self.stop_run)
        controls.addWidget(self.stop_button)
        layout.addLayout(controls)

        options = QHBoxLayout()
        options.setSpacing(10)
        self.isolated_check = QCheckBox("Run in an isolated copy")
        self.isolated_check.setToolTip(
            "Copy the project to a temporary folder and run there, so test artifacts stay out of your tree."
        )
        options.addWidget(self.isolated_check)
        options.addWidget(muted("Timeout (s)", wrap=False))
        self.timeout_spin = QSpinBox()
        self.timeout_spin.setRange(10, 3600)
        self.timeout_spin.setValue(300)
        options.addWidget(self.timeout_spin)
        options.addStretch(1)
        layout.addLayout(options)
        self.status_label = muted("")
        layout.addWidget(self.status_label)

        self.command_label = muted("", wrap=True)
        layout.addWidget(self.command_label)

        split = QHBoxLayout()
        split.setSpacing(10)

        left = QVBoxLayout()
        left.setSpacing(6)
        left.addWidget(section("Captured output"))
        self.output_view = QPlainTextEdit()
        self.output_view.setReadOnly(True)
        self.output_view.setObjectName("Output")
        self.output_view.setFont(QFont("Consolas", 9))
        self.output_view.setPlaceholderText("Test output appears here while the run is active.")
        left.addWidget(self.output_view, 1)
        split.addLayout(left, 3)

        right = QVBoxLayout()
        right.setSpacing(6)
        right.addWidget(section("Result"))
        self.counts_box = card()
        counts_layout = QVBoxLayout(self.counts_box)
        counts_layout.setContentsMargins(14, 12, 14, 12)
        counts_layout.setSpacing(6)
        self.result_badges = QHBoxLayout()
        self.result_badges.setSpacing(6)
        counts_layout.addLayout(self.result_badges)
        self.result_detail = muted("No run yet.")
        counts_layout.addWidget(self.result_detail)
        right.addWidget(self.counts_box)

        right.addWidget(section("History"))
        self.history = QListWidget()
        self.history.setMaximumWidth(330)
        self.history.currentRowChanged.connect(self._history_selected)
        right.addWidget(self.history, 1)
        split.addLayout(right, 2)
        layout.addLayout(split, 1)

        self.refresh_history()

    # -- project ---------------------------------------------------------

    def set_project(self, project: dict[str, Any] | None) -> None:
        if self._worker is not None:
            self.stop_run()
        self.project = project
        self._plans = []
        self.plan_combo.clear()
        self.output_view.clear()
        self.command_label.setText("")
        self._clear_badges()
        self.result_detail.setText("No run yet.")
        self.refresh_history()
        if project is None:
            self.status_label.setText("Attach a project to detect tests.")
            self.run_button.setEnabled(False)
            return
        self.timeout_spin.setValue(self.ctx.setting_int("test_timeout", 300))
        self.detect_plans()

    def detect_plans(self) -> None:
        if not self.project or self._detect_task:
            return
        project = dict(self.project)
        self.status_label.setText("Detecting test frameworks…")
        self.detect_button.setEnabled(False)
        task = FunctionTask(lambda: detect_test_plans(project), parent=self)
        task.finished_ok.connect(self._plans_detected)
        task.failed.connect(self._detect_failed)
        task.finished.connect(lambda: self._detect_finished(task))
        self._detect_task = task
        task.start()

    def _detect_finished(self, task: FunctionTask) -> None:
        task.deleteLater()
        self._detect_task = None
        self.detect_button.setEnabled(True)

    def _detect_failed(self, message: str) -> None:
        self.status_label.setText(f"Detection failed: {message}")

    def _plans_detected(self, result: dict[str, Any]) -> None:
        self._plans = list(result.get("plans") or [])
        self.plan_combo.blockSignals(True)
        self.plan_combo.clear()
        for plan in self._plans:
            state = "available" if plan.get("available") else "command not installed"
            self.plan_combo.addItem(
                f"{plan.get('framework')} ({plan.get('language')}) — {state}",
                plan.get("id"),
            )
        self.plan_combo.blockSignals(False)
        notes = " ".join(result.get("notes") or [])
        if self._plans:
            noun = "configuration" if len(self._plans) == 1 else "configurations"
            self.status_label.setText(f"{len(self._plans)} test {noun} detected. {notes}")
        else:
            self.status_label.setText(notes or "No supported test configuration detected.")
        self.run_button.setEnabled(bool(self._plans) and self._worker is None)
        self._plan_changed()

    def _plan_changed(self, _index: int = -1) -> None:
        plan = self.current_plan()
        if not plan:
            self.command_label.setText("")
            return
        availability = "available on PATH" if plan.get("available") else "not installed"
        notes = f" · {plan.get('notes')}" if plan.get("notes") else ""
        self.command_label.setText(
            f"Command: {plan.get('command')}  ({availability}){notes}"
        )

    def current_plan(self) -> dict[str, Any] | None:
        index = self.plan_combo.currentIndex()
        if 0 <= index < len(self._plans):
            return self._plans[index]
        return None

    # -- execution -------------------------------------------------------

    def run_plan(self) -> None:
        if not self.project or self._worker is not None:
            return
        plan = self.current_plan()
        if not plan:
            return
        if not plan.get("available"):
            QMessageBox.warning(
                self,
                "Command not available",
                f"{plan.get('framework')} is not installed or not on PATH. "
                "Install it yourself, then detect again. RepoPilot does not install dependencies.",
            )
            return
        isolated = self.isolated_check.isChecked()
        command = str(plan.get("command"))
        message = (
            f"Run this command in {self.project['root_path']}?\n\n{command}\n\n"
            + ("It runs in a temporary copy of the project.\n" if isolated else "")
            + "The process runs with your normal user rights."
        )
        answer = QMessageBox.question(
            self,
            "Approve test command",
            message,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return

        from .test_worker import TestRunWorker

        self.output_view.clear()
        self._clear_badges()
        self.result_detail.setText("Running…")
        worker = TestRunWorker(
            self.ctx.test_runner,
            dict(self.project),
            plan,
            isolated,
            int(self.timeout_spin.value()),
            self,
        )
        worker.output.connect(self._append_output)
        worker.reported.connect(self._run_reported)
        worker.failed.connect(self._run_failed)
        worker.finished.connect(self._run_finished)
        self._worker = worker
        self.run_button.setVisible(False)
        self.stop_button.setVisible(True)
        self.stop_button.setEnabled(True)
        self.detect_button.setEnabled(False)
        self.status_label.setText("Running tests…")
        worker.start()

    def _append_output(self, text: str) -> None:
        if not text:
            return
        cursor = self.output_view.textCursor()
        cursor.movePosition(cursor.MoveOperation.End)
        cursor.insertText(text)
        self.output_view.setTextCursor(cursor)
        self.output_view.ensureCursorVisible()

    def _run_reported(self, report: dict[str, Any]) -> None:
        counts = report.get("counts") or {}
        self._clear_badges()
        for key, color in (
            ("passed", theme.SUCCESS),
            ("failed", theme.DANGER),
            ("skipped", theme.WARNING),
            ("errors", "#FF6B7A"),
        ):
            chip = badge(f"{key} {counts.get(key, 0)}")
            chip.setStyleSheet(
                f"background-color: {theme.SURFACE}; border: 1px solid {color}; color: {color};"
                "border-radius: 8px; padding: 2px 8px; font-size: 8pt;"
            )
            self.result_badges.addWidget(chip)
        status = str(report.get("status") or "unknown")
        duration = report.get("duration_seconds")
        exit_code = report.get("exit_code")
        detail = f"{status.upper()} · exit {exit_code} · {duration}s"
        if report.get("raw_only"):
            detail += " · totals could not be parsed; read the raw output"
        if report.get("timed_out"):
            detail += " · timed out"
        if report.get("stopped"):
            detail += " · stopped by user"
        failed = [str(name) for name in (report.get("failed_tests") or [])][:5]
        if failed:
            detail += "\nFailed: " + ", ".join(failed)
        self.result_detail.setText(detail)
        self.status_label.setText(f"Finished: {status}.")
        self.refresh_history()

    def _run_failed(self, message: str) -> None:
        self.status_label.setText(f"Test run failed: {message}")
        self.result_detail.setText(message)
        QMessageBox.warning(self, "Test run failed", message)

    def _run_finished(self) -> None:
        worker = self._worker
        self._worker = None
        if worker is not None:
            worker.deleteLater()
        self.run_button.setVisible(True)
        self.run_button.setEnabled(bool(self._plans))
        self.stop_button.setVisible(False)
        self.detect_button.setEnabled(True)
        self.refresh_history()

    def shutdown(self) -> None:
        """Stop a running test process before the window closes."""

        if self._worker is not None:
            self._worker.request_stop()
            self._worker.wait(3000)

    def stop_run(self) -> None:
        if self._worker is None:
            return
        self.status_label.setText("Stopping the test process…")
        self.stop_button.setEnabled(False)
        self._worker.request_stop()

    def _clear_badges(self) -> None:
        while self.result_badges.count():
            item = self.result_badges.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()

    # -- history ---------------------------------------------------------

    def refresh_history(self) -> None:
        self.history.blockSignals(True)
        self.history.clear()
        if self.project:
            for run in self.ctx.db.list_test_runs(str(self.project["id"]))[:40]:
                item = QListWidgetItem(
                    f"{run.get('status', '?')} · {run.get('command')} · {str(run.get('created_at'))[5:16]}"
                )
                item.setData(Qt.ItemDataRole.UserRole, run.get("id"))
                item.setToolTip(str(run.get("report", {}).get("status") or ""))
                self.history.addItem(item)
        self.history.blockSignals(False)

    def _history_selected(self, row: int) -> None:
        if row < 0 or not self.project:
            return
        item = self.history.item(row)
        run = self.ctx.db.get_test_run(str(item.data(Qt.ItemDataRole.UserRole)))
        if not run:
            return
        self.output_view.setPlainText(str(run.get("output") or ""))
        report = run.get("report") or {}
        if report:
            self._run_reported(report)
            self.status_label.setText(f"Loaded earlier run from {run.get('created_at')}.")
        else:
            self.result_detail.setText(str(run.get("status")))
