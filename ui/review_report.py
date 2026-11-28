"""Project code review: run the engine, filter findings, export a report."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QSpinBox,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from repopilot.providers.registry import get_adapter, key_is_optional
from repopilot.review import CATEGORIES, CATEGORY_LABELS, SEVERITIES, run_review
from repopilot.secrets_store import SecretStoreError

from . import theme
from .context import AppContext
from .markdown import render_markdown
from .theme import SEVERITY_COLORS
from .widgets import (
    badge,
    card,
    ghost_button,
    muted,
    primary_button,
    section,
    toast_message,
)
from .workers import AsyncTask


class ReviewReportWidget(QWidget):
    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self.project: dict[str, Any] | None = None
        self._task: AsyncTask | None = None
        self._report: dict[str, Any] | None = None
        self._findings: list[dict[str, Any]] = []

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)

        intro = muted(
            "Static analysis always runs locally. When the selected agent has a connected "
            "provider, model-assisted review uses real file excerpts and drops findings that "
            "reference files outside the supplied context.",
            wrap=True,
        )
        layout.addWidget(intro)

        controls = QHBoxLayout()
        controls.setSpacing(8)
        controls.addWidget(muted("Agent", wrap=False))
        self.agent_combo = QComboBox()
        self.agent_combo.setMinimumWidth(190)
        controls.addWidget(self.agent_combo)
        controls.addWidget(muted("Max files", wrap=False))
        self.max_files_spin = QSpinBox()
        self.max_files_spin.setRange(1, 200)
        self.max_files_spin.setValue(40)
        controls.addWidget(self.max_files_spin)
        controls.addStretch(1)
        self.export_button = ghost_button("Export report")
        self.export_button.setEnabled(False)
        self.export_button.clicked.connect(self.export_report)
        controls.addWidget(self.export_button)
        self.run_button = primary_button("Run review")
        self.run_button.clicked.connect(self.run_review)
        controls.addWidget(self.run_button)
        layout.addLayout(controls)

        categories_row = QHBoxLayout()
        categories_row.setSpacing(10)
        self.category_checks: dict[str, QCheckBox] = {}
        for key in ("bugs", "logic", "security", "performance", "architecture", "error_handling"):
            check = QCheckBox(CATEGORY_LABELS[key])
            check.setChecked(True)
            self.category_checks[key] = check
            categories_row.addWidget(check)
        categories_row.addStretch(1)
        layout.addLayout(categories_row)

        self.status_label = muted("Attach a project to begin.")
        layout.addWidget(self.status_label)

        self.counts_row = QHBoxLayout()
        self.counts_row.setSpacing(6)
        layout.addLayout(self.counts_row)

        self.summary_view = QPlainTextEdit()
        self.summary_view.setReadOnly(True)
        self.summary_view.setMaximumHeight(88)
        self.summary_view.setVisible(False)
        layout.addWidget(self.summary_view)

        split = QHBoxLayout()
        split.setSpacing(10)

        body = QVBoxLayout()
        body.setSpacing(6)
        filters = QHBoxLayout()
        filters.addWidget(section("Findings"))
        filters.addStretch(1)
        filters.addWidget(muted("Confidence", wrap=False))
        self.confidence_combo = QComboBox()
        self.confidence_combo.addItems(["All", "Confirmed", "Possible"])
        self.confidence_combo.currentIndexChanged.connect(self._fill_findings)
        filters.addWidget(self.confidence_combo)
        filters.addWidget(muted("Severity", wrap=False))
        self.severity_combo = QComboBox()
        self.severity_combo.addItems(["All"] + [value.title() for value in SEVERITIES])
        self.severity_combo.currentIndexChanged.connect(self._fill_findings)
        filters.addWidget(self.severity_combo)
        body.addLayout(filters)

        self.tree = QTreeWidget()
        self.tree.setColumnCount(4)
        self.tree.setHeaderLabels(["Severity", "Category", "Location", "Finding"])
        self.tree.header().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.tree.setRootIsDecorated(False)
        self.tree.setAlternatingRowColors(False)
        self.tree.currentItemChanged.connect(self._selection_changed)
        body.addWidget(self.tree, 1)
        split.addLayout(body, 3)

        self.detail = QLabel()
        self.detail.setWordWrap(True)
        self.detail.setTextFormat(Qt.TextFormat.RichText)
        self.detail.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.detail.setMinimumWidth(300)
        detail_card = card()
        detail_layout = QVBoxLayout(detail_card)
        detail_layout.setContentsMargins(14, 12, 14, 12)
        detail_layout.addWidget(section("Details"))
        detail_layout.addWidget(self.detail, 1)
        split.addWidget(detail_card, 2)
        layout.addLayout(split, 1)

        self.refresh_agents()

    # -- lifecycle -------------------------------------------------------

    def refresh_agents(self) -> None:
        current = self.current_agent_id()
        self.agent_combo.blockSignals(True)
        self.agent_combo.clear()
        for agent in self.ctx.enabled_agents():
            self.agent_combo.addItem(str(agent["name"]), agent["id"])
        if current:
            index = self.agent_combo.findData(current)
            if index >= 0:
                self.agent_combo.setCurrentIndex(index)
        self.agent_combo.blockSignals(False)

    def current_agent_id(self) -> str:
        data = self.agent_combo.currentData()
        return str(data) if data else ""

    def set_project(self, project: dict[str, Any] | None) -> None:
        self.project = project
        if project is None:
            self.status_label.setText("Attach a project to begin.")
            self.run_button.setEnabled(False)
            self.tree.clear()
            self.detail.setText("")
            return
        self.run_button.setEnabled(True)
        self.status_label.setText(
            f"Ready to review {project['name']} ({self._file_count(project)} files in the index)."
        )
        previous = self.ctx.db.list_reviews(str(project["id"]))
        self._clear_counts()
        if previous:
            self.export_button.setEnabled(True)
            self.status_label.setText(
                f"Ready to review {project['name']}. {len(previous)} earlier report(s) saved."
            )

    @staticmethod
    def _file_count(project: dict[str, Any]) -> int:
        return int((project.get("index") or {}).get("stats", {}).get("total_files") or 0)

    # -- run -------------------------------------------------------------

    def run_review(self) -> None:
        if not self.project or self._task:
            return
        agent = self.ctx.db.get_agent(self.current_agent_id())
        if not agent:
            QMessageBox.warning(
                self, "No agent", "Enable an agent in Connected Agents to review code."
            )
            return
        categories = [key for key, check in self.category_checks.items() if check.isChecked()]
        if not categories:
            categories = list(CATEGORIES)
        max_files = int(self.max_files_spin.value())

        adapter = None
        model_note = "Static analysis only — no connected provider for this agent."
        provider = self.ctx.db.get_provider(agent.get("provider_id") or "")
        if provider and provider.get("enabled") and agent.get("model"):
            try:
                key = self.ctx.secrets.get_key(provider["id"])
            except SecretStoreError as exc:
                key = None
                model_note = f"Static analysis only — secret store error: {exc}"
            if key or (provider and key_is_optional(provider)):
                adapter = get_adapter(provider, key)
                model_note = f"Static analysis plus model review with {provider['name']} ({agent['model']})."

        self.run_button.setEnabled(False)
        self.status_label.setText("Running review… " + model_note)
        project = dict(self.project)
        task = AsyncTask(
            lambda: run_review(project, agent, adapter, categories, max_files), self
        )
        task.finished_ok.connect(self._review_done)
        task.failed.connect(self._review_failed)
        task.finished.connect(lambda: self._task_finished(task))
        self._task = task
        task.start()

    def _task_finished(self, task: AsyncTask) -> None:
        task.deleteLater()
        self._task = None
        self.run_button.setEnabled(self.project is not None)

    def _review_done(self, report: dict[str, Any]) -> None:
        self._report = report
        self._findings = list(report.get("findings") or [])
        try:
            self.ctx.db.create_review(
                str(report["project_id"]),
                report,
                agent_id=self.current_agent_id() or None,
            )
            saved = "Report saved."
        except Exception as exc:  # pragma: no cover - defensive
            saved = f"Report could not be saved: {exc}"
        model_status = (
            "model review used"
            if report.get("model_used")
            else f"static only ({report.get('model_error') or 'no model'})"
        )
        noun = "finding" if len(self._findings) == 1 else "findings"
        self.status_label.setText(
            f"Review complete · {len(self._findings)} {noun} · {model_status} · {saved}"
        )
        self.summary_view.setVisible(True)
        self.summary_view.setPlainText(str(report.get("summary") or ""))
        self._fill_counts(report)
        self._fill_findings()
        self.export_button.setEnabled(True)

    def _review_failed(self, message: str) -> None:
        self.status_label.setText(f"Review failed: {message}")
        QMessageBox.warning(self, "Review failed", message)

    # -- presentation ----------------------------------------------------

    def _clear_counts(self) -> None:
        while self.counts_row.count():
            item = self.counts_row.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        self.counts_row.addStretch(1)

    def _fill_counts(self, report: dict[str, Any]) -> None:
        self._clear_counts()
        counts = report.get("counts") or {}
        for severity in SEVERITIES:
            chip = badge(f"{severity} {counts.get(severity, 0)}")
            color = SEVERITY_COLORS.get(severity, "#A1A5B0")
            chip.setStyleSheet(
                f"background-color: {theme.SURFACE}; border: 1px solid {color}; color: {color};"
                "border-radius: 8px; padding: 2px 8px; font-size: 8pt;"
            )
            self.counts_row.insertWidget(self.counts_row.count() - 1, chip)

    def _fill_findings(self) -> None:
        self.tree.clear()
        confidence = self.confidence_combo.currentText().lower()
        severity = self.severity_combo.currentText().lower()
        for index, finding in enumerate(self._findings):
            if confidence != "all" and str(finding.get("confidence")) != confidence:
                continue
            if severity != "all" and str(finding.get("severity")) != severity:
                continue
            item = QTreeWidgetItem(
                [
                    str(finding.get("severity", "")).upper(),
                    CATEGORY_LABELS.get(str(finding.get("category")), str(finding.get("category"))),
                    f"{finding.get('file')}:{finding.get('line') or '—'}",
                    str(finding.get("title") or ""),
                ]
            )
            color = SEVERITY_COLORS.get(str(finding.get("severity")), "#A1A5B0")
            item.setData(0, Qt.ItemDataRole.UserRole, index)
            item.setToolTip(0, f"{finding.get('confidence')} · {finding.get('source')}")
            item.setForeground(0, QColor(color))
            self.tree.addTopLevelItem(item)
        if self.tree.topLevelItemCount() and not self.tree.currentItem():
            self.tree.setCurrentItem(self.tree.topLevelItem(0))
        elif not self.tree.topLevelItemCount():
            self.detail.setText(
                '<p style="color:#A1A5B0;">No findings match the current filters.</p>'
            )

    def _selection_changed(self, item: QTreeWidgetItem | None, _previous=None) -> None:
        if item is None:
            return
        index = item.data(0, Qt.ItemDataRole.UserRole)
        if not isinstance(index, int) or not (0 <= index < len(self._findings)):
            return
        finding = self._findings[index]
        code = str(finding.get("code") or "").strip()
        markdown = (
            f"### {finding.get('title')}\n\n"
            f"**Severity:** {finding.get('severity')} · **Confidence:** "
            f"{finding.get('confidence')} · **Category:** "
            f"{CATEGORY_LABELS.get(str(finding.get('category')), finding.get('category'))}\n\n"
            f"**Location:** `{finding.get('file')}` line {finding.get('line') or 'unknown'}\n\n"
            f"**Explanation**\n\n{finding.get('explanation') or '—'}\n\n"
            f"**Impact**\n\n{finding.get('impact') or '—'}\n\n"
            f"**Suggested fix**\n\n{finding.get('suggestion') or '—'}\n"
        )
        if code:
            markdown += f"\n**Suggested code**\n\n```\n{code}\n```\n"
        html, _ = render_markdown(markdown)
        self.detail.setText(html)

    # -- export ----------------------------------------------------------

    def _report_markdown(self) -> str:
        report = self._report
        if not report:
            return ""
        lines = [
            f"# Code review — {report.get('project_name')}",
            "",
            f"Generated: {report.get('generated_at')}",
            f"Agent: {(report.get('agent') or {}).get('name') or '—'} · "
            f"Model: {(report.get('agent') or {}).get('model') or '—'}",
            f"Model review used: {'yes' if report.get('model_used') else 'no'}",
        ]
        if report.get("model_error"):
            lines.append(f"Model note: {report['model_error']}")
        lines += ["", "## Summary", "", str(report.get("summary") or ""), "", "## Severity counts", ""]
        for severity in SEVERITIES:
            lines.append(f"- {severity}: {(report.get('counts') or {}).get(severity, 0)}")
        lines += ["", "## Findings", ""]
        for number, finding in enumerate(report.get("findings") or [], start=1):
            lines += [
                f"### {number}. [{str(finding.get('severity')).upper()}] {finding.get('title')}",
                "",
                f"- File: `{finding.get('file')}` line {finding.get('line') or 'unknown'}",
                f"- Category: {_category_label(finding)}",
                f"- Confidence: {finding.get('confidence')}",
                f"- Source: {finding.get('source')}",
                "",
                f"**Explanation.** {finding.get('explanation') or ''}",
                "",
                f"**Impact.** {finding.get('impact') or ''}",
                "",
                f"**Suggested fix.** {finding.get('suggestion') or ''}",
                "",
            ]
            if finding.get("code"):
                lines += ["```", str(finding["code"]), "```", ""]
        return "\n".join(lines)

    def export_report(self) -> None:
        if not self._report:
            if not self.project:
                return
            reviews = self.ctx.db.list_reviews(str(self.project["id"]))
            if not reviews:
                QMessageBox.information(self, "No report", "Run a review first.")
                return
            self._report = reviews[0]["report"]
        name = f"repopilot-review-{datetime.now().strftime('%Y%m%d-%H%M%S')}.md"
        path, _ = QFileDialog.getSaveFileName(self, "Export review report", name, "Markdown (*.md)")
        if not path:
            return
        try:
            Path(path).write_text(self._report_markdown(), encoding="utf-8")
        except OSError as exc:
            QMessageBox.critical(self, "Export failed", str(exc))
            return
        toast_message(self, f"Review report exported to {path}")


def _category_label(finding: dict[str, Any]) -> str:
    return CATEGORY_LABELS.get(str(finding.get("category")), str(finding.get("category")))
