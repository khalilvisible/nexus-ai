from __future__ import annotations

import shutil
import sys
import time
import uuid
from pathlib import Path

import pytest


def _wait_for_run(client, run_id: str, statuses: set[str], timeout: float = 15.0) -> dict:
    deadline = time.monotonic() + timeout
    last: dict = {}
    while time.monotonic() < deadline:
        response = client.get(f"/api/workflows/runs/{run_id}")
        assert response.status_code == 200
        last = response.json()
        if last["status"] in statuses:
            return last
        time.sleep(0.05)
    raise AssertionError(f"Workflow run did not reach {statuses}: {last}")


def _create_project(client, tmp_path: Path) -> dict:
    response = client.post(
        "/api/projects", json={"name": f"Workflow {uuid.uuid4().hex[:6]}", "path": str(tmp_path)}
    )
    assert response.status_code == 201
    return response.json()


def test_workflow_crud(client):
    created = client.post(
        "/api/workflows",
        json={
            "name": "CRUD workflow",
            "description": "start and end",
            "definition": {
                "nodes": [{"id": "start", "type": "start"}, {"id": "end", "type": "end"}],
                "edges": [{"from": "start", "to": "end"}],
            },
        },
    )
    assert created.status_code == 201
    workflow = created.json()

    listed = client.get("/api/workflows")
    assert any(item["id"] == workflow["id"] for item in listed.json())

    updated = client.patch(
        f"/api/workflows/{workflow['id']}", json={"description": "updated"}
    )
    assert updated.status_code == 200
    assert updated.json()["description"] == "updated"

    deleted = client.delete(f"/api/workflows/{workflow['id']}")
    assert deleted.status_code == 204


@pytest.mark.skipif(shutil.which("node") is None, reason="requires node on PATH")
def test_workflow_runs_a_command_node(client, tmp_path: Path):
    project = _create_project(client, tmp_path)
    workflow = client.post(
        "/api/workflows",
        json={
            "name": "Run node version",
            "definition": {
                "nodes": [
                    {"id": "start", "type": "start"},
                    {
                        "id": "command",
                        "type": "command",
                        "config": {"command": "node --version"},
                    },
                    {"id": "end", "type": "end"},
                ],
                "edges": [
                    {"from": "start", "to": "command"},
                    {"from": "command", "to": "end"},
                ],
            },
        },
    ).json()

    run = client.post(
        f"/api/workflows/{workflow['id']}/run", json={"project_id": project["id"]}
    )
    assert run.status_code == 202
    finished = _wait_for_run(client, run.json()["id"], {"completed", "failed", "cancelled"})

    assert finished["status"] == "completed", finished
    assert finished["node_states"]["command"]["status"] == "completed"
    assert "v" in finished["context"]["command"]["output"]


def test_workflow_failing_command_node_fails_the_run(client, db, tmp_path: Path):
    """A command exiting non-zero must fail its node and the whole run,
    not be reported as a completed workflow (audit P0)."""
    from app.services.permissions import save_permissions

    save_permissions(db, {"command_mode": "full"})
    project = _create_project(client, tmp_path)
    (tmp_path / "fail.py").write_text("import sys\nsys.exit(3)\n", encoding="utf-8")
    failing = f'"{sys.executable}" fail.py'
    workflow = client.post(
        "/api/workflows",
        json={
            "name": "Failing command workflow",
            "definition": {
                "nodes": [
                    {"id": "start", "type": "start"},
                    {"id": "boom", "type": "command", "config": {"command": failing}},
                    {"id": "end", "type": "end"},
                ],
                "edges": [
                    {"from": "start", "to": "boom"},
                    {"from": "boom", "to": "end"},
                ],
            },
        },
    ).json()

    run = client.post(
        f"/api/workflows/{workflow['id']}/run", json={"project_id": project["id"]}
    )
    assert run.status_code == 202
    finished = _wait_for_run(client, run.json()["id"], {"completed", "failed", "cancelled"})

    assert finished["status"] == "failed", finished
    assert finished["node_states"]["boom"]["status"] == "failed"
    assert "exited 3" in finished["node_states"]["boom"]["error"]
    assert "end" not in finished["node_states"] or finished["node_states"]["end"].get("status") != "completed"


def test_workflow_pauses_at_human_approval(client, tmp_path: Path):
    project = _create_project(client, tmp_path)
    workflow = client.post(
        "/api/workflows",
        json={
            "name": "Approval workflow",
            "definition": {
                "nodes": [
                    {"id": "start", "type": "start"},
                    {"id": "gate", "type": "approval"},
                    {"id": "end", "type": "end"},
                ],
                "edges": [
                    {"from": "start", "to": "gate"},
                    {"from": "gate", "to": "end"},
                ],
            },
        },
    ).json()

    run = client.post(
        f"/api/workflows/{workflow['id']}/run", json={"project_id": project["id"]}
    )
    waiting = _wait_for_run(
        client, run.json()["id"], {"waiting_approval", "failed", "cancelled"}
    )
    assert waiting["status"] == "waiting_approval", waiting

    approved = client.post(f"/api/workflows/runs/{waiting['id']}/approve")
    assert approved.status_code == 200
    finished = _wait_for_run(client, waiting["id"], {"completed", "failed", "cancelled"})
    assert finished["status"] == "completed", finished
