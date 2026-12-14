from __future__ import annotations

import json
from collections.abc import AsyncIterator
from typing import Any

import httpx

from ...models import ProviderConfig
from .base import ChatResult, ModelInfo, ProviderAdapter, ProviderError, ToolCall


class GeminiAdapter(ProviderAdapter):
    kind = "gemini"

    def __init__(self, provider: ProviderConfig, timeout: float = 120.0) -> None:
        super().__init__(provider, timeout)
        self._base = self.base_url.rstrip("/")
        if self._base.endswith("/v1beta"):
            self._base = self._base[: -len("/v1beta")]
        self._base += "/v1beta"

    def _params(self) -> dict[str, str]:
        return {"key": self.api_key} if self.api_key else {}

    async def test_connection(self) -> dict[str, Any]:
        if not self.api_key:
            return {"ok": False, "error": "Gemini API key is not configured"}
        return await super().test_connection()

    @property
    def health_url(self) -> str:
        return f"{self._base}/models"

    async def list_models(self) -> list[ModelInfo]:
        if self.api_key is None and not self.provider.is_local:
            raise ProviderError(
                "Missing API key: add Gemini credentials in Settings "
                "before discovering its models."
            )
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            response = await client.get(f"{self._base}/models", params=self._params())
            response.raise_for_status()
            data = response.json()
        models = []
        for item in data.get("models", []):
            name = item.get("name", "").removeprefix("models/")
            if not name or "generateContent" not in item.get("supportedGenerationMethods", []):
                continue
            models.append(
                ModelInfo(
                    name=name,
                    display_name=item.get("displayName") or name,
                    family="gemini",
                    context_length=item.get("inputTokenLimit"),
                    capabilities={
                        "tools": True,
                        "vision": "vision" in name.lower() or "gemini" in name.lower(),
                        "reasoning": "thinking" in name.lower(),
                        "source": "provider",
                    },
                    metadata=item,
                )
            )
        return models

    def _contents(self, messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
        # Map tool_call_id -> function name from earlier assistant calls so
        # tool results can be sent as proper functionResponse parts.
        call_names: dict[str, str] = {}
        for message in messages:
            for call in message.get("tool_calls") or []:
                if isinstance(call, dict) and call.get("id") and call.get("name"):
                    call_names[str(call["id"])] = str(call["name"])
        contents: list[dict[str, Any]] = []
        for message in messages:
            role = "model" if message.get("role") == "assistant" else "user"
            text = message.get("content") or ""
            parts: list[dict[str, Any]] = []
            if message.get("role") == "tool":
                name = message.get("name") or call_names.get(
                    str(message.get("tool_call_id") or "")
                )
                if name:
                    parts.append(
                        {"functionResponse": {"name": name, "response": {"result": text}}}
                    )
                elif text:
                    parts.append({"text": f"Tool result: {text}"})
            else:
                if text:
                    parts.append({"text": text})
                for call in message.get("tool_calls") or []:
                    if isinstance(call, dict) and call.get("name"):
                        parts.append(
                            {
                                "functionCall": {
                                    "name": call["name"],
                                    "args": call.get("arguments") or {},
                                }
                            }
                        )
            for image in message.get("images") or []:
                parts.append(
                    {"inline_data": {"mime_type": "image/png", "data": image}}
                )
            if not parts:
                continue
            # Gemini expects alternating user/model turns; merge consecutive
            # same-role contents (e.g. system + first user message).
            if contents and contents[-1]["role"] == role:
                contents[-1]["parts"].extend(parts)
            else:
                contents.append({"role": role, "parts": parts})
        return contents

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
            "contents": self._contents(messages),
            "generationConfig": {"temperature": temperature, "maxOutputTokens": max_tokens},
        }
        if tools:
            payload["tools"] = [
                {
                    "functionDeclarations": [
                        {
                            "name": tool["function"]["name"],
                            "description": tool["function"].get("description", ""),
                            "parameters": tool["function"].get("parameters", {"type": "object"}),
                        }
                        for tool in tools
                    ]
                }
            ]
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            response = await client.post(
                f"{self._base}/models/{model}:generateContent",
                params=self._params(),
                json=payload,
            )
            if response.status_code >= 400:
                raise RuntimeError(f"Gemini error {response.status_code}: {response.text[:500]}")
            data = response.json()
        candidates = data.get("candidates") or [{}]
        parts = candidates[0].get("content", {}).get("parts", [])
        content = "".join(part.get("text", "") for part in parts if part.get("text"))
        calls = []
        for index, part in enumerate(parts):
            call = part.get("functionCall")
            if call:
                calls.append(
                    ToolCall(
                        id=f"call_{index}",
                        name=call.get("name", ""),
                        arguments=call.get("args") or {},
                    )
                )
        usage = data.get("usageMetadata") or {}
        return ChatResult(
            content=content,
            tool_calls=calls,
            usage={
                "prompt_tokens": usage.get("promptTokenCount", 0),
                "completion_tokens": usage.get("candidatesTokenCount", 0),
            },
            finish_reason=candidates[0].get("finishReason"),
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
            "contents": self._contents(messages),
            "generationConfig": {"temperature": temperature, "maxOutputTokens": max_tokens},
        }
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            async with client.stream(
                "POST",
                f"{self._base}/models/{model}:streamGenerateContent",
                params={**self._params(), "alt": "sse"},
                json=payload,
            ) as response:
                response.raise_for_status()
                async for line in response.aiter_lines():
                    if not line.startswith("data: "):
                        continue
                    try:
                        event = json.loads(line[6:])
                    except json.JSONDecodeError:
                        continue
                    parts = (event.get("candidates") or [{}])[0].get("content", {}).get("parts", [])
                    text = "".join(part.get("text", "") for part in parts if part.get("text"))
                    if text:
                        yield text
