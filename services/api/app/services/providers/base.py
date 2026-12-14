from __future__ import annotations

import json
from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any

import httpx

from ...models import ProviderConfig
from ..credentials import credential_store


class ProviderError(RuntimeError):
    pass


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: dict[str, Any]


@dataclass
class ChatResult:
    content: str
    tool_calls: list[ToolCall] = field(default_factory=list)
    usage: dict[str, Any] = field(default_factory=dict)
    finish_reason: str | None = None
    raw: dict[str, Any] = field(default_factory=dict)


@dataclass
class ModelInfo:
    name: str
    display_name: str | None = None
    family: str = "unknown"
    context_length: int | None = None
    size_bytes: int | None = None
    capabilities: dict[str, Any] = field(default_factory=dict)
    metadata: dict[str, Any] = field(default_factory=dict)


class ProviderAdapter(ABC):
    kind = "base"

    def __init__(self, provider: ProviderConfig, timeout: float = 120.0) -> None:
        self.provider = provider
        self.timeout = timeout

    @property
    def api_key(self) -> str | None:
        if not self.provider.api_key_encrypted:
            return None
        return credential_store.decrypt(self.provider.api_key_encrypted)

    @property
    def base_url(self) -> str:
        return self.provider.base_url.rstrip("/")

    def headers(self) -> dict[str, str]:
        return {}

    async def test_connection(self) -> dict[str, Any]:
        try:
            async with httpx.AsyncClient(timeout=min(self.timeout, 10)) as client:
                response = await client.get(self.health_url, headers=self.headers())
            return {
                "ok": response.status_code < 500,
                "status_code": response.status_code,
                "latency_ms": int(response.elapsed.total_seconds() * 1000),
            }
        except httpx.HTTPError as exc:
            return {"ok": False, "error": str(exc)}

    @property
    def health_url(self) -> str:
        return self.base_url

    @abstractmethod
    async def list_models(self) -> list[ModelInfo]:
        raise NotImplementedError

    @abstractmethod
    async def chat(
        self,
        messages: list[dict[str, Any]],
        model: str,
        *,
        tools: list[dict[str, Any]] | None = None,
        temperature: float = 0.2,
        max_tokens: int = 2048,
    ) -> ChatResult:
        raise NotImplementedError

    @abstractmethod
    def stream_chat(
        self,
        messages: list[dict[str, Any]],
        model: str,
        *,
        temperature: float = 0.2,
        max_tokens: int = 2048,
    ) -> AsyncIterator[str]:
        raise NotImplementedError

    async def pull_model(self, model: str, on_progress=None) -> None:  # noqa: ANN001
        raise ProviderError(f"{self.kind} does not support model pulls")


def parse_tool_arguments(raw: Any) -> dict[str, Any]:
    if raw is None:
        return {}
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str):
        try:
            value = json.loads(raw)
            return value if isinstance(value, dict) else {"value": value}
        except json.JSONDecodeError:
            return {"raw": raw}
    return {"value": raw}


def estimate_tokens(text: str) -> int:
    return max(1, len(text) // 4)
