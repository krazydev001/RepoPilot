"""Google Gemini adapter."""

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


class GeminiAdapter(ProviderAdapter):
    kind = "google"

    def __init__(self, provider: dict[str, Any], api_key: str | None = None) -> None:
        super().__init__(provider, api_key)
        base = self.base_url.rstrip("/")
        if not base:
            raise ProviderError("Gemini base URL is required.", code="config")
        if base.endswith("/v1beta") or base.endswith("/v1"):
            self.api_root = base
        else:
            self.api_root = base + "/v1beta"

    def _timeout(self) -> httpx.Timeout:
        return httpx.Timeout(connect=15.0, read=300.0, write=60.0, pool=15.0)

    def _error_from_text(self, status_code: int, text: str) -> ProviderError:
        message = text.strip()
        try:
            payload = json.loads(text)
            error = payload.get("error") if isinstance(payload, dict) else None
            if isinstance(error, dict):
                message = str(error.get("message") or error.get("status") or message)
        except (ValueError, TypeError):
            pass
        message = message[:1200] or f"HTTP {status_code}"
        lowered = message.lower()
        if status_code == 400 and "api key" in lowered:
            return ProviderError(
                f"Invalid Gemini API key: {message}", code="invalid_key", status_code=400
            )
        if status_code in (401, 403):
            return ProviderError(
                f"Gemini authentication failed: {message}",
                code="invalid_key",
                status_code=status_code,
            )
        if status_code == 404:
            return ProviderError(
                f"Gemini model/endpoint not found: {message}",
                code="not_found",
                status_code=404,
            )
        if status_code == 429:
            return ProviderError(
                f"Gemini rate limit reached: {message}",
                code="rate_limit",
                status_code=429,
                retryable=True,
            )
        if status_code >= 500:
            return ProviderError(
                f"Gemini is unavailable: {message}",
                code="provider_down",
                status_code=status_code,
                retryable=True,
            )
        return ProviderError(message, code="api_error", status_code=status_code)

    def _model_id(self, model: str) -> str:
        return model[7:] if model.startswith("models/") else model

    async def list_models(self) -> list[ModelInfo]:
        if not self.api_key:
            raise ProviderError("A Gemini API key is required.", code="missing_key")
        async with httpx.AsyncClient(timeout=self._timeout()) as client:
            try:
                response = await client.get(
                    f"{self.api_root}/models", params={"key": self.api_key}
                )
            except httpx.HTTPError as exc:
                raise ProviderError(
                    f"Could not reach Gemini: {exc}", code="network_error"
                ) from exc
            if response.status_code >= 400:
                raise self._error_from_text(response.status_code, response.text)
            payload = response.json()
        models: list[ModelInfo] = []
        for item in payload.get("models") or []:
            if not isinstance(item, dict):
                continue
            methods = item.get("supportedGenerationMethods") or []
            if methods and "generateContent" not in methods:
                continue
            model_id = self._model_id(str(item.get("name") or ""))
            if not model_id:
                continue
            models.append(
                ModelInfo(
                    id=model_id,
                    name=str(item.get("displayName") or model_id),
                    provider_id=self.provider_id,
                    capabilities=infer_capabilities(model_id),
                    context_length=item.get("inputTokenLimit")
                    if isinstance(item.get("inputTokenLimit"), int)
                    else None,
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
        if not self.api_key:
            raise ProviderError("A Gemini API key is required.", code="missing_key")
        body = {
            "contents": [{"role": "user", "parts": [{"text": "Reply with OK."}]}],
            "generationConfig": {"maxOutputTokens": 2},
        }
        async with httpx.AsyncClient(timeout=self._timeout()) as client:
            try:
                response = await client.post(
                    f"{self.api_root}/models/{self._model_id(model)}:generateContent",
                    params={"key": self.api_key},
                    json=body,
                )
            except httpx.HTTPError as exc:
                raise ProviderError(
                    f"Could not reach Gemini: {exc}", code="network_error"
                ) from exc
            if response.status_code >= 400:
                raise self._error_from_text(response.status_code, response.text)
        return {
            "ok": True,
            "message": f"Connected. Model {model} accepted the request.",
            "latency_ms": int((time.perf_counter() - started) * 1000),
            "models": [model],
        }

    @staticmethod
    def _contents(messages: list[dict[str, str]]) -> list[dict[str, Any]]:
        contents: list[dict[str, Any]] = []
        for message in messages:
            role = "model" if message.get("role") == "assistant" else "user"
            text = str(message.get("content") or "")
            if contents and contents[-1]["role"] == role:
                contents[-1]["parts"].append({"text": text})
            else:
                contents.append({"role": role, "parts": [{"text": text}]})
        return contents

    async def stream_chat(
        self,
        model: str,
        messages: list[dict[str, str]],
        system: str = "",
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> AsyncIterator[StreamChunk]:
        if not self.api_key:
            raise ProviderError("A Gemini API key is required.", code="missing_key")
        if not model:
            raise ProviderError("No model is selected for this provider.", code="config")
        body: dict[str, Any] = {"contents": self._contents(messages)}
        if system:
            body["systemInstruction"] = {"parts": [{"text": system}]}
        generation: dict[str, Any] = {}
        if temperature is not None:
            generation["temperature"] = temperature
        if max_tokens:
            generation["maxOutputTokens"] = max_tokens
        if generation:
            body["generationConfig"] = generation
        usage = Usage()
        finish: str | None = None
        async with httpx.AsyncClient(timeout=self._timeout()) as client:
            try:
                async with client.stream(
                    "POST",
                    f"{self.api_root}/models/{self._model_id(model)}:streamGenerateContent",
                    params={"alt": "sse", "key": self.api_key},
                    json=body,
                ) as response:
                    if response.status_code >= 400:
                        text = (await response.aread()).decode("utf-8", errors="replace")
                        raise self._error_from_text(response.status_code, text)
                    async for line in response.aiter_lines():
                        if not line or line.startswith(":"):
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
                        candidates = payload.get("candidates") or []
                        if candidates and isinstance(candidates[0], dict):
                            candidate = candidates[0]
                            content = candidate.get("content") or {}
                            for part in content.get("parts") or []:
                                if isinstance(part, dict) and part.get("text"):
                                    yield StreamChunk("delta", text=str(part["text"]))
                            if candidate.get("finishReason"):
                                finish = str(candidate["finishReason"])
                        metadata = payload.get("usageMetadata") or {}
                        if metadata:
                            usage.prompt_tokens = int(
                                metadata.get("promptTokenCount") or usage.prompt_tokens
                            )
                            usage.completion_tokens = int(
                                metadata.get("candidatesTokenCount")
                                or usage.completion_tokens
                            )
                            usage.total_tokens = int(
                                metadata.get("totalTokenCount")
                                or usage.prompt_tokens + usage.completion_tokens
                            )
            except httpx.HTTPError as exc:
                raise ProviderError(
                    f"Network error while calling Gemini: {exc}",
                    code="network_error",
                    retryable=True,
                ) from exc
        if usage.total_tokens:
            yield StreamChunk("usage", usage=usage)
        yield StreamChunk("done", finish_reason=finish)
