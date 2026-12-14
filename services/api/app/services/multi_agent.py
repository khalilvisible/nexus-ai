"""Advanced Multi-Agent System (Milestone 0.3.0 pillar C; persistent engine in 0.4.0 Phase A).

Executes a directed acyclic graph of agent/command tasks with durable state:

* runs and tasks are persisted in SQLite (`multi_agent_runs` / `multi_agent_tasks`)
  — the task graph, dependencies, assignments, outputs, errors, attempts,
  idempotency keys, checkpoints, blackboard and synthesis all survive restart;
* independent tasks run in parallel (bounded), dependents receive their
  dependencies' results via the blackboard (prompt injection + ``{{task_id}}``
  substitution);
* completed tasks are never re-run after a restart (idempotency); an interrupted
  agent task resumes by harvesting its existing AgentRun from its checkpoint
  instead of starting a duplicate run;
* lifecycle: pause (stops scheduling; in-flight agent runs keep going and are
  harvested on resume), resume from the last valid state, bounded safe retries
  (`max_attempts`, explicit retry endpoint), cancellation;
* startup recovery (`recover_interrupted`) reconciles orphaned runs to
  `interrupted` without automatically repeating external side effects.

The default runner reuses the existing AgentManager. Tests inject a fake runner.
"""

from __future__ import annotations

import asyncio
import json
import os
import time
import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import select

from ..config import settings
from ..database import SessionLocal, init_db
from ..models import AgentRun, Message, MultiAgentRun, MultiAgentTask, Project
from ..models import Session as ChatSession
from .agent_executor import agent_manager
from .events import event_bus
from .permissions import classify_command, load_permissions
from .processes import communicate_with_timeout

Runner = Callable[[dict[str, Any], dict[str, Any], dict[str, Any]], Awaitable[Any]]

_MAX_TASKS = 100
_TERMINAL_RUN_STATUSES = {"completed", "failed", "cancelled"}
_RESUMABLE_RUN_STATUSES = {"paused", "interrupted", "failed"}


class MultiAgentError(RuntimeError):
    pass


def _now() -> datetime:
    return datetime.now(UTC)


def _now_iso() -> str:
    return _now().isoformat()


def _jsonable(value: Any) -> Any:
    try:
        return json.loads(json.dumps(value, default=str))
    except (TypeError, ValueError):
        return str(value)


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
        requires = raw.get("requires_capabilities") or []
        if not isinstance(requires, list) or not all(isinstance(item, str) for item in requires):
            raise MultiAgentError(f"Task {task_id}: requires_capabilities must be an array of strings")
        try:
            max_attempts = int(raw.get("max_attempts") or 1)
        except (TypeError, ValueError):
            raise MultiAgentError(f"Task {task_id}: max_attempts must be an integer") from None
        entry: dict[str, Any] = {
            "id": task_id,
            "kind": kind,
            "agent_id": str(raw.get("agent_id") or "orchestrator"),
            "prompt": str(raw.get("prompt") or ""),
            "command": str(raw.get("command") or ""),
            "depends_on": list(dict.fromkeys(depends_on)),
            "requires_capabilities": list(dict.fromkeys(requires)),
            "max_attempts": max(1, min(max_attempts, 10)),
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
    """DB-backed orchestrator. In-memory asyncio tasks are the execution
    vehicle; SQLite is the source of truth, so a new instance over the same
    database (simulated restart) can recover and resume any run."""

    def __init__(self, runner: Runner | None = None, max_concurrency: int = 3) -> None:
        self._runner = runner or self._default_runner
        self.max_concurrency = max(1, max_concurrency)
        self._live_tasks: dict[str, asyncio.Task] = {}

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
        run_id = self._create_run(
            tasks,
            project_id=project_id,
            synthesizer_agent_id=synthesizer_agent_id,
            synthesizer_prompt=synthesizer_prompt,
            on_failure=on_failure,
            context=context or {},
        )
        self._spawn(run_id)
        return self.get(run_id)  # type: ignore[return-value]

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
        run_id = self._create_run(
            tasks,
            project_id=project_id,
            synthesizer_agent_id=synthesizer_agent_id,
            synthesizer_prompt=synthesizer_prompt,
            on_failure=on_failure,
            context=context or {},
        )
        await self._execute(run_id)
        return self.get(run_id)  # type: ignore[return-value]

    def get(self, run_id: str) -> dict[str, Any] | None:
        with SessionLocal() as db:
            run = db.get(MultiAgentRun, run_id)
            if not run:
                return None
            db.refresh(run)
            tasks = {
                task.task_id: {
                    "id": task.task_id,
                    "kind": task.kind,
                    "agent_id": task.agent_id,
                    "depends_on": list(task.depends_on or []),
                    "status": task.status,
                    "result": task.result,
                    "error": task.error,
                    "attempts": task.attempts,
                    "max_attempts": task.max_attempts,
                    "idempotency_key": task.idempotency_key,
                    "checkpoint": dict(task.checkpoint or {}),
                    "agent_run_id": task.agent_run_id,
                }
                for task in run.tasks
            }
            snapshot: dict[str, Any] = {
                "id": run.id,
                "status": run.status,
                "project_id": run.project_id,
                "on_failure": run.on_failure,
                "levels": list(run.levels or []),
                "tasks": tasks,
                "blackboard": dict(run.blackboard or {}),
                "synthesis": run.synthesis,
                "synthesizer_agent_id": run.synthesizer_agent_id,
                "error": run.error,
                "created_at": run.created_at.isoformat() if run.created_at else None,
                "started_at": run.started_at.isoformat() if run.started_at else None,
                "finished_at": run.finished_at.isoformat() if run.finished_at else None,
            }
            if run.started_at and run.finished_at:
                snapshot["duration_seconds"] = round(
                    (run.finished_at - run.started_at).total_seconds(), 3
                )
            return snapshot

    def list_runs(self, limit: int = 20) -> list[dict[str, Any]]:
        with SessionLocal() as db:
            ids = db.scalars(
                select(MultiAgentRun.id)
                .order_by(MultiAgentRun.created_at.desc())
                .limit(max(1, min(limit, 100)))
            ).all()
        return [state for run_id in ids if (state := self.get(run_id))]

    def cancel(self, run_id: str) -> bool:
        with SessionLocal() as db:
            run = db.get(MultiAgentRun, run_id)
            if not run or run.status in _TERMINAL_RUN_STATUSES:
                return False
            run.status = "cancelled"
            run.finished_at = _now()
            agent_run_ids = [task.agent_run_id for task in run.tasks if task.agent_run_id]
            db.commit()
        for agent_run_id in agent_run_ids:
            try:
                agent_manager.cancel(agent_run_id)
            except Exception:
                pass
        task = self._live_tasks.get(run_id)
        if task and not task.done():
            task.cancel()
            return True
        self._finalize_cancelled(run_id)
        return True

    def pause(self, run_id: str) -> bool:
        with SessionLocal() as db:
            run = db.get(MultiAgentRun, run_id)
            if not run or run.status not in {"queued", "running"}:
                return False
            run.status = "paused"
            db.commit()
        task = self._live_tasks.get(run_id)
        if task and not task.done():
            task.cancel()
        return True

    def resume(self, run_id: str) -> dict[str, Any]:
        with SessionLocal() as db:
            run = db.get(MultiAgentRun, run_id)
            if not run:
                raise MultiAgentError("Multi-agent run not found")
            if run.status not in _RESUMABLE_RUN_STATUSES and run.status not in {"queued", "running"}:
                raise MultiAgentError(f"Run in status '{run.status}' cannot be resumed")
            if run.status in {"queued", "running"} and self._is_live(run_id):
                return self.get(run_id)  # type: ignore[return-value]
            run.status = "queued"
            run.finished_at = None
            run.error = None
            db.commit()
        self._spawn(run_id)
        return self.get(run_id)  # type: ignore[return-value]

    def retry_task(self, run_id: str, task_id: str, *, force: bool = False) -> dict[str, Any]:
        with SessionLocal() as db:
            run = db.get(MultiAgentRun, run_id)
            if not run:
                raise MultiAgentError("Multi-agent run not found")
            task = next((item for item in run.tasks if item.task_id == task_id), None)
            if not task:
                raise MultiAgentError(f"Task not found in run: {task_id}")
            if task.status == "completed":
                raise MultiAgentError(f"Task {task_id} already completed; idempotent runs never repeat it")
            if task.status not in {"failed", "interrupted", "cancelled", "skipped"}:
                raise MultiAgentError(f"Task {task_id} in status '{task.status}' cannot be retried now")
            if task.attempts >= task.max_attempts and not force:
                raise MultiAgentError(
                    f"Task {task_id} exhausted its attempts ({task.attempts}/{task.max_attempts}); "
                    "retry with force=true to allow one more attempt"
                )
            if task.attempts >= task.max_attempts and force:
                task.max_attempts = task.attempts + 1
            task.status = "queued"
            task.error = None
            task.finished_at = None
            checkpoint = dict(task.checkpoint or {})
            checkpoint["retry_requested"] = _now_iso()
            task.checkpoint = checkpoint
            db.commit()
        return self.get(run_id)  # type: ignore[return-value]

    def recover_interrupted(self) -> int:
        """Reconcile runs orphaned by a restart: running/queued runs become
        `interrupted` (running tasks keep their checkpoints). Never resumes
        automatically — external side effects are not repeated blindly."""
        recovered = 0
        with SessionLocal() as db:
            runs = db.scalars(
                select(MultiAgentRun).where(MultiAgentRun.status.in_(["queued", "running"]))
            ).all()
            for run in runs:
                if self._is_live(run.id):
                    continue
                for task in run.tasks:
                    if task.status == "running":
                        task.status = "interrupted"
                run.status = "interrupted"
                recovered += 1
            db.commit()
        return recovered

    # ------------------------------------------------------------- internals

    def _is_live(self, run_id: str) -> bool:
        task = self._live_tasks.get(run_id)
        return bool(task and not task.done())

    def _spawn(self, run_id: str) -> None:
        if self._is_live(run_id):
            return
        self._live_tasks[run_id] = asyncio.create_task(self._execute(run_id))

    @staticmethod
    def _publish(run_id: str, event_type: str, payload: dict[str, Any]) -> None:
        try:
            event_bus.publish({"run_id": run_id, "type": event_type, "payload": payload, "created_at": _now_iso()})
        except Exception:
            pass

    def _validate_capabilities(self, normalized: list[dict[str, Any]]) -> None:
        """Phase B hook: reject assignments whose declared capabilities the
        chosen agent cannot currently satisfy. No-op for tasks that declare
        no capabilities (backwards compatible)."""
        needing = [task for task in normalized if task["requires_capabilities"]]
        if not needing:
            return
        try:
            from .capabilities import CapabilityError, assert_assignable
        except Exception:
            return
        with SessionLocal() as db:
            for task in needing:
                try:
                    assert_assignable(db, task["agent_id"], task["requires_capabilities"])
                except CapabilityError as exc:
                    raise MultiAgentError(
                        f"Task {task['id']} cannot run on agent '{task['agent_id']}': {exc}"
                    ) from exc

    def _create_run(self, tasks, *, project_id, synthesizer_agent_id, synthesizer_prompt, on_failure, context) -> str:
        # Idempotent: ensures tables exist even when the orchestrator is used
        # outside the app lifespan (tests, scripts). No-op at head.
        init_db()
        if on_failure not in {"fail_fast", "continue"}:
            raise MultiAgentError("on_failure must be 'fail_fast' or 'continue'")
        normalized = _normalize_tasks(tasks)
        levels = plan_levels(normalized)
        self._validate_capabilities(normalized)
        run_id = uuid.uuid4().hex
        with SessionLocal() as db:
            db.add(MultiAgentRun(
                id=run_id,
                project_id=project_id,
                status="queued",
                on_failure=on_failure,
                synthesizer_agent_id=synthesizer_agent_id,
                synthesizer_prompt=synthesizer_prompt or "",
                context=dict(context),
                blackboard={},
                synthesis=None,
                levels=levels,
                error=None,
            ))
            db.flush()
            for task in normalized:
                db.add(MultiAgentTask(
                    run_id=run_id,
                    task_id=task["id"],
                    kind=task["kind"],
                    agent_id=task["agent_id"],
                    prompt=task["prompt"],
                    command=task["command"],
                    depends_on=task["depends_on"],
                    status="queued",
                    attempts=0,
                    max_attempts=task["max_attempts"],
                    idempotency_key=f"{run_id}:{task['id']}",
                    checkpoint={"requires_capabilities": task["requires_capabilities"]},
                ))
            if synthesizer_agent_id:
                db.add(MultiAgentTask(
                    run_id=run_id,
                    task_id="__synthesis__",
                    kind="agent",
                    agent_id=synthesizer_agent_id,
                    prompt=synthesizer_prompt or (
                        "Integrate the results of the completed tasks into one coherent final "
                        "deliverable. Summarize what each task produced and how they combine; "
                        "flag any failures or gaps."
                    ),
                    command="",
                    depends_on=[task["id"] for task in normalized],
                    status="queued",
                    attempts=0,
                    max_attempts=1,
                    idempotency_key=f"{run_id}:__synthesis__",
                ))
            db.commit()
        self._publish(run_id, "multi_agent.started", {"levels": levels, "tasks": len(normalized)})
        return run_id

    def _run_status(self, run_id: str) -> str | None:
        with SessionLocal() as db:
            run = db.get(MultiAgentRun, run_id)
            return run.status if run else None

    def _write_checkpoint(self, run_id: str, task_id: str, payload: dict[str, Any]) -> None:
        with SessionLocal() as db:
            task = db.scalar(
                select(MultiAgentTask).where(
                    MultiAgentTask.run_id == run_id, MultiAgentTask.task_id == task_id
                )
            )
            if not task:
                return
            checkpoint = dict(task.checkpoint or {})
            checkpoint.update(payload)
            task.checkpoint = checkpoint
            if "agent_run_id" in payload:
                task.agent_run_id = str(payload["agent_run_id"]) if payload["agent_run_id"] else None
            db.commit()

    def _finalize_cancelled(self, run_id: str) -> None:
        with SessionLocal() as db:
            run = db.get(MultiAgentRun, run_id)
            if not run:
                return
            for task in run.tasks:
                if task.status in {"queued", "running"}:
                    task.status = "cancelled"
                    task.finished_at = _now()
            if run.status == "cancelled":
                run.finished_at = run.finished_at or _now()
            db.commit()

    async def _execute(self, run_id: str) -> None:
        started_perf = time.perf_counter()
        semaphore = asyncio.Semaphore(self.max_concurrency)
        try:
            with SessionLocal() as db:
                run = db.get(MultiAgentRun, run_id)
                if not run:
                    return
                if run.status == "cancelled":
                    return
                run.status = "running"
                run.started_at = run.started_at or _now()
                context = dict(run.context or {})
                context["project_id"] = run.project_id
                context["multi_agent_run_id"] = run_id
                levels = [list(level) for level in (run.levels or [])]
                on_failure = run.on_failure
                failed_any = any(task.status == "failed" for task in run.tasks)
                db.commit()
            real_levels = [level for level in levels if level != ["__synthesis__"]]
            for level in real_levels:
                status_now = self._run_status(run_id)
                if status_now == "paused":
                    self._mark_running_interrupted(run_id)
                    return
                if status_now == "cancelled":
                    self._finalize_cancelled(run_id)
                    return
                if failed_any and on_failure == "fail_fast":
                    self._skip_queued(run_id, level)
                    continue

                async def run_one(task_id: str) -> None:
                    async with semaphore:
                        await self._run_task(run_id, task_id, context)

                await asyncio.gather(*(run_one(task_id) for task_id in level))
                with SessionLocal() as db:
                    run = db.get(MultiAgentRun, run_id)
                    if run and any(
                        task.task_id in level and task.status == "failed" for task in run.tasks
                    ):
                        failed_any = True

            # Optional synthesis over the full blackboard.
            with SessionLocal() as db:
                run = db.get(MultiAgentRun, run_id)
                has_synthesis = bool(run and run.synthesizer_agent_id)
            status_now = self._run_status(run_id)
            if status_now == "paused":
                self._mark_running_interrupted(run_id)
                return
            if status_now == "cancelled":
                self._finalize_cancelled(run_id)
                return
            if has_synthesis and not (failed_any and on_failure == "fail_fast"):
                await self._run_task(run_id, "__synthesis__", context)
                with SessionLocal() as db:
                    run = db.get(MultiAgentRun, run_id)
                    synthesis_task = next(
                        (item for item in run.tasks if item.task_id == "__synthesis__"), None
                    ) if run else None
                    if synthesis_task:
                        if synthesis_task.status == "completed":
                            run.synthesis = synthesis_task.result
                        elif synthesis_task.status == "failed":
                            failed_any = True
                    db.commit()

            if self._run_status(run_id) not in {"paused", "cancelled"}:
                with SessionLocal() as db:
                    run = db.get(MultiAgentRun, run_id)
                    if run and run.status not in _TERMINAL_RUN_STATUSES:
                        # Any still-queued tasks after fail_fast are skipped.
                        for task in run.tasks:
                            if task.status == "queued":
                                task.status = "skipped"
                        run.status = "failed" if failed_any else "completed"
                        run.finished_at = _now()
                        run.error = "One or more tasks failed" if failed_any else None
                        db.commit()
                self._publish(run_id, "multi_agent.finished", {"status": "failed" if failed_any else "completed"})
            _ = started_perf
        except asyncio.CancelledError:
            status_db = self._run_status(run_id)
            if status_db == "paused":
                self._mark_running_interrupted(run_id)
            elif status_db == "cancelled":
                self._finalize_cancelled(run_id)
            else:
                self._mark_running_interrupted(run_id)
                with SessionLocal() as db:
                    run = db.get(MultiAgentRun, run_id)
                    if run and run.status not in _TERMINAL_RUN_STATUSES:
                        run.status = "interrupted"
                        db.commit()
            raise
        except Exception as exc:
            with SessionLocal() as db:
                run = db.get(MultiAgentRun, run_id)
                if run and run.status not in _TERMINAL_RUN_STATUSES:
                    run.status = "failed"
                    run.error = str(exc)[:2000]
                    run.finished_at = _now()
                    db.commit()
            self._publish(run_id, "multi_agent.finished", {"status": "failed", "error": str(exc)[:200]})
        finally:
            self._live_tasks.pop(run_id, None)

    def _mark_running_interrupted(self, run_id: str) -> None:
        with SessionLocal() as db:
            run = db.get(MultiAgentRun, run_id)
            if not run:
                return
            for task in run.tasks:
                if task.status == "running":
                    task.status = "interrupted"
            if run.status not in _TERMINAL_RUN_STATUSES and run.status != "paused":
                run.status = "interrupted"
            db.commit()

    def _skip_queued(self, run_id: str, task_ids: list[str]) -> None:
        with SessionLocal() as db:
            run = db.get(MultiAgentRun, run_id)
            if not run:
                return
            for task in run.tasks:
                if task.task_id in task_ids and task.status == "queued":
                    task.status = "skipped"
            db.commit()

    async def _run_task(self, run_id: str, task_id: str, context: dict[str, Any]) -> None:
        with SessionLocal() as db:
            run = db.get(MultiAgentRun, run_id)
            task_row = next((item for item in run.tasks if item.task_id == task_id), None) if run else None
            if not task_row or task_row.status == "running":
                return
            if task_row.status == "completed":
                return  # idempotent: never re-run completed work
            if task_row.status == "failed":
                return  # explicit retry required
            blackboard = dict(run.blackboard or {})
            task_dict = {
                "id": task_row.task_id,
                "kind": task_row.kind,
                "agent_id": task_row.agent_id,
                "prompt": task_row.prompt,
                "command": task_row.command,
                "depends_on": list(task_row.depends_on or []),
                "requires_capabilities": list((task_row.checkpoint or {}).get("requires_capabilities") or []),
            }
            existing_agent_run_id = task_row.agent_run_id
            is_retry = task_row.attempts > 0
        enriched_prompt = _substitute(task_dict["prompt"], blackboard)
        dep_ctx = _dep_context(task_dict, blackboard)
        if dep_ctx:
            enriched_prompt = f"{enriched_prompt}\n\n{dep_ctx}" if enriched_prompt else dep_ctx
        task_dict["prompt"] = enriched_prompt
        task_dict["command"] = _substitute(task_dict["command"], blackboard)

        if task_dict["kind"] == "agent" and existing_agent_run_id:
            harvested = await self._harvest_agent_run(existing_agent_run_id)
            if harvested is not None:
                kind, payload = harvested
                if kind == "completed":
                    self._persist_task_result(run_id, task_id, payload)
                else:
                    self._persist_task_failure(run_id, task_id, payload)
                return
            # Previous AgentRun no longer exists: clear and execute fresh.
            self._write_checkpoint(run_id, task_id, {"agent_run_id": None, "harvest": "not_found"})

        with SessionLocal() as db:
            task_row = db.scalar(
                select(MultiAgentTask).where(
                    MultiAgentTask.run_id == run_id, MultiAgentTask.task_id == task_id
                )
            )
            task_row.status = "running"
            task_row.attempts = (task_row.attempts or 0) + 1
            task_row.started_at = _now()
            task_row.error = None
            checkpoint = dict(task_row.checkpoint or {})
            checkpoint.update({
                "stage": "running",
                "attempt": task_row.attempts,
                "enriched_prompt": enriched_prompt[:20000],
                "retry": is_retry,
            })
            task_row.checkpoint = checkpoint
            db.commit()

        self._publish(run_id, "multi_agent.task_started", {"task_id": task_id, "agent_id": task_dict["agent_id"]})
        ctx = dict(context)
        ctx["_checkpoint"] = lambda payload: self._write_checkpoint(run_id, task_id, payload)
        ctx["_task_id"] = task_id
        try:
            result = await self._runner(task_dict, dict(blackboard), ctx)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            self._persist_task_failure(run_id, task_id, str(exc)[:2000])
            return
        self._persist_task_result(run_id, task_id, result)

    def _persist_task_result(self, run_id: str, task_id: str, result: Any) -> None:
        clean = _jsonable(result)
        with SessionLocal() as db:
            run = db.get(MultiAgentRun, run_id)
            if not run:
                return
            task = next((item for item in run.tasks if item.task_id == task_id), None)
            if task:
                task.status = "completed"
                task.result = clean
                task.error = None
                task.finished_at = _now()
                checkpoint = dict(task.checkpoint or {})
                checkpoint["stage"] = "completed"
                task.checkpoint = checkpoint
            blackboard = dict(run.blackboard or {})
            blackboard[task_id] = clean
            run.blackboard = blackboard
            db.commit()
        self._publish(run_id, "multi_agent.task_completed", {"task_id": task_id})

    def _persist_task_failure(self, run_id: str, task_id: str, error: str) -> None:
        with SessionLocal() as db:
            run = db.get(MultiAgentRun, run_id)
            if not run:
                return
            task = next((item for item in run.tasks if item.task_id == task_id), None)
            if task:
                task.status = "failed"
                task.error = error[:2000]
                task.finished_at = _now()
                checkpoint = dict(task.checkpoint or {})
                checkpoint["stage"] = "failed"
                task.checkpoint = checkpoint
            blackboard = dict(run.blackboard or {})
            blackboard[task_id] = {"status": "failed", "error": error[:2000]}
            run.blackboard = blackboard
            db.commit()
        self._publish(run_id, "multi_agent.task_failed", {"task_id": task_id, "error": error[:200]})

    async def _harvest_agent_run(self, agent_run_id: str) -> tuple[str, Any] | None:
        """Resume-by-harvest: poll a previously started AgentRun instead of
        executing the task again. Returns None only when the run is gone."""
        deadline = time.monotonic() + settings.max_agent_seconds
        while True:
            with SessionLocal() as db:
                current = db.get(AgentRun, agent_run_id)
                if not current:
                    return None
                if current.status == "completed":
                    final = db.scalar(
                        select(Message)
                        .where(Message.session_id == current.session_id, Message.role == "assistant")
                        .order_by(Message.created_at.desc())
                        .limit(1)
                    )
                    return ("completed", {
                        "run_id": agent_run_id,
                        "agent_id": current.agent_id,
                        "status": "completed",
                        "output": (final.content if final else "") or "",
                        "metrics": current.metrics or {},
                        "harvested": True,
                    })
                if current.status in {"failed", "cancelled"}:
                    return ("failed", current.error or f"Previous agent run ended as {current.status}")
            if time.monotonic() >= deadline:
                return ("failed", "Timed out harvesting the previous agent run; retry manually to re-run safely")
            await asyncio.sleep(0.5)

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
        checkpoint = context.get("_checkpoint")
        if callable(checkpoint):
            checkpoint({"stage": "running", "command_started": True})
        process = await asyncio.create_subprocess_shell(
            command, cwd=str(cwd),
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
            start_new_session=os.name != "nt",
        )
        stdout, _ = await communicate_with_timeout(process, 120)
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
        checkpoint = context.get("_checkpoint")
        if callable(checkpoint):
            checkpoint({"agent_run_id": run_id, "stage": "agent_started"})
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
