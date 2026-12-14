"""0.4.0 Phases D/G: browser runtime detection, monitor aggregation."""

from __future__ import annotations

from app.models import AgentRun, Workflow, WorkflowRun
from app.services.browser import detect_browser_runtime


def test_detect_browser_runtime_shape():
    runtime = detect_browser_runtime()
    for key in ("node", "playwright_core", "chromium", "runner", "available"):
        assert key in runtime
    # Consistency: available only when every component is present.
    every = (
        runtime["node"]["available"]
        and runtime["playwright_core"]["available"]
        and runtime["chromium"]["available"]
        and runtime["runner"]["available"]
    )
    assert runtime["available"] is every
    if not runtime["chromium"]["available"]:
        assert runtime["hints"]


def test_browser_capabilities_endpoint(client):
    response = client.get("/api/browser/capabilities")
    assert response.status_code == 200
    body = response.json()
    assert "runtime" in body and "available" in body["runtime"]


def test_monitor_empty_and_seeded(db, client):
    response = client.get("/api/monitor/missions")
    assert response.status_code == 200
    assert "missions" in response.json()

    run = AgentRun(agent_id="coding", goal="demo", status="running", model_id="m1",
                   current_task="editing", progress=2, metrics={"prompt_tokens": 100, "completion_tokens": 50, "tool_calls": 3})
    db.add(run)
    workflow = Workflow(name="wf", definition={"nodes": [{"id": "a", "type": "agent", "agent_id": "coding"}, {"id": "b", "type": "agent"}]})
    db.add(workflow)
    db.flush()
    db.add(WorkflowRun(workflow_id=workflow.id, status="running",
                       node_states={"a": {"status": "completed"}, "b": {"status": "running"}}))
    db.commit()

    body = client.get("/api/monitor/missions?limit=10").json()
    kinds = {mission["kind"] for mission in body["missions"]}
    assert {"agent", "workflow"} <= kinds
    agent_mission = next(m for m in body["missions"] if m["kind"] == "agent" and m["id"] == run.id)
    assert agent_mission["token_usage"]["total_tokens"] == 150
    assert agent_mission["estimated_cost_usd"] is None  # honest: pricing not recorded
    wf_mission = next(m for m in body["missions"] if m["kind"] == "workflow")
    assert wf_mission["progress"] == {"completed": 1, "total": 2}
