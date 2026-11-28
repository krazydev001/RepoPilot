"""Anthropic Messages API adapter."""

from __future__ import annotations

import json
import time
from typing import Any, AsyncIterator

import httpx

from .base import (
    ModelInfo,
    ProviderAdapter,
    ProviderError,
    StreamChunk,
    Usage,
    infer_capabilities,
)


class AnthropicAdapter(ProviderAdapter):
    kind = "anthropic"

    def __init__(self, provider: dict[str, Any], api_key: str | None = None) -> None:
        super().__init__(provider, api_key)
        base = self.base_url.rstrip("/")
        if not base:
            raise ProviderError("Anthropic base URL is required.", code="config")
        self.root = base[:-3] if base.endswith("/v1") else base
        self.models_url = f"{self.root}/v1/models"
        self.messages_url = f"{self.root}/v1/messages"

    def _headers(self) -> dict[str, str]:
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json",
            "anthropic-version": "2023-06-01",
        }
        if self.api_key:
            headers["x-api-key"] = self.api_key
        return headers

    def _timeout(self) -> httpx.Timeout:
        return httpx.Timeout(connect=15.0, read=300.0, write=60.0, pool=15.0)

    def _error_from_text(self, status_code: int, text: str) -> ProviderError:
        message = text.strip()
        try:
            payload = json.loads(text)
            error = payload.get("error") if isinstance(payload, dict) else None
            if isinstance(error, dict):
                message = str(error.get("message") or error.get("type") or message)
            elif isinstance(error, str):
                message = error
        except (ValueError, TypeError):
            pass
        message = message[:1200] or f"HTTP {status_code}"
        if status_code == 401:
            return ProviderError(
                f"Invalid Anthropic API key: {message}", code="invalid_key", status_code=401
            )
        if status_code == 403:
            return ProviderError(
                f"Anthropic denied access: {message}", code="forbidden", status_code=403
            )
        if status_code == 404:
            return ProviderError(
                f"Anthropic model/endpoint not found: {message}",
                code="not_found",
                status_code=404,
            )
        if status_code == 429:
            return ProviderError(
                f"Anthropic rate limit reached: {message}",
                code="rate_limit",
                status_code=429,
                retryable=True,
            )
        if status_code >= 500:
            return ProviderError(
                f"Anthropic is unavailable: {message}",
                code="provider_down",
                status_code=status_code,
                retryable=True,
            )
        return ProviderError(message, code="api_error", status_code=status_code)

    async def list_models(self) -> list[ModelInfo]:
        models: list[ModelInfo] = []
        after: str | None = None
        async with httpx.AsyncClient(timeout=self._timeout()) as client:
            for _ in range(10):
                params: dict[str, Any] = {"limit": 1000}
                if after:
                    params["after_id"] = after
                try:
                    response = await client.get(
                        self.models_url, headers=self._headers(), params=params
                    )
                except httpx.HTTPError as exc:
                    raise ProviderError(
                        f"Could not reach Anthropic: {exc}", code="network_error"
                    ) from exc
                if response.status_code >= 400:
                    raise self._error_from_text(response.status_code, response.text)
                payload = response.json()
                for item in payload.get("data") or []:
                    if not isinstance(item, dict):
                        continue
                    model_id = str(item.get("id") or "").strip()
                    if not model_id:
                        continue
                    models.append(
                        ModelInfo(
                            id=model_id,
                            name=str(item.get("display_name") or model_id),
                            provider_id=self.provider_id,
                            capabilities=infer_capabilities(model_id),
                            context_length=item.get("context_window")
                            if isinstance(item.get("context_window"), int)
                            else None,
                            raw=item,
                        )
                    )
                if not payload.get("has_more"):
                    break
                after = payload.get("last_id")
                if not after:
                    break
        models.sort(key=lambda model: model.id.lower())
        return models

    async def test_connection(self, model: str | None = None) -> dict[str, Any]:
        started = time.perf_counter()
        if not model:
            models = await self.list_models()
            return {
                "ok": True,
                "message": f"Connected. {len(models)} models listed.",
                "latency_ms": int((time.perf_counter() - started) * 1000),
                "models": [m.id for m in models[:8]],
            }
        body = {
            "model": model,
            "max_tokens": 2,
            "messages": [{"role": "user", "content": "Reply with OK."}],
        }
        async with httpx.AsyncClient(timeout=self._timeout()) as client:
            try:
                response = await client.post(
                    self.messages_url, headers=self._headers(), json=body
                )
            except httpx.HTTPError as exc:
                raise ProviderError(
                    f"Could not reach Anthropic: {exc}", code="network_error"
                ) from exc
            if response.status_code >= 400:
                raise self._error_from_text(response.status_code, response.text)
        return {
            "ok": True,
            "message": f"Connected. Model {model} accepted the request.",
            "latency_ms": int((time.perf_counter() - started) * 1000),
            "models": [model],
        }

    async def stream_chat(
        self,
        model: str,
        messages: list[dict[str, str]],
        system: str = "",
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> AsyncIterator[StreamChunk]:
        if not model:
            raise ProviderError("No model is selected for this provider.", code="config")
        body: dict[str, Any] = {
            "model": model,
            "max_tokens": max_tokens or 4096,
            "messages": messages,
            "stream": True,
        }
        if system:
            body["system"] = system
        if temperature is not None:
            body["temperature"] = temperature
        usage = Usage()
        finish: str | None = None
        async with httpx.AsyncClient(timeout=self._timeout()) as client:
            try:
                async with client.stream(
                    "POST", self.messages_url, headers=self._headers(), json=body
                ) as response:
                    if response.status_code >= 400:
                        text = (await response.aread()).decode("utf-8", errors="replace")
                        raise self._error_from_text(response.status_code, text)
                    async for line in response.aiter_lines():
                        if not line:
                            continue
                        if line.startswith(":"):
                            continue
                        if not line.startswith("data:"):
                            continue
                        data = line[5:].strip()
                        if not data or data == "[DONE]":
                            continue
                        try:
                            payload = json.loads(data)
                        except ValueError:
                            continue
                        if not isinstance(payload, dict):
                            continue
                        event_type = payload.get("type")
                        if event_type == "error":
                            error = payload.get("error") or {}
                            raise ProviderError(
                                str(error.get("message") or "Anthropic stream error"),
                                code="stream_error",
                            )
                        if event_type == "message_start":
                            message = payload.get("message") or {}
                            start_usage = message.get("usage") or {}
                            usage.prompt_tokens = int(start_usage.get("input_tokens") or 0)
                        elif event_type == "content_block_delta":
                            delta = payload.get("delta") or {}
                            if delta.get("type") == "text_delta" and delta.get("text"):
                                yield StreamChunk("delta", text=str(delta["text"]))
                        elif event_type == "message_delta":
                            delta = payload.get("delta") or {}
                            if delta.get("stop_reason"):
                                finish = str(delta["stop_reason"])
                            delta_usage = payload.get("usage") or {}
                            if delta_usage.get("output_tokens") is not None:
                                usage.completion_tokens = int(delta_usage["output_tokens"])
                        elif event_type == "message_stop":
                            break
            except httpx.HTTPError as exc:
                raise ProviderError(
                    f"Network error while calling Anthropic: {exc}",
                    code="network_error",
                    retryable=True,
                ) from exc
        usage.total_tokens = usage.prompt_tokens + usage.completion_tokens
        if usage.total_tokens:
            yield StreamChunk("usage", usage=usage)
        yield StreamChunk("done", finish_reason=finish)
