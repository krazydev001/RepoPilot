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
        assert window.stack.count() == 4
        assert window.stack.indexOf(window.build_page) == -1
        assert window.stack.indexOf(window.project_details) >= 0
        assert window.stack.indexOf(window.terminal_page) >= 0
        assert "terminal" in window._pages
        assert "build" not in window._pages
        assert window.sidebar.isHidden()
        assert window.icon_rail.isHidden()
        assert "testing" not in window._pages
        assert len(ctx.db.list_providers()) == 11
        assert window.chat_page.composer.provider_combo.count() == len(ctx.enabled_providers())
        assert window.chat_page.conversation_id is None
        window.chat_page.new_chat()
        assert window.chat_page.title_label.text() == "New Chat"
        assert window.chat_page.composer.input.placeholderText().startswith("Ask anything")
        assert not window.chat_page._hero.isHidden()
        assert window.chat_page.transcript.isHidden()
    finally:
        window.close()


def test_default_appearance_is_dark(qapp):
    from repopilot.defaults import DEFAULT_SETTINGS
    from ui import theme

    assert DEFAULT_SETTINGS["theme_mode"] == "dark"
    assert theme.theme_mode() == "dark"


def test_message_widget_renders_markdown_and_code(qapp):
    from ui.chat_view import MessageWidget

    widget = MessageWidget(
        {
            "id": "m1",
            "role": "assistant",
            "content": "### Result\n\n```python\nprint('hi')\n```",
            "meta": {
                "provider_name": "Test provider",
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


def test_mode_selection_changes_accent_but_keeps_one_placeholder(qapp):
    from ui import theme
    from ui.composer import ASK_PLACEHOLDER, Composer

    composer = Composer()
    chosen: list[str] = []
    composer.mode_changed.connect(chosen.append)
    try:
        composer.mode_selector.buttons["research"].click()
        assert composer.current_mode() == "research"
        assert chosen == ["research"]
        assert composer.input.placeholderText() == ASK_PLACEHOLDER
        assert theme.current_mode() == "research"
        assert theme.accent() == theme.mode_accent("research")

        composer.mode_selector.buttons["autonomous"].click()
        assert composer.current_mode() == "autonomous"
        assert composer.input.placeholderText() == ASK_PLACEHOLDER
        assert theme.accent() == theme.mode_accent("autonomous")
    finally:
        composer.mode_selector.set_mode("manual", announce=False)
        theme.set_accent(theme.ACCENT)
        theme.apply_theme(qapp, theme.ACCENT)
        composer.deleteLater()


def test_chat_corner_settings_button_sits_bottom_left(qapp, tmp_path):
    from ui.chat_page import ChatPage
    from ui.context import build_context

    ctx = build_context(tmp_path / "corner.db")
    page = ChatPage(ctx)
    opened: list[str] = []
    page.settings_requested.connect(opened.append)
    try:
        page.resize(1000, 700)
        page.show()
        qapp.processEvents()
        assert page.settings_button.isVisible()
        assert page.settings_button.x() == 14
        assert page.settings_button.y() == page.height() - 44
        assert page.mcp_button.isVisible()
        assert page.mcp_button.x() == 14
        assert page.mcp_button.y() == page.height() - 80
        page.settings_button.click()
        page.mcp_button.click()
        assert opened == ["general", "mcp"]
    finally:
        page.deleteLater()


def test_activity_states_follow_real_lifecycle(qapp):
    from ui.chat_view import MessageWidget

    widget = MessageWidget(
        {
            "id": "a1",
            "role": "assistant",
            "content": "Working",
            "meta": {"provider_name": "Test provider", "model": "m"},
        }
    )
    try:
        widget.set_activity("thinking", "Preparing request")
        assert widget.activity_label.text() == "Thinking"
        assert widget.activity_label.toolTip() == "Preparing request"
        widget.set_activity("success", "Response complete")
        assert widget.activity_label.text() == "Complete"
        assert not widget.activity_label.isHidden()
    finally:
        widget.deleteLater()


def test_offscreen_mode_skips_animation(qapp):
    from ui import motion

    assert not motion.animations_enabled()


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
        assert sidebar.new_chat_button.text() == "New Chat"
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
            "mcp",
            "models",
            "appearance",
            "general",
            "git",
            "projects",
            "storage",
            "advanced",
            "about",
        }
        window.show_category("models")
        assert window.stack.currentWidget() is window.scrolls["models"]
        window.show_category("appearance")
        assert window.stack.currentWidget() is window.scrolls["appearance"]
    finally:
        window.close()
