from __future__ import annotations

import asyncio
import os
import time

import pytest

from app.main import _resolve_static_file
from app.services.tools import ToolExecutor


@pytest.mark.asyncio
async def test_command_timeout_kills_the_process_tree(tmp_path):
    marker = tmp_path / "survived.txt"
    executor = ToolExecutor(
        tmp_path,
        permissions={"command_mode": "full"},
        db=None,
        run=None,
    )
    started = time.monotonic()
    result = await executor.execute(
        "run_command",
        {"command": f"sh -c 'sleep 2; touch {marker}'", "timeout": 1},
    )
    elapsed = time.monotonic() - started
    assert not result.ok
    assert "timed out" in result.output
    assert elapsed < 10

    deadline = time.monotonic() + 4
    while time.monotonic() < deadline:
        assert not marker.exists(), "timed-out child process was not terminated"
        time.sleep(0.2)


def test_static_file_resolution_rejects_sibling_prefix_escape(tmp_path):
    static_dir = tmp_path / "dist"
    static_dir.mkdir()
    (static_dir / "index.html").write_text("index", encoding="utf-8")
    sibling = tmp_path / "dist-secret"
    sibling.mkdir()
    (sibling / "secret.txt").write_text("secret", encoding="utf-8")

    assert _resolve_static_file(static_dir, "").name == "index.html"
    assert _resolve_static_file(static_dir, "../dist-secret/secret.txt").read_text(
        encoding="utf-8"
    ) == "index"


def test_static_file_resolution_serves_files_inside_root(tmp_path):
    static_dir = tmp_path / "dist"
    (static_dir / "assets").mkdir(parents=True)
    (static_dir / "index.html").write_text("index", encoding="utf-8")
    (static_dir / "assets" / "app.js").write_text("console.log(1)", encoding="utf-8")

    resolved = _resolve_static_file(static_dir, "assets/app.js")
    assert resolved.read_text(encoding="utf-8") == "console.log(1)"


def test_unhandled_exception_does_not_leak_details():
    from app.main import unhandled_exception

    class FakeURL:
        path = "/api/test"

    class FakeRequest:
        url = FakeURL()

    response = asyncio.run(
        unhandled_exception(FakeRequest(), RuntimeError("secret internal path"))
    )
    assert response.status_code == 500
    assert b"secret" not in response.body


@pytest.mark.skipif(os.name == "nt", reason="PTY API is Unix-only; Windows uses subprocess")
def test_close_pty_kills_child_without_blocking_wait(monkeypatch):
    from app.routers.terminal import _close_pty

    class FakeFile:
        closed = False

        def close(self) -> None:
            self.closed = True

    class FakePty:
        pid = 4321
        fd = 7
        closed = False
        killed = None

        def __init__(self) -> None:
            self.fileobj = FakeFile()

        def kill(self, sig: int) -> None:
            self.killed = sig

    fake = FakePty()
    wait_calls: list[tuple[int, int]] = []
    monkeypatch.setattr(
        "app.routers.terminal.os.waitpid",
        lambda pid, options: wait_calls.append((pid, options)) or (0, 0),
    )
    _close_pty(fake)
    assert fake.killed is not None
    assert fake.fileobj.closed is True
    assert fake.fd == -1
    assert fake.closed is True
    assert wait_calls == [(4321, 1)]  # os.WNOHANG


def test_tool_versions_are_cached_between_dashboard_polls(monkeypatch):
    from app.routers import system

    system._TOOL_VERSIONS = {}
    system._TOOL_VERSIONS_AT = 0.0
    calls: list[str] = []
    monkeypatch.setattr(system.shutil, "which", lambda name: f"/usr/bin/{name}")
    monkeypatch.setattr(
        system.subprocess,
        "check_output",
        lambda command, **kwargs: calls.append(command[0]) or "version 1.2.3",
    )

    first = system._tool_versions()
    second = system._tool_versions()

    assert first == second
    assert len(calls) == len(first)
    assert all(value == "version 1.2.3" for value in first.values())


def test_python_version_skips_broken_stub_candidate(monkeypatch):
    # Regression: on Windows the first candidate may be the Microsoft
    # Store stub (present on PATH but exits non-zero). _python_version
    # must move on to the next candidate (py launcher) instead of
    # reporting a false negative or "installed".
    import subprocess
    import sys

    from app.routers import system

    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(system.shutil, "which", lambda name: f"C:/stub/{name}.exe")
    calls: list[list[str]] = []

    def fake_check_output(command, **kwargs):
        calls.append(list(command))
        if command[0] == "python":
            raise subprocess.CalledProcessError(49, command)
        return "Python 3.14.6"

    monkeypatch.setattr(system.subprocess, "check_output", fake_check_output)
    assert system._python_version() == "Python 3.14.6"
    assert calls == [["python", "--version"], ["py", "-3", "--version"]]


def test_npm_command_uses_cmd_shim_on_windows_without_node_modules(monkeypatch, tmp_path):
    # Regression: bare `npm` is a .cmd shim on Windows and cannot be
    # spawned directly; detection must route through cmd.exe (or the
    # npm CLI entry point via node) instead of degrading to "installed".
    import sys

    from app.routers import system

    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(
        system.shutil,
        "which",
        lambda name: "C:/nodejs/npm.cmd" if name == "npm.cmd" else name,
    )
    fake_node = str(tmp_path / "node.exe")  # no node_modules/npm next to it
    assert system._npm_command(fake_node) == ["cmd", "/c", "C:/nodejs/npm.cmd", "--version"]
