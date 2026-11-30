"""First-run setup: connect one AI provider without opening Settings."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QVBoxLayout,
    QWidget,
)

from repopilot.providers.registry import key_is_optional
from repopilot.secrets_store import SecretStoreError

from . import theme
from .context import AppContext
from .models import discover_models, provider_model_choices, provider_status
from .icons import icon
from .widgets import ghost_button, icon_button, label, primary_button
from .workers import AsyncTask


def setup_is_needed(ctx: AppContext) -> bool:
    """True until a usable provider is configured or setup is dismissed."""

    if ctx.setting("setup_complete", "") == "1":
        return False
    if ctx.setting("setup_dismissed", "") == "1":
        return False
    return not any(
        provider_status(ctx, provider) == "connected"
        for provider in ctx.enabled_providers()
    )


class SetupPage(QWidget):
    """One quiet screen that gets a new install to its first message."""

    finished = Signal()
    skipped = Signal()
    settings_requested = Signal()

    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self._providers: dict[str, dict[str, Any]] = {}
        self._task = None
        self._silent_discover = False
        self.setObjectName("SetupPage")

        outer = QVBoxLayout(self)
        outer.setContentsMargins(24, 32, 24, 32)
        outer.setSpacing(0)
        outer.addStretch(1)

        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        row.addStretch(1)

        column = QWidget()
        column.setObjectName("SetupColumn")
        column.setFixedWidth(600)
        layout = QVBoxLayout(column)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self.wordmark = QLabel("repopilot")
        self.wordmark.setObjectName("SetupWordmark")
        self.wordmark.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.wordmark)
        layout.addSpacing(6)

        title = QLabel("Connect a model")
        title.setObjectName("SetupTitle")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(title)
        layout.addSpacing(6)

        intro = QLabel(
            "RepoPilot needs one AI provider before it can answer. "
            "This takes a minute and can be changed later."
        )
        intro.setObjectName("SetupIntro")
        intro.setWordWrap(True)
        intro.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(intro)
        layout.addSpacing(22)

        card = QFrame()
        card.setObjectName("SetupCard")
        form = QVBoxLayout(card)
        form.setContentsMargins(22, 20, 22, 20)
        form.setSpacing(5)

        form.addWidget(label("Provider", "section"))
        self.provider_combo = QComboBox()
        self.provider_combo.setObjectName("SetupProvider")
        self.provider_combo.setMinimumHeight(34)
        self.provider_combo.currentIndexChanged.connect(self._provider_changed)
        form.addWidget(self.provider_combo)
        form.addSpacing(10)

        self.base_box = QWidget()
        base_layout = QVBoxLayout(self.base_box)
        base_layout.setContentsMargins(0, 0, 0, 0)
        base_layout.setSpacing(5)
        base_layout.addWidget(label("API endpoint", "section"))
        self.base_edit = QLineEdit()
        self.base_edit.setObjectName("SetupBase")
        self.base_edit.setPlaceholderText("https://api.example.com/v1")
        self.base_edit.setMinimumHeight(34)
        base_layout.addWidget(self.base_edit)
        self.base_hint = QLabel("Required for a custom OpenAI-compatible endpoint.")
        self.base_hint.setObjectName("SetupFieldHint")
        base_layout.addWidget(self.base_hint)
        self.base_box.hide()
        form.addWidget(self.base_box)

        form.addWidget(label("API key", "section"))
        self.key_edit = QLineEdit()
        self.key_edit.setObjectName("SetupKey")
        self.key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.key_edit.setMinimumHeight(34)
        self.key_edit.returnPressed.connect(self._save_and_start)
        self.key_edit.editingFinished.connect(self._on_key_entered)
        form.addWidget(self.key_edit)
        self.key_hint = QLabel("")
        self.key_hint.setObjectName("SetupFieldHint")
        self.key_hint.setWordWrap(True)
        form.addWidget(self.key_hint)
        form.addSpacing(10)

        form.addWidget(label("Model", "section"))
        model_row = QHBoxLayout()
        model_row.setContentsMargins(0, 0, 0, 0)
        model_row.setSpacing(6)
        self.model_combo = QComboBox()
        self.model_combo.setObjectName("SetupModel")
        self.model_combo.setEditable(True)
        self.model_combo.setMinimumHeight(34)
        if self.model_combo.lineEdit() is not None:
            self.model_combo.lineEdit().setPlaceholderText("Model id")
            self.model_combo.lineEdit().returnPressed.connect(self._save_and_start)
        model_row.addWidget(self.model_combo, 1)
        self.discover_btn = ghost_button("Discover")
        self.discover_btn.clicked.connect(self._discover_models)
        model_row.addWidget(self.discover_btn)
        form.addLayout(model_row)
        self.model_hint = QLabel("")
        self.model_hint.setObjectName("SetupFieldHint")
        self.model_hint.setWordWrap(True)
        form.addWidget(self.model_hint)

        self.error_label = QLabel("")
        self.error_label.setProperty("role", "error")
        self.error_label.setWordWrap(True)
        self.error_label.hide()
        form.addSpacing(6)
        form.addWidget(self.error_label)

        layout.addWidget(card)
        layout.addSpacing(14)

        self.start_button = primary_button("Save and start")
        self.start_button.setObjectName("SetupStart")
        self.start_button.setMinimumHeight(40)
        self.start_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.start_button.clicked.connect(self._save_and_start)
        layout.addWidget(self.start_button)
        layout.addSpacing(8)

        footer = QHBoxLayout()
        footer.setContentsMargins(0, 0, 0, 0)
        footer.setSpacing(4)
        footer.addStretch(1)
        self.skip_button = ghost_button("Skip for now")
        self.skip_button.clicked.connect(lambda: self.skipped.emit())
        footer.addWidget(self.skip_button)
        layout.addLayout(footer)

        row.addWidget(column)
        row.addStretch(1)
        outer.addLayout(row)
        outer.addStretch(1)

        if self.model_combo.lineEdit() is not None:
            self.model_combo.lineEdit().setClearButtonEnabled(False)

        # The same corner gear as the chat screen, so Settings is reachable
        # before any provider has been configured.
        self.settings_button = icon_button(
            "settings", "Settings", size=16, button_size=30
        )
        self.settings_button.setObjectName("CornerSettingsButton")
        self.settings_button.setParent(self)
        self.settings_button.clicked.connect(
            lambda: self.settings_requested.emit()
        )
        self.settings_button.raise_()
        self._position_settings_button()

        self.refresh_theme()
        self.reload()

    # -- state ------------------------------------------------------------

    def refresh_theme(self) -> None:
        self.wordmark.setStyleSheet(
            f"color: {theme.with_alpha(theme.TEXT, 38)}; background: transparent;"
        )
        self.settings_button.setIcon(icon("settings", theme.MUTED, 16))

    def _position_settings_button(self) -> None:
        if not hasattr(self, "settings_button"):
            return
        self.settings_button.move(14, max(14, self.height() - 44))
        self.settings_button.raise_()

    def resizeEvent(self, event) -> None:  # noqa: ANN001 - Qt event
        super().resizeEvent(event)
        self._position_settings_button()

    def reload(self) -> None:
        """Reload providers from the database and preselect the best one."""

        providers = self.ctx.db.list_providers()
        self._providers = {str(provider["id"]): provider for provider in providers}

        self.provider_combo.blockSignals(True)
        self.provider_combo.clear()
        for provider in providers:
            self.provider_combo.addItem(str(provider["name"]), str(provider["id"]))
        if providers:
            selected_id, _model = self.ctx.db.selected_model()
            if not selected_id:
                enabled = next(
                    (provider for provider in providers if provider.get("enabled")),
                    providers[0],
                )
                selected_id = str(enabled["id"])
            index = self.provider_combo.findData(selected_id)
            self.provider_combo.setCurrentIndex(index if index >= 0 else 0)
        self.provider_combo.blockSignals(False)

        self.key_edit.clear()
        self.error_label.hide()
        self.start_button.setEnabled(bool(providers))
        self.skip_button.setText(
            "Back to chat" if self._has_connected_provider() else "Skip for now"
        )
        if providers:
            self._load_provider()

    def _has_connected_provider(self) -> bool:
        return any(
            provider_status(self.ctx, provider) == "connected"
            for provider in self.ctx.enabled_providers()
        )

    def _current_provider(self) -> dict[str, Any] | None:
        provider_id = self.provider_combo.currentData()
        return self._providers.get(str(provider_id)) if provider_id else None

    @staticmethod
    def _key_optional(provider: dict[str, Any]) -> bool:
        return bool((provider.get("config") or {}).get("key_optional")) or key_is_optional(
            provider
        )

    def _provider_changed(self, _index: int = 0) -> None:
        self.key_edit.clear()
        self.error_label.hide()
        self._load_provider()

    def _load_provider(self) -> None:
        provider = self._current_provider()
        if not provider:
            return

        provider_id = str(provider["id"])
        kind = str(provider.get("kind") or "custom")
        self.base_box.setVisible(kind == "custom")
        self.base_edit.setText(str(provider.get("base_url") or ""))
        optional = self._key_optional(provider)

        try:
            has_key = self.ctx.secrets.has_key(provider_id)
        except SecretStoreError:
            has_key = False

        if has_key:
            self.key_edit.setPlaceholderText(
                "A key is already saved - leave blank to keep it"
            )
            self.key_hint.setText(
                "A key is stored in the Windows Credential Manager."
            )
        elif optional:
            self.key_edit.setPlaceholderText("Not required for this provider")
            self.key_hint.setText(
                "Local or optional-key providers can connect without a key."
            )
        else:
            self.key_edit.setPlaceholderText(f"Paste your {provider['name']} API key")
            self.key_hint.setText(
                "Stored in the Windows Credential Manager, never in the project "
                "database or logs."
            )

        config = provider.get("config") or {}
        default_model = str(config.get("default_model") or "")
        models = provider_model_choices(self.ctx, provider_id)
        self.model_combo.blockSignals(True)
        self.model_combo.clear()
        self.model_combo.addItems(models)
        self.model_combo.setCurrentText(default_model or (models[0] if models else ""))
        self.model_combo.blockSignals(False)
        if hasattr(self, "model_hint"):
            self.model_hint.setText("")
        # Auto-discover models if we have key or it's optional
        if (has_key or optional) and not self._task:
            self._discover_models(silent=True)

    # -- actions ----------------------------------------------------------

    def focus_key(self) -> None:
        self.key_edit.setFocus()

    def _show_error(self, message: str) -> None:
        if not message:
            self.error_label.hide()
            return
        self.error_label.setText(message)
        self.error_label.show()

    def _save_and_start(self) -> None:
        provider = self._current_provider()
        if not provider:
            self._show_error("Choose a provider to continue.")
            return

        provider_id = str(provider["id"])
        kind = str(provider.get("kind") or "custom")
        model = self.model_combo.currentText().strip()
        if not model:
            self._show_error("Choose or type a model id.")
            return

        base_url = self.base_edit.text().strip()
        if kind == "custom" and not base_url.lower().startswith(
            ("http://", "https://")
        ):
            self._show_error("Enter an http:// or https:// API endpoint.")
            return

        key = self.key_edit.text().strip()
        try:
            has_key = self.ctx.secrets.has_key(provider_id)
        except SecretStoreError:
            has_key = False
        optional = self._key_optional(provider)
        if not key and not has_key and not optional:
            self._show_error(f"Paste an API key for {provider['name']}.")
            return

        if key:
            try:
                self.ctx.secrets.set_key(provider_id, key)
            except SecretStoreError as exc:
                self._show_error(str(exc))
                return

        config = dict(provider.get("config") or {})
        config["default_model"] = model
        updates: dict[str, Any] = {"enabled": True, "config": config}
        if kind == "custom":
            updates["base_url"] = base_url
        updated = self.ctx.db.update_provider(provider_id, updates)
        if not updated:
            self._show_error("The provider could not be saved.")
            return

        self.ctx.db.set_selected_model(provider_id, model)
        self.ctx.db.set_settings(
            {"setup_complete": "1", "setup_dismissed": ""}
        )
        self.key_edit.clear()
        self.error_label.hide()
        self.finished.emit()

    def _discover_models(self, silent: bool = False) -> None:
        provider = self._current_provider()
        if not provider or self._task:
            return
        # Save key if entered so discovery can use it
        key = self.key_edit.text().strip()
        if key:
            try:
                self.ctx.secrets.set_key(str(provider["id"]), key)
            except Exception:
                pass
        provider_id = str(provider["id"])
        self._silent_discover = silent
        self._task = AsyncTask(lambda: discover_models(self.ctx, provider_id), self)
        self._task.finished_ok.connect(self._models_discovered)
        self._task.failed.connect(self._discover_failed)
        self._task.finished.connect(self._clear_task)
        self.discover_btn.setEnabled(False)
        if not silent:
            self._show_error("")
            self.error_label.hide()
        self._task.start()

    def _discover_failed(self, msg: str) -> None:
        if getattr(self, "_silent_discover", False):
            return
        self._show_error(f"Could not list models: {msg}")

    def _on_key_entered(self) -> None:
        provider = self._current_provider()
        if not provider:
            return
        key = self.key_edit.text().strip()
        if key:
            try:
                from repopilot.secrets_store import SecretStoreError
                self.ctx.secrets.set_key(str(provider["id"]), key)
            except Exception:
                return
        if not self._task:
            self._discover_models(silent=True)

    def _clear_task(self) -> None:
        if self._task:
            self._task.deleteLater()
            self._task = None
        self.discover_btn.setEnabled(True)

    def _models_discovered(self, models: list[dict[str, Any]]) -> None:
        provider = self._current_provider()
        if not provider:
            return
        provider_id = str(provider["id"])
        current = self.model_combo.currentText().strip()
        choices = provider_model_choices(self.ctx, provider_id, current)
        self.model_combo.blockSignals(True)
        self.model_combo.clear()
        self.model_combo.addItems(choices)
        if current and current in choices:
            self.model_combo.setCurrentText(current)
        elif choices:
            self.model_combo.setCurrentIndex(0)
        self.model_combo.blockSignals(False)
        if hasattr(self, "model_hint"):
            if choices:
                self.model_hint.setText(f"{len(choices)} model(s) available — select one below.")
            else:
                self.model_hint.setText("No models found. You can type a model ID manually.")

    def showEvent(self, event) -> None:  # noqa: ANN001 - Qt event
        super().showEvent(event)
        self.focus_key()
