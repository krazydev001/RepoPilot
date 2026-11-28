"""Model discovery shared by the composer and provider settings."""

from __future__ import annotations

import json
from typing import Any

from repopilot.providers.registry import get_adapter, key_is_optional

from .context import AppContext


class ModelDiscoveryError(RuntimeError):
    pass


def _settings_key(provider_id: str) -> str:
    return f"models_{provider_id}"


def cached_models(ctx: AppContext, provider_id: str) -> list[dict[str, Any]]:
    cached = ctx.models.get(provider_id)
    if cached is not None:
        return list(cached)
    raw = ctx.db.get_setting(_settings_key(provider_id), "")
    models: list[dict[str, Any]] = []
    if raw:
        try:
            value = json.loads(raw)
            if isinstance(value, list):
                models = [item for item in value if isinstance(item, dict) and item.get("id")]
        except ValueError:
            models = []
    ctx.models[provider_id] = models
    return list(models)


def store_models(ctx: AppContext, provider_id: str, models: list[dict[str, Any]]) -> None:
    ctx.models[provider_id] = list(models)
    ids = [{"id": str(item.get("id")), "name": str(item.get("name") or item.get("id"))}
           for item in models if item.get("id")]
    ctx.db.set_settings({_settings_key(provider_id): json.dumps(ids)})


def _api_key(ctx: AppContext, provider: dict[str, Any]) -> str | None:
    key = ctx.secrets.get_key(provider["id"])
    if not key and not key_is_optional(provider):
        raise ModelDiscoveryError(
            f"Add an API key for {provider['name']} before listing its models."
        )
    return key


async def discover_models(ctx: AppContext, provider_id: str) -> list[dict[str, Any]]:
    """Call the provider's models endpoint and cache the result."""

    provider = ctx.db.get_provider(provider_id)
    if not provider:
        raise ModelDiscoveryError("Provider not found.")
    if not provider.get("enabled"):
        raise ModelDiscoveryError(
            f"Enable {provider['name']} first, then discover its models."
        )
    adapter = get_adapter(provider, _api_key(ctx, provider))
    models = await adapter.list_models()
    payload = [model.as_dict() for model in models]
    store_models(ctx, provider_id, payload)
    return payload
