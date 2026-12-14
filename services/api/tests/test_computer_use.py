"""0.4.0 Phase C: Windows Computer Use safety gates and actions."""

from __future__ import annotations

import os

import pytest

from app.models import AuditEvent
from app.services import computer_use
from app.services.computer_use import (
    ComputerUseBlocked,
    perform_action,
    set_allowed_apps,
    set_emergency_stop,
)
from app.services.permissions import load_permissions, save_permissions


@pytest.fixture(autouse=True)
def _reset_state(db):
    perms = load_permissions(db)
    perms["allow_computer_use"] = False
    save_permissions(db, perms)
    set_emergency_stop(db, False)
    set_allowed_apps(db, [])
    yield


@pytest.mark.asyncio
async def test_disabled_by_default(db):
    with pytest.raises(ComputerUseBlocked, match="disabled"):
        await perform_action(db, "list_windows", {})


@pytest.mark.asyncio
async def test_emergency_stop_blocks_enabled_use(db):
    save_permissions(db, {"allow_computer_use": True})
    set_emergency_stop(db, True)
    with pytest.raises(ComputerUseBlocked, match="Emergency stop"):
        await perform_action(db, "list_windows", {})


@pytest.mark.asyncio
async def test_launch_requires_allowlist_and_confirmation(db, monkeypatch):
    save_permissions(db, {"allow_computer_use": True})
    launched = {}
    monkeypatch.setattr(computer_use, "_launch_process", lambda exe, args: launched.update(exe=exe) or {"launched": exe, "pid": 4242})
    with pytest.raises(ComputerUseBlocked, match="allowlist"):
        await perform_action(db, "launch_app", {"exe": "notepad.exe", "confirmed": True})
    set_allowed_apps(db, ["notepad.exe"])
    with pytest.raises(ComputerUseBlocked, match="confirmed"):
        await perform_action(db, "launch_app", {"exe": "C:\\Windows\\System32\\notepad.exe"})
    result = await perform_action(db, "launch_app", {"exe": "notepad.exe", "confirmed": True})
    assert result["ok"] is True and result["pid"] == 4242 and launched["exe"] == "notepad.exe"


@pytest.mark.asyncio
async def test_click_via_user32_seam_and_audit(db, monkeypatch):
    save_permissions(db, {"allow_computer_use": True})
    calls = []
    monkeypatch.setattr(
        computer_use, "_user32_action",
        lambda kind, payload: calls.append((kind, payload)) or {"clicked": [payload["x"], payload["y"]]},
    )
    result = await perform_action(db, "click", {"x": 10, "y": 20})
    assert result["ok"] is True
    assert calls == [("click", {"x": 10, "y": 20})]
    events = db.query(AuditEvent).filter(AuditEvent.action == "computer_use.action").all()
    assert events and events[-1].details["action"] == "click"


def test_computer_use_api_gates(client, db):
    status = client.get("/api/computer-use/status")
    assert status.status_code == 200
    assert status.json()["emergency_stop"] is False
    blocked = client.post("/api/computer-use/actions", json={"action": "list_windows"})
    assert blocked.status_code == 403


@pytest.mark.skipif(os.environ.get("NEXUS_LIVE_COMPUTER_USE") != "1", reason="live computer use disabled (NEXUS_LIVE_COMPUTER_USE=1)")
@pytest.mark.asyncio
async def test_live_list_windows_and_capture(db):
    save_permissions(db, {"allow_computer_use": True})
    result = await perform_action(db, "list_windows", {})
    assert result["ok"] is True and isinstance(result["windows"], list)
    capture = await perform_action(db, "capture", {})
    assert os.path.isfile(capture["capture"]["path"])
