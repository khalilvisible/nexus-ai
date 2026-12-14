from __future__ import annotations

import json
from collections.abc import AsyncIterator
from typing import Any

import httpx

from ...models import ProviderConfig
from .base import ChatResult, ModelInfo, ProviderAdapter, ToolCall, parse_tool_arguments


class OllamaAdapter(ProviderAdapter):
    kind = "ollama"

    def __init__(self, provider: ProviderConfig, timeout: float = 120.0) -> None:
        super().__init__(provider, timeout)
        if self.base_url.endswith("/v1"):
            self._base = self.base_url[:-3]
        else:
            self._base = self.base_url

    @property
    def health_url(self) -> str:
        return f"{self._base}/api/version"

    @staticmethod
    def _messages(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
        normalized = []
        for message in messages:
            item = dict(message)
            if item.get("tool_calls"):
                item["tool_calls"] = [
                    {
                        "function": {
                            "name": call.get("name"),
                            "arguments": call.get("arguments") or {},
                        }
                    }
                    for call in item["tool_calls"]
                ]
            normalized.append(item)
        return normalized

    async def list_models(self) -> list[ModelInfo]:
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            response = await client.get(f"{self._base}/api/tags")
            response.raise_for_status()
            payload = response.json()
        models: list[ModelInfo] = []
        for item in payload.get("models", []):
            name = item.get("name") or item.get("model")
            if not name:
                continue
            details = item.get("details") or {}
            capabilities = {
                "tools": any(
                    token in name.lower()
                    for token in (
                        "llama3.1",
                        "llama3.2",
                        "qwen2.5",
                        "qwen3",
                        "mistral",
                        "command-r",
                    )
                ),
                "vision": any(
                    token in name.lower()
                    for token in ("llava", "vision", "vl", "moondream", "minicpm")
                ),
                "reasoning": any(
                    token in name.lower() for token in ("deepseek-r1", "qwen3", "reasoning")
                ),
                "source": "heuristic",
            }
            models.append(
                ModelInfo(
                    name=name,
                    display_name=name,
                    family=details.get("family", "unknown"),
                    context_length=4096,
                    size_bytes=item.get("size"),
                    capabilities=capabilities,
                    metadata={"details": details, "digest": item.get("digest")},
                )
            )
        return models

    async def get_model_info(self, model: str) -> ModelInfo:
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            response = await client.post(f"{self._base}/api/show", json={"model": model})
            response.raise_for_status()
            data = response.json()
        details = data.get("details") or {}
        caps = data.get("capabilities") or []
        context_length = None
        for family in data.get("model_info", {}) or {}:
            if family.endswith("context_length"):
                context_length = data["model_info"][family]
                break
        return ModelInfo(
            name=model,
            display_name=model,
            family=details.get("family", "unknown"),
            context_length=context_length,
            capabilities={
                "tools": "tools" in caps,
                "vision": "vision" in caps,
                "reasoning": "reasoning" in caps,
                "source": "ollama",
            },
            metadata={"details": details, "capabilities": caps},
        )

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
            "stream": False,
            "options": {"temperature": temperature, "num_predict": max_tokens},
        }
        if tools:
            payload["tools"] = tools
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            response = await client.post(f"{self._base}/api/chat", json=payload)
            if response.status_code >= 400:
                raise RuntimeError(f"Ollama error {response.status_code}: {response.text[:500]}")
            data = response.json()
        message = data.get("message", {})
        calls = [
            ToolCall(
                id=f"call_{index}",
                name=call.get("function", {}).get("name", ""),
                arguments=parse_tool_arguments(call.get("function", {}).get("arguments")),
            )
            for index, call in enumerate(message.get("tool_calls") or [])
        ]
        return ChatResult(
            content=message.get("content") or "",
            tool_calls=calls,
            usage={
                "prompt_tokens": data.get("prompt_eval_count", 0),
                "completion_tokens": data.get("eval_count", 0),
            },
            finish_reason="tool_calls" if calls else "stop",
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
            "stream": True,
            "options": {"temperature": temperature, "num_predict": max_tokens},
        }
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            async with client.stream("POST", f"{self._base}/api/chat", json=payload) as response:
                response.raise_for_status()
                async for line in response.aiter_lines():
                    if not line:
                        continue
                    try:
                        event = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if event.get("done"):
                        break
                    delta = event.get("message", {}).get("content")
                    if delta:
                        yield delta

    async def pull_model(self, model: str, on_progress=None) -> None:  # noqa: ANN001
        async with httpx.AsyncClient(timeout=None) as client:
            async with client.stream(
                "POST", f"{self._base}/api/pull", json={"model": model, "stream": True}
            ) as response:
                response.raise_for_status()
                async for line in response.aiter_lines():
                    if not line:
                        continue
                    try:
                        event = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if on_progress:
                        on_progress(event)
                    if event.get("error"):
                        raise RuntimeError(event["error"])
