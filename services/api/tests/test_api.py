from __future__ import annotations

from pathlib import Path


def test_health(client):
    response = client.get("/api/health")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["app"] == "NEXUS AI"


def test_project_file_roundtrip_and_guards(client, tmp_path: Path):
    created = client.post(
        "/api/projects",
        json={"name": "API Test Project", "path": str(tmp_path), "description": "test"},
    )
    assert created.status_code == 201
    project = created.json()
    assert project["name"] == "API Test Project"

    written = client.put(
        f"/api/projects/{project['id']}/files/write",
        json={"path": "src/main.txt", "content": "hello nexus"},
    )
    assert written.status_code == 200

    read = client.get(f"/api/projects/{project['id']}/files/read", params={"path": "src/main.txt"})
    assert read.status_code == 200
    assert read.json()["content"] == "hello nexus"

    search = client.post(
        f"/api/projects/{project['id']}/files/search", json={"query": "nexus"}
    )
    assert search.status_code == 200
    assert search.json()[0]["path"] == "src/main.txt"

    escaped = client.put(
        f"/api/projects/{project['id']}/files/write",
        json={"path": "../outside.txt", "content": "nope"},
    )
    assert escaped.status_code == 400

    protected = client.put(
        f"/api/projects/{project['id']}/files/write",
        json={"path": ".env", "content": "SECRET=1"},
    )
    assert protected.status_code == 400

    deleted = client.request(
        "DELETE",
        f"/api/projects/{project['id']}/files",
        params={"confirm": "true"},
        json={"path": "src/main.txt"},
    )
    assert deleted.status_code == 200
    assert not (tmp_path / "src" / "main.txt").exists()


def test_init_command_creates_project_instructions(client, tmp_path: Path):
    project = client.post(
        "/api/projects", json={"name": "Init Project", "path": str(tmp_path)}
    ).json()

    first = client.post(
        "/api/commands/execute", json={"command": "/init", "project_id": project["id"]}
    )
    assert first.status_code == 200
    assert "Created" in first.json()["message"]

    target = tmp_path / ".nexus" / "NEXUS.md"
    assert target.exists()
    assert "Init Project" in target.read_text(encoding="utf-8")

    second = client.post(
        "/api/commands/execute", json={"command": "/init", "project_id": project["id"]}
    )
    assert "already exists" in second.json()["message"]

    forced = client.post(
        "/api/commands/execute",
        json={"command": "/init", "args": "--force", "project_id": project["id"]},
    )
    assert "Created" in forced.json()["message"]
    assert list((tmp_path / ".nexus" / "backups").glob("*/NEXUS.md"))


def test_builtin_skills_are_discovered(client):
    response = client.get("/api/skills")

    assert response.status_code == 200
    skills = response.json()
    ids = {skill["id"] for skill in skills}
    assert "builtin:software-development" in ids
    assert "builtin:game-development" in ids


def test_settings_roundtrip(client):
    response = client.put(
        "/api/settings",
        json={"appearance": {"theme": "light"}, "permissions": {"command_mode": "workspace"}},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["appearance"]["theme"] == "light"
    assert body["permissions"]["command_mode"] == "workspace"

    client.put("/api/settings", json={"appearance": {"theme": "dark"}, "permissions": {"command_mode": "safe"}})


def test_sessions_are_created_and_listed(client, tmp_path: Path):
    project = client.post(
        "/api/projects", json={"name": "Session Project", "path": str(tmp_path)}
    ).json()

    created = client.post(
        "/api/sessions",
        json={"project_id": project["id"], "title": "Planning", "mode": "plan"},
    )
    assert created.status_code == 201
    session = created.json()
    assert session["title"] == "Planning"
    assert session["messages"] == []

    listed = client.get("/api/sessions", params={"project_id": project["id"]})
    assert listed.status_code == 200
    assert any(item["id"] == session["id"] for item in listed.json())


def test_api_response_headers(client):
    response = client.get("/api/health")
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["referrer-policy"] == "no-referrer"
