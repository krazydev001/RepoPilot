from __future__ import annotations

from repopilot.db import Database


def test_seed_and_settings(tmp_path):
    db = Database(tmp_path / "repopilot.db")

    assert len(db.list_providers()) == 11
    assert len(db.list_agents()) == 8
    assert db.get_setting("context_chars") == "60000"

    settings = db.set_settings({"context_chars": "12000", "custom": "ignored-by-route"})
    assert settings["context_chars"] == "12000"
    assert db.get_setting("context_chars") == "12000"


def test_conversation_and_message_lifecycle(tmp_path):
    db = Database(tmp_path / "repopilot.db")
    agent = db.list_agents()[0]
    conversation = db.create_conversation("Test conversation", agent["id"])

    assert conversation["title"] == "Test conversation"
    assert conversation["agent_id"] == agent["id"]
    assert conversation["message_count"] == 0

    user = db.add_message(conversation["id"], "user", "Find the bug")
    assistant = db.add_message(
        conversation["id"],
        "assistant",
        "I need the stack trace.",
        meta={"model": "test-model"},
    )
    assert user["seq"] < assistant["seq"]
    assert db.get_conversation(conversation["id"])["message_count"] == 2

    updated = db.update_message(user["id"], content="Find the real bug")
    assert updated["content"] == "Find the real bug"

    db.delete_messages_after(conversation["id"], int(user["seq"]))
    messages = db.list_messages(conversation["id"])
    assert [message["role"] for message in messages] == ["user"]

    db.clear_conversation(conversation["id"])
    assert db.list_messages(conversation["id"]) == []


def test_conversation_search_and_pin(tmp_path):
    db = Database(tmp_path / "repopilot.db")
    first = db.create_conversation("Alpha chat")
    second = db.create_conversation("Beta chat")
    db.add_message(first["id"], "user", "unique needle in a message")

    assert [item["id"] for item in db.list_conversations("needle")] == [first["id"]]
    db.update_conversation(second["id"], {"pinned": True})
    assert db.list_conversations()[0]["id"] == second["id"]


def test_agent_and_provider_crud(tmp_path):
    db = Database(tmp_path / "repopilot.db")
    provider = db.create_provider(
        {
            "name": "Local test provider",
            "kind": "custom",
            "base_url": "http://127.0.0.1:9999/v1",
            "enabled": True,
            "config": {"key_optional": True},
        }
    )
    assert provider["enabled"] is True
    assert provider["config"]["key_optional"] is True

    agent = db.create_agent(
        {
            "name": "Test agent",
            "provider_id": provider["id"],
            "model": "test-model",
            "agent_type": "coding",
            "tools": ["chat"],
            "permissions": {"project_read": True},
            "temperature": 0.1,
            "max_tokens": 128,
        }
    )
    assert agent["provider_id"] == provider["id"]
    assert agent["tools"] == ["chat"]
    assert agent["permissions"] == {"project_read": True}

    updated = db.update_agent(agent["id"], {"enabled": False, "max_tokens": 256})
    assert updated["enabled"] is False
    assert updated["max_tokens"] == 256

    db.delete_agent(agent["id"])
    assert db.get_agent(agent["id"]) is None
    db.delete_provider(provider["id"])
    assert db.get_provider(provider["id"]) is None
