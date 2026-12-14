"""Native Anthropic adapter (Messages API).

Anthropic is not OpenAI-wire-compatible, so it gets a real native adapter
instead of a misleading preset. Conversion happens at this boundary only;
the rest of NEXUS (gateway, router, agent loop) sees the universal
ChatResult/ToolCall shapes.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from typing import Any

import httpx

from .base import ChatResult, ModelInfo, ProviderAdapter, ProviderError, ToolCall

ANTHROPIC_VERSION = "2023-06-01"


class AnthropicAdapter(ProviderAdapter):
    kind = "anthropic"

    def headers(self) -> dict[str, str]:
        headers = {
            "Content-Type": "application/json",
            "anthropic-version": ANTHROPIC_VERSION,
        }
        if self.api_key:
            headers["x-api-key"] = self.api_key
        return headers

    @property
    def health_url(self) -> str:
        return f"{self.base_url}/v1/models"

    @staticmethod
    def _split_messages(
        messages: list[dict[str, Any]],
    ) -> tuple[str, list[dict[str, Any]]]:
        system_parts: list[str] = []
        converted: list[dict[str, Any]] = []
        for message in messages:
            role = message.get("role", "user")
            content = message.get("content") or ""
            if role == "system":
                if isinstance(content, str):
                    system_parts.append(content)
                continue
            if role == "tool":
                converted.append(
                    {
                        "role": "user",
                        "content": [
                            {
                                "type": "tool_result",
                                "tool_use_id": message.get("tool_call_id") or "unknown",
                                "content": content if isinstance(content, str) else json.dumps(content),
                            }
                        ],
                    }
                )
                continue
            if role == "assistant" and message.get("tool_calls"):
                blocks: list[dict[str, Any]] = []
                if isinstance(content, str) and content:
                    blocks.append({"type": "text", "text": content})
                for call in message["tool_calls"]:
                    if not isinstance(call, dict):
                        continue
                    blocks.append(
                        {
                            "type": "tool_use",
                            "id": call.get("id") or "call",
                            "name": call.get("name") or "tool",
                            "input": call.get("arguments") or {},
                        }
                    )
                converted.append({"role": "assistant", "content": blocks})
                continue
            converted.append(
                {
                    "role": "assistant" if role == "assistant" else "user",
                    "content": content if isinstance(content, str) else json.dumps(content),
                }
            )
        # Anthropic requires alternating roles starting with user; merge
        # consecutive same-role turns created by tool-result conversion.
        merged: list[dict[str, Any]] = []
        for item in converted:
            if merged and merged[-1]["role"] == item["role"] and isinstance(item.get("content"), list):
                merged[-1]["content"] = (
                    [{"type": "text", "text": merged[-1]["content"]}]
                    if isinstance(merged[-1].get("content"), str)
                    else merged[-1]["content"]
                ) + item["content"]
            elif merged and merged[-1]["role"] == item["role"]:
                merged[-1]["content"] = f"{merged[-1]['content']}\n\n{item['content']}"
            else:
                merged.append(item)
        return "\n\n".join(system_parts), merged

    @staticmethod
    def _convert_tools(tools: list[dict[str, Any]] | None) -> list[dict[str, Any]] | None:
        if not tools:
            return None
        converted = []
        for tool in tools:
            function = tool.get("function", tool) if isinstance(tool, dict) else {}
            converted.append(
                {
                    "name": function.get("name"),
                    "description": function.get("description"),
                    "input_schema": function.get("parameters")
                    or {"type": "object", "properties": {}},
                }
            )
        return converted

    async def list_models(self) -> list[ModelInfo]:
        if self.api_key is None:
            raise ProviderError(
                "Missing API key: add credentials for this provider in Settings "
                "before discovering its models."
            )
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            response = await client.get(f"{self.base_url}/v1/models", headers=self.headers())
            if response.status_code >= 400:
                raise ProviderError(f"Provider error {response.status_code}: {response.text[:500]}")
            data = response.json()
        return [
            ModelInfo(
                name=item["id"],
                display_name=item.get("display_name") or item["id"],
                family="claude",
                context_length=item.get("context_length"),
                capabilities={"tools": True, "vision": True, "reasoning": False, "source": "provider"},
                metadata=item,
            )
            for item in data.get("data", [])
            if isinstance(item, dict) and item.get("id")
        ]

    async def chat(
        self,
        messages: list[dict[str, Any]],
        model: str,
        *,
        tools: list[dict[str, Any]] | None = None,
        temperature: float = 0.2,
        max_tokens: int = 2048,
    ) -> ChatResult:
        system, converted = self._split_messages(messages)
        payload: dict[str, Any] = {
            "model": model,
            "messages": converted,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        if system:
            payload["system"] = system
        converted_tools = self._convert_tools(tools)
        if converted_tools:
            payload["tools"] = converted_tools
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            response = await client.post(
                f"{self.base_url}/v1/messages", json=payload, headers=self.headers()
            )
            if response.status_code >= 400:
                raise RuntimeError(f"Provider error {response.status_code}: {response.text[:500]}")
            data = response.json()
        text_parts: list[str] = []
        calls: list[ToolCall] = []
        for block in data.get("content") or []:
            if block.get("type") == "text":
                text_parts.append(block.get("text") or "")
            elif block.get("type") == "tool_use":
                calls.append(
                    ToolCall(
                        id=block.get("id") or "call",
                        name=block.get("name") or "",
                        arguments=block.get("input") or {},
                    )
                )
        usage_raw = data.get("usage") or {}
        return ChatResult(
            content="".join(text_parts),
            tool_calls=calls,
            usage={
                "prompt_tokens": usage_raw.get("input_tokens", 0),
                "completion_tokens": usage_raw.get("output_tokens", 0),
            },
            finish_reason=data.get("stop_reason"),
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
        system, converted = self._split_messages(messages)
        payload: dict[str, Any] = {
            "model": model,
            "messages": converted,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": True,
        }
        if system:
            payload["system"] = system
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            async with client.stream(
                "POST", f"{self.base_url}/v1/messages", json=payload, headers=self.headers()
            ) as response:
                if response.status_code >= 400:
                    body = await response.aread()
                    raise RuntimeError(f"Provider error {response.status_code}: {body[:500]!r}")
                async for line in response.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    raw = line[5:].strip()
                    try:
                        event = json.loads(raw)
                    except json.JSONDecodeError:
                        continue
                    delta = event.get("delta") or {}
                    if event.get("type") == "content_block_delta" and delta.get("text"):
                        yield delta["text"]
