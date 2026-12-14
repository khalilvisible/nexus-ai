from __future__ import annotations

from sqlalchemy import inspect

from app.database import engine, init_db
from app.models import AgentRun, Message, RunEvent
from app.models import Session as ChatSession


def _index_columns(table: str) -> set[tuple[str, ...]]:
    inspector = inspect(engine)
    return {tuple(index["column_names"]) for index in inspector.get_indexes(table)}


def test_hot_path_indexes_exist():
    init_db()

    assert ("session_id", "created_at") in _index_columns("messages")
    assert ("run_id", "created_at") in _index_columns("run_events")
    assert ("project_id", "created_at") in _index_columns("agent_runs")
    assert ("session_id", "created_at") in _index_columns("agent_runs")
    assert ("provider_id", "available") in _index_columns("models")
    assert ("project_id", "scope") in _index_columns("memory_entries")


def test_session_list_can_omit_messages(client, db):
    session = ChatSession(title="Optimized session")
    db.add(session)
    db.commit()
    db.add(Message(session_id=session.id, role="user", content="hidden on list"))
    db.commit()

    listed = next(
        item
        for item in client.get("/api/sessions", params={"include_messages": "false"}).json()
        if item["id"] == session.id
    )
    assert listed["messages"] == []

    detail = client.get(f"/api/sessions/{session.id}").json()
    assert len(detail["messages"]) == 1


def test_agent_run_list_can_omit_events(client, db):
    run = AgentRun(agent_id="coding", goal="Optimized run", status="completed")
    db.add(run)
    db.commit()
    db.add(RunEvent(run_id=run.id, type="status", payload={"status": "completed"}))
    db.commit()

    listed = next(
        item
        for item in client.get("/api/agents/runs", params={"include_events": "false"}).json()
        if item["id"] == run.id
    )
    assert listed["events"] == []

    detail = client.get(f"/api/agents/runs/{run.id}").json()
    assert len(detail["events"]) == 1


def test_sqlite_busy_timeout_is_configured():
    with engine.connect() as connection:
        assert connection.exec_driver_sql("PRAGMA busy_timeout").scalar() == 5000
