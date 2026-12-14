from __future__ import annotations

from app.models import AgentRun, AuditEvent, Message
from app.services import agent_executor
from app.services.providers.base import ChatResult, ToolCall
from tests.test_agent_loop import _add_fake_model, _create_project, _wait_for_run


class DelegatingAdapter:
    def __init__(self) -> None:
        self.calls: list[list[dict]] = []

    async def chat(self, messages, model, **kwargs):
        self.calls.append(messages)
        system = messages[0]["content"]
        if "autonomous software delivery orchestrator" in system:
            if not any(item.get("role") == "tool" for item in messages):
                return ChatResult(
                    content="",
                    tool_calls=[
                        ToolCall(
                            id="call-delegate",
                            name="delegate_task",
                            arguments={
                                "agent_id": "coding",
                                "task": "Inspect the workspace and report one finding.",
                            },
                        )
                    ],
                )
            return ChatResult(content="Integrated the sub-agent finding.")
        if "senior implementation engineer" in system:
            return ChatResult(content="child finding: the workspace is small.")
        return ChatResult(content="unexpected agent")


def test_orchestrator_delegates_to_a_subagent(client, db, tmp_path, monkeypatch):
    model_id = _add_fake_model(db)
    project = _create_project(client, tmp_path)
    adapter = DelegatingAdapter()
    monkeypatch.setattr(agent_executor, "get_adapter", lambda provider: adapter)

    run = client.post(
        "/api/agents/runs",
        json={
            "project_id": project["id"],
            "agent_id": "orchestrator",
            "goal": "Plan the work and delegate inspection",
            "model_id": model_id,
        },
    )
    assert run.status_code == 202
    finished = _wait_for_run(client, run.json()["id"], {"completed", "failed", "cancelled"})

    assert finished["status"] == "completed", finished
    assert finished["metrics"]["sub_agents"] == 1

    runs = db.query(AgentRun).all()
    child = next(
        item for item in runs if item.context.get("parent_run_id") == run.json()["id"]
    )
    assert child.agent_id == "coding"
    assert child.status == "completed"
    assert child.context["depth"] == 1

    tool_messages = [
        message
        for message in db.query(Message).all()
        if message.role == "tool" and message.tool_call_id == "call-delegate"
    ]
    assert tool_messages
    assert "child finding: the workspace is small" in tool_messages[0].content

    audits = db.query(AuditEvent).filter(AuditEvent.action == "agent.delegate").all()
    assert any(audit.resource == child.id for audit in audits)

    tree = client.get(f"/api/agents/runs/{run.json()['id']}/tree")
    assert tree.status_code == 200
    assert tree.json()["children"][0]["id"] == child.id
    assert tree.json()["children"][0]["agent_id"] == "coding"
