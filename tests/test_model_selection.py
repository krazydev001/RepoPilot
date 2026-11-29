from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

pytest.importorskip("PySide6.QtWidgets")

from ui.context import build_context
from ui.models import (
    cached_models,
    default_model_for,
    invalidate_models,
    provider_model_choices,
    provider_status,
    store_models,
)


@pytest.fixture(scope="module")
def qapp():
    from PySide6.QtWidgets import QApplication

    from ui.theme import apply_theme

    app = QApplication.instance() or QApplication([])
    apply_theme(app)
    yield app


@pytest.fixture
def ctx(tmp_path):
    return build_context(tmp_path / "models.db")


def make_provider(ctx, name: str, *, enabled: bool = True, default: str = "", key_optional: bool = True):
    config = {"key_optional": key_optional}
    if default:
        config["default_model"] = default
    return ctx.db.create_provider(
        {
            "name": name,
            "kind": "openai",
            "base_url": "https://example.invalid/v1",
            "enabled": enabled,
            "config": config,
        }
    )


def test_provider_status_distinguishes_disabled_and_connected(ctx):
    disabled = make_provider(ctx, "Disabled", enabled=False)
    connected = make_provider(ctx, "Connected")

    assert provider_status(ctx, disabled) == "disconnected"
    assert provider_status(ctx, connected) == "connected"
    assert provider_status(ctx, None) == "no provider"


def test_provider_status_reports_a_missing_key(ctx, monkeypatch):
    provider = make_provider(ctx, "Needs key", key_optional=False)
    monkeypatch.setattr(type(ctx.secrets), "has_key", lambda self, provider_id: False)

    assert provider_status(ctx, provider) == "key required"


def test_model_choices_keep_the_saved_default_and_a_custom_model(ctx):
    provider = make_provider(ctx, "Provider", default="saved-default")
    store_models(ctx, str(provider["id"]), [{"id": "alpha"}, {"id": "beta"}])

    choices = provider_model_choices(ctx, str(provider["id"]), "my-custom-model")

    assert choices == ["alpha", "beta", "saved-default", "my-custom-model"]
    # A repeated refresh must not drop the custom value.
    assert provider_model_choices(ctx, str(provider["id"]), "my-custom-model") == choices
    assert default_model_for(ctx, str(provider["id"])) == "saved-default"


def test_empty_memory_cache_is_refilled_from_storage(ctx):
    provider = make_provider(ctx, "Provider", default="m1")
    store_models(ctx, str(provider["id"]), [{"id": "m1"}, {"id": "m2"}])

    ctx.models[str(provider["id"])] = []
    models = cached_models(ctx, str(provider["id"]))

    assert [model["id"] for model in models] == ["m1", "m2"]


def test_invalidate_models_drops_only_the_named_provider(ctx):
    first = make_provider(ctx, "First", default="a")
    second = make_provider(ctx, "Second", default="b")
    store_models(ctx, str(first["id"]), [{"id": "a"}])
    store_models(ctx, str(second["id"]), [{"id": "b"}])

    invalidate_models(ctx, str(first["id"]))
    assert str(first["id"]) not in ctx.models
    assert str(second["id"]) in ctx.models

    invalidate_models(ctx)
    assert ctx.models == {}


def test_active_model_falls_back_to_the_provider_default(ctx):
    provider = make_provider(ctx, "Provider", default="default-model")
    ctx.set_active_model(str(provider["id"]), "")

    active_provider, model = ctx.active_model()

    assert active_provider is not None
    assert model == "default-model"


def test_active_model_ignores_a_disabled_provider(ctx):
    provider = make_provider(ctx, "Provider", enabled=False, default="m")
    ctx.set_active_model(str(provider["id"]), "m")

    active_provider, model = ctx.active_model()

    assert active_provider is None
    assert model == ""


def test_chat_page_handles_a_completely_empty_provider_list(qapp, ctx, monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    from ui.chat_page import ChatPage

    monkeypatch.setattr(QMessageBox, "warning", lambda *args, **kwargs: None)
    monkeypatch.setattr(QMessageBox, "information", lambda *args, **kwargs: None)

    page = ChatPage(ctx)
    try:
        assert page.composer.provider_combo.count() == 0
        assert page.model_button.text().startswith("No provider")
        page.send("Hello there")
        assert page.conversation_id is None
        assert page._worker is None
    finally:
        page.deleteLater()


def test_chat_page_keeps_a_custom_model_when_models_refresh(qapp, ctx):
    from ui.chat_page import ChatPage

    provider = make_provider(ctx, "Provider", default="default-model")
    page = ChatPage(ctx)
    try:
        page.composer.set_model_text("custom-model")
        page._model_changed("custom-model")

        page.refresh_models(str(provider["id"]), "custom-model")

        assert page.composer.current_model() == "custom-model"
        assert ctx.db.selected_model() == (str(provider["id"]), "custom-model")
    finally:
        page.deleteLater()
