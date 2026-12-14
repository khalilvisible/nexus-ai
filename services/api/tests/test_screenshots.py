from __future__ import annotations

import asyncio
import struct
import subprocess
import uuid
import zlib
from datetime import UTC, datetime
from pathlib import Path

import pytest

from app.services import screenshots, vision
from app.services.providers.base import ChatResult
from app.services.providers.gemini import GeminiAdapter
from app.services.providers.openai_compatible import OpenAICompatibleAdapter
from app.services.screenshots import ScreenshotError
from app.services.tools import ToolExecutor
from app.services.vision import VisionError, build_vision_message


def _png_bytes(width: int = 320, height: int = 200) -> bytes:
    def chunk(kind: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data))
            + kind
            + data
            + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
        )

    header = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", b"\x00" * 128)
        + chunk(b"IEND", b"")
    )


def test_capture_screen_writes_png_and_metadata(monkeypatch, tmp_path):
    # Force the Linux branch whatever the host OS: on Windows capture_screen
    # would otherwise build the PowerShell command (covered separately below).
    # Never patch os.name: pathlib consults it at runtime on Python 3.11.
    monkeypatch.setattr(screenshots, "_capture_kind", lambda: "linux")
    monkeypatch.setattr(screenshots.settings, "data_dir", tmp_path)
    monkeypatch.setattr(screenshots.shutil, "which", lambda name: "/usr/bin/grim")

    def fake_run(command, **kwargs):
        Path(command[-1]).write_bytes(_png_bytes())
        return subprocess.CompletedProcess(command, 0, "", "")

    monkeypatch.setattr(screenshots.subprocess, "run", fake_run)
    result = screenshots.capture_screen()
    assert result["width"] == 320
    assert result["height"] == 200
    assert Path(result["path"]).read_bytes().startswith(b"\x89PNG")
    assert result["bytes"] > 0


def test_windows_command_encodes_powershell_script(monkeypatch, tmp_path):
    import base64

    target = tmp_path / "shot.png"
    command = screenshots._windows_command(target)
    assert command[0] == "powershell"
    assert "-EncodedCommand" in command
    script = base64.b64decode(command[-1]).decode("utf-16-le")
    assert "System.Windows.Forms" in script
    assert str(target) in script


def test_capture_screen_reports_missing_linux_tool(monkeypatch, tmp_path):
    monkeypatch.setattr(screenshots.shutil, "which", lambda name: None)
    with pytest.raises(ScreenshotError, match="No screenshot tool"):
        screenshots._linux_command(tmp_path / "shot.png")


def test_vision_message_is_normalized_for_each_provider():
    message = build_vision_message("Is there an error dialog?", b"abc")
    assert message["images"] == ["YWJj"]

    openai = OpenAICompatibleAdapter._messages([message])
    parts = openai[0]["content"]
    assert parts[0] == {"type": "text", "text": "Is there an error dialog?"}
    assert parts[1]["image_url"]["url"].startswith("data:image/png;base64,")

    gemini = object.__new__(GeminiAdapter)._contents([message])
    assert gemini[0]["parts"][1]["inline_data"] == {
        "mime_type": "image/png",
        "data": "YWJj",
    }


def test_resolve_screenshot_path_confines_analysis_to_screenshots(monkeypatch, tmp_path):
    monkeypatch.setattr(vision, "screenshots_dir", lambda: tmp_path)
    inside = tmp_path / "shot.png"
    inside.write_bytes(b"png")
    assert vision.resolve_screenshot_path(str(inside)) == inside.resolve()

    outside = tmp_path.parent / "outside.png"
    outside.write_bytes(b"png")
    with pytest.raises(VisionError, match="only accepts files inside"):
        vision.resolve_screenshot_path(str(outside))


def _add_model(db, *, vision_capable: bool, local: bool) -> str:
    from app.models import ModelRecord, ProviderConfig

    suffix = uuid.uuid4().hex[:10]
    provider_id = f"shot-provider-{suffix}-{int(vision_capable)}-{int(local)}"
    db.add(
        ProviderConfig(
            id=provider_id,
            name=f"Shot Provider {suffix}",
            kind="openai_compatible",
            base_url="http://127.0.0.1:9/v1",
            enabled=True,
            is_local=local,
        )
    )
    db.flush()
    model_id = f"shot-model-{suffix}-{int(vision_capable)}-{int(local)}"
    db.add(
        ModelRecord(
            id=model_id,
            provider_id=provider_id,
            name=f"shot-model-{suffix}",
            display_name="Shot Model",
            family="test",
            capabilities={"tools": True, "vision": vision_capable},
            installed=True,
            available=True,
            last_seen_at=datetime.now(UTC),
        )
    )
    db.commit()
    return model_id


def test_find_vision_model_requires_vision_capability(db):
    model_id = _add_model(db, vision_capable=False, local=True)
    with pytest.raises(VisionError, match="does not support vision"):
        vision.find_vision_model(db, model_id)


def test_find_vision_model_prefers_local_vision_model(db):
    remote_id = _add_model(db, vision_capable=True, local=False)
    local_id = _add_model(db, vision_capable=True, local=True)
    assert vision.find_vision_model(db).id == local_id
    assert vision.find_vision_model(db, remote_id).id == remote_id


@pytest.mark.asyncio
async def test_analyze_image_sends_screenshot_to_vision_model(db, monkeypatch, tmp_path):
    model_id = _add_model(db, vision_capable=True, local=True)
    monkeypatch.setattr(vision, "screenshots_dir", lambda: tmp_path)
    screenshot = tmp_path / "shot.png"
    screenshot.write_bytes(_png_bytes())

    class FakeAdapter:
        def __init__(self) -> None:
            self.messages = None

        async def chat(self, messages, model, **kwargs):
            self.messages = messages
            return ChatResult(content="An error dialog is visible.", usage={"prompt_tokens": 3})

    adapter = FakeAdapter()
    monkeypatch.setattr(vision, "get_adapter", lambda provider: adapter)
    result = await vision.analyze_image(
        db, str(screenshot), "Is there an error dialog?", model_id=model_id
    )
    assert result["analysis"] == "An error dialog is visible."
    assert result["model"] == model_id
    assert adapter.messages[0]["images"][0]


def test_screenshot_tool_requires_permission(tmp_path):
    executor = ToolExecutor(
        tmp_path, permissions={"allow_screenshots": False}, db=None, run=None
    )
    result = asyncio.run(executor.execute("screenshot", {}))
    assert not result.ok
    assert "disabled" in result.output


def test_screenshot_tool_captures_when_enabled(monkeypatch, tmp_path):
    from app.services import tools

    monkeypatch.setattr(
        tools,
        "capture_screen",
        lambda: {"path": "/tmp/shot.png", "width": 10, "height": 20, "bytes": 100},
    )
    executor = ToolExecutor(
        tmp_path, permissions={"allow_screenshots": True}, db=None, run=None
    )
    result = asyncio.run(executor.execute("screenshot", {}))
    assert result.ok
    assert result.data["path"] == "/tmp/shot.png"


def test_analyze_tool_requires_permission(tmp_path):
    executor = ToolExecutor(
        tmp_path, permissions={"allow_screenshots": False}, db=None, run=None
    )
    result = asyncio.run(
        executor.execute("analyze_screenshot", {"path": "/tmp/shot.png", "question": "ok?"})
    )
    assert not result.ok
    assert "disabled" in result.output


def test_builtin_agents_can_use_screenshot_verification():
    from app.services.agent_definitions import AGENTS

    for agent_id in ("orchestrator", "coding", "testing", "game-dev", "frontend"):
        agent = next(item for item in AGENTS if item["id"] == agent_id)
        assert "screenshot" in agent["tools"]
        assert "analyze_screenshot" in agent["tools"]


def test_screenshot_command_reports_capture_failure(client, monkeypatch):
    def fail() -> dict:
        raise ScreenshotError("No graphical session is available")

    monkeypatch.setattr("app.routers.commands.capture_screen", fail)
    response = client.post("/api/commands/execute", json={"command": "/screenshot"})
    assert response.status_code == 200
    assert "Screenshot failed" in response.json()["message"]


def test_screenshot_command_returns_capture_details(client, monkeypatch):
    capture = {"path": "/tmp/shot.png", "width": 800, "height": 600, "bytes": 1234}
    monkeypatch.setattr("app.routers.commands.capture_screen", lambda: capture)
    response = client.post("/api/commands/execute", json={"command": "/screenshot"})
    assert response.status_code == 200
    payload = response.json()
    assert "Screenshot captured" in payload["message"]
    assert payload["screenshot"]["path"] == "/tmp/shot.png"
