from __future__ import annotations

import pytest

from app.models import AgentRun, Project
from app.models import Session as ChatSession
from app.services import agent_executor
from app.services.batch import BatchExecutor
from app.services.node_runtime import resolve_node
from app.services.providers.base import ChatResult, ToolCall
from tests.test_agent_loop import _add_fake_model, _create_project, _wait_for_run

requires_node = pytest.mark.skipif(
    resolve_node() is None, reason="requires Node.js 22+ (bundled, PATH or NEXUS_NODE_PATH)"
)


def _batch_executor(db, tmp_path, mode: str = "safe") -> BatchExecutor:
    project = Project(name=f"Batch {tmp_path.name}", path=str(tmp_path))
    db.add(project)
    db.commit()
    session = ChatSession(project_id=project.id, title="batch", mode="agent", status="idle")
    db.add(session)
    db.commit()
    run = AgentRun(
        session_id=session.id,
        project_id=project.id,
        agent_id="coding",
        goal="run batch",
        status="running",
    )
    db.add(run)
    db.commit()
    return BatchExecutor(
        tmp_path, permissions={"command_mode": mode}, db=db, run=run
    )


@requires_node
@pytest.mark.asyncio
async def test_batch_runs_one_typescript_script_with_guarded_tools(db, tmp_path):
    executor = _batch_executor(db, tmp_path)
    script = """
const listing: string[] = await nexus.listDirectory(".");
await nexus.writeFile("hello.txt", "hello from batch");
const content: string = await nexus.readFile("hello.txt");
nexus.log("files", listing.length, "chars", content.length);
"""

    result = await executor.execute(script, timeout=30)

    assert result.ok, result.output
    assert (tmp_path / "hello.txt").read_text(encoding="utf-8") == "hello from batch"
    methods = [call["method"] for call in result.data["calls"]]
    assert methods == ["list_directory", "write_file", "read_file"]


@requires_node
@pytest.mark.asyncio
async def test_batch_blocks_direct_filesystem_access(db, tmp_path):
    executor = _batch_executor(db, tmp_path)
    script = """
import fs from "node:fs";
try {
  fs.readFileSync("hello.txt", "utf8");
  nexus.log("UNEXPECTED READ");
} catch (error) {
  nexus.log("blocked", error.code);
}
"""

    result = await executor.execute(script, timeout=30)

    assert result.ok, result.output
    assert "blocked ERR_ACCESS_DENIED" in result.output


@requires_node
@pytest.mark.asyncio
async def test_batch_rejects_commands_that_need_approval(db, tmp_path):
    executor = _batch_executor(db, tmp_path, mode="workspace")
    script = 'const result = await nexus.runCommand("git push origin main"); nexus.log(result);'

    result = await executor.execute(script, timeout=30)

    assert not result.ok
    assert "requires approval" in result.output


class BatchAdapter:
    def __init__(self) -> None:
        self.calls = 0

    async def chat(self, messages, model, **kwargs):
        self.calls += 1
        if self.calls == 1:
            return ChatResult(
                content="",
                tool_calls=[
                    ToolCall(
                        id="call-batch",
                        name="run_batch",
                        arguments={
                            "script": 'await nexus.writeFile("batch-agent.txt", "from ptc");',
                            "timeout": 30,
                        },
                    )
                ],
            )
        return ChatResult(content="Batch complete.")


@requires_node
def test_agent_runs_a_batch_script(client, db, tmp_path, monkeypatch):
    model_id = _add_fake_model(db)
    project = _create_project(client, tmp_path)
    monkeypatch.setattr(agent_executor, "get_adapter", lambda provider: BatchAdapter())

    run = client.post(
        "/api/agents/runs",
        json={
            "project_id": project["id"],
            "agent_id": "coding",
            "goal": "Write a file using one batch script",
            "model_id": model_id,
        },
    )
    assert run.status_code == 202
    run_id = run.json()["id"]
    finished = _wait_for_run(client, run_id, {"completed", "failed", "cancelled"})

    assert finished["status"] == "completed", finished
    assert (tmp_path / "batch-agent.txt").read_text(encoding="utf-8") == "from ptc"
    assert run_id
