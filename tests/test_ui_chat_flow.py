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


def test_agent_and_model_switch_without_new_conversation(qapp, tmp_path):
    from ui.context import build_context
    from ui.main_window import MainWindow

    ctx = build_context(tmp_path / "switch.db")
    provider = ctx.db.create_provider(
        {
            "id": "switch-provider",
            "name": "Switch provider",
            "kind": "custom",
            "base_url": "http://127.0.0.1:9/v1",
            "enabled": True,
            "config": {"key_optional": True},
        }
    )
    first = ctx.db.list_agents()[0]
    second = ctx.db.create_agent(
        {
            "name": "Second agent",
            "provider_id": provider["id"],
            "model": "second-model",
            "agent_type": "general",
            "tools": ["chat"],
            "permissions": {"project_read": True},
        }
    )
    conversation = ctx.db.create_conversation("Switchable", agent_id=first["id"])

    window = MainWindow(ctx)
    try:
        window.open_conversation(str(conversation["id"]))
        window.chat_page.composer.set_agent_id(second["id"])
        window.chat_page._agent_changed(second["id"])
        assert window.chat_page.composer.current_agent_id() == second["id"]
        assert window.chat_page.composer.current_model() == "second-model"
        saved = ctx.db.get_conversation(str(conversation["id"]))
        assert saved["agent_id"] == second["id"]

        window.chat_page.composer.set_model_text("override-model")
        window.chat_page._model_changed("override-model")
        saved = ctx.db.get_conversation(str(conversation["id"]))
        assert saved["model_override"] == "override-model"
        assert "override-model" in window.chat_page.agent_button.text()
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
    provider = ctx.db.create_provider(
        {
            "id": "ui-flow-provider",
            "name": "UI flow provider",
            "kind": "custom",
            "base_url": "http://127.0.0.1:9/v1",
            "enabled": True,
            "config": {"key_optional": True},
        }
    )
    agent = ctx.db.create_agent(
        {
            "name": "UI flow agent",
            "provider_id": provider["id"],
            "model": "fake-model",
            "agent_type": "general",
            "tools": ["chat"],
            "permissions": {"project_read": True},
        }
    )
    ctx.chat = ChatService(ctx.db, ctx.secrets, ctx.context_engine)

    window = MainWindow(ctx)
    try:
        window.chat_page.refresh_agents(str(agent["id"]))
        window.chat_page.composer.set_model_text("fake-model")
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
        assert "error" not in messages[-1]["meta"]

        # Two message cards plus the trailing stretch in the transcript.
        assert window.chat_page.transcript._layout.count() >= 3
        assert window.chat_page.title_label.text() == "Hello there"
        assert window.sidebar.list.count() >= 1
        assert not window.chat_page.composer.send_button.isHidden()
    finally:
        window.close()
