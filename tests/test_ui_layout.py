from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

pytest.importorskip("PySide6.QtWidgets")

from PySide6.QtWidgets import QWidget  # noqa: E402

from ui.system_info import gather_system_info  # noqa: E402


@pytest.fixture(scope="module")
def qapp():
    from PySide6.QtWidgets import QApplication

    from ui.theme import apply_theme

    app = QApplication.instance() or QApplication([])
    apply_theme(app)
    yield app


def _seeded_context(tmp_path):
    from ui.context import build_context

    ctx = build_context(tmp_path / "layout.db")
    provider = ctx.db.create_provider(
        {
            "id": "provider-1",
            "name": "Provider One",
            "kind": "custom",
            "base_url": "http://127.0.0.1:9/v1",
            "enabled": True,
            "config": {"key_optional": True, "default_model": "model-1"},
        }
    )
    project = ctx.db.create_project(
        {"id": "project-1", "name": "Demo project", "root_path": str(tmp_path)}
    )
    ctx.db.create_conversation("Chat one", provider_id=provider["id"], project_id=project["id"])
    ctx.db.create_conversation("Chat two", provider_id=provider["id"])
    return ctx


def test_sidebar_rows_fit_expanded_and_collapsed(qapp, tmp_path):
    from ui.sidebar import COLLAPSED_WIDTH, EXPANDED_WIDTH, Sidebar

    ctx = _seeded_context(tmp_path)
    sidebar = Sidebar()
    try:
        sidebar.show()
        qapp.processEvents()
        sidebar.set_projects(ctx.db.list_projects())
        sidebar.set_conversations(ctx.db.list_conversations())
        assert sidebar.width() == EXPANDED_WIDTH
        assert sidebar.sizeHint().width() <= sidebar.width()
        assert sidebar.project_list.count() == 1
        assert sidebar.project_list.item(0).text() == "Demo project"

        sidebar.set_collapsed(True)
        qapp.processEvents()
        assert sidebar.width() == COLLAPSED_WIDTH
        assert sidebar.sizeHint().width() <= sidebar.width()
        assert sidebar.new_chat_button.text() == ""
        assert sidebar.list.isHidden()
    finally:
        sidebar.deleteLater()


def test_main_window_resizes_without_nav_or_composer_overflow(qapp, tmp_path):
    from ui.main_window import MainWindow

    ctx = _seeded_context(tmp_path)
    window = MainWindow(ctx)
    try:
        window.show()
        for width, height in ((900, 600), (1280, 800), (1600, 900)):
            window.resize(width, height)
            qapp.processEvents()
            assert window.stack.width() >= 480
            assert window.chat_page.composer.width() <= window.stack.width()
            assert window.chat_page.composer.width() >= 320
            assert window.chat_page.composer.height() <= window.chat_page.height()
            assert window.sidebar.sizeHint().width() <= window.sidebar.width()
            def assert_in_window(widgets) -> None:
                for widget in widgets:
                    host = widget.window()
                    right = widget.mapTo(host, widget.rect().topRight()).x()
                    assert right <= host.width() + 1, (
                        f"{widget.objectName() or widget.__class__.__name__} "
                        f"({getattr(widget, 'text', lambda: '')()}) "
                        f"extends to {right} in a {host.width()}px window"
                    )

            assert_in_window(
                (
                    window.chat_page.title_label,
                    window.chat_page.workspace_switch,
                    window.chat_page.project_button,
                    window.chat_page.model_button,
                )
            )
            window.show_page("build")
            qapp.processEvents()
            assert_in_window(
                (
                    window.build_page.title_label,
                    window.build_page.workspace_switch,
                    window.build_page.project_button,
                    window.build_page.configure_button,
                    window.build_page.attach_task_button,
                    window.build_page.phases_button,
                )
            )
            window.show_page("chat")
            qapp.processEvents()
            for child in window.sidebar.findChildren(QWidget):
                if not child.isVisible():
                    continue
                right = child.mapTo(window.sidebar, child.rect().topRight()).x()
                assert right <= window.sidebar.width() + 1
    finally:
        window.close()


def test_transcript_keeps_messages_bottom_aligned(qapp):
    from ui.chat_view import ChatView

    view = ChatView()
    try:
        # A fresh conversation shows the centred empty state before its spacer.
        assert view._layout.itemAt(0).widget() is not None
        assert view._layout.itemAt(1).spacerItem() is not None
        view.show_transcript(
            [{"id": "u1", "role": "user", "content": "Hello"}]
        )
        assert view._layout.itemAt(0).spacerItem() is not None
        assert view._layout.itemAt(1).widget() is not None
        assert view._layout.stretch(0) == 1
    finally:
        view.deleteLater()


def test_system_info_reports_real_local_facts(qapp, tmp_path):
    ctx = _seeded_context(tmp_path)
    rows = dict(gather_system_info(ctx))
    assert rows["Application"] == "RepoPilot"
    assert rows["Operating system"]
    assert rows["Python"]
    assert rows["Qt runtime"]
    providers = ctx.db.list_providers()
    expected = f"{sum(1 for item in providers if item.get('enabled'))} enabled of {len(providers)}"
    assert rows["Providers"] == expected
    assert rows["Conversations"] == "2"
    assert rows["Database schema"].startswith("version")


def test_build_composer_exposes_real_controls(qapp, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QFileDialog

    from ui.build_page import BuildPage

    ctx = _seeded_context(tmp_path)
    page = BuildPage(ctx)
    try:
        page.show()
        qapp.processEvents()
        assert page.attach_task_button.isVisible()
        assert page.project_button.isVisible()
        assert page.phases_button.isVisible()
        assert page.save_task_button.text() == "Send to build"

        attachment = tmp_path / "notes.txt"
        attachment.write_text("context", encoding="utf-8")
        monkeypatch.setattr(
            QFileDialog,
            "getOpenFileNames",
            lambda *args, **kwargs: ([str(attachment)], ""),
        )
        page.attach_task_files()
        assert "(1)" in page.attach_task_button.text()
        assert page._attachments[0]["name"] == "notes.txt"
    finally:
        page.deleteLater()
