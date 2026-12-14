from __future__ import annotations

import asyncio
import json
import re
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from ..database import get_db
from ..models import ModelRecord, ProviderConfig
from ..schemas import (
    ModelOut,
    ModelRouteOut,
    ModelRouteRequest,
    ProviderCreate,
    ProviderOut,
    ProviderUpdate,
)
from ..services.credentials import credential_store
from ..services.discovery import (
    PROVIDER_PRESETS,
    discover_models,
    ensure_provider_presets,
    route_model,
)
from ..services.providers import get_adapter

router = APIRouter(prefix="/api/providers", tags=["providers"])


def _provider_out(provider: ProviderConfig) -> ProviderOut:
    return ProviderOut(
        id=provider.id,
        name=provider.name,
        kind=provider.kind,
        base_url=provider.base_url,
        enabled=provider.enabled,
        is_local=provider.is_local,
        has_api_key=bool(provider.api_key_encrypted),
        settings=provider.settings or {},
        created_at=provider.created_at,
        updated_at=provider.updated_at,
    )


def _model_schema(record: ModelRecord) -> ModelOut:
    return ModelOut(
        id=record.id,
        provider_id=record.provider_id,
        name=record.name,
        display_name=record.display_name,
        family=record.family,
        context_length=record.context_length,
        capabilities=dict(record.capabilities or {}),
        metadata=dict(record.metadata_ or {}),
        installed=bool(record.installed),
        available=bool(record.available),
        last_seen_at=record.last_seen_at,
        size_bytes=record.size_bytes,
    )


def _model_out(record: ModelRecord) -> dict[str, Any]:
    data = _model_schema(record).model_dump()
    data["provider_name"] = record.provider.name if record.provider else record.provider_id
    data["is_local"] = bool(record.provider and record.provider.is_local)
    return data


@router.get("/presets")
async def presets():
    return PROVIDER_PRESETS


@router.get("")
async def list_providers(db: Session = Depends(get_db)):
    ensure_provider_presets(db)
    providers = list(
        db.scalars(
            select(ProviderConfig).order_by(ProviderConfig.is_local.desc(), ProviderConfig.name)
        )
    )
    return [_provider_out(provider) for provider in providers]


@router.post("", response_model=ProviderOut, status_code=201)
async def create_provider(payload: ProviderCreate, db: Session = Depends(get_db)):
    identifier = payload.id or re.sub(r"[^a-z0-9-]+", "-", payload.name.lower()).strip("-")
    if not identifier:
        raise HTTPException(400, "A valid provider id is required")
    if db.get(ProviderConfig, identifier):
        raise HTTPException(409, "A provider with this id already exists")
    provider = ProviderConfig(
        id=identifier,
        name=payload.name,
        kind=payload.kind,
        base_url=payload.base_url.rstrip("/"),
        enabled=payload.enabled,
        is_local=payload.is_local,
        settings=payload.settings,
    )
    if payload.api_key:
        provider.api_key_encrypted = credential_store.encrypt(payload.api_key)
    db.add(provider)
    db.commit()
    db.refresh(provider)
    return _provider_out(provider)


@router.patch("/{provider_id}", response_model=ProviderOut)
async def update_provider(provider_id: str, payload: ProviderUpdate, db: Session = Depends(get_db)):
    provider = db.get(ProviderConfig, provider_id)
    if not provider:
        raise HTTPException(404, "Provider not found")
    if payload.name is not None:
        provider.name = payload.name
    if payload.base_url is not None:
        provider.base_url = payload.base_url.rstrip("/")
    if payload.enabled is not None:
        provider.enabled = payload.enabled
    if payload.is_local is not None:
        provider.is_local = payload.is_local
    if payload.settings is not None:
        provider.settings = payload.settings
    if payload.api_key is not None:
        provider.api_key_encrypted = (
            credential_store.encrypt(payload.api_key) if payload.api_key else None
        )
    db.commit()
    db.refresh(provider)
    return _provider_out(provider)


@router.delete("/{provider_id}", status_code=204)
async def delete_provider(provider_id: str, db: Session = Depends(get_db)):
    provider = db.get(ProviderConfig, provider_id)
    if not provider:
        raise HTTPException(404, "Provider not found")
    if any(preset["id"] == provider_id for preset in PROVIDER_PRESETS):
        raise HTTPException(400, "Built-in providers can be disabled but not deleted")
    db.delete(provider)
    db.commit()


@router.post("/{provider_id}/test")
async def test_provider(provider_id: str, db: Session = Depends(get_db)):
    provider = db.get(ProviderConfig, provider_id)
    if not provider:
        raise HTTPException(404, "Provider not found")
    adapter = get_adapter(provider)
    result = await adapter.test_connection()
    if result.get("ok"):
        try:
            models = await adapter.list_models()
            result["models"] = len(models)
        except Exception as exc:
            result["model_error"] = str(exc)[:500]
    return {"provider_id": provider_id, **result}


@router.post("/discover")
async def discover_all(db: Session = Depends(get_db)):
    return await discover_models(db)


@router.post("/{provider_id}/discover")
async def discover_one(provider_id: str, db: Session = Depends(get_db)):
    provider = db.get(ProviderConfig, provider_id)
    if not provider:
        raise HTTPException(404, "Provider not found")
    result = await discover_models(db, provider_ids={provider_id})
    provider_result = next(
        (item for item in result["providers"] if item["provider_id"] == provider_id),
        None,
    )
    return provider_result or {"provider_id": provider_id, "ok": False, "error": "Not discovered"}


@router.get("/models/registry")
async def models_registry(db: Session = Depends(get_db)):
    records = list(
        db.scalars(
            select(ModelRecord)
            .options(selectinload(ModelRecord.provider))
            .join(ProviderConfig)
            .where(ProviderConfig.enabled.is_(True))
            .order_by(ModelRecord.available.desc(), ModelRecord.display_name)
        )
    )
    return [_model_out(record) for record in records]


@router.post("/route", response_model=ModelRouteOut)
async def route(payload: ModelRouteRequest, db: Session = Depends(get_db)):
    try:
        result = route_model(db, payload.model_dump())
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    return ModelRouteOut(
        model=_model_schema(result["model"]),
        score=result["score"],
        rationale=result["rationale"],
        alternatives=[_model_schema(record) for record in result["alternatives"]],
    )


@router.post("/{provider_id}/pull")
async def pull_model(provider_id: str, payload: dict[str, str], db: Session = Depends(get_db)):
    provider = db.get(ProviderConfig, provider_id)
    if not provider:
        raise HTTPException(404, "Provider not found")
    model = payload.get("model", "").strip()
    if not model:
        raise HTTPException(400, "A model name is required")
    adapter = get_adapter(provider)
    queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=100)

    def progress(event: dict[str, Any]) -> None:
        try:
            queue.put_nowait(event)
        except asyncio.QueueFull:
            pass

    task = asyncio.create_task(adapter.pull_model(model, progress))

    async def stream():
        try:
            while not task.done() or not queue.empty():
                try:
                    event = await asyncio.wait_for(queue.get(), timeout=0.2)
                    yield json.dumps(event, ensure_ascii=False) + "\n"
                except TimeoutError:
                    continue
            await task
            yield json.dumps({"status": "complete", "model": model}) + "\n"
        except Exception as exc:
            yield json.dumps({"status": "error", "error": str(exc)}) + "\n"

    return StreamingResponse(stream(), media_type="application/x-ndjson")
