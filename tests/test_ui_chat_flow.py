from __future__ import annotations

import os
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

pytest.importorskip("PySide6.QtWidgets")

from repopilot.providers.base import StreamChunk


class FakeAdapter:
    async def stream_chat(self, **kwargs):
        for text in ("Hello ", "from ", "the stream."):
            yield StreamChunk("delta", text=text)
        yield StreamChunk("done")


@pytest.fixture(scope="module")
def qapp():
    from PySide6.QtWidgets import QApplication

    from ui.theme import apply_theme

    app = QApplication.instance() or QApplication([])
    apply_theme(app)
    yield app


def wait_for(app, predicate, timeout: float = 20.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        app.processEvents()
        if predicate():
            return True
        time.sleep(0.02)
    return False


def make_provider(db, provider_id: str, name: str, model: str):
    return db.create_provider(
        {
            "id": provider_id,
            "name": name,
            "kind": "custom",
            "base_url": "http://127.0.0.1:9/v1",
            "enabled": True,
            "config": {"key_optional": True, "default_model": model},
        }
    )


def test_provider_model_switch_without_new_conversation(qapp, tmp_path):
    from ui.context import build_context
    from ui.main_window import MainWindow

    ctx = build_context(tmp_path / "switch.db")
    first = make_provider(ctx.db, "first-provider", "First provider", "first-model")
    second = make_provider(ctx.db, "second-provider", "Second provider", "second-model")
    ctx.db.set_selected_model(first["id"], "first-model")
    conversation = ctx.db.create_conversation("Switchable", provider_id=first["id"])

    window = MainWindow(ctx)
    try:
        window.open_conversation(str(conversation["id"]))
        window.chat_page.composer.set_provider_id(second["id"])
        window.chat_page._provider_changed(second["id"])
        assert window.chat_page.composer.current_provider_id() == second["id"]
        assert window.chat_page.composer.current_model() == "second-model"
        saved = ctx.db.get_conversation(str(conversation["id"]))
        assert saved["provider_id"] == second["id"]

        window.chat_page.composer.set_model_text("override-model")
        window.chat_page._model_changed("override-model")
        saved = ctx.db.get_conversation(str(conversation["id"]))
        assert saved["model_override"] == "override-model"
        assert "override-model" in window.chat_page.model_button.text()
        assert window.chat_page.conversation_id == conversation["id"]
    finally:
        window.close()


def test_send_streams_response_into_transcript(qapp, tmp_path, monkeypatch):
    from repopilot.chat import ChatService

    from ui.context import build_context
    from ui.main_window import MainWindow

    monkeypatch.setattr(
        "repopilot.chat.get_adapter", lambda provider, api_key: FakeAdapter()
    )

    ctx = build_context(tmp_path / "chat-flow.db")
    provider = make_provider(ctx.db, "ui-flow-provider", "UI flow provider", "fake-model")
    ctx.db.set_selected_model(provider["id"], "fake-model")
    ctx.chat = ChatService(ctx.db, ctx.secrets, ctx.context_engine)

    window = MainWindow(ctx)
    try:
        window.chat_page.refresh_models(provider["id"], "fake-model")
        window.chat_page.send("Hello there")

        assert wait_for(
            qapp,
            lambda: window.chat_page._worker is None and window.chat_page.conversation_id,
        )

        conversation_id = window.chat_page.conversation_id
        assert conversation_id
        messages = ctx.db.list_messages(conversation_id)
        assert [message["role"] for message in messages] == ["user", "assistant"]
        assert messages[-1]["content"] == "Hello from the stream."
        assert messages[-1]["meta"]["model"] == "fake-model"
        assert messages[-1]["meta"]["provider_name"] == "UI flow provider"
        assert "error" not in messages[-1]["meta"]

        # Two message cards plus the trailing stretch in the transcript.
        assert window.chat_page.transcript._layout.count() >= 3
        assert window.chat_page.title_label.text() == "Hello there"
        assert window.sidebar.list.count() >= 1
        assert not window.chat_page.composer.send_button.isHidden()
    finally:
        window.close()
