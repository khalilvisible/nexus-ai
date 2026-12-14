from __future__ import annotations

import asyncio
import json
import os
import tempfile
from pathlib import Path
from typing import Any

from ..config import settings
from ..models import AgentRun
from .node_runtime import resolve_node
from .processes import kill_process_tree
from .tools import ToolExecutor, ToolResult


class BatchExecutor:
    def __init__(
        self,
        root: Path,
        *,
        permissions: dict[str, Any],
        db,
        run: AgentRun,
    ) -> None:
        self.root = root
        self.executor = ToolExecutor(root, permissions=permissions, db=db, run=run)

    async def execute(self, script: str, timeout: int = 120) -> ToolResult:
        if not script.strip():
            return ToolResult(False, "A batch script is required")
        node = resolve_node()
        if node is None:
            return ToolResult(
                False,
                "Node.js 22+ is required for batch execution but was not found. "
                "Install Node.js 22+, bundle the runtime (scripts/fetch-node-runtime), "
                "or set NEXUS_NODE_PATH to a node binary. Other agent tools still work.",
                {"node_available": False},
            )
        timeout = max(5, min(int(timeout), settings.max_command_seconds))
        runtime_dir = settings.data_dir / "batch"
        runtime_dir.mkdir(parents=True, exist_ok=True)
        descriptor, name = tempfile.mkstemp(
            prefix="nexus-batch-", suffix=".ts", dir=runtime_dir
        )
        script_path = Path(name)
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            handle.write(script)

        env = os.environ.copy()
        env.pop("NEXUS_API_TOKEN", None)
        env["NEXUS_BATCH_SCRIPT"] = str(script_path)
        env["NODE_NO_WARNINGS"] = "1"
        bootstrap = Path(__file__).with_name("batch_runtime.mjs")
        try:
            process = await asyncio.create_subprocess_exec(
                node,
                "--permission",
                f"--allow-fs-read={script_path}",
                # The bootstrap itself must be readable, otherwise Node's
                # permission model rejects loading it (observed on Windows,
                # where the entry module is canonicalised to a \\?\ path).
                f"--allow-fs-read={bootstrap}",
                "--experimental-strip-types",
                str(bootstrap),
                cwd=str(self.root),
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                env=env,
            )
        except FileNotFoundError:
            script_path.unlink(missing_ok=True)
            return ToolResult(
                False,
                "Node.js was found but could not be executed. "
                "Check NEXUS_NODE_PATH or reinstall Node.js 22+.",
                {"node_available": False},
            )

        try:
            calls, stderr = await asyncio.wait_for(self._bridge(process), timeout=timeout)
        except TimeoutError:
            kill_process_tree(process)
            await process.wait()
            return ToolResult(False, f"Batch script timed out after {timeout} seconds")
        except RuntimeError as exc:
            return ToolResult(False, f"Batch script failed: {exc}")
        finally:
            script_path.unlink(missing_ok=True)

        output = (
            "\n".join(
                f"{item['method']}: {'ok' if item['ok'] else 'failed'}" for item in calls
            )
            or "(no tool calls)"
        )
        if stderr.strip():
            output += f"\n[script output]\n{stderr.strip()[:4000]}"
        return ToolResult(True, output, {"calls": calls, "script": script[:4000]})

    async def _bridge(self, process) -> tuple[list[dict[str, Any]], str]:
        calls: list[dict[str, Any]] = []
        stderr_task = asyncio.create_task(process.stderr.read())

        async def handle(message: dict[str, Any]) -> None:
            method = str(message.get("method", ""))
            params = message.get("params") or {}
            try:
                if method == "run_command":
                    result = await self.executor.execute(
                        "run_command", params, approved=False, interactive=False
                    )
                else:
                    result = await self.executor.execute(method, params)
            except Exception as exc:  # keep the bridge alive for remaining calls
                result = ToolResult(False, f"Tool error: {exc}")
            calls.append({"method": method, "ok": result.ok})
            response: dict[str, Any] = {
                "id": message.get("id"),
                "ok": result.ok,
                "result": {"output": result.output, "data": result.data},
            }
            if not result.ok:
                response["error"] = result.output
            try:
                process.stdin.write((json.dumps(response) + "\n").encode())
                await process.stdin.drain()
            except (BrokenPipeError, ConnectionResetError):
                pass

        error: str | None = None
        try:
            while True:
                line = await process.stdout.readline()
                if not line:
                    break
                try:
                    message = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if message.get("done"):
                    error = str(message.get("error") or "") or None
                    break
                await handle(message)
        finally:
            stderr = (await stderr_task).decode("utf-8", errors="replace")
            await process.wait()

        if error:
            raise RuntimeError(error)
        if process.returncode not in (0, None):
            raise RuntimeError(
                stderr.strip()[:2000] or f"Node exited with code {process.returncode}"
            )
        return calls, stderr
