"""Model discovery and provider status shared by every model selector.

Chat, the Build configuration dialog and Settings all read their provider/model
data from here so the active pair, the cached lists and the connection status
cannot drift between screens.
"""

from __future__ import annotations

import json
from typing import Any

from repopilot.providers.base import ProviderError
from repopilot.providers.registry import get_adapter, key_is_optional

from .context import AppContext


class ModelDiscoveryError(RuntimeError):
    pass


def _settings_key(provider_id: str) -> str:
    return f"models_{provider_id}"


def cached_models(ctx: AppContext, provider_id: str) -> list[dict[str, Any]]:
    """Return the cached model list for a provider.

    An empty in-memory entry is treated as "not loaded yet" so a provider that
    was discovered in another screen (or before its key was saved) never keeps
    showing an empty list for the rest of the session.
    """

    if not provider_id:
        return []
    cached = ctx.models.get(provider_id)
    if cached:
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
    if models or cached is None:
        ctx.models[provider_id] = models
    return list(models)


def invalidate_models(ctx: AppContext, provider_id: str = "") -> None:
    """Drop the in-memory cache after a provider changes."""

    if not provider_id:
        ctx.models.clear()
        return
    ctx.models.pop(provider_id, None)


def store_models(ctx: AppContext, provider_id: str, models: list[dict[str, Any]]) -> None:
    ctx.models[provider_id] = list(models)
    ids = [
        {"id": str(item.get("id")), "name": str(item.get("name") or item.get("id"))}
        for item in models
        if item.get("id")
    ]
    ctx.db.set_settings({_settings_key(provider_id): json.dumps(ids)})


def provider_status(ctx: AppContext, provider: dict[str, Any] | None) -> str:
    """One honest status sentence fragment for any provider."""

    if not provider:
        return "no provider"
    if not provider.get("enabled"):
        return "disconnected"
    try:
        if (provider.get("config") or {}).get("key_optional") or key_is_optional(provider):
            return "connected"
        return "connected" if ctx.secrets.has_key(str(provider["id"])) else "key required"
    except Exception:
        return "key status unknown"


def provider_status_color(ctx: AppContext, provider: dict[str, Any] | None) -> str:
    from . import theme

    status = provider_status(ctx, provider)
    if status == "connected":
        return theme.SUCCESS
    if status == "key required":
        return theme.WARNING
    if status == "disconnected":
        return theme.FAINT
    return theme.MUTED


def provider_model_choices(
    ctx: AppContext, provider_id: str, *extra: str
) -> list[str]:
    """Ordered, de-duplicated model ids for one provider.

    Discovered models come first, then the provider's saved default and any
    caller-supplied value (a conversation override or a custom model). The
    custom value is always present so a refresh never drops it.
    """

    provider = ctx.db.get_provider(provider_id) if provider_id else None
    models: list[str] = []
    values = [
        *[str(item.get("id")) for item in cached_models(ctx, provider_id) if item.get("id")],
        str((provider.get("config") or {}).get("default_model") or "") if provider else "",
        *[str(value or "") for value in extra],
    ]
    for value in values:
        if value and value not in models:
            models.append(value)
    return models


def default_model_for(ctx: AppContext, provider_id: str) -> str:
    provider = ctx.db.get_provider(provider_id) if provider_id else None
    if not provider:
        return ""
    saved = str((provider.get("config") or {}).get("default_model") or "")
    if saved:
        return saved
    models = provider_model_choices(ctx, provider_id)
    return models[0] if models else ""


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
    # Allow discovery if enabled OR if we can authenticate (key present or optional)
    try:
        key = _api_key(ctx, provider)
    except ModelDiscoveryError:
        if not provider.get("enabled"):
            raise ModelDiscoveryError(
                f"Enable {provider['name']} first, then discover its models."
            )
        raise
    adapter = get_adapter(provider, key)
    try:
        models = await adapter.list_models()
    except ProviderError as exc:
        # Provide helpful messages based on the error code
        code = exc.code or ""
        msg = str(exc)
        if code == "network_error":
            msg = (
                f"No Ollama detected on your computer. "
                f"Make sure Ollama is installed and running at {provider.get('base_url', 'http://localhost:11434')}. "
                f"Install from https://ollama.com and restart RepoPilot."
            )
        elif code == "not_found":
            msg = (
                f"Ollama is running but no models were found. "
                f"Pull a model first with: `ollama pull <model_name>`"
            )
        elif code == "provider_down":
            msg = (
                f"Ollama appears to be down. "
                f"Make sure the Ollama service is running."
            )
        raise ModelDiscoveryError(msg) from exc
    payload = [model.as_dict() for model in models]
    store_models(ctx, provider_id, payload)
    config = dict(provider.get("config") or {})
    if payload and not str(config.get("default_model") or "").strip():
        config["default_model"] = str(payload[0].get("id") or "")
        ctx.db.update_provider(provider_id, {"config": config})
    return payload
