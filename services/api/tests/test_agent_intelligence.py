"""Agent intelligence loop: verification gate, repeat-failure breaker,
goal-relevant memory ranking, stack/git context detection."""

from __future__ import annotations

import json
import time
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

from app.services import agent_executor
from app.services.agent_executor import AgentManager
from app.services.providers.base import ChatResult, ToolCall


def _add_fake_model(db) -> str:
    from app.models import ModelRecord, ProviderConfig

    suffix = uuid.uuid4().hex[:8]
    db.add(
        ProviderConfig(
            id=f"fake-provider-{suffix}",
            name="Fake Provider",
            kind="openai_compatible",
            base_url="http://127.0.0.1:9/v1",
            enabled=True,
            is_local=False,
        )
    )
    db.flush()
    db.add(
        ModelRecord(
            id=f"fake-model-{suffix}",
            provider_id=f"fake-provider-{suffix}",
            name="fake-model",
            display_name="Fake Model",
            family="test",
            capabilities={"tools": True},
            installed=True,
            available=True,
            last_seen_at=datetime.now(UTC),
        )
    )
    db.commit()
    return f"fake-model-{suffix}"


def _create_project(client, tmp_path: Path) -> dict:
    response = client.post(
        "/api/projects", json={"name": f"Intel {uuid.uuid4().hex[:6]}", "path": str(tmp_path)}
    )
    assert response.status_code == 201
    return response.json()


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


def _start_run(client, project_id: str, model_id: str, goal: str) -> str:
    run = client.post(
        "/api/agents/runs",
        json={
            "project_id": project_id,
            "agent_id": "coding",
            "goal": goal,
            "model_id": model_id,
        },
    )
    assert run.status_code == 202, run.text
    return run.json()["id"]


def _event_types(client, run_id: str) -> list[str]:
    response = client.get(f"/api/agents/runs/{run_id}/events")
    assert response.status_code == 200
    return [event["type"] for event in response.json()]


class VerifyThenFinishAdapter:
    """Writes a file, tries to finish immediately (must be bounced by the
    verification gate), re-reads the file, then finishes for real."""

    def __init__(self, provider=None) -> None:
        self.calls = 0

    async def chat(self, messages, model, **kwargs):
        self.calls += 1
        if self.calls == 1:
            return ChatResult(
                content="- [ ] write note\n- [ ] verify note",
                tool_calls=[
                    ToolCall(
                        id="call-write",
                        name="write_file",
                        arguments={"path": "note.txt", "content": "hello intelligence"},
                    )
                ],
            )
        if self.calls == 2:
            return ChatResult(content="Done — created note.txt.")
        if self.calls == 3:
            # The gate must have injected a reminder by now.
            assert any("verification has run since" in str(m.get("content", "")) for m in messages)
            return ChatResult(
                content="",
                tool_calls=[
                    ToolCall(id="call-read", name="read_file", arguments={"path": "note.txt"})
                ],
            )
        return ChatResult(
            content=(
                "Changed: note.txt\nVerification: re-read note.txt after writing; "
                "content confirmed.\n- [x] write note\n- [x] verify note"
            ),
            usage={"prompt_tokens": 10, "completion_tokens": 5},
        )


def test_verification_gate_blocks_unverified_completion(client, db, tmp_path, monkeypatch):
    model_id = _add_fake_model(db)
    project = _create_project(client, tmp_path)
    adapter = VerifyThenFinishAdapter()
    monkeypatch.setattr(agent_executor, "get_adapter", lambda provider: adapter)

    run_id = _start_run(client, project["id"], model_id, "Create note.txt and verify it")
    finished = _wait_for_run(client, run_id)

    assert finished["status"] == "completed", finished
    assert adapter.calls == 4
    assert (tmp_path / "note.txt").read_text(encoding="utf-8") == "hello intelligence"
    assert finished["metrics"]["edits"] == 1
    assert finished["metrics"]["verification_reminders"] == 1
    assert "verification_reminder" in _event_types(client, run_id)


class RepeatFailureAdapter:
    """Keeps issuing the same failing command until the loop breaker
    blocks it, then finishes when it sees the block message."""

    def __init__(self, provider=None) -> None:
        self.calls = 0

    async def chat(self, messages, model, **kwargs):
        self.calls += 1
        for message in reversed(messages):
            if message.get("role") == "tool" and "Blocked: this exact" in str(
                message.get("content", "")
            ):
                return ChatResult(content="Gave up on the failing command after two identical attempts.")
        return ChatResult(
            content="",
            tool_calls=[
                ToolCall(id=f"call-{self.calls}", name="run_command", arguments={"command": "exit 3"})
            ],
        )


def test_identical_failing_call_is_blocked_after_two_attempts(client, db, tmp_path, monkeypatch):
    from app.services.permissions import load_permissions, save_permissions

    # Permissions are global app settings shared by the whole test session:
    # restore the previous mode afterwards or later tests that expect the
    # approval flow will silently run unapproved (observed failure).
    original_permissions = load_permissions(db)
    save_permissions(db, {"command_mode": "full"})
    try:
        model_id = _add_fake_model(db)
        project = _create_project(client, tmp_path)
        adapter = RepeatFailureAdapter()
        monkeypatch.setattr(agent_executor, "get_adapter", lambda provider: adapter)

        run_id = _start_run(client, project["id"], model_id, "Run a command that always fails")
        finished = _wait_for_run(client, run_id)

        assert finished["status"] == "completed", finished
        # 2 real executions + 1 blocked = 3 tool calls, then the model finished.
        assert finished["metrics"]["tool_calls"] == 3
        assert finished["metrics"]["blocked_duplicates"] == 1
        assert "repeated_call_blocked" in _event_types(client, run_id)
    finally:
        save_permissions(db, original_permissions)


# --- Pure helpers ------------------------------------------------------------


def test_rank_memories_prefers_goal_relevant_over_recent():
    now = datetime.now(UTC)
    memories = [
        SimpleNamespace(key="deploy", content="deploys happen on friday", updated_at=now),
        SimpleNamespace(
            key="database migrations",
            content="alembic migrations for the database schema",
            updated_at=now - timedelta(days=30),
        ),
        SimpleNamespace(key="ui theme", content="dark theme colors", updated_at=now - timedelta(days=1)),
    ]
    ranked = AgentManager._rank_memories(memories, "Fix the database migrations ordering", limit=2)
    assert ranked[0].key == "database migrations"


def test_detect_stack_and_git_branch(tmp_path: Path):
    (tmp_path / "package.json").write_text("{}", encoding="utf-8")
    (tmp_path / "pyproject.toml").write_text("", encoding="utf-8")
    assert AgentManager._detect_stack(tmp_path) == "Node.js/TypeScript, Python"

    git_dir = tmp_path / ".git"
    git_dir.mkdir()
    (git_dir / "HEAD").write_text("ref: refs/heads/feature/intelligence\n", encoding="utf-8")
    assert AgentManager._git_branch(tmp_path) == "feature/intelligence"
    assert AgentManager._detect_stack(tmp_path / "missing") == ""


def test_call_key_ignores_argument_order():
    first = ToolCall(id="1", name="read_file", arguments={"path": "a.txt", "offset": 1})
    second = ToolCall(id="2", name="read_file", arguments={"offset": 1, "path": "a.txt"})
    assert AgentManager._call_key(first) == AgentManager._call_key(second)
    assert json.loads(json.dumps(first.arguments)) == second.arguments
