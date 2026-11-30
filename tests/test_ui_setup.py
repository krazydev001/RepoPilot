from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

pytest.importorskip("PySide6.QtWidgets")


@pytest.fixture(scope="module")
def qapp():
    from PySide6.QtWidgets import QApplication

    from ui.theme import apply_theme

    app = QApplication.instance() or QApplication([])
    apply_theme(app)
    yield app


def test_setup_is_only_needed_without_a_usable_provider(qapp, tmp_path, monkeypatch):
    from ui.context import build_context
    from ui.setup_page import setup_is_needed

    ctx = build_context(tmp_path / "needed.db")
    monkeypatch.setattr(ctx.secrets, "has_key", lambda provider_id: False)
    assert setup_is_needed(ctx)

    ctx.db.update_provider("openai", {"enabled": True})
    assert setup_is_needed(ctx)
    monkeypatch.setattr(ctx.secrets, "has_key", lambda provider_id: True)
    assert not setup_is_needed(ctx)

    ctx.db.set_settings({"setup_dismissed": "1"})
    assert not setup_is_needed(ctx)


def test_setup_saves_key_model_and_selection(qapp, tmp_path, monkeypatch):
    from ui.context import build_context
    from ui.setup_page import SetupPage

    ctx = build_context(tmp_path / "save.db")
    monkeypatch.setattr(ctx.secrets, "has_key", lambda provider_id: False)
    saved: dict[str, str] = {}
    monkeypatch.setattr(
        ctx.secrets,
        "set_key",
        lambda provider_id, key: saved.__setitem__(provider_id, key),
    )

    page = SetupPage(ctx)
    finished: list[bool] = []
    page.finished.connect(lambda: finished.append(True))
    try:
        assert page.provider_combo.count() == 11
        page.provider_combo.setCurrentIndex(
            page.provider_combo.findData("openai")
        )
        page.model_combo.setCurrentText("gpt-5")
        page.key_edit.setText("test-key")
        page._save_and_start()

        assert finished == [True]
        provider = ctx.db.get_provider("openai")
        assert provider["enabled"]
        assert provider["config"]["default_model"] == "gpt-5"
        assert saved == {"openai": "test-key"}
        assert ctx.db.selected_model() == ("openai", "gpt-5")
        assert ctx.setting("setup_complete") == "1"
        assert page.error_label.isHidden()
    finally:
        page.deleteLater()


def test_setup_requires_a_key_and_custom_endpoint(qapp, tmp_path, monkeypatch):
    from ui.context import build_context
    from ui.setup_page import SetupPage

    ctx = build_context(tmp_path / "validation.db")
    monkeypatch.setattr(ctx.secrets, "has_key", lambda provider_id: False)
    page = SetupPage(ctx)
    try:
        page.provider_combo.setCurrentIndex(
            page.provider_combo.findData("anthropic")
        )
        page.key_edit.clear()
        page._save_and_start()
        assert not page.error_label.isHidden()
        assert "API key" in page.error_label.text()
        assert not ctx.db.get_provider("anthropic")["enabled"]

        page.provider_combo.setCurrentIndex(page.provider_combo.findData("custom"))
        assert not page.base_box.isHidden()
        page.base_edit.setText("not-a-url")
        page.key_edit.setText("test-key")
        page.model_combo.setCurrentText("custom-model")
        page._save_and_start()
        assert "API endpoint" in page.error_label.text()
        assert not ctx.db.get_provider("custom")["enabled"]
    finally:
        page.deleteLater()


def test_setup_has_a_bottom_left_settings_button(qapp, tmp_path):
    from ui.context import build_context
    from ui.setup_page import SetupPage

    ctx = build_context(tmp_path / "settings-corner.db")
    page = SetupPage(ctx)
    opened: list[bool] = []
    page.settings_requested.connect(lambda: opened.append(True))
    try:
        page.resize(900, 600)
        page.show()
        qapp.processEvents()
        assert page.settings_button.isVisible()
        assert page.settings_button.x() == 14
        assert page.settings_button.y() == page.height() - 44
        page.settings_button.click()
        assert opened == [True]
    finally:
        page.deleteLater()


def test_main_window_shows_setup_and_returns_to_chat(qapp, tmp_path, monkeypatch):
    from ui.context import build_context
    from ui.main_window import MainWindow

    ctx = build_context(tmp_path / "window.db")
    monkeypatch.setattr(ctx.secrets, "has_key", lambda provider_id: False)
    monkeypatch.setattr(ctx.secrets, "set_key", lambda provider_id, key: None)

    window = MainWindow(ctx)
    try:
        assert window.root_stack.currentWidget() is window.stack
        window.show_setup()
        assert window.root_stack.currentWidget() is window.setup_page
        assert window.windowTitle().startswith("Set up")

        page = window.setup_page
        page.provider_combo.setCurrentIndex(
            page.provider_combo.findData("openai")
        )
        page.key_edit.setText("test-key")
        page.model_combo.setCurrentText("gpt-5")
        page._save_and_start()

        assert window.root_stack.currentWidget() is window.stack
        assert window.chat_page.composer.current_provider_id() == "openai"
        assert window.chat_page.composer.current_model() == "gpt-5"
    finally:
        window.close()


def test_skipping_setup_returns_to_the_workspace(qapp, tmp_path):
    from ui.context import build_context
    from ui.main_window import MainWindow

    ctx = build_context(tmp_path / "skip.db")
    window = MainWindow(ctx)
    try:
        window.show_setup()
        window.setup_page.skip_button.click()
        assert window.root_stack.currentWidget() is window.stack
        assert ctx.setting("setup_dismissed") == "1"
    finally:
        window.close()
