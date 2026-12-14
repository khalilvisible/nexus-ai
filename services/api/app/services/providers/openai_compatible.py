from __future__ import annotations

import json
from collections.abc import AsyncIterator
from typing import Any

import httpx

from ...models import ProviderConfig
from .base import (
    ChatResult,
    ModelInfo,
    ProviderAdapter,
    ProviderError,
    ToolCall,
    parse_tool_arguments,
)


class OpenAICompatibleAdapter(ProviderAdapter):
    kind = "openai_compatible"

    def __init__(self, provider: ProviderConfig, timeout: float = 120.0) -> None:
        super().__init__(provider, timeout)
        base = self.base_url
        self._base = base if base.endswith("/v1") else f"{base}/v1"

    def headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        return headers

    @staticmethod
    def _messages(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
        normalized = []
        for message in messages:
            item = dict(message)
            images = item.pop("images", None)
            if images:
                text = item.get("content")
                if not isinstance(text, str):
                    text = json.dumps(text)
                parts = [{"type": "text", "text": text}]
                for image in images:
                    parts.append(
                        {
                            "type": "image_url",
                            "image_url": {"url": f"data:image/png;base64,{image}"},
                        }
                    )
                item["content"] = parts
            if item.get("tool_calls"):
                item["tool_calls"] = [
                    {
                        "id": call.get("id"),
                        "type": "function",
                        "function": {
                            "name": call.get("name"),
                            "arguments": json.dumps(call.get("arguments") or {}),
                        },
                    }
                    for call in item["tool_calls"]
                ]
            normalized.append(item)
        return normalized

    @property
    def health_url(self) -> str:
        return f"{self._base}/models"

    async def list_models(self) -> list[ModelInfo]:
        if self.api_key is None and not self.provider.is_local:
            raise ProviderError(
                "Missing API key: add credentials for this provider in Settings "
                "before discovering its models."
            )
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            response = await client.get(f"{self._base}/models", headers=self.headers())
            response.raise_for_status()
            data = response.json()
        models = []
        for item in data.get("data", []):
            name = item.get("id")
            if not name:
                continue
            models.append(
                ModelInfo(
                    name=name,
                    display_name=item.get("display_name") or name,
                    family=item.get("owned_by") or "unknown",
                    context_length=item.get("context_length") or item.get("context_window"),
                    capabilities={
                        "tools": item.get("capabilities", {}).get("tools", True),
                        "vision": item.get("capabilities", {}).get("vision", False),
                        "reasoning": "reasoning" in name.lower(),
                        "source": "provider",
                    },
                    metadata=item,
                )
            )
        return models

    async def chat(
        self,
        messages: list[dict[str, Any]],
        model: str,
        *,
        tools: list[dict[str, Any]] | None = None,
        temperature: float = 0.2,
        max_tokens: int = 2048,
    ) -> ChatResult:
        payload: dict[str, Any] = {
            "model": model,
            "messages": self._messages(messages),
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": False,
        }
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = "auto"
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            response = await client.post(
                f"{self._base}/chat/completions", json=payload, headers=self.headers()
            )
            if response.status_code >= 400:
                raise RuntimeError(f"Provider error {response.status_code}: {response.text[:500]}")
            data = response.json()
        choice = (data.get("choices") or [{}])[0]
        message = choice.get("message") or {}
        calls = [
            ToolCall(
                id=call.get("id", f"call_{index}"),
                name=call.get("function", {}).get("name", ""),
                arguments=parse_tool_arguments(call.get("function", {}).get("arguments")),
            )
            for index, call in enumerate(message.get("tool_calls") or [])
        ]
        return ChatResult(
            content=message.get("content") or "",
            tool_calls=calls,
            usage=data.get("usage") or {},
            finish_reason=choice.get("finish_reason"),
            raw=data,
        )

    async def stream_chat(
        self,
        messages: list[dict[str, Any]],
        model: str,
        *,
        temperature: float = 0.2,
        max_tokens: int = 2048,
    ) -> AsyncIterator[str]:
        payload = {
            "model": model,
            "messages": self._messages(messages),
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": True,
        }
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            async with client.stream(
                "POST",
                f"{self._base}/chat/completions",
                json=payload,
                headers=self.headers(),
            ) as response:
                response.raise_for_status()
                async for line in response.aiter_lines():
                    if not line.startswith("data: "):
                        continue
                    raw = line[6:].strip()
                    if raw == "[DONE]":
                        break
                    try:
                        event = json.loads(raw)
                    except json.JSONDecodeError:
                        continue
                    delta = (event.get("choices") or [{}])[0].get("delta", {})
                    if delta.get("content"):
                        yield delta["content"]
