"""Ollama native adapter for local models."""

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


class OllamaAdapter(ProviderAdapter):
    kind = "ollama"

    def __init__(self, provider: dict[str, Any], api_key: str | None = None) -> None:
        super().__init__(provider, api_key)
        base = self.base_url.rstrip("/")
        if not base:
            raise ProviderError("Ollama base URL is required.", code="config")
        for suffix in ("/api", "/v1"):
            if base.endswith(suffix):
                base = base[: -len(suffix)].rstrip("/")
        self.root = base

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        return headers

    def _timeout(self) -> httpx.Timeout:
        return httpx.Timeout(connect=5.0, read=600.0, write=60.0, pool=5.0)

    def _error_from_text(self, status_code: int, text: str) -> ProviderError:
        message = text.strip()[:1200] or f"HTTP {status_code}"
        if status_code == 404:
            return ProviderError(
                "Ollama is running but the model was not found. Pull it with `ollama pull <model>`.",
                code="not_found",
                status_code=404,
            )
        if status_code >= 500:
            return ProviderError(
                f"Ollama returned an error: {message}",
                code="provider_down",
                status_code=status_code,
                retryable=True,
            )
        return ProviderError(message, code="api_error", status_code=status_code)

    async def list_models(self) -> list[ModelInfo]:
        async with httpx.AsyncClient(timeout=self._timeout()) as client:
            try:
                response = await client.get(f"{self.root}/api/tags", headers=self._headers())
            except httpx.HTTPError as exc:
                raise ProviderError(
                    f"No Ollama detected on your computer (could not reach {self.root}). "
                    "Install and start Ollama from https://ollama.com, then discover models again. "
                    f"Details: {exc}",
                    code="network_error",
                ) from exc
            if response.status_code >= 400:
                raise self._error_from_text(response.status_code, response.text)
            payload = response.json()
        models: list[ModelInfo] = []
        for item in payload.get("models") or []:
            if not isinstance(item, dict):
                continue
            model_id = str(item.get("name") or item.get("model") or "").strip()
            if not model_id:
                continue
            models.append(
                ModelInfo(
                    id=model_id,
                    name=model_id,
                    provider_id=self.provider_id,
                    capabilities=infer_capabilities(model_id),
                    raw=item,
                )
            )
        models.sort(key=lambda model: model.id.lower())
        return models

    async def test_connection(self, model: str | None = None) -> dict[str, Any]:
        started = time.perf_counter()
        if not model:
            models = await self.list_models()
            return {
                "ok": True,
                "message": f"Connected. {len(models)} local models available.",
                "latency_ms": int((time.perf_counter() - started) * 1000),
                "models": [m.id for m in models[:8]],
            }
        body = {
            "model": model,
            "messages": [{"role": "user", "content": "Reply with OK."}],
            "stream": False,
            "options": {"num_predict": 2},
        }
        async with httpx.AsyncClient(timeout=self._timeout()) as client:
            try:
                response = await client.post(
                    f"{self.root}/api/chat", headers=self._headers(), json=body
                )
            except httpx.HTTPError as exc:
                raise ProviderError(
                    f"No Ollama detected on your computer (could not reach {self.root}). "
                    "Install and start Ollama from https://ollama.com, then try again. "
                    f"Details: {exc}",
                    code="network_error",
                ) from exc
            if response.status_code >= 400:
                raise self._error_from_text(response.status_code, response.text)
        return {
            "ok": True,
            "message": f"Connected. Local model {model} accepted the request.",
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
        payload_messages: list[dict[str, str]] = []
        if system:
            payload_messages.append({"role": "system", "content": system})
        payload_messages.extend(messages)
        options: dict[str, Any] = {}
        if temperature is not None:
            options["temperature"] = temperature
        if max_tokens:
            options["num_predict"] = max_tokens
        body = {
            "model": model,
            "messages": payload_messages,
            "stream": True,
            "options": options,
        }
        usage = Usage()
        async with httpx.AsyncClient(timeout=self._timeout()) as client:
            try:
                async with client.stream(
                    "POST", f"{self.root}/api/chat", headers=self._headers(), json=body
                ) as response:
                    if response.status_code >= 400:
                        text = (await response.aread()).decode("utf-8", errors="replace")
                        raise self._error_from_text(response.status_code, text)
                    async for line in response.aiter_lines():
                        if not line.strip():
                            continue
                        try:
                            payload = json.loads(line)
                        except ValueError:
                            continue
                        if not isinstance(payload, dict):
                            continue
                        if payload.get("error"):
                            raise ProviderError(str(payload["error"]), code="stream_error")
                        message = payload.get("message") or {}
                        if message.get("content"):
                            yield StreamChunk("delta", text=str(message["content"]))
                        if payload.get("done"):
                            usage.prompt_tokens = int(
                                payload.get("prompt_eval_count") or usage.prompt_tokens
                            )
                            usage.completion_tokens = int(
                                payload.get("eval_count") or usage.completion_tokens
                            )
                            usage.total_tokens = usage.prompt_tokens + usage.completion_tokens
                            break
            except httpx.HTTPError as exc:
                raise ProviderError(
                    f"Network error while calling Ollama: {exc}",
                    code="network_error",
                    retryable=True,
                ) from exc
        if usage.total_tokens:
            yield StreamChunk("usage", usage=usage)
        yield StreamChunk("done")
