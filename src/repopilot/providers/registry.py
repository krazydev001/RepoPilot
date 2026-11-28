"""Provider adapter registry."""

from __future__ import annotations

from typing import Any

from .anthropic import AnthropicAdapter
from .base import ProviderAdapter, ProviderError
from .gemini import GeminiAdapter
from .ollama import OllamaAdapter
from .openai_compat import OpenAICompatibleAdapter


def get_adapter(provider: dict[str, Any], api_key: str | None = None) -> ProviderAdapter:
    kind = str(provider.get("kind") or "custom").lower()
    if kind == "anthropic":
        return AnthropicAdapter(provider, api_key)
    if kind in {"google", "gemini"}:
        return GeminiAdapter(provider, api_key)
    if kind == "ollama":
        return OllamaAdapter(provider, api_key)
    if kind in {
        "openai",
        "deepseek",
        "openrouter",
        "nvidia",
        "groq",
        "mistral",
        "xai",
        "custom",
    }:
        return OpenAICompatibleAdapter(provider, api_key)
    raise ProviderError(
        f"Unknown provider kind: {kind}. Use a supported adapter or the custom OpenAI-compatible adapter.",
        code="unknown_provider",
    )


def key_is_optional(provider: dict[str, Any]) -> bool:
    config = provider.get("config") or {}
    if bool(config.get("key_optional")):
        return True
    return str(provider.get("kind") or "") in {"ollama", "custom"}
