from __future__ import annotations

import asyncio
import json
import os
import shutil
import signal
import subprocess
from pathlib import Path

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from ..auth import authorize_websocket
from ..config import settings
from ..database import SessionLocal
from ..models import Project

router = APIRouter(tags=["terminal"])

_ACTIVE = 0
_LOCK = asyncio.Lock()


def _close_pty(pty_process) -> None:  # noqa: ANN001 - ptyprocess type is optional
    """Kill a PTY child without blocking on waitpid.

    ``PtyProcess.close()`` calls ``isalive()``, which performs a blocking
    ``waitpid()`` once the reader has seen EOF. That can freeze the API event
    loop while the shell is still alive.
    """
    try:
        pty_process.kill(signal.SIGKILL)
    except Exception:
        pass
    try:
        os.waitpid(pty_process.pid, os.WNOHANG)
    except Exception:
        pass
    try:
        pty_process.fileobj.close()
    except Exception:
        pass
    pty_process.fd = -1
    pty_process.closed = True


def _shell_command() -> list[str]:
    if os.name == "nt":
        powershell = shutil.which("pwsh") or shutil.which("powershell")
        if powershell:
            return [powershell, "-NoLogo"]
        return [os.environ.get("COMSPEC", "cmd.exe")]
    return [shutil.which("bash") or "/bin/bash", "-l"]


@router.websocket("/ws/terminal")
async def terminal_socket(websocket: WebSocket, project_id: str | None = None):
    global _ACTIVE
    if not await authorize_websocket(websocket):
        return
    async with _LOCK:
        if _ACTIVE >= 8:
            await websocket.close(code=4429, reason="Too many terminal sessions")
            return
        _ACTIVE += 1

    cwd = settings.data_dir
    if project_id:
        with SessionLocal() as db:
            project = db.get(Project, project_id)
            if project:
                cwd = project.path
    Path(cwd).mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env.pop("NEXUS_API_TOKEN", None)

    process = None
    reader_task = None
    output_queue: asyncio.Queue[str] = asyncio.Queue(maxsize=256)

    def enqueue_output(text: str) -> None:
        """Drop the oldest chunk when the websocket consumer falls behind."""
        if output_queue.full():
            try:
                output_queue.get_nowait()
            except asyncio.QueueEmpty:
                pass
        try:
            output_queue.put_nowait(text)
        except asyncio.QueueFull:
            pass

    try:
        if os.name == "nt":
            process = await asyncio.create_subprocess_exec(
                *_shell_command(),
                cwd=str(cwd),
                env=env,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
            )
            stream_process = process

            async def read_output() -> None:
                assert stream_process.stdout is not None
                try:
                    while True:
                        data = await stream_process.stdout.read(4096)
                        if not data:
                            break
                        enqueue_output(data.decode("utf-8", errors="replace"))
                except Exception:
                    pass
                enqueue_output("\r\n[process exited]\r\n")

            async def write_input(data: str) -> None:
                if stream_process.stdin:
                    stream_process.stdin.write(data.encode("utf-8"))
                    await stream_process.stdin.drain()

            def close_process() -> None:
                if stream_process.returncode is None:
                    try:
                        subprocess.run(
                            [
                                "taskkill",
                                "/PID",
                                str(stream_process.pid),
                                "/T",
                                "/F",
                            ],
                            capture_output=True,
                            timeout=10,
                            check=False,
                        )
                    except (OSError, subprocess.SubprocessError):
                        stream_process.kill()

            reader_task = asyncio.create_task(read_output())
        else:
            from ptyprocess import PtyProcess

            process = PtyProcess.spawn(
                _shell_command(),
                cwd=str(cwd),
                env=env,
                dimensions=(24, 100),
            )
            pty_process = process
            loop = asyncio.get_running_loop()

            def read_output() -> None:
                try:
                    while True:
                        data = pty_process.read(4096)
                        if not data:
                            break
                        if isinstance(data, bytes):
                            data = data.decode("utf-8", errors="replace")
                        loop.call_soon_threadsafe(enqueue_output, data)
                except Exception:
                    loop.call_soon_threadsafe(
                        enqueue_output, "\r\n[process exited]\r\n"
                    )

            async def write_input(data: str) -> None:
                pty_process.write(data.encode("utf-8"))

            def close_process() -> None:
                _close_pty(pty_process)

            reader_task = asyncio.create_task(asyncio.to_thread(read_output))

        async def forward() -> None:
            while True:
                data = await output_queue.get()
                await websocket.send_text(data)

        forward_task = asyncio.create_task(forward())
        try:
            while True:
                raw = await websocket.receive_text()
                try:
                    message = json.loads(raw)
                except json.JSONDecodeError:
                    await write_input(raw)
                    continue
                if message.get("type") == "input":
                    await write_input(str(message.get("data", "")))
                elif message.get("type") == "resize" and os.name != "nt":
                    pty_process.setwinsize(
                        int(message.get("rows", 24)), int(message.get("cols", 100))
                    )
                elif message.get("type") == "close":
                    break
        finally:
            forward_task.cancel()
            if reader_task:
                reader_task.cancel()
    except WebSocketDisconnect:
        pass
    except Exception as exc:
        try:
            await websocket.send_text(f"\r\n[nexus terminal error] {exc}\r\n")
        except Exception:
            pass
    finally:
        if process:
            close_process()
        if reader_task and not reader_task.done():
            reader_task.cancel()
        async with _LOCK:
            _ACTIVE -= 1
        try:
            await websocket.close()
        except Exception:
            pass
