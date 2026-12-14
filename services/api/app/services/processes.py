"""Shared subprocess helpers: timed communication that never orphans children."""

from __future__ import annotations

import asyncio
import os
import signal
import subprocess
from typing import Any


def kill_process_tree(process: asyncio.subprocess.Process) -> None:
    """Terminate a process and its children, not only the direct child.

    A shell/command timeout that only kills the direct child leaves
    grandchildren (git helpers, PowerShell children, Chromium, …) running
    unattended. On POSIX we signal the child's process group — but only
    when the child leads its own group (spawned with
    ``start_new_session=True``); signalling our own group would kill the
    API server itself, so there we fall back to killing just the child.
    """
    try:
        if process.returncode is not None:
            return
        if os.name == "nt":
            subprocess.run(
                ["taskkill", "/PID", str(process.pid), "/T", "/F"],
                capture_output=True,
                timeout=10,
                check=False,
            )
            return
        try:
            group = os.getpgid(process.pid)
        except (ProcessLookupError, PermissionError, OSError):
            group = None
        if group is not None and group != os.getpgrp():
            os.killpg(group, signal.SIGKILL)
        else:
            process.kill()
    except (ProcessLookupError, PermissionError, OSError, subprocess.SubprocessError):
        try:
            process.kill()
        except (ProcessLookupError, OSError):
            return


async def communicate_with_timeout(
    process: asyncio.subprocess.Process,
    timeout: float,
    *,
    input_data: bytes | None = None,
) -> tuple[Any, Any]:
    """``process.communicate()`` bounded by ``timeout``.

    On timeout the whole process tree is killed and reaped before the
    ``TimeoutError`` propagates, so no orphan keeps running (or holding
    pipes/files) after the caller has moved on.
    """
    try:
        if input_data is not None:
            return await asyncio.wait_for(process.communicate(input_data), timeout=timeout)
        return await asyncio.wait_for(process.communicate(), timeout=timeout)
    except TimeoutError:
        kill_process_tree(process)
        try:
            await asyncio.wait_for(process.wait(), timeout=5)
        except (TimeoutError, OSError):
            pass
        raise
