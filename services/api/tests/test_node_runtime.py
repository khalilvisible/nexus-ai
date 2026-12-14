from __future__ import annotations

import pytest

from app.models import AgentRun, Project
from app.models import Session as ChatSession
from app.services import batch as batch_module
from app.services import node_runtime
from app.services.batch import BatchExecutor


def test_resolve_node_prefers_explicit_setting(monkeypatch, tmp_path):
    fake = tmp_path / "node"
    fake.write_text("", encoding="utf-8")
    monkeypatch.setattr(node_runtime.settings, "node_path", fake)
    monkeypatch.setattr(node_runtime.shutil, "which", lambda name: "/usr/bin/node")

    assert node_runtime.resolve_node() == str(fake)


def test_resolve_node_ignores_missing_explicit_setting(monkeypatch, tmp_path):
    monkeypatch.setattr(node_runtime.settings, "node_path", tmp_path / "missing-node")
    monkeypatch.setattr(node_runtime, "_bundled_candidates", lambda: [])
    monkeypatch.setattr(node_runtime.shutil, "which", lambda name: "/usr/bin/node")

    assert node_runtime.resolve_node() == "/usr/bin/node"


def test_resolve_node_returns_none_when_unavailable(monkeypatch, tmp_path):
    monkeypatch.setattr(node_runtime.settings, "node_path", None)
    monkeypatch.setattr(node_runtime, "_bundled_candidates", lambda: [])
    monkeypatch.setattr(node_runtime.shutil, "which", lambda name: None)

    assert node_runtime.resolve_node() is None
    assert not node_runtime.node_available()


@pytest.mark.asyncio
async def test_batch_degrades_gracefully_without_node(db, tmp_path, monkeypatch):
    monkeypatch.setattr(batch_module, "resolve_node", lambda: None)
    project = Project(name="NoNode", path=str(tmp_path))
    db.add(project)
    db.commit()
    session = ChatSession(project_id=project.id, title="s", mode="agent", status="idle")
    db.add(session)
    db.commit()
    run = AgentRun(
        session_id=session.id, project_id=project.id, agent_id="coding",
        goal="g", status="running",
    )
    db.add(run)
    db.commit()
    executor = BatchExecutor(tmp_path, permissions={"command_mode": "safe"}, db=db, run=run)

    result = await executor.execute("await nexus.listDirectory('.');", timeout=10)

    assert not result.ok
    assert "Node.js 22+" in result.output
    assert result.data["node_available"] is False
