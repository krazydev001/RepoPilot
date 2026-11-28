from __future__ import annotations

import asyncio

from repopilot.chat import ChatService
from repopilot.db import Database
from repopilot.providers.base import ProviderError, StreamChunk


class FakeSecrets:
    def __init__(self, key: str | None = "test-key") -> None:
        self.key = key

    def get_key(self, provider_id: str) -> str | None:
        return self.key


class FakeAdapter:
    def __init__(self, chunks: tuple[str, ...] = ("Hello", " world"), error: str | None = None) -> None:
        self.chunks = chunks
        self.error = error
        self.last_kwargs: dict = {}

    async def stream_chat(self, **kwargs):
        self.last_kwargs = kwargs
        for text in self.chunks:
            yield StreamChunk("delta", text=text)
        if self.error:
            raise ProviderError(self.error, code="api_error", retryable=True)
        yield StreamChunk("done")


def make_service(tmp_path, monkeypatch, adapter: FakeAdapter, key: str | None = "test-key"):
    db = Database(tmp_path / "chat.db")
    provider = db.create_provider(
        {
            "id": "test-provider",
            "name": "Test provider",
            "kind": "openai",
            "base_url": "http://127.0.0.1:9/v1",
            "enabled": True,
            "config": {
                "default_model": "test-model",
                "temperature": 0.1,
                "max_tokens": 512,
            },
        }
    )
    db.set_selected_model(provider["id"], "test-model")
    conversation = db.create_conversation("New chat", provider_id=provider["id"])
    monkeypatch.setattr("repopilot.chat.get_adapter", lambda provider, api_key: adapter)
    service = ChatService(db, FakeSecrets(key))
    return service, db, provider, conversation


def collect(service, conversation_id, **kwargs):
    async def run():
        return [event async for event in service.stream(conversation_id, **kwargs)]

    return asyncio.run(run())


def test_stream_persists_messages_and_metadata(tmp_path, monkeypatch):
    adapter = FakeAdapter()
    service, db, provider, conversation = make_service(tmp_path, monkeypatch, adapter)

    events = collect(
        service,
        conversation["id"],
        content="Explain the project",
        provider_id=provider["id"],
        model="test-model",
        mode="research",
    )
    types = [event.type for event in events]
    assert "meta" in types and "delta" in types and "done" in types
    done = next(event for event in events if event.type == "done")
    assert done.data["content"] == "Hello world"

    messages = db.list_messages(conversation["id"])
    assert [message["role"] for message in messages] == ["user", "assistant"]
    assert messages[1]["content"] == "Hello world"
    assert messages[1]["meta"]["model"] == "test-model"
    assert messages[1]["meta"]["provider_name"] == "Test provider"
    assert messages[1]["meta"]["mode"] == "research"
    assert db.get_conversation(conversation["id"])["title"] == "Explain the project"
    assert adapter.last_kwargs["system"]
    assert "Investigate" in adapter.last_kwargs["system"]
    assert "## Findings" in adapter.last_kwargs["system"]
    assert "## Verification" in adapter.last_kwargs["system"]
    assert adapter.last_kwargs["temperature"] == 0.1


def test_stream_reports_provider_errors_and_keeps_partial_text(tmp_path, monkeypatch):
    adapter = FakeAdapter(chunks=("Partial ",), error="rate limited")
    service, db, provider, conversation = make_service(tmp_path, monkeypatch, adapter)

    events = collect(
        service,
        conversation["id"],
        content="Review this",
        provider_id=provider["id"],
        model="test-model",
    )
    error = next(event for event in events if event.type == "error")
    assert error.data["code"] == "api_error"
    assert error.data["partial"] == "Partial "

    messages = db.list_messages(conversation["id"])
    assert messages[-1]["meta"]["error"]["message"] == "rate limited"
    assert messages[-1]["content"] == "Partial "


def test_stop_saves_partial_response_with_stopped_flag(tmp_path, monkeypatch):
    adapter = FakeAdapter(chunks=("One ", "Two ", "Three "))
    service, db, provider, conversation = make_service(tmp_path, monkeypatch, adapter)

    state = {"count": 0}

    def should_stop() -> bool:
        state["count"] += 1
        return state["count"] > 1

    events = collect(
        service,
        conversation["id"],
        content="Long answer",
        provider_id=provider["id"],
        model="test-model",
        should_stop=should_stop,
    )
    done = next(event for event in events if event.type == "done")
    assert done.data["stopped"] is True
    assert db.list_messages(conversation["id"])[-1]["meta"]["stopped"] is True


def test_validation_errors_are_reported(tmp_path, monkeypatch):
    adapter = FakeAdapter()
    service, db, provider, conversation = make_service(tmp_path, monkeypatch, adapter)

    events = collect(
        service,
        conversation["id"],
        content="",
        provider_id=provider["id"],
        model="test-model",
    )
    assert [event.type for event in events] == ["error"]
    assert events[0].data["code"] == "empty_message"

    missing = collect(service, "missing-conversation", content="Hi")
    assert missing[0].data["code"] == "not_found"


def test_missing_provider_key_is_reported(tmp_path, monkeypatch):
    adapter = FakeAdapter()
    service, db, provider, conversation = make_service(tmp_path, monkeypatch, adapter, key=None)
    events = collect(
        service,
        conversation["id"],
        content="Hi",
        provider_id=provider["id"],
        model="test-model",
    )
    assert events[0].type == "error"
    assert events[0].data["code"] == "missing_key"


def test_model_override_is_persisted_per_conversation(tmp_path, monkeypatch):
    adapter = FakeAdapter()
    service, db, provider, conversation = make_service(tmp_path, monkeypatch, adapter)
    collect(
        service,
        conversation["id"],
        content="Hi",
        provider_id=provider["id"],
        model="override-model",
    )
    assert db.get_conversation(conversation["id"])["model_override"] == "override-model"

    events = collect(
        service,
        conversation["id"],
        content="Again",
        provider_id=provider["id"],
    )
    assert adapter.last_kwargs["model"] == "override-model"
    assert events[-1].type == "done"


def test_regenerate_replaces_the_last_answer(tmp_path, monkeypatch):
    adapter = FakeAdapter(chunks=("First answer",))
    service, db, provider, conversation = make_service(tmp_path, monkeypatch, adapter)
    collect(
        service,
        conversation["id"],
        content="Question",
        provider_id=provider["id"],
        model="test-model",
    )

    adapter.chunks = ("Second answer",)
    events = collect(
        service,
        conversation["id"],
        regenerate=True,
        provider_id=provider["id"],
        model="test-model",
    )
    assert events[-1].data["content"] == "Second answer"
    messages = db.list_messages(conversation["id"])
    assert [message["role"] for message in messages] == ["user", "assistant"]
    assert messages[-1]["content"] == "Second answer"
