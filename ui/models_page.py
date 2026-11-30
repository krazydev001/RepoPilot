"""Models settings: cached provider catalogues and default model selection."""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QPlainTextEdit,
    QVBoxLayout,
    QWidget,
)

from .context import AppContext
from .models import cached_models, discover_models, provider_status
from .widgets import (
    card,
    ghost_button,
    label,
    muted,
    section,
    toast_message,
)
from .workers import AsyncTask


class ModelsPage(QWidget):
    """Read-only view of discovered models, with on-demand discovery."""

    models_changed = Signal()

    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self._task: AsyncTask | None = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 22, 28, 24)
        layout.setSpacing(14)
        layout.addWidget(label("Models", "title"))
        layout.addWidget(
            muted(
                "Models discovered from each enabled provider are cached locally. "
                "The default model is set on the Providers page.",
                wrap=True,
            )
        )

        picker = card()
        picker_layout = QVBoxLayout(picker)
        picker_layout.setContentsMargins(20, 16, 20, 18)
        picker_layout.setSpacing(10)
        picker_layout.addWidget(section("Provider catalogue"))
        row = QHBoxLayout()
        row.setSpacing(8)
        self.provider_combo = QComboBox()
        self.provider_combo.setMinimumWidth(280)
        self.provider_combo.currentIndexChanged.connect(self._provider_changed)
        row.addWidget(self.provider_combo, 1)
        self.refresh_button = ghost_button("Refresh", "refresh")
        self.refresh_button.clicked.connect(self.reload)
        row.addWidget(self.refresh_button)
        self.discover_button = ghost_button("Discover models")
        self.discover_button.clicked.connect(self._discover)
        row.addWidget(self.discover_button)
        picker_layout.addLayout(row)
        self.status_label = muted("", wrap=True)
        picker_layout.addWidget(self.status_label)
        self.default_label = label("", "subtitle")
        picker_layout.addWidget(self.default_label)
        layout.addWidget(picker)

        catalogue = card()
        catalogue_layout = QVBoxLayout(catalogue)
        catalogue_layout.setContentsMargins(20, 16, 20, 18)
        catalogue_layout.setSpacing(8)
        catalogue_layout.addWidget(section("Cached model IDs"))
        self.models_view = QPlainTextEdit()
        self.models_view.setReadOnly(True)
        self.models_view.setMinimumHeight(220)
        catalogue_layout.addWidget(self.models_view)
        layout.addWidget(catalogue)
        layout.addStretch(1)

        self.reload()

    # -- state ------------------------------------------------------------

    def reload(self) -> None:
        current = str(self.provider_combo.currentData() or "")
        providers = [item for item in self.ctx.db.list_providers() if item.get("enabled")]
        self.provider_combo.blockSignals(True)
        self.provider_combo.clear()
        if not providers:
            self.provider_combo.addItem("No providers enabled", "")
        for provider in providers:
            self.provider_combo.addItem(str(provider.get("name") or provider["id"]), str(provider["id"]))
        index = self.provider_combo.findData(current)
        self.provider_combo.setCurrentIndex(max(0, index))
        self.provider_combo.blockSignals(False)
        self._provider_changed(self.provider_combo.currentIndex())

    def _provider_changed(self, _index: int) -> None:
        provider_id = str(self.provider_combo.currentData() or "")
        provider = self.ctx.db.get_provider(provider_id) if provider_id else None
        if provider is None:
            self.status_label.setText("Enable a provider in Settings → Providers first.")
            self.default_label.setText("")
            self.models_view.setPlainText("")
            self.discover_button.setEnabled(False)
            return
        models = cached_models(self.ctx, provider_id)
        default = str((provider.get("config") or {}).get("default_model") or "")
        self.status_label.setText(
            f"Connection: {provider_status(self.ctx, provider)} · {len(models)} cached model(s)"
        )
        self.default_label.setText(f"Default model: {default or 'not set'}")
        self.models_view.setPlainText(
            "\n".join(str(item.get("id")) for item in models)
            if models
            else "No models discovered yet. Use Discover models to list them."
        )
        self.discover_button.setEnabled(self._task is None)

    # -- discovery --------------------------------------------------------

    def _discover(self) -> None:
        provider_id = str(self.provider_combo.currentData() or "")
        if not provider_id or self._task is not None:
            return
        self.discover_button.setEnabled(False)
        task = AsyncTask(lambda: discover_models(self.ctx, provider_id), self)
        task.finished_ok.connect(lambda models: self._discovered(models, provider_id))
        task.failed.connect(self._failed)
        task.finished.connect(lambda: self._clear_task(task))
        self._task = task
        task.start()

    def _discovered(self, models: list[dict[str, object]], provider_id: str) -> None:
        toast_message(self, f"Found {len(models)} models.")
        self.models_changed.emit()
        if str(self.provider_combo.currentData() or "") == provider_id:
            self.reload()

    def _failed(self, message: str) -> None:
        toast_message(self, f"Model discovery failed: {message}")

    def _clear_task(self, task: AsyncTask) -> None:
        if self._task is task:
            self._task = None
        task.deleteLater()
