from __future__ import annotations

from sqlalchemy import select

from app.models import ModelRecord, ProviderConfig
from app.services.discovery import discover_models, ensure_provider_presets


async def test_remote_provider_without_api_key_is_not_available(db):
    ensure_provider_presets(db)
    original_enabled = {
        provider.id: provider.enabled for provider in db.scalars(select(ProviderConfig))
    }
    for provider in db.scalars(select(ProviderConfig)):
        provider.enabled = False
    provider = ProviderConfig(
        id="remote-no-key",
        name="Remote No Key",
        kind="openai_compatible",
        base_url="https://example.invalid",
        enabled=True,
        is_local=False,
    )
    db.add(provider)
    db.add(
        ModelRecord(
            id="remote-no-key::stale-model",
            provider_id=provider.id,
            name="stale-model",
            display_name="stale-model",
            available=True,
            installed=True,
        )
    )
    db.commit()

    try:
        result = await discover_models(db)
        stale = db.get(ModelRecord, "remote-no-key::stale-model")
        stale_state = (stale.available, stale.installed) if stale else None
    finally:
        db.rollback()
        for existing in db.scalars(select(ProviderConfig)):
            existing.enabled = original_enabled.get(existing.id, existing.enabled)
        db.delete(db.get(ProviderConfig, "remote-no-key"))
        db.commit()

    entry = next(item for item in result["providers"] if item["provider_id"] == "remote-no-key")
    assert entry["ok"] is False
    assert "API key" in entry["error"]
    assert not any(
        model["provider_id"] == "remote-no-key" for model in result["models"]
    )
    assert stale_state == (False, False)


async def test_discovery_can_target_a_single_provider(db, monkeypatch):
    provider = ProviderConfig(
        id="single-target",
        name="Single Target",
        kind="openai_compatible",
        base_url="http://127.0.0.1:9/v1",
        enabled=True,
        is_local=True,
    )
    db.add(provider)
    db.commit()
    calls: list[str] = []

    class FakeAdapter:
        async def list_models(self):
            calls.append(provider.id)
            return []

    monkeypatch.setattr("app.services.discovery.get_adapter", lambda item: FakeAdapter())
    try:
        result = await discover_models(db, provider_ids={provider.id})
    finally:
        db.delete(provider)
        db.commit()

    assert calls == [provider.id]
    assert [item["provider_id"] for item in result["providers"]] == [provider.id]
