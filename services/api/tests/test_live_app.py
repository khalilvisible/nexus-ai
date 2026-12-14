from __future__ import annotations

import json
import os

import pytest

from tests.test_agent_loop import _wait_for_run


def _ollama_url() -> str:
    return os.environ.get("NEXUS_LIVE_OLLAMA_URL", "").rstrip("/")


@pytest.mark.skipif(
    not _ollama_url(),
    reason="set NEXUS_LIVE_OLLAMA_URL to run the live application validation",
)
def test_live_app_ollama_discovery_route_stream_and_tool_call(client, tmp_path):
    updated = client.patch(
        "/api/providers/ollama",
        json={"base_url": _ollama_url(), "enabled": True},
    )
    assert updated.status_code == 200

    discovery = client.post("/api/providers/ollama/discover").json()
    assert discovery["ok"] is True, discovery
    assert discovery["models"] > 0

    registry = client.get("/api/providers/models/registry").json()
    available = [
        model
        for model in registry
        if model["provider_id"] == "ollama" and model["available"]
    ]
    assert available, registry
    model = available[0]
    assert model["capabilities"].get("tools") is True

    route = client.post(
        "/api/providers/route",
        json={
            "task": "coding",
            "prompt": "Create a small file in the workspace",
            "prefer_local": True,
            "require_tools": True,
        },
    )
    assert route.status_code == 200, route.text
    assert route.json()["model"]["provider_id"] == "ollama"

    stream = client.post(
        "/api/chat/stream",
        json={
            "model_id": model["id"],
            "messages": [{"role": "user", "content": "Reply with one short sentence."}],
            "max_tokens": 32,
        },
    )
    assert stream.status_code == 200, stream.text
    events = [json.loads(line) for line in stream.text.splitlines() if line.strip()]
    assert any(event["type"] == "delta" for event in events), events
    done = next(event for event in events if event["type"] == "done")
    assert done["content"].strip()

    project = client.post(
        "/api/projects",
        json={"name": "Live Ollama Project", "path": str(tmp_path)},
    )
    assert project.status_code == 201, project.text
    run = client.post(
        "/api/agents/runs",
        json={
            "project_id": project.json()["id"],
            "agent_id": "coding",
            "goal": (
                "Use the write_file tool exactly once to create hello.txt "
                "with the content NEXUS_LIVE_OK, then stop."
            ),
            "model_id": model["id"],
            "permission_mode": "workspace",
        },
    )
    assert run.status_code == 202, run.text
    finished = _wait_for_run(
        client,
        run.json()["id"],
        {"completed", "failed", "cancelled"},
        timeout=180,
    )
    assert finished["status"] == "completed", finished

    target = tmp_path / "hello.txt"
    assert target.exists(), finished
    assert "NEXUS_LIVE_OK" in target.read_text(encoding="utf-8")
