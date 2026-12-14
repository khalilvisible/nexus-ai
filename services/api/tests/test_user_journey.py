from __future__ import annotations

from app.database import SessionLocal
from app.models import MemoryEntry, Project
from app.models import Session as ChatSession
from app.services import agent_executor
from app.services.providers.base import ChatResult, ToolCall
from tests.test_agent_loop import _add_fake_model, _create_project, _wait_for_run


class JourneyAdapter:
    def __init__(self) -> None:
        self.calls = 0

    async def chat(self, messages, model, **kwargs):
        self.calls += 1
        if self.calls == 1:
            return ChatResult(
                content="",
                tool_calls=[
                    ToolCall(
                        id="call-journey-write",
                        name="write_file",
                        arguments={
                            "path": "journey.txt",
                            "content": "created by the journey test",
                        },
                    )
                ],
            )
        if self.calls == 2:
            return ChatResult(
                content="",
                tool_calls=[
                    ToolCall(
                        id="call-journey-command",
                        name="run_command",
                        arguments={"command": "node --version"},
                    )
                ],
            )
        return ChatResult(content="Journey complete.")


def test_user_journey_agent_checkpoint_and_restart(client, db, tmp_path, monkeypatch):
    model_id = _add_fake_model(db)
    project = _create_project(client, tmp_path)
    session_response = client.post(
        "/api/sessions",
        json={"project_id": project["id"], "title": "Journey session", "mode": "agent"},
    )
    assert session_response.status_code == 201
    session_id = session_response.json()["id"]
    monkeypatch.setattr(agent_executor, "get_adapter", lambda provider: JourneyAdapter())

    run = client.post(
        "/api/agents/runs",
        json={
            "project_id": project["id"],
            "session_id": session_id,
            "agent_id": "coding",
            "goal": "Create journey.txt and report the Node version",
            "model_id": model_id,
        },
    )
    assert run.status_code == 202
    finished = _wait_for_run(client, run.json()["id"], {"completed", "failed", "cancelled"})
    assert finished["status"] == "completed", finished

    assert (tmp_path / "journey.txt").read_text(encoding="utf-8") == "created by the journey test"
    checkpoint = client.post(
        "/api/commands/execute",
        json={
            "command": "/checkpoint",
            "project_id": project["id"],
            "session_id": session_id,
        },
    )
    assert checkpoint.status_code == 200
    assert "Checkpoint saved" in checkpoint.json()["message"]

    restored = client.get(f"/api/sessions/{session_id}")
    assert restored.status_code == 200
    messages = restored.json()["messages"]
    assert any("journey.txt" in message["content"] for message in messages)
    command_outputs = [
        message
        for message in messages
        if message["role"] == "tool" and message["tool_call_id"] == "call-journey-command"
    ]
    assert command_outputs
    assert "v" in command_outputs[0]["content"]

    with SessionLocal() as fresh:
        persisted_session = fresh.get(ChatSession, session_id)
        persisted_project = fresh.get(Project, project["id"])
        memories = (
            fresh.query(MemoryEntry)
            .filter(MemoryEntry.project_id == project["id"])
            .all()
        )
        assert persisted_session is not None
        assert persisted_project is not None
        assert any(memory.key.startswith("checkpoint-") for memory in memories)
