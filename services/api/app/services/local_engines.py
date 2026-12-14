"""Local AI engine probing (§5): detect what is actually running on
loopback and what models it reports. Detection only -- a probe that
fails simply reports ``detected: False``; nothing is invented.
"""

from __future__ import annotations

import time
from typing import Any

import httpx

# (engine id, display name, default base URL, wire kind)
LOCAL_ENGINES: list[tuple[str, str, str, str]] = [
    ("ollama", "Ollama", "http://127.0.0.1:11434", "ollama"),
    ("lmstudio", "LM Studio", "http://127.0.0.1:1234", "openai_compatible"),
    ("llamacpp", "llama.cpp", "http://127.0.0.1:8080", "openai_compatible"),
    ("localai", "LocalAI", "http://127.0.0.1:8080", "openai_compatible"),
    ("vllm", "vLLM", "http://127.0.0.1:8000", "openai_compatible"),
    ("jan", "Jan", "http://127.0.0.1:1337", "openai_compatible"),
]


async def probe_engine(
    engine_id: str,
    name: str,
    base_url: str,
    kind: str,
    *,
    timeout: float = 1.5,
) -> dict[str, Any]:
    started = time.perf_counter()
    base = base_url.rstrip("/")
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            if kind == "ollama":
                response = await client.get(f"{base}/api/tags")
                response.raise_for_status()
                payload = response.json()
                models = [
                    str(item.get("name"))
                    for item in payload.get("models", [])
                    if isinstance(item, dict) and item.get("name")
                ]
            else:
                response = await client.get(f"{base}/v1/models")
                response.raise_for_status()
                payload = response.json()
                models = [
                    str(item.get("id"))
                    for item in payload.get("data", [])
                    if isinstance(item, dict) and item.get("id")
                ]
        return {
            "engine": engine_id,
            "name": name,
            "base_url": base,
            "kind": kind,
            "detected": True,
            "models": models,
            "latency_ms": round((time.perf_counter() - started) * 1000),
            "error": None,
        }
    except Exception as exc:  # noqa: BLE001 - detection must never raise
        return {
            "engine": engine_id,
            "name": name,
            "base_url": base,
            "kind": kind,
            "detected": False,
            "models": [],
            "latency_ms": round((time.perf_counter() - started) * 1000),
            "error": str(exc)[:300],
        }


async def probe_local_engines() -> list[dict[str, Any]]:
    import asyncio

    return list(
        await asyncio.gather(
            *(probe_engine(engine_id, name, url, kind) for engine_id, name, url, kind in LOCAL_ENGINES)
        )
    )
