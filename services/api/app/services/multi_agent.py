"""Advanced Multi-Agent System (Milestone 0.3.0, pillar C).

Executes a directed acyclic graph of agent/command tasks:

* tasks declare ``depends_on`` — independent tasks run in parallel
  (bounded by ``max_concurrency``), dependents start only after their
  dependencies finish;
* a shared blackboard carries every task result: dependents receive their
  dependencies' results injected into their prompt (plus ``{{task_id}}``
  substitution), which is how agents communicate;
* an optional synthesizer agent runs last over the full blackboard and
  integrates all results into one final output;
* failure policy: ``fail_fast`` skips everything downstream of a failure,
  ``continue`` lets dependents run with the failure visible in context.

The default runner reuses the existing AgentManager (same agent runs,
approvals and metrics as single-agent execution). Tests inject a fake
runner, so scheduling/parallelism/blackboard behaviour is verified without
a model provider. Run state is held in memory (like workflow tasks).
"""

from __future__ import annotations

import asyncio
import json
import time
import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import select

from ..config import settings
from ..database import SessionLocal
from ..models import AgentRun, Message, Project
from ..models import Session as ChatSession
from .agent_executor import agent_manager
from .events import event_bus
from .permissions import classify_command, load_permissions

Runner = Callable[[dict[str, Any], dict[str, Any], dict[str, Any]], Awaitable[Any]]

_MAX_TASKS = 100


class MultiAgentError(RuntimeError):
    pass


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _normalize_tasks(tasks: Any) -> list[dict[str, Any]]:
    if not isinstance(tasks, list) or not tasks:
        raise MultiAgentError("tasks must be a non-empty array")
    if len(tasks) > _MAX_TASKS:
        raise MultiAgentError(f"At most {_MAX_TASKS} tasks per run")
    normalized: list[dict[str, Any]] = []
    seen: set[str] = set()
    for index, raw in enumerate(tasks):
        if not isinstance(raw, dict):
            raise MultiAgentError(f"Task at index {index} must be an object")
        task_id = str(raw.get("id") or "").strip()
        if not task_id:
            raise MultiAgentError(f"Task at index {index} is missing an 'id'")
        if task_id in seen:
            raise MultiAgentError(f"Duplicate task id: {task_id}")
        seen.add(task_id)
        kind = str(raw.get("kind") or "agent")
        if kind not in {"agent", "command"}:
            raise MultiAgentError(f"Task {task_id}: unsupported kind {kind!r} (expected 'agent' or 'command')")
        depends_on = raw.get("depends_on") or []
        if not isinstance(depends_on, list) or not all(isinstance(item, str) for item in depends_on):
            raise MultiAgentError(f"Task {task_id}: depends_on must be an array of task ids")
        if task_id in depends_on:
            raise MultiAgentError(f"Task {task_id} depends on itself")
        entry: dict[str, Any] = {
            "id": task_id,
            "kind": kind,
            "agent_id": str(raw.get("agent_id") or "orchestrator"),
            "prompt": str(raw.get("prompt") or ""),
            "command": str(raw.get("command") or ""),
            "depends_on": list(dict.fromkeys(depends_on)),
        }
        if kind == "agent" and not entry["prompt"]:
            raise MultiAgentError(f"Task {task_id}: agent tasks require a prompt")
        if kind == "command" and not entry["command"]:
            raise MultiAgentError(f"Task {task_id}: command tasks require a command")
        normalized.append(entry)
    known = {task["id"] for task in normalized}
    for task in normalized:
        unknown = [dep for dep in task["depends_on"] if dep not in known]
        if unknown:
            raise MultiAgentError(f"Task {task['id']} depends on unknown task(s): {', '.join(unknown)}")
    return normalized


def plan_levels(tasks: Any) -> list[list[str]]:
    """Validate a task graph and return topological levels (task ids)."""
    normalized = _normalize_tasks(tasks)
    by_id = {task["id"]: task for task in normalized}
    indegree = {task["id"]: len(task["depends_on"]) for task in normalized}
    dependents: dict[str, list[str]] = {task["id"]: [] for task in normalized}
    for task in normalized:
        for dep in task["depends_on"]:
            dependents[dep].append(task["id"])
    levels: list[list[str]] = []
    ready = sorted(task_id for task_id, degree in indegree.items() if degree == 0)
    placed = 0
    while ready:
        levels.append(ready)
        placed += len(ready)
        next_ready: list[str] = []
        for task_id in ready:
            for child in dependents[task_id]:
                indegree[child] -= 1
                if indegree[child] == 0:
                    next_ready.append(child)
        ready = sorted(next_ready)
    if placed != len(normalized):
        remaining = sorted(task_id for task_id, degree in indegree.items() if degree > 0)
        cycle_path = _find_cycle(remaining, by_id)
        raise MultiAgentError(f"Task graph contains a dependency cycle: {' -> '.join(cycle_path)}")
    return levels


def _find_cycle(nodes: list[str], by_id: dict[str, dict[str, Any]]) -> list[str]:
    visiting: list[str] = []
    visited: set[str] = set()

    def dfs(node_id: str) -> list[str] | None:
        if node_id in visiting:
            start = visiting.index(node_id)
            return visiting[start:] + [node_id]
        if node_id in visited:
            return None
        visiting.append(node_id)
        for dep in by_id.get(node_id, {}).get("depends_on", []):
            found = dfs(dep)
            if found:
                return found
        visiting.pop()
        visited.add(node_id)
        return None

    for node_id in nodes:
        found = dfs(node_id)
        if found:
            return found
    return nodes


def _dep_context(task: dict[str, Any], blackboard: dict[str, Any]) -> str:
    if not task["depends_on"]:
        return ""
    sections = []
    for dep in task["depends_on"]:
        result = blackboard.get(dep)
        rendered = json.dumps(result, default=str)[:4000] if result is not None else "(no result)"
        sections.append(f"--- Result of prerequisite task '{dep}' ---\n{rendered}")
    return "\n\n".join(sections)


def _substitute(text: str, blackboard: dict[str, Any]) -> str:
    for key, value in blackboard.items():
        rendered = value if isinstance(value, str) else json.dumps(value, default=str)
        text = text.replace("{{" + str(key) + "}}", rendered[:4000])
    return text


class MultiAgentOrchestrator:
    def __init__(self, runner: Runner | None = None, max_concurrency: int = 3) -> None:
        self._runner = runner or self._default_runner
        self.max_concurrency = max(1, max_concurrency)
        self.runs: dict[str, dict[str, Any]] = {}
        self._tasks: dict[str, asyncio.Task] = {}

    # ------------------------------------------------------------------ API

    def plan(self, tasks: Any) -> dict[str, Any]:
        levels = plan_levels(tasks)
        return {"levels": levels, "task_count": sum(len(level) for level in levels)}

    def start(
        self,
        tasks: Any,
        *,
        project_id: str | None = None,
        synthesizer_agent_id: str | None = None,
        synthesizer_prompt: str | None = None,
        on_failure: str = "fail_fast",
        context: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        normalized = _normalize_tasks(tasks)
        levels = plan_levels(normalized)
        if on_failure not in {"fail_fast", "continue"}:
            raise MultiAgentError("on_failure must be 'fail_fast' or 'continue'")
        run_id = uuid.uuid4().hex
        state: dict[str, Any] = {
            "id": run_id,
            "status": "queued",
            "project_id": project_id,
            "on_failure": on_failure,
            "levels": levels,
            "tasks": {
                task["id"]: {"id": task["id"], "kind": task["kind"], "agent_id": task["agent_id"],
                             "depends_on": task["depends_on"], "status": "queued", "result": None, "error": None}
                for task in normalized
            },
            "blackboard": {},
            "synthesis": None,
            "synthesizer_agent_id": synthesizer_agent_id,
            "error": None,
            "created_at": _now_iso(),
            "started_at": None,
            "finished_at": None,
        }
        self.runs[run_id] = state
        self._publish(run_id, "multi_agent.started", {"levels": levels, "tasks": len(normalized)})
        self._tasks[run_id] = asyncio.create_task(
            self._execute(
                run_id,
                normalized,
                levels,
                project_id=project_id,
                synthesizer_agent_id=synthesizer_agent_id,
                synthesizer_prompt=synthesizer_prompt,
                on_failure=on_failure,
                context=context or {},
            )
        )
        return self._snapshot(run_id)

    def get(self, run_id: str) -> dict[str, Any] | None:
        if run_id not in self.runs:
            return None
        return self._snapshot(run_id)

    def cancel(self, run_id: str) -> bool:
        task = self._tasks.get(run_id)
        if task and not task.done():
            task.cancel()
            return True
        return False

    async def execute(
        self,
        tasks: Any,
        *,
        project_id: str | None = None,
        synthesizer_agent_id: str | None = None,
        synthesizer_prompt: str | None = None,
        on_failure: str = "fail_fast",
        context: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Blocking variant (used by tests and inline callers)."""
        run_id = uuid.uuid4().hex
        normalized = _normalize_tasks(tasks)
        levels = plan_levels(normalized)
        if on_failure not in {"fail_fast", "continue"}:
            raise MultiAgentError("on_failure must be 'fail_fast' or 'continue'")
        self.runs[run_id] = {
            "id": run_id, "status": "queued", "project_id": project_id, "on_failure": on_failure,
            "levels": levels,
            "tasks": {task["id"]: {"id": task["id"], "kind": task["kind"], "agent_id": task["agent_id"],
                                   "depends_on": task["depends_on"], "status": "queued", "result": None, "error": None}
                      for task in normalized},
            "blackboard": {}, "synthesis": None, "synthesizer_agent_id": synthesizer_agent_id,
            "error": None, "created_at": _now_iso(), "started_at": None, "finished_at": None,
        }
        await self._execute(run_id, normalized, levels, project_id=project_id,
                            synthesizer_agent_id=synthesizer_agent_id,
                            synthesizer_prompt=synthesizer_prompt, on_failure=on_failure,
                            context=context or {})
        return self._snapshot(run_id)

    # ------------------------------------------------------------- internals

    def _snapshot(self, run_id: str) -> dict[str, Any]:
        return json.loads(json.dumps(self.runs[run_id], default=str))

    @staticmethod
    def _publish(run_id: str, event_type: str, payload: dict[str, Any]) -> None:
        try:
            event_bus.publish({"run_id": run_id, "type": event_type, "payload": payload, "created_at": _now_iso()})
        except Exception:
            pass

    async def _execute(
        self,
        run_id: str,
        tasks: list[dict[str, Any]],
        levels: list[list[str]],
        *,
        project_id: str | None,
        synthesizer_agent_id: str | None,
        synthesizer_prompt: str | None,
        on_failure: str,
        context: dict[str, Any],
    ) -> None:
        state = self.runs[run_id]
        by_id = {task["id"]: task for task in tasks}
        semaphore = asyncio.Semaphore(self.max_concurrency)
        started = time.perf_counter()
        state["status"] = "running"
        state["started_at"] = _now_iso()
        ctx = dict(context)
        ctx["project_id"] = project_id
        ctx["multi_agent_run_id"] = run_id
        failed_any = False
        try:
            for level in levels:
                if failed_any and on_failure == "fail_fast":
                    for task_id in level:
                        state["tasks"][task_id]["status"] = "skipped"
                    continue

                async def run_one(task_id: str) -> None:
                    task = dict(by_id[task_id])
                    record = state["tasks"][task_id]
                    record["status"] = "running"
                    self._publish(run_id, "multi_agent.task_started", {"task_id": task_id, "agent_id": task["agent_id"]})
                    async with semaphore:
                        enriched_prompt = _substitute(task["prompt"], state["blackboard"])
                        dep_ctx = _dep_context(task, state["blackboard"])
                        if dep_ctx:
                            enriched_prompt = f"{enriched_prompt}\n\n{dep_ctx}" if enriched_prompt else dep_ctx
                        task["prompt"] = enriched_prompt
                        task["command"] = _substitute(task["command"], state["blackboard"])
                        try:
                            result = await self._runner(task, dict(state["blackboard"]), ctx)
                        except asyncio.CancelledError:
                            record["status"] = "cancelled"
                            raise
                        except Exception as exc:
                            record["status"] = "failed"
                            record["error"] = str(exc)[:2000]
                            state["blackboard"][task_id] = {"status": "failed", "error": record["error"]}
                            self._publish(run_id, "multi_agent.task_failed", {"task_id": task_id, "error": record["error"]})
                            return
                    record["status"] = "completed"
                    record["result"] = result
                    state["blackboard"][task_id] = result
                    self._publish(run_id, "multi_agent.task_completed", {"task_id": task_id})

                results = await asyncio.gather(*(run_one(task_id) for task_id in level), return_exceptions=True)
                for outcome in results:
                    if isinstance(outcome, asyncio.CancelledError):
                        raise outcome
                if any(state["tasks"][task_id]["status"] == "failed" for task_id in level):
                    failed_any = True

            if synthesizer_agent_id and not (failed_any and on_failure == "fail_fast"):
                synthesis_task = {
                    "id": "__synthesis__",
                    "kind": "agent",
                    "agent_id": synthesizer_agent_id,
                    "prompt": synthesizer_prompt or (
                        "Integrate the results of the completed tasks into one coherent final deliverable. "
                        "Summarize what each task produced and how they combine; flag any failures or gaps."
                    ),
                    "command": "",
                    "depends_on": [task["id"] for task in tasks],
                }
                dep_ctx = _dep_context(synthesis_task, state["blackboard"])
                synthesis_task["prompt"] = f"{synthesis_task['prompt']}\n\n{dep_ctx}"
                state["status"] = "running"
                state["tasks"]["__synthesis__"] = {
                    "id": "__synthesis__", "kind": "agent", "agent_id": synthesizer_agent_id,
                    "depends_on": synthesis_task["depends_on"], "status": "running", "result": None, "error": None,
                }
                try:
                    synthesis = await self._runner(synthesis_task, dict(state["blackboard"]), ctx)
                    state["synthesis"] = synthesis
                    state["tasks"]["__synthesis__"]["status"] = "completed"
                    state["tasks"]["__synthesis__"]["result"] = synthesis
                except Exception as exc:
                    state["tasks"]["__synthesis__"]["status"] = "failed"
                    state["tasks"]["__synthesis__"]["error"] = str(exc)[:2000]
                    failed_any = True

            state["status"] = "failed" if failed_any else "completed"
            state["finished_at"] = _now_iso()
            state["duration_seconds"] = round(time.perf_counter() - started, 3)
            self._publish(run_id, "multi_agent.finished", {"status": state["status"]})
        except asyncio.CancelledError:
            for record in state["tasks"].values():
                if record["status"] in {"queued", "running"}:
                    record["status"] = "cancelled"
            state["status"] = "cancelled"
            state["finished_at"] = _now_iso()
            self._publish(run_id, "multi_agent.finished", {"status": "cancelled"})
            raise
        except Exception as exc:
            state["status"] = "failed"
            state["error"] = str(exc)[:2000]
            state["finished_at"] = _now_iso()
            self._publish(run_id, "multi_agent.finished", {"status": "failed", "error": state["error"]})
        finally:
            self._tasks.pop(run_id, None)

    async def _default_runner(
        self, task: dict[str, Any], blackboard: dict[str, Any], context: dict[str, Any]
    ) -> Any:
        if task["kind"] == "command":
            return await self._run_command_task(task, context)
        return await asyncio.to_thread(self._run_agent_task_sync, task, context)

    async def _run_command_task(self, task: dict[str, Any], context: dict[str, Any]) -> Any:
        command = task["command"]
        db = SessionLocal()
        try:
            permissions = load_permissions(db)
            decision = classify_command(command, permissions.get("command_mode", "safe"))
            if not decision.allowed:
                raise MultiAgentError(decision.reason)
            project = db.get(Project, context.get("project_id")) if context.get("project_id") else None
        finally:
            db.close()
        cwd = Path(project.path) if project else settings.data_dir / "projects" / "scratch"
        cwd.mkdir(parents=True, exist_ok=True)
        process = await asyncio.create_subprocess_shell(
            command, cwd=str(cwd),
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
        )
        stdout, _ = await asyncio.wait_for(process.communicate(), timeout=120)
        output = stdout.decode("utf-8", errors="replace")[:20000]
        if process.returncode != 0:
            raise MultiAgentError(f"Command exited {process.returncode}: {output[:1000]}")
        return {"command": command, "exit_code": process.returncode, "output": output}

    def _run_agent_task_sync(self, task: dict[str, Any], context: dict[str, Any]) -> Any:
        db = SessionLocal()
        try:
            session = ChatSession(
                project_id=context.get("project_id"),
                title=f"Multi-agent: {task['id']}",
                mode="agent",
                status="running",
            )
            db.add(session)
            db.commit()
            db.refresh(session)
            db.add(Message(session_id=session.id, role="user", content=task["prompt"]))
            run = AgentRun(
                session_id=session.id,
                project_id=context.get("project_id"),
                agent_id=task.get("agent_id") or "orchestrator",
                goal=task["prompt"],
                status="queued",
                context={
                    "multi_agent_run_id": context.get("multi_agent_run_id"),
                    "task_id": task["id"],
                    "depends_on": task.get("depends_on", []),
                },
            )
            db.add(run)
            db.commit()
            db.refresh(run)
            run_id = run.id
        finally:
            db.close()
        agent_manager.start(run_id)
        deadline = time.monotonic() + settings.max_agent_seconds
        while time.monotonic() < deadline:
            time.sleep(0.5)
            db = SessionLocal()
            try:
                current = db.get(AgentRun, run_id)
                if not current:
                    raise MultiAgentError("Agent run disappeared")
                if current.status in {"completed", "failed", "cancelled"}:
                    if current.status != "completed":
                        raise MultiAgentError(current.error or f"Agent run {current.status}")
                    final = db.scalar(
                        select(Message)
                        .where(Message.session_id == current.session_id, Message.role == "assistant")
                        .order_by(Message.created_at.desc())
                        .limit(1)
                    )
                    return {
                        "run_id": run_id,
                        "agent_id": current.agent_id,
                        "status": "completed",
                        "output": (final.content if final else "") or "",
                        "metrics": current.metrics or {},
                    }
            finally:
                db.close()
        agent_manager.cancel(run_id)
        raise MultiAgentError(f"Agent task {task['id']} timed out")


multi_agent_manager = MultiAgentOrchestrator(max_concurrency=3)
