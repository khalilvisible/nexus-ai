"""0.4.0 Phase B: Agent Capability Registry."""

from __future__ import annotations

import pytest

from app.models import ModelRecord, ProviderConfig
from app.services.capabilities import (
    CAPABILITY_IDS,
    CapabilityError,
    assert_assignable,
    capabilities_for_agent,
    check_assignable,
    list_capabilities,
)
from app.services.permissions import save_permissions


def _seed_model(db, *, tools=True, vision=False):
    provider = ProviderConfig(id="cap-test", name="Cap Test", kind="ollama", base_url="http://127.0.0.1:11434", enabled=True)
    db.add(provider)
    db.flush()
    db.add(ModelRecord(
        id="cap-test:model", provider_id=provider.id, name="model",
        display_name="Model", available=True, installed=True,
        capabilities={"tools": tools, "vision": vision, "streaming": True},
    ))
    db.commit()


def test_registry_shape(db):
    entries = list_capabilities(db)
    ids = {entry["id"] for entry in entries}
    assert {"code.reading", "code.editing", "browser.automation", "git.writes", "computer_use.control"} <= ids
    for entry in entries:
        assert entry["version"]
        assert "owning_agents" in entry
        assert "availability" in entry
        assert entry["id"] in CAPABILITY_IDS


def test_owner_and_unavailable_reasons(db):
    _seed_model(db, tools=True, vision=False)
    problems_owner = check_assignable(db, "coding", ["code.reading"])
    assert problems_owner == []
    # reviewer agent lacks write_file: not an owner of code.editing.
    problems = check_assignable(db, "reviewer", ["code.editing"])
    assert any("does not own" in problem for problem in problems)
    # vision trait unavailable -> vision.analysis unavailable even for orchestrator.
    vision_problems = check_assignable(db, "orchestrator", ["vision.analysis"])
    assert any("vision" in problem for problem in vision_problems)
    # browser.automation needs allow_browser permission (default off).
    browser_problems = check_assignable(db, "frontend", ["browser.automation"])
    assert any("allow_browser" in problem for problem in browser_problems)
    save_permissions(db, {"allow_browser": True})
    assert check_assignable(db, "frontend", ["browser.automation"]) == []


def test_unknown_capability_and_agent_views(db):
    problems = check_assignable(db, "coding", ["nope.capability"])
    assert any("unknown capability" in problem for problem in problems)
    owned = {entry["id"] for entry in capabilities_for_agent(db, "orchestrator")}
    assert {"code.reading", "delegation.parallel", "browser.fetch"} <= owned
    with pytest.raises(CapabilityError):
        assert_assignable(db, "reviewer", ["code.editing"])


def test_capabilities_api(client):
    response = client.get("/api/capabilities")
    assert response.status_code == 200
    ids = {entry["id"] for entry in response.json()}
    assert "code.reading" in ids
    check = client.post("/api/capabilities/assign-check", json={
        "agent_id": "reviewer", "capabilities": ["code.editing"],
    })
    assert check.status_code == 200
    assert check.json()["ok"] is False
    assert client.get("/api/capabilities/agents/no-such-agent").status_code == 404
