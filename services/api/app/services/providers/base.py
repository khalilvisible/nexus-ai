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

    # --- Optional universal-interface capabilities (§4) -------------------
    # Every method below has a safe default so adapters only override what
    # their provider genuinely supports. Unsupported capabilities report
    # ``supported: False`` -- callers must never assume them.

    async def initialize(self) -> dict[str, Any]:
        return {"ok": True, "supported": False, "detail": "stateless adapter: nothing to initialize"}

    async def authenticate(self) -> dict[str, Any]:
        has_key = bool(self.provider.api_key_encrypted) if self.provider else False
        return {"ok": True, "supported": has_key, "detail": "api key configured" if has_key else "no api key configured"}

    async def health_check(self) -> dict[str, Any]:
        """Structured health result (test_connection kept for compatibility)."""
        result = await self.test_connection()
        return {"ok": bool(result.get("ok")), "supported": True, **result}

    async def get_model_info(self, model: str) -> ModelInfo | None:
        try:
            for info in await self.list_models():
                if info.name == model:
                    return info
        except Exception:  # noqa: BLE001 - capability probe must not raise
            return None
        return None

    async def discover_capabilities(self, model: str) -> dict[str, Any]:
        info = await self.get_model_info(model)
        if info is None:
            return {"supported": False, "capabilities": {}}
        return {"supported": True, "capabilities": dict(info.capabilities)}

    async def get_usage(self) -> dict[str, Any]:
        return {"supported": False, "detail": f"{self.kind} exposes no usage endpoint here"}

    async def get_pricing(self, model: str) -> dict[str, Any]:
        return {"supported": False, "model": model, "detail": "provider pricing not exposed by this adapter"}

    async def disconnect(self) -> dict[str, Any]:
        return {"ok": True, "supported": False, "detail": "stateless adapter: nothing to disconnect"}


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
