"""0.4.0 Phase A/F: persistence, recovery, pause/resume, retry bounds.

A "restart" is simulated by a brand-new orchestrator instance over the same
database (the test DB from conftest), plus cancelling the live asyncio task
the way a process kill would leave rows behind.
"""

from __future__ import annotations

import asyncio
import sys
import time
from pathlib import Path

import pytest

from app.database import SessionLocal
from app.models import AgentRun, Message, MultiAgentRun, WorkflowRun
from app.models import Session as ChatSession
from app.services.multi_agent import MultiAgentError, MultiAgentOrchestrator


def _agent(task_id, deps=None, prompt="do work", **extra):
    task = {"id": task_id, "kind": "agent", "agent_id": "coding", "prompt": prompt,
            "depends_on": deps or []}
    task.update(extra)
    return task


async def _wait_until(predicate, timeout=20.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if predicate():
            return True
        await asyncio.sleep(0.1)
    return predicate()


@pytest.mark.asyncio
async def test_resume_after_simulated_restart_skips_completed(db):
    gate = asyncio.Event()
    calls_first: list[str] = []

    async def runner1(task, blackboard, context):
        calls_first.append(task["id"])
        if task["id"] == "b":
            await gate.wait()
            return "b-result"
        return f"result-{task['id']}"

    orch1 = MultiAgentOrchestrator(runner=runner1)
    state = orch1.start([_agent("a"), _agent("b", ["a"])])
    run_id = state["id"]
    assert await _wait_until(lambda: (s := orch1.get(run_id)) and s["tasks"]["a"]["status"] == "completed"
                             and s["tasks"]["b"]["status"] == "running")
    # Simulate process death: kill the live task without pausing/cancelling the run.
    orch1._live_tasks[run_id].cancel()
    assert await _wait_until(lambda: (s := orch1.get(run_id)) and s["status"] == "interrupted")
    snapshot = orch1.get(run_id)
    assert snapshot["tasks"]["a"]["status"] == "completed"
    assert snapshot["blackboard"]["a"] == "result-a"

    calls_second: list[str] = []

    async def runner2(task, blackboard, context):
        calls_second.append(task["id"])
        assert blackboard.get("a") == "result-a"  # blackboard survived the restart
        return "b-result"

    orch2 = MultiAgentOrchestrator(runner=runner2)
    assert orch2.recover_interrupted() == 0  # already reconciled by the crash handler
    orch2.resume(run_id)
    assert await _wait_until(lambda: (s := orch2.get(run_id)) and s["status"] == "completed")
    # `a` was completed before the crash: never re-run (idempotency).
    assert calls_second == ["b"]
    final = orch2.get(run_id)
    assert final["blackboard"] == {"a": "result-a", "b": "b-result"}


@pytest.mark.asyncio
async def test_checkpoint_harvest_avoids_duplicate_agent_run(db):
    gate = asyncio.Event()
    calls: list[str] = []

    async def runner1(task, blackboard, context):
        calls.append(task["id"])
        checkpoint = context.get("_checkpoint")
        if callable(checkpoint):
            # pretend the agent runner started a real AgentRun then stalls
            checkpoint({"agent_run_id": "seeded-agent-run", "stage": "agent_started"})
        await gate.wait()
        return "should-not-happen"

    orch1 = MultiAgentOrchestrator(runner=runner1)
    run_id = orch1.start([_agent("only")])["id"]
    assert await _wait_until(lambda: (s := orch1.get(run_id)) and s["tasks"]["only"]["status"] == "running"
                             and s["tasks"]["only"]["agent_run_id"] == "seeded-agent-run")

    # Seed the completed AgentRun the checkpoint points at.
    with SessionLocal() as session:
        chat = ChatSession(title="seed", mode="agent", status="completed")
        session.add(chat)
        session.flush()
        session.add(Message(session_id=chat.id, role="assistant", content="harvested-output"))
        session.add(AgentRun(id="seeded-agent-run", session_id=chat.id, agent_id="coding",
                             goal="only", status="completed", metrics={"tool_calls": 3}))
        session.commit()

    orch1._live_tasks[run_id].cancel()
    assert await _wait_until(lambda: (s := orch1.get(run_id)) and s["status"] == "interrupted")

    calls2: list[str] = []

    async def runner2(task, blackboard, context):
        calls2.append(task["id"])
        return "fresh-run"

    orch2 = MultiAgentOrchestrator(runner=runner2)
    orch2.resume(run_id)
    assert await _wait_until(lambda: (s := orch2.get(run_id)) and s["status"] == "completed")
    final = orch2.get(run_id)
    assert calls2 == []  # harvested, not re-executed
    assert final["tasks"]["only"]["result"]["output"] == "harvested-output"
    assert final["tasks"]["only"]["result"]["harvested"] is True


@pytest.mark.asyncio
async def test_pause_then_resume(db):
    calls: list[str] = []
    release_b = asyncio.Event()

    async def runner(task, blackboard, context):
        calls.append(task["id"])
        if task["id"] == "b" and calls.count("b") == 1:
            await release_b.wait()
        return f"result-{task['id']}"

    orch = MultiAgentOrchestrator(runner=runner)
    run_id = orch.start([_agent("a"), _agent("b", ["a"])])["id"]
    assert await _wait_until(lambda: (s := orch.get(run_id)) and s["tasks"]["b"]["status"] == "running")
    assert orch.pause(run_id) is True
    assert await _wait_until(
        lambda: (s := orch.get(run_id))
        and s["status"] == "paused"
        and s["tasks"]["b"]["status"] == "interrupted"
    )
    paused = orch.get(run_id)
    assert paused["tasks"]["a"]["status"] == "completed"
    assert paused["tasks"]["b"]["status"] == "interrupted"

    orch.resume(run_id)
    assert await _wait_until(lambda: (s := orch.get(run_id)) and s["status"] == "completed")
    assert calls.count("a") == 1
    assert calls.count("b") == 2  # interrupted attempt + resumed attempt


@pytest.mark.asyncio
async def test_retry_bounds_and_force(db):
    attempts = {"n": 0}

    async def runner(task, blackboard, context):
        attempts["n"] += 1
        if attempts["n"] < 3:
            raise RuntimeError("transient failure")
        return "finally-ok"

    orch = MultiAgentOrchestrator(runner=runner)
    state = await orch.execute([_agent("a", max_attempts=2)], on_failure="continue")
    assert state["status"] == "failed"
    assert state["tasks"]["a"]["attempts"] == 1

    run_id = state["id"]
    orch.retry_task(run_id, "a")
    state_id = run_id
    orch.resume(state_id)
    assert await _wait_until(lambda: (s := orch.get(state_id)) and s["status"] == "failed")
    assert orch.get(state_id)["tasks"]["a"]["attempts"] == 2

    with pytest.raises(MultiAgentError, match="exhausted"):
        orch.retry_task(state_id, "a")
    orch.retry_task(state_id, "a", force=True)
    orch.resume(state_id)
    assert await _wait_until(lambda: (s := orch.get(state_id)) and s["status"] == "completed")
    assert orch.get(state_id)["tasks"]["a"]["result"] == "finally-ok"
    assert attempts["n"] == 3


@pytest.mark.asyncio
async def test_recover_interrupted_marks_orphans(db):
    orch = MultiAgentOrchestrator(runner=lambda task, bb, ctx: asyncio.sleep(0))
    run_id = orch._create_run([_agent("a")], project_id=None, synthesizer_agent_id=None,
                              synthesizer_prompt=None, on_failure="fail_fast", context={})
    with SessionLocal() as session:
        run = session.get(MultiAgentRun, run_id)
        run.status = "running"
        task = run.tasks[0]
        task.status = "running"
        task.checkpoint = {"agent_run_id": "still-linked"}
        session.commit()
    fresh = MultiAgentOrchestrator(runner=lambda task, bb, ctx: asyncio.sleep(0))
    assert fresh.recover_interrupted() == 1
    state = fresh.get(run_id)
    assert state["status"] == "interrupted"
    assert state["tasks"]["a"]["status"] == "interrupted"
    assert state["tasks"]["a"]["checkpoint"]["agent_run_id"] == "still-linked"


def _wait_for_status(client, url: str, wanted: str, timeout=30.0) -> dict:
    deadline = time.time() + timeout
    last = {}
    while time.time() < deadline:
        last = client.get(url).json()
        if last.get("status") == wanted:
            return last
        time.sleep(0.4)
    return last


def test_workflow_resume_skips_completed_nodes(client, db, tmp_path: Path):
    from app.services.permissions import save_permissions

    save_permissions(db, {"command_mode": "full"})
    project = client.post("/api/projects", json={
        "name": "WF Resume", "path": str(tmp_path), "description": "",
    }).json()
    workflow = client.post("/api/workflows", json={
        "name": "Resume test",
        "description": "",
        "definition": {
            "nodes": [
                {"id": "start", "type": "start", "config": {}},
                {"id": "fs1", "type": "filesystem", "config": {"action": "write", "path": "a.txt", "content": "SHOULD_NOT_RUN"}},
                {"id": "fs2", "type": "filesystem", "config": {"action": "write", "path": "b.txt", "content": "second"}},
                {"id": "end", "type": "end", "config": {}},
            ],
            "edges": [
                {"from": "start", "to": "fs1"},
                {"from": "fs1", "to": "fs2"},
                {"from": "fs2", "to": "end"},
            ],
        },
    })
    assert workflow.status_code in (200, 201), workflow.text
    workflow_id = workflow.json()["id"]

    (tmp_path / "a.txt").write_text("ORIGINAL", encoding="utf-8")
    with SessionLocal() as session:
        run = WorkflowRun(
            workflow_id=workflow_id,
            status="interrupted",
            context={"project_id": project["id"]},
            node_states={
                "start": {"status": "completed"},
                "fs1": {"status": "completed"},
                "fs2": {"status": "running"},
            },
        )
        session.add(run)
        session.commit()
        run_id = run.id

    resumed = client.post(f"/api/workflows/runs/{run_id}/resume")
    assert resumed.status_code == 200, resumed.text
    final = _wait_for_status(client, f"/api/workflows/runs/{run_id}", "completed")
    assert final["status"] == "completed", final
    assert (tmp_path / "a.txt").read_text(encoding="utf-8") == "ORIGINAL"  # fs1 not re-run
    assert (tmp_path / "b.txt").read_text(encoding="utf-8") == "second"


def test_workflow_loop_node_repeats_body(client, db, tmp_path: Path):
    from app.services.permissions import save_permissions

    save_permissions(db, {"command_mode": "full"})
    project_dir = tmp_path / "loop-proj"
    project_dir.mkdir()
    (project_dir / "bump.py").write_text("open('count.txt', 'a').write('x')\n", encoding="utf-8")
    project = client.post("/api/projects", json={
        "name": "WF Loop", "path": str(project_dir), "description": "",
    })
    assert project.status_code == 201, project.text
    project_id = project.json()["id"]

    workflow = client.post("/api/workflows", json={
        "name": "Loop test",
        "description": "",
        "definition": {
            "nodes": [
                {"id": "start", "type": "start", "config": {}},
                {"id": "loop1", "type": "loop", "config": {"times": 3}},
                {"id": "bump", "type": "command", "config": {"command": f'"{sys.executable}" bump.py'}},
                {"id": "end", "type": "end", "config": {}},
            ],
            "edges": [
                {"from": "start", "to": "loop1"},
                {"from": "loop1", "to": "bump"},
                {"from": "bump", "to": "end"},
            ],
        },
    })
    assert workflow.status_code in (200, 201), workflow.text
    started = client.post(f"/api/workflows/{workflow.json()['id']}/run",
                          json={"project_id": project_id})
    assert started.status_code == 202, started.text
    run_id = started.json()["id"]
    final = _wait_for_status(client, f"/api/workflows/runs/{run_id}", "completed")
    assert final["status"] == "completed", final
    assert (project_dir / "count.txt").read_text(encoding="utf-8") == "xxx"
    assert final["node_states"]["loop1"]["iterations"] == 3
