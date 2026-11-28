"""OpenAI-compatible adapter.

Covers OpenAI itself plus DeepSeek, OpenRouter, NVIDIA NIM, Groq, Mistral, xAI
and user-supplied compatible endpoints. The adapter uses streaming chat
completions and falls back to a non-streaming call when an endpoint refuses
streaming.
"""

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


def normalize_openai_base(base_url: str, kind: str) -> str:
    base = (base_url or "").strip().rstrip("/")
    if not base:
        raise ProviderError("A base URL is required for this provider.", code="config")
    for suffix in ("/chat/completions", "/models"):
        if base.endswith(suffix):
            base = base[: -len(suffix)].rstrip("/")
    if kind != "custom" and not base.endswith("/v1"):
        base += "/v1"
    return base


class OpenAICompatibleAdapter(ProviderAdapter):
    kind = "openai"

    def __init__(self, provider: dict[str, Any], api_key: str | None = None) -> None:
        super().__init__(provider, api_key)
        self.kind = str(provider.get("kind") or "openai")
        self.base_url = normalize_openai_base(self.base_url, self.kind)
        self.chat_url = f"{self.base_url}/chat/completions"
        self.models_url = f"{self.base_url}/models"

    def _headers(self, accept: str = "application/json") -> dict[str, str]:
        headers = {"Content-Type": "application/json", "Accept": accept}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        if self.kind == "openrouter":
            headers["HTTP-Referer"] = "http://localhost:8765"
            headers["X-Title"] = "RepoPilot"
        return headers

    def _timeout(self) -> httpx.Timeout:
        return httpx.Timeout(connect=15.0, read=300.0, write=60.0, pool=15.0)

    def _error_from_text(self, status_code: int, text: str) -> ProviderError:
        message = text.strip()
        try:
            payload = json.loads(text)
            error = payload.get("error") if isinstance(payload, dict) else None
            if isinstance(error, dict):
                message = str(error.get("message") or error.get("code") or message)
            elif isinstance(error, str):
                message = error
            elif isinstance(payload, dict) and payload.get("message"):
                message = str(payload["message"])
        except (ValueError, TypeError):
            pass
        message = message[:1200] or f"HTTP {status_code}"
        if status_code == 401:
            return ProviderError(
                f"Invalid API key or authentication failed: {message}",
                code="invalid_key",
                status_code=status_code,
            )
        if status_code == 402:
            return ProviderError(
                f"Insufficient credits or billing issue: {message}",
                code="insufficient_credits",
                status_code=status_code,
            )
        if status_code == 403:
            return ProviderError(
                f"Access denied for this key/model: {message}",
                code="forbidden",
                status_code=status_code,
            )
        if status_code == 404:
            return ProviderError(
                f"Model or endpoint not found: {message}",
                code="not_found",
                status_code=status_code,
            )
        if status_code == 429:
            return ProviderError(
                f"Rate limit reached: {message}",
                code="rate_limit",
                status_code=status_code,
                retryable=True,
            )
        if status_code >= 500:
            return ProviderError(
                f"Provider is unavailable right now: {message}",
                code="provider_down",
                status_code=status_code,
                retryable=True,
            )
        return ProviderError(message, code="api_error", status_code=status_code)

    async def list_models(self) -> list[ModelInfo]:
        async with httpx.AsyncClient(timeout=self._timeout()) as client:
            try:
                response = await client.get(self.models_url, headers=self._headers())
            except httpx.HTTPError as exc:
                raise ProviderError(
                    f"Could not reach {self.base_url}: {exc}", code="network_error"
                ) from exc
            if response.status_code >= 400:
                raise self._error_from_text(response.status_code, response.text)
            try:
                payload = response.json()
            except ValueError as exc:
                raise ProviderError(
                    "The models endpoint did not return JSON.", code="bad_response"
                ) from exc
        items = payload.get("data") if isinstance(payload, dict) else payload
        if not isinstance(items, list):
            items = []
        models: list[ModelInfo] = []
        for item in items:
            if not isinstance(item, dict):
                continue
            model_id = str(item.get("id") or item.get("name") or "").strip()
            if not model_id:
                continue
            name = str(item.get("name") or item.get("display_name") or model_id)
            context_length = (
                item.get("context_length")
                or item.get("context_window")
                or item.get("max_context_length")
            )
            capabilities = infer_capabilities(model_id)
            architecture = item.get("architecture")
            if isinstance(architecture, dict):
                modalities = architecture.get("input_modalities") or []
                if "image" in modalities and "vision" not in capabilities:
                    capabilities.append("vision")
            models.append(
                ModelInfo(
                    id=model_id,
                    name=name,
                    provider_id=self.provider_id,
                    capabilities=capabilities,
                    context_length=int(context_length) if isinstance(context_length, (int, float)) else None,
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
                "message": f"Connected. {len(models)} models listed.",
                "latency_ms": int((time.perf_counter() - started) * 1000),
                "models": [m.id for m in models[:8]],
            }
        body = {
            "model": model,
            "messages": [{"role": "user", "content": "Reply with OK."}],
            "max_tokens": 2,
            "stream": False,
        }
        async with httpx.AsyncClient(timeout=self._timeout()) as client:
            try:
                response = await client.post(
                    self.chat_url, headers=self._headers(), json=body
                )
            except httpx.HTTPError as exc:
                raise ProviderError(
                    f"Could not reach {self.base_url}: {exc}", code="network_error"
                ) from exc
            if response.status_code >= 400:
                raise self._error_from_text(response.status_code, response.text)
        return {
            "ok": True,
            "message": f"Connected. Model {model} accepted the request.",
            "latency_ms": int((time.perf_counter() - started) * 1000),
            "models": [model],
        }

    def _body(
        self,
        model: str,
        messages: list[dict[str, str]],
        system: str,
        temperature: float | None,
        max_tokens: int | None,
        stream: bool,
    ) -> dict[str, Any]:
        payload_messages: list[dict[str, str]] = []
        if system:
            payload_messages.append({"role": "system", "content": system})
        payload_messages.extend(messages)
        body: dict[str, Any] = {
            "model": model,
            "messages": payload_messages,
            "stream": stream,
        }
        if temperature is not None:
            body["temperature"] = temperature
        if max_tokens:
            body["max_tokens"] = max_tokens
        return body

    @staticmethod
    def _usage(payload: dict[str, Any]) -> Usage | None:
        usage = payload.get("usage")
        if not isinstance(usage, dict):
            return None
        prompt = int(usage.get("prompt_tokens") or usage.get("input_tokens") or 0)
        completion = int(
            usage.get("completion_tokens") or usage.get("output_tokens") or 0
        )
        total = int(usage.get("total_tokens") or prompt + completion)
        if not (prompt or completion or total):
            return None
        return Usage(prompt, completion, total)

    async def _non_stream(
        self,
        body: dict[str, Any],
    ) -> AsyncIterator[StreamChunk]:
        async with httpx.AsyncClient(timeout=self._timeout()) as client:
            response = await client.post(
                self.chat_url, headers=self._headers(), json=body
            )
            if response.status_code >= 400:
                raise self._error_from_text(response.status_code, response.text)
            try:
                payload = response.json()
            except ValueError as exc:
                raise ProviderError(
                    "The provider returned a non-JSON response.", code="bad_response"
                ) from exc
        choices = payload.get("choices") or []
        content = ""
        finish = None
        if choices and isinstance(choices[0], dict):
            message = choices[0].get("message") or {}
            content = str(message.get("content") or "")
            finish = choices[0].get("finish_reason")
        if content:
            yield StreamChunk("delta", text=content)
        usage = self._usage(payload)
        if usage:
            yield StreamChunk("usage", usage=usage)
        yield StreamChunk("done", finish_reason=finish)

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
        body = self._body(model, messages, system, temperature, max_tokens, True)
        for attempt in range(3):
            try:
                async with httpx.AsyncClient(timeout=self._timeout()) as client:
                    async with client.stream(
                        "POST",
                        self.chat_url,
                        headers=self._headers("text/event-stream"),
                        json=body,
                    ) as response:
                        if response.status_code >= 400:
                            text = (await response.aread()).decode(
                                "utf-8", errors="replace"
                            )
                            lowered = text.lower()
                            if attempt < 2 and "temperature" in lowered and "temperature" in body:
                                body.pop("temperature", None)
                                continue
                            if attempt < 2 and "max_tokens" in lowered and "max_tokens" in body:
                                body["max_completion_tokens"] = body.pop("max_tokens")
                                continue
                            if attempt < 2 and "stream" in lowered and body.get("stream"):
                                body["stream"] = False
                                async for chunk in self._non_stream(body):
                                    yield chunk
                                return
                            raise self._error_from_text(response.status_code, text)
                        usage: Usage | None = None
                        finish: str | None = None
                        async for line in response.aiter_lines():
                            if not line:
                                continue
                            if line.startswith(":"):
                                continue
                            data = line[5:].strip() if line.startswith("data:") else line.strip()
                            if data == "[DONE]":
                                break
                            if not data:
                                continue
                            try:
                                payload = json.loads(data)
                            except ValueError:
                                continue
                            if not isinstance(payload, dict):
                                continue
                            choices = payload.get("choices") or []
                            if choices and isinstance(choices[0], dict):
                                choice = choices[0]
                                delta = choice.get("delta") or {}
                                text = delta.get("content")
                                if isinstance(text, list):
                                    text = "".join(
                                        part.get("text", "")
                                        for part in text
                                        if isinstance(part, dict)
                                    )
                                if text:
                                    yield StreamChunk("delta", text=str(text))
                                if choice.get("finish_reason"):
                                    finish = str(choice["finish_reason"])
                            parsed_usage = self._usage(payload)
                            if parsed_usage:
                                usage = parsed_usage
                        if usage:
                            yield StreamChunk("usage", usage=usage)
                        yield StreamChunk("done", finish_reason=finish)
                        return
            except httpx.HTTPError as exc:
                if attempt < 2:
                    continue
                raise ProviderError(
                    f"Network error while calling {self.base_url}: {exc}",
                    code="network_error",
                    retryable=True,
                ) from exc
