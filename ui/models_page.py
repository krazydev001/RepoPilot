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
from .models import cached_models, discover_models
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
                "to use across chat and review.",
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
        self.list.currentRowChanged.connect(self._update_default_button)
        layout.addWidget(self.list, 1)

        footer = QHBoxLayout()
        self.default_label = muted("", wrap=False)
        footer.addWidget(self.default_label, 1)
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
            suffix = "" if provider.get("enabled") else " (off)"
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
        if not provider:
            self.status_label.setText("No providers configured.")
            self.set_default_button.setEnabled(False)
            return
        models = cached_models(self.ctx, str(provider["id"]))
        for model in models:
            item = QListWidgetItem(str(model.get("id")))
            item.setToolTip(str(model.get("name") or model.get("id")))
            self.list.addItem(item)
        default = str((provider.get("config") or {}).get("default_model") or "")
        self.count_label.setText(f"{len(models)} cached")
        self.default_label.setText(f"Default model: {default}" if default else "No default model set")
        self.status_label.setText(
            f"{provider['name']} · {provider.get('base_url') or 'local endpoint'}"
            + ("" if provider.get("enabled") else " · provider disabled")
        )
        self.set_default_button.setEnabled(bool(models))
        self._select_current(default)
        self._update_default_button()

    def _select_current(self, model: str) -> None:
        for row in range(self.list.count()):
            if self.list.item(row).text() == model:
                self.list.setCurrentRow(row)
                return
        if self.list.count():
            self.list.setCurrentRow(0)

    def _update_default_button(self, _row: int = -1) -> None:
        self.set_default_button.setEnabled(
            self._task is None
            and self.list.currentItem() is not None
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
        item = self.list.currentItem()
        if not provider or not item:
            return
        config = dict(provider.get("config") or {})
        config["default_model"] = item.text()
        updated = self.ctx.db.update_provider(str(provider["id"]), {"config": config})
        if not updated:
            QMessageBox.warning(self, "Could not save", "The provider could not be updated.")
            return
        self.default_label.setText(f"Default model: {item.text()}")
        toast_message(self, f"{item.text()} is now the default for {provider['name']}.")
        self.models_changed.emit()
