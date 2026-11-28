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


def test_main_window_builds_all_pages(qapp, tmp_path):
    from ui.context import build_context
    from ui.main_window import MainWindow

    ctx = build_context(tmp_path / "ui.db")
    window = MainWindow(ctx)
    try:
        assert window.stack.count() == 5
        assert window.chat_page.composer.agent_combo.count() >= 1
        assert window.projects_page.tabs.count() == 2
        assert window.chat_page.conversation_id is None
        window.chat_page.new_chat()
        assert window.chat_page.title_label.text() == "New chat"
    finally:
        window.close()


def test_message_widget_renders_markdown_and_code(qapp):
    from ui.chat_view import MessageWidget

    widget = MessageWidget(
        {
            "id": "m1",
            "role": "assistant",
            "content": "### Result\n\n```python\nprint('hi')\n```",
            "meta": {
                "agent_name": "Reviewer",
                "model": "test-model",
                "context_files": [{"path": "a.py"}],
            },
        }
    )
    try:
        html = widget.view.toHtml()
        assert "Result" in html
        assert "print" in html
        assert widget.content().startswith("### Result")
        assert widget.retry_button.isHidden()
        assert not widget.regenerate_button.isHidden()
    finally:
        widget.deleteLater()


def test_user_message_uses_bubble_without_card_boxes(qapp):
    from ui.chat_view import MessageWidget

    widget = MessageWidget({"id": "u1", "role": "user", "content": "hello"})
    try:
        assert widget.bubble.objectName() == "MessageBubble"
        assert widget.edit_button is not None
        assert widget.copy_button is not None
    finally:
        widget.deleteLater()


def test_composer_send_button_requires_content(qapp):
    from ui.composer import Composer

    composer = Composer()
    try:
        assert not composer.send_button.isEnabled()
        composer.input.setPlainText("hello")
        qapp.processEvents()
        assert composer.send_button.isEnabled()
        composer.set_streaming(True)
        assert not composer.send_button.isEnabled()
        assert not composer.stop_button.isHidden()
    finally:
        composer.deleteLater()


def test_sidebar_collapses_and_restores(qapp):
    from ui.sidebar import COLLAPSED_WIDTH, EXPANDED_WIDTH, Sidebar

    sidebar = Sidebar()
    try:
        assert sidebar.width() == EXPANDED_WIDTH
        sidebar.set_collapsed(True)
        assert sidebar.width() == COLLAPSED_WIDTH
        assert sidebar.new_chat_button.text() == ""
        assert sidebar.list.isHidden()
        sidebar.set_collapsed(False)
        assert sidebar.width() == EXPANDED_WIDTH
        assert sidebar.new_chat_button.text() == "New chat"
    finally:
        sidebar.deleteLater()


def test_settings_window_categories(qapp, tmp_path):
    from ui.context import build_context
    from ui.settings_window import SettingsWindow

    ctx = build_context(tmp_path / "settings.db")
    window = SettingsWindow(ctx)
    try:
        assert set(window.pages) == {
            "providers",
            "agents",
            "mcp",
            "models",
            "appearance",
            "general",
            "git",
            "projects",
        }
        window.show_category("models")
        assert window.stack.currentWidget() is window.scrolls["models"]
        window.show_category("appearance")
        assert window.stack.currentWidget() is window.scrolls["appearance"]
    finally:
        window.close()
