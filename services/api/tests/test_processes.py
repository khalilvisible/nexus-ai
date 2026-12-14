"""Subprocess timeout cleanup: a timed-out command must not orphan children."""

from __future__ import annotations

import asyncio
import sys
import time

import pytest

from app.services.processes import communicate_with_timeout


async def test_timeout_kills_the_process():
    process = await asyncio.create_subprocess_exec(
        sys.executable,
        "-c",
        "import time; time.sleep(30)",
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    with pytest.raises(TimeoutError):
        await communicate_with_timeout(process, 0.5)
    assert process.returncode is not None


async def test_timeout_kills_grandchildren(tmp_path):
    """The direct child spawns a grandchild that would write a marker file
    after ~2s if it survived. Killing only the child (the old behaviour)
    would leave the grandchild alive to write it."""
    marker = tmp_path / "grandchild-survived.txt"
    grandchild = tmp_path / "grandchild.py"
    grandchild.write_text(
        "import sys, time\n"
        "time.sleep(2)\n"
        "open(sys.argv[1], 'w').write('x')\n",
        encoding="utf-8",
    )
    child = tmp_path / "child.py"
    child.write_text(
        "import subprocess, sys, time\n"
        f"subprocess.Popen([sys.executable, r'{grandchild}', sys.argv[1]])\n"
        "time.sleep(30)\n",
        encoding="utf-8",
    )
    kwargs: dict = {}
    if sys.platform != "win32":
        kwargs["start_new_session"] = True
    process = await asyncio.create_subprocess_exec(
        sys.executable,
        str(child),
        str(marker),
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        **kwargs,
    )
    with pytest.raises(TimeoutError):
        await communicate_with_timeout(process, 0.7)
    # Give a surviving grandchild ample time to write its marker.
    deadline = time.time() + 3.0
    while time.time() < deadline and not marker.exists():
        await asyncio.sleep(0.1)
    assert not marker.exists()
