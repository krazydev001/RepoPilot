"""Models settings: inspect cached models, discover new ones, set a default."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QVBoxLayout,
    QWidget,
)

from repopilot.providers.registry import key_is_optional

from .context import AppContext
from .models import discover_models, provider_model_choices, provider_status
from .widgets import (
    ghost_button,
    label,
    muted,
    primary_button,
    section,
    toast_message,
)
from .workers import AsyncTask


class ModelsPage(QWidget):
    models_changed = Signal()

    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self._task: AsyncTask | None = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 22, 28, 22)
        layout.setSpacing(12)

        layout.addWidget(label("Models", "title"))
        layout.addWidget(
            muted(
                "Models come from each provider's own models endpoint. Discovery calls that "
                "endpoint once and caches the list locally; choose one provider/model pair "
                "to use across chat and builds.",
                wrap=True,
            )
        )

        row = QHBoxLayout()
        row.setSpacing(8)
        self.provider_combo = QComboBox()
        self.provider_combo.setMinimumWidth(280)
        self.provider_combo.currentIndexChanged.connect(self._provider_changed)
        row.addWidget(self.provider_combo, 1)
        self.discover_button = primary_button("Discover models")
        self.discover_button.clicked.connect(self.discover)
        row.addWidget(self.discover_button)
        layout.addLayout(row)

        self.status_label = muted("Select a provider to see its models.")
        layout.addWidget(self.status_label)

        list_header = QHBoxLayout()
        list_header.addWidget(section("Available models"))
        list_header.addStretch(1)
        self.count_label = muted("", wrap=False)
        list_header.addWidget(self.count_label)
        layout.addLayout(list_header)

        self.list = QListWidget()
        self.list.setObjectName("ConversationList")
        self.list.currentRowChanged.connect(self._select_default)
        layout.addWidget(self.list, 1)

        footer = QHBoxLayout()
        footer.setSpacing(8)
        self.default_label = muted("", wrap=False)
        footer.addWidget(self.default_label, 1)
        self.default_combo = QComboBox()
        self.default_combo.setEditable(True)
        self.default_combo.setMinimumWidth(240)
        self.default_combo.setToolTip(
            "The default model for this provider. Type any model id to use a custom model."
        )
        self.default_combo.currentTextChanged.connect(lambda _text: self._update_default_button())
        footer.addWidget(self.default_combo)
        self.set_default_button = ghost_button("Set as provider default")
        self.set_default_button.setEnabled(False)
        self.set_default_button.clicked.connect(self.set_default)
        footer.addWidget(self.set_default_button)
        layout.addLayout(footer)

        self.reload()

    # -- data -------------------------------------------------------------

    def reload(self) -> None:
        current = str(self.provider_combo.currentData() or "")
        providers = self.ctx.db.list_providers()
        self.provider_combo.blockSignals(True)
        self.provider_combo.clear()
        for provider in providers:
            status = provider_status(self.ctx, provider)
            suffix = {
                "connected": " · connected",
                "key required": " · no key",
                "disconnected": " · off",
            }.get(status, "")
            self.provider_combo.addItem(f"{provider['name']}{suffix}", provider["id"])
        index = self.provider_combo.findData(current)
        self.provider_combo.setCurrentIndex(max(0, index))
        self.provider_combo.blockSignals(False)
        self._provider_changed(self.provider_combo.currentIndex())

    def _provider(self) -> dict[str, Any] | None:
        provider_id = self.provider_combo.currentData()
        return self.ctx.db.get_provider(str(provider_id)) if provider_id else None

    def _provider_changed(self, _index: int) -> None:
        provider = self._provider()
        self.list.clear()
        self.count_label.setText("")
        self.default_label.setText("")
        self.default_combo.blockSignals(True)
        self.default_combo.clear()
        if not provider:
            self.status_label.setText("No providers configured.")
            self.set_default_button.setEnabled(False)
            self.default_combo.blockSignals(False)
            return
        provider_id = str(provider["id"])
        choices = provider_model_choices(self.ctx, provider_id)
        default = str((provider.get("config") or {}).get("default_model") or "")
        for model_id in choices:
            item = QListWidgetItem(model_id)
            item.setToolTip("Provider default" if model_id == default else model_id)
            self.list.addItem(item)
        self.default_combo.addItems(choices)
        self.default_combo.setCurrentText(default or (choices[0] if choices else ""))
        self.default_combo.setEnabled(bool(provider.get("enabled")))
        self.default_combo.blockSignals(False)
        status = provider_status(self.ctx, provider)
        self.count_label.setText(f"{len(choices)} model{'s' if len(choices) != 1 else ''}")
        self.default_label.setText(
            f"Default model: {default}" if default else "No default model set"
        )
        self.status_label.setText(
            f"{provider['name']} · {provider.get('base_url') or 'local endpoint'}"
            + {
                "connected": " · connected",
                "key required": " · API key required",
                "disconnected": " · provider disabled",
            }.get(status, "")
        )
        self._select_current(default)
        self._update_default_button()

    def _select_current(self, model: str) -> None:
        for row in range(self.list.count()):
            if self.list.item(row).text() == model:
                self.list.setCurrentRow(row)
                return
        if self.list.count():
            self.list.setCurrentRow(0)

    def _select_default(self, _row: int) -> None:
        """Keep the editable default in sync with the selected row."""

        item = self.list.currentItem()
        if item is not None:
            self.default_combo.setText(item.text())
        self._update_default_button()

    def _update_default_button(self, _row: int = -1) -> None:
        self.set_default_button.setEnabled(
            self._task is None
            and bool(self.default_combo.currentText().strip())
            and self.provider_combo.currentData() is not None
        )

    # -- actions ----------------------------------------------------------

    def discover(self) -> None:
        if self._task:
            return
        provider = self._provider()
        if not provider:
            return
        provider_id = str(provider["id"])
        if not provider.get("enabled"):
            QMessageBox.information(
                self,
                "Provider disabled",
                "Enable this provider under AI Providers before discovering models.",
            )
            return
        try:
            key = self.ctx.secrets.get_key(provider_id)
        except Exception as exc:
            QMessageBox.warning(self, "Secret store", str(exc))
            return
        if not key and not key_is_optional(provider):
            QMessageBox.information(
                self,
                "API key required",
                f"Add a key for {provider['name']} under AI Providers first.",
            )
            return
        self.discover_button.setEnabled(False)
        self.status_label.setText(f"Requesting models from {provider['name']}…")
        task = AsyncTask(lambda: discover_models(self.ctx, provider_id), self)
        task.finished_ok.connect(self._discovered)
        task.failed.connect(self._failed)
        task.finished.connect(lambda: self._finished(task))
        self._task = task
        task.start()

    def _finished(self, task: AsyncTask) -> None:
        task.deleteLater()
        self._task = None
        self.discover_button.setEnabled(True)
        self._update_default_button()

    def _discovered(self, models: list[dict[str, Any]]) -> None:
        self.status_label.setText(f"Discovered {len(models)} models.")
        self.reload()
        self.models_changed.emit()

    def _failed(self, message: str) -> None:
        self.status_label.setText(f"Discovery failed: {message}")

    def set_default(self) -> None:
        provider = self._provider()
        model_id = self.default_combo.currentText().strip()
        if not provider or not model_id:
            return
        config = dict(provider.get("config") or {})
        config["default_model"] = model_id
        updated = self.ctx.db.update_provider(str(provider["id"]), {"config": config})
        if not updated:
            QMessageBox.warning(self, "Could not save", "The provider could not be updated.")
            return
        selected_provider, _selected_model = self.ctx.db.selected_model()
        if not selected_provider or selected_provider == str(provider["id"]):
            self.ctx.set_active_model(str(provider["id"]), model_id)
        self.default_label.setText(f"Default model: {model_id}")
        toast_message(self, f"{model_id} is now the default for {provider['name']}.")
        self.models_changed.emit()
