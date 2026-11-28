"""Chat orchestration: persistence, context selection, provider streaming.

The desktop edition emits structured events instead of HTTP SSE so a Qt worker
thread can forward them to the interface. It imports no web framework. A single
selected provider/model pair handles every request; the active mode supplies the
task instructions.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from typing import Any, AsyncIterator, Callable

from .config import CONTEXT_CHARS
from .db import Database
from .defaults import DEFAULT_MODE, MODES, compose_system_prompt
from .projects.context import ContextEngine
from .providers.base import ProviderError, Usage
from .providers.registry import get_adapter, key_is_optional
from .secrets_store import SecretStore, SecretStoreError

HISTORY_MAX_MESSAGES = 24
HISTORY_MAX_CHARS = 36_000
DEFAULT_MAX_TOKENS = 4096
DEFAULT_TEMPERATURE = 0.2


@dataclass
class ChatEvent:
    """One streamed event for the interface.

    Types: ``meta``, ``context``, ``delta``, ``usage``, ``done``, ``error``.
    """

    type: str
    data: dict[str, Any] = field(default_factory=dict)


def _normalize_messages(messages: list[dict[str, str]]) -> list[dict[str, str]]:
    cleaned: list[dict[str, str]] = []
    for message in messages:
        role = message.get("role")
        content = str(message.get("content") or "")
        if role not in {"user", "assistant"} or not content.strip():
            continue
        if cleaned and cleaned[-1]["role"] == role:
            cleaned[-1]["content"] += "\n\n" + content
        else:
            cleaned.append({"role": role, "content": content})
    while cleaned and cleaned[0]["role"] != "user":
        cleaned.pop(0)
    if not cleaned:
        cleaned.append({"role": "user", "content": "Continue."})
    return cleaned


def _history_for_model(
    messages: list[dict[str, Any]],
    max_messages: int = HISTORY_MAX_MESSAGES,
    max_chars: int = HISTORY_MAX_CHARS,
) -> list[dict[str, str]]:
    selected: list[dict[str, str]] = []
    used = 0
    for message in reversed(messages):
        if message.get("role") not in {"user", "assistant"}:
            continue
        content = str(message.get("content") or "")
        if not content.strip():
            continue
        if len(selected) >= max_messages:
            break
        if used + len(content) > max_chars and selected:
            break
        selected.append({"role": message["role"], "content": content})
        used += len(content)
    selected.reverse()
    return _normalize_messages(selected)


class ChatService:
    """Validates a request, persists messages and streams provider output."""

    def __init__(
        self,
        db: Database,
        secrets: SecretStore,
        context: ContextEngine | None = None,
    ) -> None:
        self.db = db
        self.secrets = secrets
        self.context = context or ContextEngine()

    @staticmethod
    def _conversation_title(content: str) -> str:
        title = " ".join(content.strip().split())
        return (title[:60] + "…") if len(title) > 60 else (title or "New chat")

    async def stream(
        self,
        conversation_id: str,
        *,
        content: str = "",
        attachments: list[dict[str, Any]] | None = None,
        provider_id: str | None = None,
        model: str | None = None,
        mode: str | None = None,
        project_id: str | None = None,
        regenerate: bool = False,
        edit_message_id: str | None = None,
        should_stop: Callable[[], bool] | None = None,
    ) -> AsyncIterator[ChatEvent]:
        attachments = attachments or []

        def stopped() -> bool:
            return bool(should_stop and should_stop())

        conversation = self.db.get_conversation(conversation_id)
        if not conversation:
            yield ChatEvent("error", {"message": "Conversation not found.", "code": "not_found"})
            return

        resolved_provider_id = (
            provider_id or conversation.get("provider_id") or self.db.get_setting("selected_provider_id", "")
        )
        provider = self.db.get_provider(str(resolved_provider_id)) if resolved_provider_id else None
        if not provider:
            yield ChatEvent(
                "error",
                {
                    "message": "No AI provider is selected. Connect one in Settings → AI Providers.",
                    "code": "no_provider",
                },
            )
            return
        if not provider.get("enabled"):
            yield ChatEvent(
                "error",
                {
                    "message": (
                        f"Provider “{provider['name']}” is disconnected. Add a key and enable it "
                        "in Settings → AI Providers."
                    ),
                    "code": "provider_disabled",
                },
            )
            return

        try:
            api_key = self.secrets.get_key(str(provider["id"]))
        except SecretStoreError as exc:
            yield ChatEvent("error", {"message": str(exc), "code": "secret_store_error"})
            return
        if not api_key and not key_is_optional(provider):
            yield ChatEvent(
                "error",
                {
                    "message": f"No API key saved for {provider['name']}. Add one in Settings → AI Providers.",
                    "code": "missing_key",
                },
            )
            return

        config = provider.get("config") or {}
        resolved_model = (
            model
            or conversation.get("model_override")
            or self.db.get_setting("selected_model", "")
            or config.get("default_model")
            or ""
        ).strip()
        if not resolved_model:
            yield ChatEvent(
                "error",
                {
                    "message": "No model is selected. Choose one in the composer or discover models in Settings → Models.",
                    "code": "no_model",
                },
            )
            return

        resolved_mode = str(mode or conversation.get("mode") or self.db.get_setting("task_mode", DEFAULT_MODE) or DEFAULT_MODE)
        if resolved_mode not in MODES:
            resolved_mode = DEFAULT_MODE

        resolved_project_id = (
            project_id if project_id is not None else conversation.get("project_id")
        )
        project: dict[str, Any] | None = None
        if resolved_project_id:
            project = self.db.get_project(str(resolved_project_id))
            if not project:
                yield ChatEvent(
                    "error",
                    {"message": "The attached project was not found. Re-attach it.", "code": "no_project"},
                )
                return

        # Resolve the user message and the working history.
        if edit_message_id:
            target = self.db.get_message(str(edit_message_id))
            if (
                not target
                or target["conversation_id"] != conversation_id
                or target["role"] != "user"
            ):
                yield ChatEvent(
                    "error", {"message": "The message to edit was not found.", "code": "not_found"}
                )
                return
            new_content = content.strip()
            if not new_content:
                yield ChatEvent(
                    "error",
                    {"message": "Edited message cannot be empty.", "code": "empty_message"},
                )
                return
            self.db.update_message(target["id"], content=new_content)
            self.db.delete_messages_after(conversation_id, int(target["seq"]))
            user_content = new_content
        elif regenerate:
            messages = self.db.list_messages(conversation_id)
            last_user = next(
                (message for message in reversed(messages) if message["role"] == "user"), None
            )
            if not last_user:
                yield ChatEvent(
                    "error",
                    {"message": "There is no user message to regenerate.", "code": "nothing_to_regenerate"},
                )
                return
            self.db.delete_messages_after(conversation_id, int(last_user["seq"]))
            user_content = str(last_user["content"])
        else:
            new_content = content.strip()
            if not new_content and not attachments:
                yield ChatEvent(
                    "error", {"message": "Enter a message or attach a file.", "code": "empty_message"}
                )
                return
            self.db.add_message(
                conversation_id, "user", new_content, meta={}, attachments=attachments
            )
            user_content = new_content or "(attached files)"
            if conversation.get("title") in {"", "New chat"}:
                self.db.update_conversation(
                    conversation_id,
                    {
                        "title": self._conversation_title(
                            new_content or attachments[0].get("name", "Attached files")
                        )
                    },
                )

        updates: dict[str, Any] = {
            "provider_id": provider["id"],
            "mode": resolved_mode,
        }
        if resolved_project_id:
            updates["project_id"] = resolved_project_id
        if model:
            updates["model_override"] = model
        self.db.update_conversation(conversation_id, updates)

        budget = int(self.db.get_setting("context_chars", str(CONTEXT_CHARS)) or CONTEXT_CHARS)
        context_bundle = await asyncio.to_thread(
            self.context.select, project, user_content, attachments, budget
        )
        system = compose_system_prompt(resolved_mode)
        if context_bundle["text"]:
            system += "\n\n" + context_bundle["text"]
        history = _history_for_model(self.db.list_messages(conversation_id))
        adapter = get_adapter(provider, api_key)

        yield ChatEvent(
            "meta",
            {
                "conversation_id": conversation_id,
                "provider": {"id": provider["id"], "name": provider["name"], "kind": provider["kind"]},
                "model": resolved_model,
                "mode": resolved_mode,
                "project": (
                    {"id": project["id"], "name": project["name"]} if project else None
                ),
            },
        )
        yield ChatEvent(
            "context",
            {
                "files": context_bundle["files"],
                "approx_chars": context_bundle["approx_chars"],
                "project": project["name"] if project else None,
            },
        )

        assistant_content = ""
        usage: Usage | None = None
        error_payload: dict[str, Any] | None = None

        def save_assistant(stopped_flag: bool) -> dict[str, Any] | None:
            if not assistant_content and not error_payload and stopped_flag:
                return None
            meta: dict[str, Any] = {
                "provider_id": provider["id"],
                "provider_name": provider["name"],
                "model": resolved_model,
                "mode": resolved_mode,
                "usage": usage.as_dict() if usage else None,
                "stopped": stopped_flag,
                "context_files": context_bundle["files"],
            }
            if error_payload:
                meta["error"] = error_payload
            return self.db.add_message(
                conversation_id, "assistant", assistant_content, meta=meta
            )

        max_tokens = config.get("max_tokens", DEFAULT_MAX_TOKENS)
        temperature = config.get("temperature", DEFAULT_TEMPERATURE)
        try:
            async for chunk in adapter.stream_chat(
                model=resolved_model,
                messages=history,
                system=system,
                temperature=temperature,
                max_tokens=max_tokens,
            ):
                if stopped():
                    break
                if chunk.type == "delta" and chunk.text:
                    assistant_content += chunk.text
                    yield ChatEvent("delta", {"text": chunk.text})
                elif chunk.type == "usage" and chunk.usage:
                    usage = chunk.usage
                    yield ChatEvent("usage", chunk.usage.as_dict())
                elif chunk.type == "done":
                    break
        except ProviderError as exc:
            error_payload = exc.as_dict()
        except Exception as exc:  # pragma: no cover - defensive
            error_payload = {
                "message": f"Unexpected provider failure: {exc}",
                "code": "unexpected_error",
                "retryable": True,
            }

        was_stopped = stopped()
        if not error_payload and not assistant_content and not was_stopped:
            error_payload = {
                "message": "The provider returned no text. Try another model or retry the request.",
                "code": "empty_response",
                "retryable": True,
            }

        if error_payload:
            message = save_assistant(False)
            yield ChatEvent(
                "error",
                {
                    **error_payload,
                    "message_id": message["id"] if message else None,
                    "partial": assistant_content,
                },
            )
            return

        message = save_assistant(was_stopped)
        yield ChatEvent(
            "done",
            {
                "message_id": message["id"] if message else None,
                "content": assistant_content,
                "usage": usage.as_dict() if usage else None,
                "stopped": was_stopped,
            },
        )
