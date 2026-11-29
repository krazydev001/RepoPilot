"""Advanced settings: scanning limits, test timeout and local diagnostics."""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QFormLayout,
    QHBoxLayout,
    QLineEdit,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from .context import AppContext
from .widgets import (
    card,
    ghost_button,
    label,
    muted,
    primary_button,
    section,
    toast_message,
)

DEFAULTS = {"test_timeout": 300, "ignored_dirs": "", "ignored_files": ""}


class AdvancedPage(QWidget):
    settings_changed = Signal()

    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctx = ctx

        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 22, 28, 24)
        layout.setSpacing(14)
        layout.addWidget(label("Advanced", "title"))
        layout.addWidget(
            muted(
                "Controls for project indexing and test execution. The defaults are safe; "
                "change them only when a project needs it.",
                wrap=True,
            )
        )

        scanning = card()
        scanning_layout = QVBoxLayout(scanning)
        scanning_layout.setContentsMargins(20, 16, 20, 18)
        scanning_layout.setSpacing(10)
        scanning_layout.addWidget(section("Project scanning"))
        scanning_layout.addWidget(
            muted(
                "Ignored entries are never indexed or sent to a model. Comma-separated names "
                "or globs; built-in ignores such as .git and node_modules always apply."
            )
        )
        form = QFormLayout()
        form.setContentsMargins(0, 4, 0, 0)
        form.setHorizontalSpacing(24)
        form.setVerticalSpacing(12)
        self.ignored_dirs_edit = QLineEdit()
        self.ignored_dirs_edit.setPlaceholderText("comma-separated directory names")
        form.addRow("Extra ignored folders", self.ignored_dirs_edit)
        self.ignored_files_edit = QLineEdit()
        self.ignored_files_edit.setPlaceholderText("comma-separated file names or globs")
        form.addRow("Extra ignored files", self.ignored_files_edit)
        scanning_layout.addLayout(form)
        layout.addWidget(scanning)

        tests = card()
        tests_layout = QVBoxLayout(tests)
        tests_layout.setContentsMargins(20, 16, 20, 18)
        tests_layout.setSpacing(10)
        tests_layout.addWidget(section("Test execution"))
        tests_layout.addWidget(
            muted("Tests still require explicit approval before a command is started.")
        )
        test_form = QFormLayout()
        test_form.setContentsMargins(0, 4, 0, 0)
        test_form.setHorizontalSpacing(24)
        test_form.setVerticalSpacing(12)
        self.test_timeout_spin = QSpinBox()
        self.test_timeout_spin.setRange(10, 3600)
        self.test_timeout_spin.setSuffix(" seconds")
        self.test_timeout_spin.setMinimumWidth(160)
        test_form.addRow("Test timeout", self.test_timeout_spin)
        tests_layout.addLayout(test_form)
        layout.addWidget(tests)

        actions = QHBoxLayout()
        actions.setSpacing(8)
        self.save_button = primary_button("Save changes")
        self.save_button.clicked.connect(self.save)
        actions.addWidget(self.save_button)
        self.reset_button = ghost_button("Reset defaults")
        self.reset_button.clicked.connect(self.reset)
        actions.addWidget(self.reset_button)
        actions.addStretch(1)
        layout.addLayout(actions)
        layout.addStretch(1)

        self.reload()

    def reload(self) -> None:
        self.ignored_dirs_edit.setText(self.ctx.setting("ignored_dirs", ""))
        self.ignored_files_edit.setText(self.ctx.setting("ignored_files", ""))
        self.test_timeout_spin.setValue(
            self.ctx.setting_int("test_timeout", DEFAULTS["test_timeout"])
        )

    def save(self) -> None:
        try:
            self.ctx.db.set_settings(
                {
                    "ignored_dirs": self.ignored_dirs_edit.text().strip(),
                    "ignored_files": self.ignored_files_edit.text().strip(),
                    "test_timeout": str(self.test_timeout_spin.value()),
                }
            )
        except Exception as exc:  # pragma: no cover - defensive
            toast_message(self, f"Could not save settings: {exc}")
            return
        self.settings_changed.emit()
        toast_message(self, "Advanced settings saved.")

    def reset(self) -> None:
        self.ignored_dirs_edit.setText(DEFAULTS["ignored_dirs"])
        self.ignored_files_edit.setText(DEFAULTS["ignored_files"])
        self.test_timeout_spin.setValue(DEFAULTS["test_timeout"])
        self.save()
