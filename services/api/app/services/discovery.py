from __future__ import annotations

import time
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import ModelRecord, ProviderConfig
from .providers import ModelInfo, get_adapter

PROVIDER_PRESETS: list[dict[str, Any]] = [
    {
        "id": "ollama",
        "name": "Ollama",
        "kind": "ollama",
        "base_url": "http://127.0.0.1:11434",
        "is_local": True,
    },
    {
        "id": "lmstudio",
        "name": "LM Studio",
        "kind": "openai_compatible",
        "base_url": "http://127.0.0.1:1234",
        "is_local": True,
    },
    {
        "id": "llamacpp",
        "name": "llama.cpp",
        "kind": "openai_compatible",
        "base_url": "http://127.0.0.1:8080",
        "is_local": True,
    },
    {
        "id": "openai",
        "name": "OpenAI",
        "kind": "openai_compatible",
        "base_url": "https://api.openai.com",
    },
    {
        "id": "gemini",
        "name": "Google Gemini",
        "kind": "gemini",
        "base_url": "https://generativelanguage.googleapis.com",
    },
    {
        "id": "openrouter",
        "name": "OpenRouter",
        "kind": "openai_compatible",
        "base_url": "https://openrouter.ai/api",
    },
    {
        "id": "groq",
        "name": "Groq",
        "kind": "openai_compatible",
        "base_url": "https://api.groq.com/openai",
    },
    {
        "id": "together",
        "name": "Together AI",
        "kind": "openai_compatible",
        "base_url": "https://api.together.xyz",
    },
    {
        "id": "deepseek",
        "name": "DeepSeek",
        "kind": "openai_compatible",
        "base_url": "https://api.deepseek.com",
    },
    {
        "id": "anthropic",
        "name": "Anthropic",
        "kind": "anthropic",
        "base_url": "https://api.anthropic.com",
    },
    {
        "id": "mistral",
        "name": "Mistral",
        "kind": "openai_compatible",
        "base_url": "https://api.mistral.ai/v1",
    },
    {
        "id": "cerebras",
        "name": "Cerebras",
        "kind": "openai_compatible",
        "base_url": "https://api.cerebras.ai/v1",
    },
    {
        "id": "fireworks",
        "name": "Fireworks",
        "kind": "openai_compatible",
        "base_url": "https://api.fireworks.ai/inference/v1",
    },
    {
        "id": "qwen",
        "name": "Qwen (DashScope)",
        "kind": "openai_compatible",
        "base_url": "https://dashscope-intl.aliyuncs.com/compatible-mode/v1",
    },
    {
        "id": "github_models",
        "name": "GitHub Models",
        "kind": "openai_compatible",
        "base_url": "https://models.github.ai/inference",
    },
    {
        "id": "huggingface",
        "name": "Hugging Face",
        "kind": "openai_compatible",
        "base_url": "https://router.huggingface.co/v1",
    },
    {
        "id": "localai",
        "name": "LocalAI",
        "kind": "openai_compatible",
        "base_url": "http://127.0.0.1:8080",
        "is_local": True,
    },
    {
        "id": "vllm",
        "name": "vLLM",
        "kind": "openai_compatible",
        "base_url": "http://127.0.0.1:8000/v1",
        "is_local": True,
    },
    {
        "id": "jan",
        "name": "Jan",
        "kind": "openai_compatible",
        "base_url": "http://127.0.0.1:1337/v1",
        "is_local": True,
    },
    {
        # Local unified gateway aggregating many upstream models behind one
        # OpenAI-compatible endpoint. The unified API key is per-user and
        # must be added in Settings (backend vault) -- never preset here.
        "id": "freellmapi",
        "name": "FreeLLMAPI",
        "kind": "openai_compatible",
        "base_url": "http://127.0.0.1:31415/v1",
        "is_local": True,
    },
]


def ensure_provider_presets(db: Session) -> None:
    existing = set(db.scalars(select(ProviderConfig.id)))
    for preset in PROVIDER_PRESETS:
        if preset["id"] in existing:
            continue
        db.add(
            ProviderConfig(
                id=preset["id"],
                name=preset["name"],
                kind=preset["kind"],
                base_url=preset["base_url"],
                enabled=True,
                is_local=preset.get("is_local", False),
                settings={},
            )
        )
    db.commit()


def model_id(provider_id: str, name: str) -> str:
    return f"{provider_id}::{name}"


def upsert_model(db: Session, provider: ProviderConfig, info: ModelInfo) -> ModelRecord:
    identifier = model_id(provider.id, info.name)
    record = db.get(ModelRecord, identifier)
    if not record:
        record = ModelRecord(id=identifier, provider_id=provider.id, name=info.name)
        db.add(record)
    record.display_name = info.display_name or info.name
    record.family = info.family
    record.context_length = info.context_length
    record.capabilities = info.capabilities
    record.metadata_ = info.metadata
    record.size_bytes = info.size_bytes
    record.installed = True
    record.available = True
    record.last_seen_at = datetime.now(UTC)
    return record


async def discover_models(
    db: Session, *, provider_ids: set[str] | None = None
) -> dict[str, Any]:
    ensure_provider_presets(db)
    results: list[dict[str, Any]] = []
    query = select(ProviderConfig).where(ProviderConfig.enabled.is_(True))
    if provider_ids:
        query = query.where(ProviderConfig.id.in_(provider_ids))
    providers = list(db.scalars(query))
    seen_by_provider: dict[str, set[str]] = {}
    for provider in providers:
        started = time.perf_counter()
        adapter = get_adapter(provider)
        try:
            models = await adapter.list_models()
            seen_by_provider[provider.id] = {model.name for model in models}
            for info in models:
                upsert_model(db, provider, info)
            db.commit()
            results.append(
                {
                    "provider_id": provider.id,
                    "name": provider.name,
                    "ok": True,
                    "models": len(models),
                    "latency_ms": round((time.perf_counter() - started) * 1000),
                }
            )
        except Exception as exc:  # provider failures must not break the registry
            for record in db.scalars(
                select(ModelRecord).where(ModelRecord.provider_id == provider.id)
            ):
                record.available = False
                record.installed = False
            db.commit()
            results.append(
                {
                    "provider_id": provider.id,
                    "name": provider.name,
                    "ok": False,
                    "models": 0,
                    "error": str(exc)[:500],
                    "latency_ms": round((time.perf_counter() - started) * 1000),
                }
            )

    for provider in providers:
        if provider.id not in seen_by_provider:
            continue
        records = db.scalars(
            select(ModelRecord).where(ModelRecord.provider_id == provider.id)
        ).all()
        for record in records:
            if record.name not in seen_by_provider[provider.id]:
                record.available = False
                record.installed = False
        db.commit()

    total = list(db.scalars(select(ModelRecord).where(ModelRecord.available.is_(True))))
    return {
        "providers": results,
        "models": [
            {
                "id": record.id,
                "name": record.name,
                "provider_id": record.provider_id,
                "capabilities": record.capabilities,
            }
            for record in total
        ],
        "discovered_at": datetime.now(UTC).isoformat(),
    }


def score_model(record: ModelRecord, request: dict[str, Any]) -> tuple[float, list[str]]:
    capabilities = record.capabilities or {}
    prompt = (request.get("prompt") or "").lower()
    task = (request.get("task") or "general").lower()
    score = 50.0
    reasons: list[str] = []
    needs_code = task in {"code", "coding", "architecture", "debug", "refactor"} or any(
        word in prompt for word in ("code", "build", "debug", "refactor")
    )
    if needs_code and capabilities.get("tools"):
        score += 15
        reasons.append("supports tool use for coding tasks")
    if needs_code and any(
        token in record.name.lower() for token in ("coder", "code", "qwen", "deepseek")
    ):
        score += 10
        reasons.append("model family is suited to code")
    if capabilities.get("reasoning") and task in {"architecture", "plan", "reasoning"}:
        score += 12
        reasons.append("reasoning capability available")
    if request.get("require_vision") and not capabilities.get("vision"):
        score -= 100
        reasons.append("vision required")
    elif request.get("require_vision") and capabilities.get("vision"):
        score += 20
        reasons.append("vision input supported")
    if request.get("require_tools") and not capabilities.get("tools"):
        score -= 100
        reasons.append("tool use required")
    context = record.context_length or 0
    if request.get("max_context") and context and context < request["max_context"]:
        score -= 35
        reasons.append("context window is smaller than requested")
    elif context >= 32000:
        score += 5
        reasons.append("large context window")
    if request.get("prefer_local"):
        provider = record.provider
        if provider and provider.is_local:
            score += 10
            reasons.append("local model keeps data on this device")
    score += min(8, (record.size_bytes or 0) / 10_000_000_000 * 4)
    return round(score, 2), reasons


def route_model(db: Session, request: dict[str, Any]) -> dict[str, Any]:
    records = list(
        db.scalars(
            select(ModelRecord)
            .join(ProviderConfig)
            .where(
                ModelRecord.available.is_(True),
                ProviderConfig.enabled.is_(True),
            )
        )
    )
    if not records:
        raise LookupError("No available models. Connect a provider and run model discovery.")
    scored = sorted(
        ((record, *score_model(record, request)) for record in records),
        key=lambda item: item[1],
        reverse=True,
    )
    winner, score, reasons = scored[0]
    return {
        "model": winner,
        "score": score,
        "rationale": reasons or ["selected from currently available models"],
        "alternatives": [record for record, _, _ in scored[1:4]],
    }


def resolve_model(
    db: Session, model_id: str | None, task: Any = None
) -> tuple[ProviderConfig, ModelRecord]:
    # Universal Model Hub: "auto" / "auto:<profile>" model ids resolve
    # through the Smart Router instead of a fixed record. Manual ids keep
    # their exact legacy behaviour.
    if model_id == "auto" or (model_id or "").startswith("auto:"):
        from .router import TaskSpec, resolve_with_router

        profile = model_id.split(":", 1)[1] if ":" in model_id else "auto"
        provider, record, _decision = resolve_with_router(db, profile, task or TaskSpec())
        return provider, record
    query = (
        select(ModelRecord)
        .join(ProviderConfig)
        .where(ModelRecord.available.is_(True), ProviderConfig.enabled.is_(True))
    )
    if model_id:
        record = db.scalar(query.where(ModelRecord.id == model_id))
        if not record:
            raise LookupError(f"Model is not available: {model_id}")
    else:
        record = db.scalar(query.order_by(ModelRecord.last_seen_at.desc()))
    if not record:
        raise LookupError("No available models. Run model discovery in Settings.")
    return record.provider, record
