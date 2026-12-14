from __future__ import annotations

import asyncio
import subprocess
import time
from pathlib import Path

import pytest

from app.services.multi_agent import MultiAgentError, MultiAgentOrchestrator, plan_levels


def _agent(task_id: str, deps: list[str] | None = None, prompt: str = "do work") -> dict:
    return {"id": task_id, "kind": "agent", "agent_id": "coding", "prompt": prompt,
            "depends_on": deps or []}


def test_plan_levels_diamond():
    levels = plan_levels([
        _agent("c", ["b1", "b2"]),
        _agent("a"),
        _agent("b2", ["a"]),
        _agent("b1", ["a"]),
    ])
    assert levels == [["a"], ["b1", "b2"], ["c"]]


def test_plan_levels_rejects_cycle_unknown_and_duplicate():
    with pytest.raises(MultiAgentError, match="cycle"):
        plan_levels([_agent("a", ["b"]), _agent("b", ["a"])])
    with pytest.raises(MultiAgentError, match="unknown"):
        plan_levels([_agent("a", ["missing"])])
    with pytest.raises(MultiAgentError, match="Duplicate"):
        plan_levels([_agent("a"), _agent("a")])
    with pytest.raises(MultiAgentError, match="itself"):
        plan_levels([_agent("a", ["a"])])


@pytest.mark.asyncio
async def test_parallel_execution_and_blackboard():
    concurrency = {"current": 0, "max": 0}
    seen_prompts: dict[str, str] = {}

    async def fake_runner(task, blackboard, context):
        concurrency["current"] += 1
        concurrency["max"] = max(concurrency["max"], concurrency["current"])
        seen_prompts[task["id"]] = task["prompt"]
        await asyncio.sleep(0.25)
        concurrency["current"] -= 1
        return f"result-{task['id']}"

    orchestrator = MultiAgentOrchestrator(runner=fake_runner, max_concurrency=3)
    state = await orchestrator.execute([
        _agent("a"),
        _agent("b"),
        _agent("c", ["a", "b"], prompt="combine {{a}} and {{b}}"),
    ])

    assert state["status"] == "completed", state
    # a and b really ran at the same time
    assert concurrency["max"] == 2
    # c observed its dependencies via blackboard injection and {{}} substitution
    assert "result-a" in seen_prompts["c"]
    assert "result-b" in seen_prompts["c"]
    assert state["blackboard"] == {"a": "result-a", "b": "result-b", "c": "result-c"}


@pytest.mark.asyncio
async def test_synthesis_integrates_results():
    async def fake_runner(task, blackboard, context):
        if task["id"] == "__synthesis__":
            assert "result-a" in task["prompt"] and "result-b" in task["prompt"]
            return "final-answer"
        return f"result-{task['id']}"

    orchestrator = MultiAgentOrchestrator(runner=fake_runner)
    state = await orchestrator.execute(
        [_agent("a"), _agent("b", ["a"])],
        synthesizer_agent_id="orchestrator",
    )
    assert state["status"] == "completed"
    assert state["synthesis"] == "final-answer"
    assert state["tasks"]["__synthesis__"]["status"] == "completed"


@pytest.mark.asyncio
async def test_fail_fast_skips_downstream():
    async def fake_runner(task, blackboard, context):
        if task["id"] == "a":
            raise RuntimeError("boom")
        return f"result-{task['id']}"

    orchestrator = MultiAgentOrchestrator(runner=fake_runner)
    state = await orchestrator.execute([_agent("a"), _agent("b", ["a"])], on_failure="fail_fast")
    assert state["status"] == "failed"
    assert state["tasks"]["a"]["status"] == "failed"
    assert "boom" in state["tasks"]["a"]["error"]
    assert state["tasks"]["b"]["status"] == "skipped"


@pytest.mark.asyncio
async def test_continue_runs_dependent_with_failure_context():
    seen: dict[str, str] = {}

    async def fake_runner(task, blackboard, context):
        seen[task["id"]] = task["prompt"]
        if task["id"] == "a":
            raise RuntimeError("boom")
        return "recovered"

    orchestrator = MultiAgentOrchestrator(runner=fake_runner)
    state = await orchestrator.execute([_agent("a"), _agent("b", ["a"])], on_failure="continue")
    assert state["tasks"]["b"]["status"] == "completed"
    assert "failed" in seen["b"] and "boom" in seen["b"]
    assert state["status"] == "failed"  # overall still reports the failure


def test_multi_agent_api_plan_and_command_run(client, tmp_path: Path):
    # plan endpoint validates without executing anything
    planned = client.post("/api/multi-agent/plan", json={"tasks": [
        _agent("b", ["a"]), _agent("a"),
    ]})
    assert planned.status_code == 200
    assert planned.json()["levels"] == [["a"], ["b"]]

    cyclic = client.post("/api/multi-agent/plan", json={"tasks": [
        _agent("a", ["b"]), _agent("b", ["a"]),
    ]})
    assert cyclic.status_code == 400
    assert "cycle" in cyclic.json()["detail"]

    agents = client.get("/api/multi-agent/agents")
    assert agents.status_code == 200
    ids = {item["id"] for item in agents.json()}
    assert {"orchestrator", "coding", "research"} <= ids

    # real run: command tasks in a temp git project (git branch/log are
    # allow-listed safe commands)
    repo = tmp_path / "repo"
    repo.mkdir()
    for args in (["git", "init", "-b", "main"], ["git", "config", "user.email", "t@t.local"],
                 ["git", "config", "user.name", "T"]):
        subprocess.run(args, cwd=repo, check=True, capture_output=True)
    (repo / "a.txt").write_text("x", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=repo, check=True, capture_output=True)

    created = client.post("/api/projects", json={"name": "MA Test", "path": str(repo), "description": ""})
    assert created.status_code == 201
    project_id = created.json()["id"]

    started = client.post("/api/multi-agent/runs", json={
        "project_id": project_id,
        "tasks": [
            {"id": "branches", "kind": "command", "command": "git branch", "depends_on": []},
            {"id": "history", "kind": "command", "command": "git log --oneline -1", "depends_on": ["branches"]},
        ],
    })
    assert started.status_code == 202, started.text
    run_id = started.json()["id"]

    deadline = time.time() + 60
    state = None
    while time.time() < deadline:
        fetched = client.get(f"/api/multi-agent/runs/{run_id}")
        assert fetched.status_code == 200
        state = fetched.json()
        if state["status"] in {"completed", "failed", "cancelled"}:
            break
        time.sleep(0.5)
    assert state is not None and state["status"] == "completed", state
    assert "main" in state["blackboard"]["branches"]["output"]
    assert "init" in state["blackboard"]["history"]["output"]

    missing = client.get("/api/multi-agent/runs/does-not-exist")
    assert missing.status_code == 404
