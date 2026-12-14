from __future__ import annotations

from pathlib import Path

from app.services.mcp_manager import namespace_tool, parse_tool_name
from app.services.providers.base import ChatResult, ToolCall
from app.services.tools import ToolResult
from tests.test_agent_loop import _add_fake_model, _create_project, _wait_for_run


def _create_game_project(client, tmp_path: Path) -> dict:
    response = client.post(
        "/api/projects",
        json={"name": "Game Project", "path": str(tmp_path / "game"), "create_if_missing": True},
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_game_engines_are_exposed(client):
    response = client.get("/api/games/engines")
    assert response.status_code == 200
    engines = {engine["id"] for engine in response.json()}
    assert {"godot", "unity", "blender"} <= engines


def test_scaffold_godot_game(client, tmp_path):
    project = _create_game_project(client, tmp_path)
    response = client.post(
        "/api/games/scaffold",
        json={"project_id": project["id"], "engine": "godot", "name": "Test Runner"},
    )
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["engine"] == "godot"
    assert "project.godot" in payload["files"]
    assert "scenes/main.tscn" in payload["files"]
    assert all("WARNING" not in check for check in payload["checks"])

    root = Path(project["path"])
    assert 'run/main_scene="res://scenes/main.tscn"' in (root / "project.godot").read_text()
    assert "extends CharacterBody3D" in (root / "scripts/player.gd").read_text()
    assert "collect_orb" in (root / "scripts/collectible.gd").read_text()


def test_scaffold_unity_game(client, tmp_path):
    project = _create_game_project(client, tmp_path)
    response = client.post(
        "/api/games/scaffold",
        json={"project_id": project["id"], "engine": "unity", "name": "Test Runner"},
    )
    assert response.status_code == 200, response.text
    payload = response.json()
    assert "Assets/Editor/GameBuilder.cs" in payload["files"]
    assert all("WARNING" not in check for check in payload["checks"])

    builder = (Path(project["path"]) / "Assets/Editor/GameBuilder.cs").read_text()
    assert 'MenuItem("NEXUS/Build 3D Orb Runner")' in builder


def test_scaffold_blender_assets(client, tmp_path):
    project = _create_game_project(client, tmp_path)
    response = client.post(
        "/api/games/scaffold",
        json={"project_id": project["id"], "engine": "blender", "name": "Test Assets"},
    )
    assert response.status_code == 200, response.text
    payload = response.json()
    assert "build_scene.py" in payload["files"]
    assert all("WARNING" not in check for check in payload["checks"])

    script = (Path(project["path"]) / "build_scene.py").read_text()
    assert "export_scene.gltf" in script
    assert "game_assets.glb" in script


def test_scaffold_requires_overwrite(client, tmp_path):
    project = _create_game_project(client, tmp_path)
    first = client.post(
        "/api/games/scaffold",
        json={"project_id": project["id"], "engine": "godot"},
    )
    assert first.status_code == 200
    second = client.post(
        "/api/games/scaffold",
        json={"project_id": project["id"], "engine": "godot"},
    )
    assert second.status_code == 409
    forced = client.post(
        "/api/games/scaffold",
        json={"project_id": project["id"], "engine": "godot", "overwrite": True},
    )
    assert forced.status_code == 200


def test_mcp_presets_include_game_engines(client):
    response = client.get("/api/mcp/presets")
    assert response.status_code == 200
    presets = {preset["id"] for preset in response.json()}
    assert {"unity-mcp", "blender-mcp", "godot-editor-mcp", "godot-mcp"} <= presets


def test_mcp_tool_names_are_namespaced():
    name = namespace_tool("unity-server", "scene.create")
    assert name == "mcp:unity-server:scene.create"
    assert parse_tool_name(name) == ("unity-server", "scene.create")


class MCPAdapter:
    def __init__(self) -> None:
        self.calls = 0

    async def chat(self, messages, model, **kwargs):
        self.calls += 1
        if self.calls == 1:
            return ChatResult(
                content="",
                tool_calls=[
                    ToolCall(
                        id="call-mcp-scene",
                        name="mcp:unity-server:scene.create",
                        arguments={"name": "Player"},
                    )
                ],
            )
        return ChatResult(content="Scene created through MCP.")


def test_agent_executes_namespaced_mcp_tool(client, db, tmp_path, monkeypatch):
    model_id = _add_fake_model(db)
    project = _create_project(client, tmp_path)
    from app.services import agent_executor

    async def fake_schemas(_db):
        return [
            {
                "type": "function",
                "function": {
                    "name": "mcp:unity-server:scene.create",
                    "description": "Create a Unity scene object",
                    "parameters": {"type": "object", "properties": {}},
                },
            }
        ]

    async def fake_call(name, arguments):
        assert name == "mcp:unity-server:scene.create"
        assert arguments == {"name": "Player"}
        return ToolResult(True, "scene object created", {"mcp": True})

    monkeypatch.setattr(agent_executor, "get_adapter", lambda provider: MCPAdapter())
    monkeypatch.setattr(agent_executor.mcp_manager, "tool_schemas", fake_schemas)
    monkeypatch.setattr(agent_executor.mcp_manager, "call_tool", fake_call)

    run = client.post(
        "/api/agents/runs",
        json={
            "project_id": project["id"],
            "agent_id": "coding",
            "goal": "Create a Unity scene object through MCP",
            "model_id": model_id,
        },
    )
    assert run.status_code == 202, run.text
    finished = _wait_for_run(client, run.json()["id"], {"completed", "failed", "cancelled"})
    assert finished["status"] == "completed", finished
    messages = client.get(f"/api/sessions/{finished['session_id']}").json()["messages"]
    assert any("scene object created" in message["content"] for message in messages)
