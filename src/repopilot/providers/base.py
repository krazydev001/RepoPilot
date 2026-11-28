"""Shared provider adapter contract."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, AsyncIterator


class ProviderError(RuntimeError):
    """A provider/API failure that can be shown to the user."""

    def __init__(
        self,
        message: str,
        code: str = "provider_error",
        status_code: int | None = None,
        retryable: bool = False,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.code = code
        self.status_code = status_code
        self.retryable = retryable

    def as_dict(self) -> dict[str, Any]:
        return {
            "message": self.message,
            "code": self.code,
            "status_code": self.status_code,
            "retryable": self.retryable,
        }


@dataclass
class ModelInfo:
    id: str
    name: str
    provider_id: str
    capabilities: list[str] = field(default_factory=list)
    context_length: int | None = None
    raw: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "provider_id": self.provider_id,
            "capabilities": self.capabilities,
            "context_length": self.context_length,
        }


@dataclass
class Usage:
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0

    def as_dict(self) -> dict[str, int]:
        return {
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "total_tokens": self.total_tokens,
        }


@dataclass
class StreamChunk:
    type: str
    text: str = ""
    usage: Usage | None = None
    finish_reason: str | None = None
    raw: dict[str, Any] = field(default_factory=dict)


def infer_capabilities(model_id: str) -> list[str]:
    """Conservative capability labels; unknown models only get ``chat``."""

    value = (model_id or "").lower()
    capabilities: list[str] = []
    if any(
        token in value
        for token in (
            "codex",
            "coder",
            "codestral",
            "starcoder",
            "deepseek-coder",
            "qwen2.5-coder",
            "qwen3-coder",
            "devstral",
        )
    ):
        capabilities.append("coding")
    if any(token in value for token in ("o1", "o3", "o4", "r1", "reason", "think")):
        capabilities.append("reasoning")
    if any(
        token in value
        for token in (
            "vision",
            "gpt-4o",
            "gpt-5",
            "gemini",
            "claude-3",
            "claude-4",
            "llava",
            "pixtral",
            "qwen-vl",
        )
    ):
        capabilities.append("vision")
    if any(token in value for token in ("instruct", "chat", "gpt", "claude", "gemini", "llama", "mistral", "grok", "deepseek")):
        capabilities.append("chat")
    if not capabilities:
        capabilities.append("chat")
    if any(token in value for token in ("128k", "200k", "1m", "long")):
        capabilities.append("long_context")
    return capabilities


class ProviderAdapter:
    kind = "base"

    def __init__(self, provider: dict[str, Any], api_key: str | None = None) -> None:
        self.provider = provider
        self.provider_id = str(provider.get("id") or "")
        self.api_key = (api_key or "").strip() or None
        self.base_url = str(provider.get("base_url") or "").strip()

    async def list_models(self) -> list[ModelInfo]:
        raise NotImplementedError

    async def test_connection(self, model: str | None = None) -> dict[str, Any]:
        raise NotImplementedError

    async def stream_chat(
        self,
        model: str,
        messages: list[dict[str, str]],
        system: str = "",
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> AsyncIterator[StreamChunk]:
        raise NotImplementedError
        yield StreamChunk("done")  # pragma: no cover
