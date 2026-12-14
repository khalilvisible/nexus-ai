from __future__ import annotations

import time
import uuid
from datetime import UTC, datetime, timedelta

import pytest

from app.models import AuditEvent, Message, RunEvent
from app.models import Session as ChatSession
from app.services import agent_executor, compaction
from app.services.compaction import (
    TRIM_MARKER,
    compaction_cut,
    estimate_history_tokens,
    history_token_budget,
    trim_history,
)
from app.services.providers.base import ChatResult


def _message(role: str, content: str = "", *, tool_calls=None, tool_call_id=None) -> Message:
    return Message(
        id=uuid.uuid4().hex,
        session_id="session",
        role=role,
        content=content,
        tool_calls=tool_calls or [],
        tool_call_id=tool_call_id,
    )


def test_token_estimation_uses_character_heuristic():
    messages = [_message("user", "a" * 400), _message("assistant", "b" * 200)]
    assert estimate_history_tokens(messages) == 150


def test_history_budget_honours_model_context_length(monkeypatch):
    monkeypatch.setattr(compaction.settings, "context_token_budget", 8000)

    class Model:
        context_length = 4000

    assert history_token_budget(Model()) == 2400
    assert history_token_budget(None) == 6000


def test_compaction_cut_keeps_recent_messages():
    messages = [_message("user", str(index)) for index in range(8)]
    assert compaction_cut(messages, 3) == 5
    assert compaction_cut(messages, 8) is None


def test_compaction_cut_never_keeps_an_orphan_tool_result():
    messages = [
        _message("user", "one"),
        _message("assistant", "", tool_calls=[{"id": "c1", "arguments": {}}]),
        _message("tool", "result", tool_call_id="c1"),
        _message("user", "two"),
        _message("assistant", "", tool_calls=[{"id": "c2", "arguments": {}}]),
        _message("tool", "result", tool_call_id="c2"),
        _message("user", "three"),
        _message("assistant", "answer"),
    ]
    cut = compaction_cut(messages, 3)
    assert cut == 6
    assert [message.role for message in messages[cut:]] == ["user", "assistant"]


def test_compaction_cut_skips_incomplete_tool_groups():
    messages = [
        _message("user", "one"),
        _message("assistant", "", tool_calls=[{"id": "c1", "arguments": {}}]),
        _message("tool", "result", tool_call_id="c1"),
        _message("user", "two"),
        _message("assistant", "", tool_calls=[{"id": "c2", "arguments": {}}]),
        _message("tool", "result", tool_call_id="c2"),
        _message("user", "three"),
        _message("assistant", "answer"),
    ]
    assert compaction_cut(messages, 4) == 6
    assert compaction_cut(messages, 3) == 6


def test_trim_history_drops_oldest_and_adds_marker():
    messages = [
        {"role": "user", "content": "x" * 400},
        {"role": "assistant", "content": "y" * 400},
        {"role": "user", "content": "z" * 400},
        {"role": "assistant", "content": "w" * 400},
    ]
    trimmed = trim_history(messages, 250)
    assert trimmed[0] == {"role": "user", "content": TRIM_MARKER}
    assert trimmed[1:] == messages[-2:]


def test_trim_history_returns_input_when_within_budget():
    messages = [{"role": "user", "content": "short"}]
    assert trim_history(messages, 100) == messages


def test_trim_history_keeps_tool_call_groups_together():
    messages = [
        {"role": "user", "content": "x" * 400},
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [{"id": "c1", "arguments": {"path": "a"}}],
        },
        {"role": "tool", "content": "y" * 400, "tool_call_id": "c1"},
        {"role": "user", "content": "z" * 100},
    ]

    trimmed = trim_history(messages, 200)

    assert trimmed[0]["content"] == TRIM_MARKER
    assert [message["role"] for message in trimmed[1:]] == ["assistant", "tool", "user"]


def test_trim_history_never_starts_with_an_orphan_tool_result():
    messages = [
        {"role": "user", "content": "x" * 400},
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [{"id": "c1", "arguments": {"path": "a"}}],
        },
        {"role": "tool", "content": "y" * 400, "tool_call_id": "c1"},
    ]

    trimmed = trim_history(messages, 10)

    assert trimmed[0]["content"] == TRIM_MARKER
    assert [message["role"] for message in trimmed[1:]] == ["assistant", "tool"]


class SummaryAdapter:
    def __init__(self, summary: str = "compact summary") -> None:
        self.summary = summary
        self.calls: list[list[dict]] = []

    async def chat(self, messages, model, **kwargs):
        self.calls.append(messages)
        return ChatResult(content=self.summary)


def _add_session(db, project_id: str | None, model_id: str) -> ChatSession:
    session = ChatSession(
        project_id=project_id,
        title="Long session",
        mode="agent",
        status="idle",
        model_id=model_id,
    )
    db.add(session)
    db.commit()
    return session


def _add_messages(db, session: ChatSession, count: int, size: int = 200) -> None:
    base = datetime.now(UTC)
    for index in range(count):
        db.add(
            Message(
                session_id=session.id,
                role="user" if index % 2 == 0 else "assistant",
                content=f"message {index} " + "x" * size,
                created_at=base + timedelta(seconds=index),
            )
        )
    db.commit()


@pytest.mark.asyncio
async def test_compact_session_summarizes_and_deletes_older_messages(db):
    session = _add_session(db, None, "model")
    _add_messages(db, session, 10)
    adapter = SummaryAdapter("a fresh summary")

    result = await compaction.compact_session(db, session, adapter, "model", keep=4)

    assert result is not None
    assert result["removed_messages"] == 6
    assert session.summary == "a fresh summary"
    assert len(compaction.session_messages(db, session.id)) == 4
    assert "Existing summary" not in adapter.calls[0][1]["content"]


@pytest.mark.asyncio
async def test_compact_session_carries_forward_previous_summary(db):
    session = _add_session(db, None, "model")
    session.summary = "earlier summary"
    _add_messages(db, session, 10)
    adapter = SummaryAdapter("combined summary")

    result = await compaction.compact_session(db, session, adapter, "model", keep=4)

    assert result is not None
    assert "earlier summary" in adapter.calls[0][1]["content"]
    assert session.summary == "combined summary"


class AutoCompactionAdapter:
    def __init__(self) -> None:
        self.calls: list[list[dict]] = []

    async def chat(self, messages, model, **kwargs):
        self.calls.append(messages)
        if len(self.calls) == 1:
            return ChatResult(content="automatic summary")
        return ChatResult(content="task complete", usage={"prompt_tokens": 5})


def _wait_for_run(client, run_id: str, timeout: float = 15.0) -> dict:
    deadline = time.monotonic() + timeout
    last: dict = {}
    while time.monotonic() < deadline:
        response = client.get(f"/api/agents/runs/{run_id}")
        assert response.status_code == 200
        last = response.json()
        if last["status"] in {"completed", "failed", "cancelled"}:
            return last
        time.sleep(0.05)
    raise AssertionError(f"Run did not finish: {last}")


def test_agent_run_auto_compacts_an_oversized_session(client, db, tmp_path, monkeypatch):
    from tests.test_agent_loop import _add_fake_model, _create_project

    monkeypatch.setattr(compaction.settings, "context_token_budget", 500)
    model_id = _add_fake_model(db)
    project = _create_project(client, tmp_path)
    session = _add_session(db, project["id"], model_id)
    _add_messages(db, session, 10, size=400)
    adapter = AutoCompactionAdapter()
    monkeypatch.setattr(agent_executor, "get_adapter", lambda provider: adapter)

    run = client.post(
        "/api/agents/runs",
        json={
            "project_id": project["id"],
            "session_id": session.id,
            "agent_id": "coding",
            "goal": "message 9 " + "x" * 400,
            "model_id": model_id,
        },
    )
    assert run.status_code == 202
    finished = _wait_for_run(client, run.json()["id"])

    assert finished["status"] == "completed", finished
    db.refresh(session)
    assert session.summary == "automatic summary"
    assert len(compaction.session_messages(db, session.id)) == 7
    assert len(adapter.calls) == 2
    system_prompt = adapter.calls[1][0]["content"]
    assert "Previous conversation summary:\nautomatic summary" in system_prompt

    events = list(
        db.query(RunEvent).filter(RunEvent.run_id == run.json()["id"]).all()
    )
    compacted = next(event for event in events if event.type == "context_compacted")
    assert compacted.payload["removed_messages"] == 5
    audits = db.query(AuditEvent).filter(AuditEvent.action == "session.compact").all()
    assert any(audit.details.get("source") == "automatic" for audit in audits)


def test_agent_run_skips_compaction_for_small_sessions(client, db, tmp_path, monkeypatch):
    from tests.test_agent_loop import _add_fake_model, _create_project

    monkeypatch.setattr(compaction.settings, "context_token_budget", 32_000)
    model_id = _add_fake_model(db)
    project = _create_project(client, tmp_path)
    session = _add_session(db, project["id"], model_id)
    _add_messages(db, session, 3, size=20)
    adapter = AutoCompactionAdapter()
    monkeypatch.setattr(agent_executor, "get_adapter", lambda provider: adapter)

    run = client.post(
        "/api/agents/runs",
        json={
            "project_id": project["id"],
            "session_id": session.id,
            "agent_id": "coding",
            "goal": "message 2 " + "x" * 20,
            "model_id": model_id,
        },
    )
    assert run.status_code == 202
    finished = _wait_for_run(client, run.json()["id"])

    assert finished["status"] == "completed", finished
    assert session.summary == ""
    assert len(adapter.calls) == 1
    compacted = (
        db.query(RunEvent)
        .filter(
            RunEvent.run_id == run.json()["id"],
            RunEvent.type == "context_compacted",
        )
        .first()
    )
    assert compacted is None


def test_manual_compact_command_uses_shared_service(client, db, tmp_path, monkeypatch):
    from app.routers import commands
    from tests.test_agent_loop import _add_fake_model, _create_project

    model_id = _add_fake_model(db)
    project = _create_project(client, tmp_path)
    session = _add_session(db, project["id"], model_id)
    _add_messages(db, session, 10, size=100)
    adapter = SummaryAdapter("manual summary")
    monkeypatch.setattr(commands, "get_adapter", lambda provider: adapter)

    response = client.post(
        "/api/commands/execute",
        json={
            "command": "/compact",
            "session_id": session.id,
            "project_id": project["id"],
        },
    )

    assert response.status_code == 200
    assert "Compacted 6 messages" in response.json()["message"]
    db.refresh(session)
    assert session.summary == "manual summary"
    assert len(compaction.session_messages(db, session.id)) == 4


class FailingCompactionAdapter:
    def __init__(self) -> None:
        self.calls = 0

    async def chat(self, messages, model, **kwargs):
        self.calls += 1
        if self.calls == 1:
            raise RuntimeError("summary endpoint unavailable")
        return ChatResult(content="recovered after trimming")


def test_agent_run_survives_compaction_failure(client, db, tmp_path, monkeypatch):
    from tests.test_agent_loop import _add_fake_model, _create_project

    monkeypatch.setattr(compaction.settings, "context_token_budget", 500)
    model_id = _add_fake_model(db)
    project = _create_project(client, tmp_path)
    session = _add_session(db, project["id"], model_id)
    _add_messages(db, session, 10, size=400)
    monkeypatch.setattr(
        agent_executor, "get_adapter", lambda provider: FailingCompactionAdapter()
    )

    run = client.post(
        "/api/agents/runs",
        json={
            "project_id": project["id"],
            "session_id": session.id,
            "agent_id": "coding",
            "goal": "keep working",
            "model_id": model_id,
        },
    )
    finished = _wait_for_run(client, run.json()["id"])

    assert finished["status"] == "completed", finished
    db.refresh(session)
    assert session.summary == ""
    failed = (
        db.query(RunEvent)
        .filter(
            RunEvent.run_id == run.json()["id"],
            RunEvent.type == "context_compaction_failed",
        )
        .first()
    )
    assert failed is not None
    assert "summary endpoint unavailable" in failed.payload["message"]
