from __future__ import annotations

import asyncio
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path

from app.services import agent_executor
from app.services.providers.base import ChatResult, ToolCall


def _add_fake_model(db) -> str:
    from app.models import ModelRecord, ProviderConfig

    suffix = uuid.uuid4().hex[:8]
    provider = ProviderConfig(
        id=f"fake-provider-{suffix}",
        name="Fake Provider",
        kind="openai_compatible",
        base_url="http://127.0.0.1:9/v1",
        enabled=True,
        is_local=False,
    )
    db.add(provider)
    db.flush()
    model = ModelRecord(
        id=f"fake-model-{suffix}",
        provider_id=provider.id,
        name="fake-model",
        display_name="Fake Model",
        family="test",
        capabilities={"tools": True},
        installed=True,
        available=True,
        last_seen_at=datetime.now(UTC),
    )
    db.add(model)
    db.commit()
    return model.id


def _wait_for_run(client, run_id: str, statuses: set[str], timeout: float = 15.0) -> dict:
    deadline = time.monotonic() + timeout
    last: dict = {}
    while time.monotonic() < deadline:
        response = client.get(f"/api/agents/runs/{run_id}")
        assert response.status_code == 200
        last = response.json()
        if last["status"] in statuses:
            return last
        time.sleep(0.05)
    raise AssertionError(f"Run did not reach {statuses}: {last}")


class WriteFileAdapter:
    def __init__(self, provider=None) -> None:
        self.provider = provider
        self.calls = 0

    async def chat(self, messages, model, **kwargs):
        self.calls += 1
        if self.calls == 1:
            return ChatResult(
                content="",
                tool_calls=[
                    ToolCall(
                        id="call-write",
                        name="write_file",
                        arguments={"path": "agent-output.txt", "content": "written by agent"},
                    )
                ],
            )
        return ChatResult(
            content="Created agent-output.txt and verified the file contents.",
            usage={"prompt_tokens": 12, "completion_tokens": 6},
        )


class ApprovalAdapter:
    def __init__(self, provider=None) -> None:
        self.provider = provider
        self.calls = 0

    async def chat(self, messages, model, **kwargs):
        self.calls += 1
        if self.calls == 1:
            return ChatResult(
                content="",
                tool_calls=[
                    ToolCall(
                        id="call-approval",
                        name="run_command",
                        arguments={"command": "echo approval-flow && echo done"},
                    )
                ],
            )
        return ChatResult(content="Command approved and executed.")


class SlowAdapter:
    def __init__(self, provider=None) -> None:
        self.provider = provider

    async def chat(self, messages, model, **kwargs):
        await asyncio.sleep(30)
        return ChatResult(content="too late")


def _create_project(client, tmp_path: Path) -> dict:
    response = client.post(
        "/api/projects", json={"name": f"Agent {uuid.uuid4().hex[:6]}", "path": str(tmp_path)}
    )
    assert response.status_code == 201
    return response.json()


def test_agent_executes_tool_and_completes(client, db, tmp_path, monkeypatch):
    model_id = _add_fake_model(db)
    project = _create_project(client, tmp_path)
    monkeypatch.setattr(agent_executor, "get_adapter", lambda provider: WriteFileAdapter(provider))

    run = client.post(
        "/api/agents/runs",
        json={
            "project_id": project["id"],
            "agent_id": "coding",
            "goal": "Create agent-output.txt containing a greeting",
            "model_id": model_id,
        },
    )
    assert run.status_code == 202
    finished = _wait_for_run(client, run.json()["id"], {"completed", "failed", "cancelled"})

    assert finished["status"] == "completed", finished
    assert finished["progress"] == 100
    assert (tmp_path / "agent-output.txt").read_text(encoding="utf-8") == "written by agent"
    assert finished["metrics"]["tool_calls"] == 1


def test_agent_pauses_for_approval_and_resumes(client, db, tmp_path, monkeypatch):
    model_id = _add_fake_model(db)
    project = _create_project(client, tmp_path)
    adapter = ApprovalAdapter()
    monkeypatch.setattr(agent_executor, "get_adapter", lambda provider: adapter)

    run = client.post(
        "/api/agents/runs",
        json={
            "project_id": project["id"],
            "agent_id": "coding",
            "goal": "Run a command that needs approval",
            "model_id": model_id,
        },
    )
    run_id = run.json()["id"]
    waiting = _wait_for_run(client, run_id, {"waiting_approval", "failed", "cancelled"})
    assert waiting["status"] == "waiting_approval", waiting

    approvals = client.get("/api/agents/approvals")
    assert approvals.status_code == 200
    approval = next(item for item in approvals.json() if item["run_id"] == run_id)
    assert approval["tool_name"] == "run_command"

    decision = client.post(
        f"/api/agents/approvals/{approval['id']}/decision",
        json={"approved": True, "reason": "test approval"},
    )
    assert decision.status_code == 200
    finished = _wait_for_run(client, run_id, {"completed", "failed", "cancelled"})
    assert finished["status"] == "completed", finished


def test_agent_can_be_cancelled(client, db, tmp_path, monkeypatch):
    model_id = _add_fake_model(db)
    project = _create_project(client, tmp_path)
    monkeypatch.setattr(agent_executor, "get_adapter", lambda provider: SlowAdapter(provider))

    run = client.post(
        "/api/agents/runs",
        json={
            "project_id": project["id"],
            "agent_id": "coding",
            "goal": "Wait for a long time",
            "model_id": model_id,
        },
    )
    run_id = run.json()["id"]
    _wait_for_run(client, run_id, {"running", "waiting_approval"})

    cancelled = client.post(f"/api/agents/runs/{run_id}/cancel")
    assert cancelled.status_code == 200
    finished = _wait_for_run(client, run_id, {"cancelled", "completed", "failed"})
    assert finished["status"] == "cancelled", finished


def test_agent_requires_an_available_model(client, tmp_path):
    project = _create_project(client, tmp_path)

    run = client.post(
        "/api/agents/runs",
        json={
            "project_id": project["id"],
            "agent_id": "coding",
            "goal": "do work",
            "model_id": "missing-model-id",
        },
    )
    run_id = run.json()["id"]
    finished = _wait_for_run(client, run_id, {"completed", "failed", "cancelled"})

    assert finished["status"] == "failed", finished
    assert "model" in (finished["error"] or "").lower()
