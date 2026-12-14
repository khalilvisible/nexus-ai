from __future__ import annotations

import os

import pytest

from app.models import ProviderConfig
from app.services.credentials import credential_store
from app.services.providers import get_adapter


def _ollama_url() -> str:
    return os.environ.get("NEXUS_LIVE_OLLAMA_URL", "").rstrip("/")


def _openai_config() -> tuple[str, str] | None:
    base_url = os.environ.get("NEXUS_LIVE_OPENAI_BASE_URL", "").rstrip("/")
    api_key = os.environ.get("NEXUS_LIVE_OPENAI_API_KEY", "")
    if base_url and api_key:
        return base_url, api_key
    return None


@pytest.mark.skipif(
    not _ollama_url(),
    reason="set NEXUS_LIVE_OLLAMA_URL to run live Ollama validation",
)
@pytest.mark.asyncio
async def test_live_ollama_discovery_chat_and_stream():
    provider = ProviderConfig(
        id="live-ollama",
        name="Live Ollama",
        kind="ollama",
        base_url=_ollama_url(),
        enabled=True,
        is_local=True,
    )
    adapter = get_adapter(provider)

    models = await adapter.list_models()
    assert models, "Ollama returned no installed models"
    model = models[0].name

    result = await adapter.chat(
        [{"role": "user", "content": "Reply with the single word OK."}],
        model,
        max_tokens=8,
    )
    assert result.content.strip(), "Ollama returned an empty chat response"

    chunks = [
        chunk
        async for chunk in adapter.stream_chat(
            [{"role": "user", "content": "Reply with the single word OK."}],
            model,
            max_tokens=8,
        )
    ]
    assert "".join(chunks).strip(), "Ollama returned an empty stream"


@pytest.mark.skipif(
    _openai_config() is None,
    reason="set NEXUS_LIVE_OPENAI_BASE_URL and NEXUS_LIVE_OPENAI_API_KEY for live validation",
)
@pytest.mark.asyncio
async def test_live_openai_compatible_discovery_chat_and_stream():
    base_url, api_key = _openai_config() or ("", "")
    provider = ProviderConfig(
        id="live-openai",
        name="Live OpenAI-compatible",
        kind="openai_compatible",
        base_url=base_url,
        api_key_encrypted=credential_store.encrypt(api_key),
        enabled=True,
        is_local=False,
    )
    adapter = get_adapter(provider)

    models = await adapter.list_models()
    assert models, "Provider returned no models"
    model = models[0].name

    result = await adapter.chat(
        [{"role": "user", "content": "Reply with the single word OK."}],
        model,
        max_tokens=8,
    )
    assert result.content.strip(), "Provider returned an empty chat response"

    chunks = [
        chunk
        async for chunk in adapter.stream_chat(
            [{"role": "user", "content": "Reply with the single word OK."}],
            model,
            max_tokens=8,
        )
    ]
    assert "".join(chunks).strip(), "Provider returned an empty stream"
