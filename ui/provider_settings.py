"""Provider settings: connections, API keys, model discovery and tests."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from repopilot.providers.registry import get_adapter, key_is_optional
from repopilot.secrets_store import SecretStoreError

from . import theme
from .context import AppContext
from .models import (
    cached_models,
    discover_models,
    provider_model_choices,
    provider_status,
    provider_status_color,
)
from .widgets import (
    badge,
    card,
    confirm,
    danger_button,
    divider,
    ghost_button,
    label,
    muted,
    primary_button,
    section,
    toast_message,
)
from .workers import AsyncTask


class ProviderSettingsPage(QWidget):
    providers_changed = Signal()

    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self._provider: dict[str, Any] | None = None
        self._task: AsyncTask | None = None
        self._dirty_from_load = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 24, 28, 24)
        layout.setSpacing(16)

        head = QHBoxLayout()
        title_column = QVBoxLayout()
        title_column.setSpacing(2)
        title_column.addWidget(label("Provider settings", "title"))
        title_column.addWidget(
            muted(
                "Providers are connections. API keys are stored only in the Windows "
                "Credential Manager — never in SQLite, source files or logs.",
                wrap=True,
            )
        )
        head.addLayout(title_column, 1)
        layout.addLayout(head)

        self.backend_label = muted("")
        layout.addWidget(self.backend_label)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        layout.addWidget(splitter, 1)

        left = QWidget()
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(0, 0, 0, 0)
        left_layout.setSpacing(8)
        left_layout.addWidget(section("Connections"))
        self.list = QListWidget()
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.currentRowChanged.connect(self._selection_changed)
        left_layout.addWidget(self.list, 1)
        splitter.addWidget(left)

        right = QWidget()
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(12)

        self.detail_card = card()
        detail_layout = QVBoxLayout(self.detail_card)
        detail_layout.setContentsMargins(18, 16, 18, 18)
        detail_layout.setSpacing(12)

        detail_head = QHBoxLayout()
        self.name_label = label("Select a provider", "subtitle")
        detail_head.addWidget(self.name_label)
        self.kind_badge = badge("")
        detail_head.addWidget(self.kind_badge)
        detail_head.addStretch(1)
        self.status_label = muted("")
        detail_head.addWidget(self.status_label)
        detail_layout.addLayout(detail_head)

        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
        form.setSpacing(10)

        self.name_edit = QLineEdit()
        form.addRow("Name", self.name_edit)

        self.base_url_edit = QLineEdit()
        self.base_url_edit.setPlaceholderText("https://api.example.com/v1")
        form.addRow("Base URL", self.base_url_edit)

        self.default_model_combo = QComboBox()
        self.default_model_combo.setEditable(True)
        self.default_model_combo.setPlaceholderText("Provider default model")
        form.addRow("Default model", self.default_model_combo)

        self.enabled_check = QCheckBox("Enabled for chat and builds")
        form.addRow("Status", self.enabled_check)

        key_row = QWidget()
        key_layout = QHBoxLayout(key_row)
        key_layout.setContentsMargins(0, 0, 0, 0)
        key_layout.setSpacing(6)
        self.key_edit = QLineEdit()
        self.key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.key_edit.setPlaceholderText("Paste an API key")
        key_layout.addWidget(self.key_edit, 1)
        self.save_key_button = ghost_button("Save key")
        self.save_key_button.clicked.connect(self._save_key)
        key_layout.addWidget(self.save_key_button)
        self.remove_key_button = danger_button("Remove key")
        self.remove_key_button.clicked.connect(self._remove_key)
        key_layout.addWidget(self.remove_key_button)
        form.addRow("API key", key_row)

        self.key_state_label = muted("")
        form.addRow("", self.key_state_label)

        detail_layout.addLayout(form)

        actions = QHBoxLayout()
        actions.setSpacing(8)
        self.save_button = primary_button("Save provider")
        self.save_button.clicked.connect(self._save_provider)
        actions.addWidget(self.save_button)
        self.test_button = ghost_button("Test connection")
        self.test_button.clicked.connect(self._test_connection)
        actions.addWidget(self.test_button)
        self.discover_button = ghost_button("Discover models")
        self.discover_button.clicked.connect(self._discover_models)
        actions.addWidget(self.discover_button)
        actions.addStretch(1)
        detail_layout.addLayout(actions)

        self.test_result = muted("")
        detail_layout.addWidget(self.test_result)

        detail_layout.addWidget(divider())
        detail_layout.addWidget(section("Models"))
        self.models_list = QPlainTextEdit()
        self.models_list.setReadOnly(True)
        self.models_list.setPlaceholderText(
            "Discovered models appear here. Discovery uses the provider's models endpoint."
        )
        self.models_list.setMinimumHeight(130)
        detail_layout.addWidget(self.models_list)

        self.docs_label = muted("", wrap=True)
        detail_layout.addWidget(self.docs_label)

        right_layout.addWidget(self.detail_card, 1)
        splitter.addWidget(right)
        self.list.setMaximumWidth(300)
        splitter.setSizes([220, 560])
        splitter.setStretchFactor(1, 1)

        self.error_label = QLabel()
        self.error_label.setProperty("role", "error")
        self.error_label.setWordWrap(True)
        self.error_label.setVisible(False)
        layout.addWidget(self.error_label)

        self.setEnabled(False)
        self.reload()

    # -- listing ---------------------------------------------------------

    def reload(self, select: str = "") -> None:
        self.backend_label.setText(
            f"Secret backend: {self.ctx.secret_backend()} · "
            f"database: {self.ctx.db.path}"
        )
        providers = self.ctx.db.list_providers()
        self.list.blockSignals(True)
        self.list.clear()
        for provider in providers:
            status = provider_status(self.ctx, provider)
            suffix = {
                "connected": " · connected",
                "key required": " · no key",
                "disconnected": " · off",
            }.get(status, f" · {status}")
            item = QListWidgetItem(f"{provider['name']}{suffix}")
            item.setToolTip(f"{provider['name']}\nConnection: {status}")
            item.setData(Qt.ItemDataRole.UserRole, provider["id"])
            self.list.addItem(item)
            if select and provider["id"] == select:
                self.list.setCurrentItem(item)
        self.list.blockSignals(False)
        if self.list.currentRow() < 0 and self.list.count():
            self.list.setCurrentRow(0)

    def _selection_changed(self, _row: int) -> None:
        item = self.list.currentItem()
        provider_id = item.data(Qt.ItemDataRole.UserRole) if item else None
        provider = self.ctx.db.get_provider(str(provider_id)) if provider_id else None
        self._provider = provider
        self.setEnabled(provider is not None)
        if not provider:
            return

        self.name_label.setText(provider["name"])
        self.kind_badge.setText(str(provider.get("kind") or "custom"))
        self.name_edit.setText(str(provider.get("name") or ""))
        self.base_url_edit.setText(str(provider.get("base_url") or ""))
        enabled = bool(provider.get("enabled"))
        status = provider_status(self.ctx, provider)
        self.enabled_check.setChecked(enabled)
        self.status_label.setText(status.capitalize())
        self.status_label.setStyleSheet(
            f"color: {provider_status_color(self.ctx, provider)};"
        )

        self.key_edit.clear()
        try:
            has_key = self.ctx.secrets.has_key(provider["id"])
        except SecretStoreError as exc:
            has_key = False
            self.key_state_label.setText(str(exc))
        optional = key_is_optional(provider)
        if has_key:
            self.key_state_label.setText("A key is saved in the Windows Credential Manager.")
            self.key_edit.setPlaceholderText("Replace the saved key (leave blank to keep it)")
            self.remove_key_button.setEnabled(True)
        else:
            self.key_state_label.setText(
                "No key saved. This provider can work without one."
                if optional
                else "No key saved. Add one before using this provider."
            )
            self.key_edit.setPlaceholderText("Paste an API key")
            self.remove_key_button.setEnabled(False)

        defaults = provider.get("config") or {}
        docs = str(defaults.get("docs") or "")
        self.docs_label.setText(f"Documentation: {docs}" if docs else "")

        models = cached_models(self.ctx, provider["id"])
        saved_default = str(defaults.get("default_model") or "")
        self.models_list.setPlainText(
            "\n".join(str(m.get("id")) for m in models)
            if models
            else "No models discovered yet. Use Discover models to list them, "
            "or type a model id as the default."
        )
        self.default_model_combo.blockSignals(True)
        self.default_model_combo.clear()
        # The saved default and any discovered model stay selectable, and the
        # editable combo accepts a custom id that survives every reload.
        self.default_model_combo.addItems(
            provider_model_choices(self.ctx, str(provider["id"]), saved_default)
        )
        self.default_model_combo.setCurrentText(saved_default)
        self.default_model_combo.blockSignals(False)
        self.test_result.setText("")
        self.error_label.setVisible(False)

    # -- saving ----------------------------------------------------------

    def _save_provider(self) -> None:
        if not self._provider:
            return
        name = self.name_edit.text().strip()
        if not name:
            QMessageBox.warning(self, "Name required", "Give the provider a name.")
            return
        base_url = self.base_url_edit.text().strip()
        if not base_url and str(self._provider.get("kind")) != "custom":
            QMessageBox.warning(self, "Base URL required", "Enter the provider's base URL.")
            return
        config = dict(self._provider.get("config") or {})
        default_model = self.default_model_combo.currentText().strip()
        if default_model:
            config["default_model"] = default_model
        else:
            config.pop("default_model", None)
        provider = self.ctx.db.update_provider(
            self._provider["id"],
            {
                "name": name,
                "base_url": base_url,
                "enabled": self.enabled_check.isChecked(),
                "config": config,
            },
        )
        if not provider:
            QMessageBox.warning(self, "Save failed", "The provider could not be updated.")
            return
        self._provider = provider
        self.reload(provider["id"])
        self.providers_changed.emit()
        toast_message(self, f"Saved {provider['name']}.")

    def _save_key(self) -> None:
        if not self._provider:
            return
        key = self.key_edit.text().strip()
        if not key:
            QMessageBox.information(
                self,
                "Nothing to save",
                "Paste a key first. Saved keys are never displayed again.",
            )
            return
        try:
            self.ctx.secrets.set_key(self._provider["id"], key)
        except SecretStoreError as exc:
            QMessageBox.critical(self, "Could not save the key", str(exc))
            return
        self.key_edit.clear()
        if not self.enabled_check.isChecked():
            self.enabled_check.setChecked(True)
            self._provider = self.ctx.db.update_provider(
                self._provider["id"], {"enabled": True}
            )
        self.reload(self._provider["id"])
        self.providers_changed.emit()
        toast_message(self, "API key saved to the Windows Credential Manager.")

    def _remove_key(self) -> None:
        if not self._provider:
            return
        if not confirm(
            self,
            "Remove API key",
            f"Remove the saved key for {self._provider['name']}? "
            "Chat and builds will need a new key before they can use this provider.",
            "Remove key",
            danger=True,
        ):
            return
        try:
            self.ctx.secrets.delete_key(self._provider["id"])
        except SecretStoreError as exc:
            QMessageBox.critical(self, "Could not remove the key", str(exc))
            return
        self.reload(self._provider["id"])
        self.providers_changed.emit()
        toast_message(self, "API key removed.")

    # -- connection ------------------------------------------------------

    def _adapter(self) -> tuple[dict[str, Any], str | None]:
        if not self._provider:
            raise RuntimeError("Select a provider first.")
        provider = self.ctx.db.get_provider(self._provider["id"])
        if not provider:
            raise RuntimeError("The provider no longer exists.")
        key = self.ctx.secrets.get_key(provider["id"])
        if not key and not key_is_optional(provider):
            raise RuntimeError(
                f"Add an API key for {provider['name']} before testing the connection."
            )
        return provider, key

    def _test_model(self) -> str:
        if not self._provider:
            return ""
        models = cached_models(self.ctx, self._provider["id"])
        if models:
            return str(models[0].get("id") or "")
        return str((self._provider.get("config") or {}).get("default_model") or "")

    def _set_busy(self, busy: bool, message: str = "") -> None:
        for button in (
            self.save_button,
            self.test_button,
            self.discover_button,
            self.save_key_button,
            self.remove_key_button,
        ):
            button.setEnabled(not busy)
        if message:
            self.test_result.setText(message)

    def _test_connection(self) -> None:
        if not self._provider or self._task:
            return
        try:
            provider, key = self._adapter()
        except (RuntimeError, SecretStoreError) as exc:
            QMessageBox.warning(self, "Connection not tested", str(exc))
            return
        model = self._test_model()
        self._set_busy(True, "Testing connection…")
        provider_id = provider["id"]
        task = AsyncTask(lambda: get_adapter(provider, key).test_connection(model or None), self)
        task.finished_ok.connect(lambda result: self._test_done(result, provider_id))
        task.failed.connect(self._test_failed)
        task.finished.connect(lambda: self._clear_task(task))
        self._task = task
        task.start()

    def _clear_task(self, task: AsyncTask) -> None:
        self._set_busy(False)
        task.deleteLater()
        self._task = None

    def _test_done(self, result: dict[str, Any], provider_id: str) -> None:
        latency = result.get("latency_ms")
        message = str(result.get("message") or "Connected.")
        suffix = f" ({latency} ms)" if latency is not None else ""
        self.test_result.setText(message + suffix)
        self.test_result.setStyleSheet(f"color: {theme.SUCCESS};")
        self.reload(provider_id)

    def _test_failed(self, message: str) -> None:
        self.test_result.setText(f"Failed: {message}")
        self.test_result.setStyleSheet(f"color: {theme.DANGER};")

    # -- models ----------------------------------------------------------

    def _discover_models(self) -> None:
        if not self._provider or self._task:
            return
        try:
            provider, _ = self._adapter()
        except (RuntimeError, SecretStoreError) as exc:
            QMessageBox.warning(self, "Models not listed", str(exc))
            return
        provider_id = provider["id"]
        self._set_busy(True, "Requesting the model list…")
        task = AsyncTask(lambda: discover_models(self.ctx, provider_id), self)
        task.finished_ok.connect(lambda models: self._models_done(models, provider_id))
        task.failed.connect(self._models_failed)
        task.finished.connect(lambda: self._clear_task(task))
        self._task = task
        task.start()

    def _models_done(self, models: list[dict[str, Any]], provider_id: str) -> None:
        self.models_list.setPlainText("\n".join(str(item.get("id")) for item in models))
        self.test_result.setText(f"Found {len(models)} models.")
        self.test_result.setStyleSheet(f"color: {theme.SUCCESS};")
        self.reload(provider_id)
        self.providers_changed.emit()

    def _models_failed(self, message: str) -> None:
        self.test_result.setText(f"Discovery failed: {message}")
        self.test_result.setStyleSheet(f"color: {theme.DANGER};")
