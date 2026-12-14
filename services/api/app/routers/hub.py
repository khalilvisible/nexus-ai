"""Universal Model Hub API (§16 backend): routing preview, council,
pipeline, benchmarks, usage ledger, tool registry, local discovery,
privacy/gmail status, circuit-breaker health, router preferences."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import BenchmarkResult, ModelRecord, ProviderConfig, UsageLedgerEntry
from ..services import tool_registry
from ..services.benchmarks import PROFILES as BENCHMARK_PROFILES
from ..services.benchmarks import run_benchmark
from ..services.council import CouncilBudgetError, run_council, run_pipeline
from ..services.fallback import circuit_breakers
from ..services.gmail_integration import gmail_status
from ..services.local_engines import probe_local_engines
from ..services.pricing import pricing_for_record
from ..services.router import (
    PROFILES,
    TaskSpec,
    load_router_prefs,
    rank_models,
    save_router_prefs,
)

router = APIRouter(prefix="/api/hub", tags=["hub"])


class RoutePreviewRequest(BaseModel):
    profile: str = "auto"
    need_tools: bool = False
    need_vision: bool = False
    min_context: int | None = None
    privacy: str = "cloud_allowed"
    allowed_providers: list[str] = Field(default_factory=list)


class CouncilRequest(BaseModel):
    question: str
    model_ids: list[str]
    judge_model_id: str | None = None
    max_models: int = 5
    budget_usd: float | None = None
    per_model_timeout: float = 120.0
    project_id: str | None = None


class PipelineRequest(BaseModel):
    steps: list[dict[str, Any]]
    input_text: str
    project_id: str | None = None


class BenchmarkRequest(BaseModel):
    model_id: str
    profile: str = "quick"
    project_id: str | None = None


class RouterPrefsRequest(BaseModel):
    provider_priority: list[str] = Field(default_factory=list)
    daily_budget_usd: float | None = None
    monthly_budget_usd: float | None = None


def _model_out(record: ModelRecord) -> dict[str, Any]:
    return {
        "id": record.id,
        "name": record.name,
        "display_name": record.display_name,
        "provider_id": record.provider_id,
        "family": record.family,
        "context_length": record.context_length,
        "capabilities": record.capabilities or {},
        "available": record.available,
        "installed": record.installed,
        "last_seen_at": record.last_seen_at.isoformat() if record.last_seen_at else None,
        "size_bytes": record.size_bytes,
        "pricing": pricing_for_record(record),
    }


@router.get("/overview")
async def overview(db: Session = Depends(get_db)):
    providers = list(db.scalars(select(ProviderConfig)))
    models = list(db.scalars(select(ModelRecord).where(ModelRecord.available.is_(True))))
    ledger_total = db.scalar(select(func.count(UsageLedgerEntry.id))) or 0
    spent = db.scalar(
        select(func.coalesce(func.sum(UsageLedgerEntry.estimated_cost_usd), 0.0)).where(
            UsageLedgerEntry.estimated_cost_usd.is_not(None)
        )
    ) or 0.0
    unknown_cost_calls = (
        db.scalar(
            select(func.count(UsageLedgerEntry.id)).where(
                UsageLedgerEntry.cost_status == "unknown",
                UsageLedgerEntry.status == "succeeded",
            )
        )
        or 0
    )
    return {
        "providers": len(providers),
        "providers_enabled": sum(1 for provider in providers if provider.enabled),
        "local_providers": sum(1 for provider in providers if provider.is_local),
        "models_available": len(models),
        "models_local_free": sum(
            1 for record in models if pricing_for_record(record)["category"] == "local_free"
        ),
        "models_free_hosted": sum(
            1
            for record in models
            if pricing_for_record(record)["category"] in ("free_hosted", "free_api_tier")
        ),
        "models_pricing_unknown": sum(
            1 for record in models if pricing_for_record(record)["category"] == "unknown"
        ),
        "ledger_entries": ledger_total,
        "estimated_spend_usd": round(float(spent), 6),
        "succeeded_calls_unknown_cost": unknown_cost_calls,
        "circuits": circuit_breakers.snapshot(),
        "profiles": list(PROFILES),
        "benchmark_profiles": list(BENCHMARK_PROFILES),
    }


@router.get("/catalog")
async def catalog(db: Session = Depends(get_db)):
    records = list(
        db.scalars(select(ModelRecord).order_by(ModelRecord.provider_id, ModelRecord.name))
    )
    return [_model_out(record) for record in records]


@router.post("/route")
async def route_preview(payload: RoutePreviewRequest, db: Session = Depends(get_db)):
    if payload.profile not in PROFILES:
        raise HTTPException(400, f"Unknown routing profile: {payload.profile}")
    task = TaskSpec(
        need_tools=payload.need_tools,
        need_vision=payload.need_vision,
        min_context=payload.min_context,
        privacy=payload.privacy,
        allowed_providers=payload.allowed_providers,
    )
    try:
        ranked = rank_models(db, payload.profile, task)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return [
        {
            "model_id": entry["model"].id,
            "display_name": entry["model"].display_name,
            "provider_id": entry["provider"].id,
            "score": entry["score"],
            "reasons": entry["reasons"],
            "pricing": entry["pricing"],
            "measured_latency_ms": entry["measured_latency_ms"],
            "benchmark_success_rate": entry["benchmark_success_rate"],
        }
        for entry in ranked[:10]
    ]


@router.get("/router/preferences")
async def get_router_preferences(db: Session = Depends(get_db)):
    return load_router_prefs(db)


@router.put("/router/preferences")
async def put_router_preferences(payload: RouterPrefsRequest, db: Session = Depends(get_db)):
    return save_router_prefs(db, payload.model_dump())


@router.get("/health")
async def health(db: Session = Depends(get_db)):
    providers = list(db.scalars(select(ProviderConfig)))
    return {
        "circuits": circuit_breakers.snapshot(),
        "providers": [
            {
                "id": provider.id,
                "name": provider.name,
                "kind": provider.kind,
                "is_local": provider.is_local,
                "enabled": provider.enabled,
                "circuit": circuit_breakers.snapshot().get(provider.id),
            }
            for provider in providers
        ],
    }


@router.post("/discover/local")
async def discover_local():
    engines = await probe_local_engines()
    return {
        "engines": engines,
        "detected": [engine["engine"] for engine in engines if engine["detected"]],
    }


@router.post("/council")
async def council(payload: CouncilRequest, db: Session = Depends(get_db)):
    try:
        return await run_council(
            db,
            question=payload.question,
            model_ids=payload.model_ids,
            judge_model_id=payload.judge_model_id,
            max_models=payload.max_models,
            budget_usd=payload.budget_usd,
            per_model_timeout=payload.per_model_timeout,
            project_id=payload.project_id,
        )
    except CouncilBudgetError as exc:
        raise HTTPException(402, str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.post("/pipeline")
async def pipeline(payload: PipelineRequest, db: Session = Depends(get_db)):
    try:
        return await run_pipeline(
            db,
            steps=payload.steps,
            input_text=payload.input_text,
            project_id=payload.project_id,
        )
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.post("/benchmarks/run")
async def benchmark_run(payload: BenchmarkRequest, db: Session = Depends(get_db)):
    try:
        return await run_benchmark(
            db, payload.model_id, payload.profile, project_id=payload.project_id
        )
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.get("/benchmarks")
async def benchmark_results(
    model_id: str | None = None, limit: int = 100, db: Session = Depends(get_db)
):
    query = select(BenchmarkResult).order_by(BenchmarkResult.created_at.desc())
    if model_id:
        query = query.where(BenchmarkResult.model_id == model_id)
    rows = list(db.scalars(query.limit(max(1, min(limit, 500)))))
    return [
        {
            "id": row.id,
            "model_id": row.model_id,
            "profile": row.profile,
            "task": row.task,
            "passed": row.passed,
            "score": row.score,
            "latency_ms": row.latency_ms,
            "tokens_per_second": row.tokens_per_second,
            "input_tokens": row.input_tokens,
            "output_tokens": row.output_tokens,
            "estimated_cost_usd": row.estimated_cost_usd,
            "error": row.error,
            "created_at": row.created_at.isoformat() if row.created_at else None,
        }
        for row in rows
    ]


@router.get("/usage")
async def usage(
    limit: int = 100,
    model_id: str | None = None,
    db: Session = Depends(get_db),
):
    query = select(UsageLedgerEntry).order_by(UsageLedgerEntry.created_at.desc())
    if model_id:
        query = query.where(UsageLedgerEntry.model_id == model_id)
    rows = list(db.scalars(query.limit(max(1, min(limit, 500)))))
    totals = db.scalar(
        select(func.coalesce(func.sum(UsageLedgerEntry.estimated_cost_usd), 0.0)).where(
            UsageLedgerEntry.estimated_cost_usd.is_not(None)
        )
    ) or 0.0
    by_status = {
        str(status): count
        for status, count in db.execute(
            select(UsageLedgerEntry.status, func.count(UsageLedgerEntry.id)).group_by(
                UsageLedgerEntry.status
            )
        ).all()
    }
    return {
        "entries": [
            {
                "id": row.id,
                "request_id": row.request_id,
                "provider_id": row.provider_id,
                "model_id": row.model_id,
                "project_id": row.project_id,
                "agent_id": row.agent_id,
                "input_tokens": row.input_tokens,
                "output_tokens": row.output_tokens,
                "cached_tokens": row.cached_tokens,
                "estimated_cost_usd": row.estimated_cost_usd,
                "cost_status": row.cost_status,
                "latency_ms": row.latency_ms,
                "attempt": row.attempt,
                "fallback_from": row.fallback_from,
                "status": row.status,
                "error": row.error,
                "created_at": row.created_at.isoformat() if row.created_at else None,
            }
            for row in rows
        ],
        "estimated_spend_usd": round(float(totals), 6),
        "by_status": by_status,
        "prefs": load_router_prefs(db),
    }


@router.get("/tools")
async def tools_registry(project_id: str | None = None, db: Session = Depends(get_db)):
    entries = await tool_registry.build_registry(db, project_id)
    return entries


@router.get("/privacy")
async def privacy_status():
    return {
        "policies": ["local_only", "cloud_allowed", "local_first", "selected_providers", "no_external"],
        "profiles": list(PROFILES),
        "note": "Privacy policies are enforced by the Smart Router before any transmission.",
    }


@router.get("/gmail/status")
async def gmail():
    return gmail_status()
