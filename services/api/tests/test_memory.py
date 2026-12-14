from __future__ import annotations

from pathlib import Path


def test_memory_crud_and_search(client, tmp_path: Path):
    project = client.post(
        "/api/projects", json={"name": "Memory Project", "path": str(tmp_path)}
    ).json()

    created = client.post(
        "/api/memory",
        json={
            "project_id": project["id"],
            "scope": "project",
            "key": "architecture-decision",
            "content": "Use SQLite for local persistence",
            "metadata": {"source": "test"},
        },
    )
    assert created.status_code == 201
    entry = created.json()
    assert entry["metadata"] == {"source": "test"}

    listed = client.get("/api/memory", params={"project_id": project["id"]})
    assert listed.status_code == 200
    assert [item["id"] for item in listed.json()] == [entry["id"]]

    searched = client.get("/api/memory", params={"query": "sqlite"})
    assert searched.status_code == 200
    assert any(item["id"] == entry["id"] for item in searched.json())

    updated = client.patch(
        f"/api/memory/{entry['id']}", json={"content": "Use SQLite WAL for persistence"}
    )
    assert updated.status_code == 200
    assert "WAL" in updated.json()["content"]

    deleted = client.delete(f"/api/memory/{entry['id']}")
    assert deleted.status_code == 204
    assert client.get("/api/memory", params={"project_id": project["id"]}).json() == []


def test_memory_rejects_missing_project(client):
    response = client.post(
        "/api/memory",
        json={"project_id": "missing-project", "key": "goal", "content": "do work"},
    )

    assert response.status_code == 404
