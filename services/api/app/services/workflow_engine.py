from __future__ import annotations

import asyncio
import os
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from ..config import settings
from ..database import SessionLocal
from ..models import (
    AgentRun,
    Message,
    Project,
    Workflow,
    WorkflowRun,
)
from ..models import Session as ChatSession
from .agent_executor import agent_manager
from .path_guard import PathGuard
from .permissions import classify_command, load_permissions
from .processes import communicate_with_timeout


class WorkflowManager:
    def __init__(self) -> None:
        self.tasks: dict[str, asyncio.Task] = {}

    def start(self, run_id: str) -> None:
        existing = self.tasks.get(run_id)
        if existing and not existing.done():
            return
        self.tasks[run_id] = asyncio.create_task(self._execute(run_id))

    def cancel(self, run_id: str) -> bool:
        task = self.tasks.get(run_id)
        if task and not task.done():
            task.cancel()
            return True
        return False

    def recover_interrupted(self) -> int:
        """0.4.0 Phase F: runs left in queued/running by a previous process
        become `interrupted` (node_states preserved) so they can be resumed
        explicitly instead of being silently orphaned."""
        recovered = 0
        db = SessionLocal()
        try:
            stale = [
                run
                for run in db.query(WorkflowRun)
                .filter(WorkflowRun.status.in_(["queued", "running"]))
                .all()
                if not (self.tasks.get(run.id) and not self.tasks[run.id].done())
            ]
            for run in stale:
                run.status = "interrupted"
                recovered += 1
            if stale:
                db.commit()
            return recovered
        finally:
            db.close()

    async def _execute(self, run_id: str) -> None:
        started = time.perf_counter()
        db = SessionLocal()
        try:
            run = db.get(WorkflowRun, run_id)
            if not run:
                return
            workflow = db.get(Workflow, run.workflow_id)
            if not workflow:
                raise RuntimeError("Workflow no longer exists")
            run.status = "running"
            run.started_at = run.started_at or datetime.now(UTC)
            db.commit()
            await self._run_graph(db, run, workflow, started)
        except asyncio.CancelledError:
            run = db.get(WorkflowRun, run_id)
            if run:
                run.status = "cancelled"
                run.finished_at = datetime.now(UTC)
                db.commit()
        except Exception as exc:
            run = db.get(WorkflowRun, run_id)
            if run:
                run.status = "failed"
                run.error = str(exc)[:4000]
                run.finished_at = datetime.now(UTC)
                db.commit()
        finally:
            self.tasks.pop(run_id, None)
            db.close()

    async def _run_graph(
        self,
        db,
        run: WorkflowRun,
        workflow: Workflow,
        started: float,
    ) -> None:
        definition = workflow.definition or {}
        nodes = {node["id"]: node for node in definition.get("nodes", []) if node.get("id")}
        edges = definition.get("edges", [])
        if not nodes:
            raise RuntimeError("Workflow has no nodes")
        start = next(
            (node for node in nodes.values() if node.get("type") == "start"),
            next(iter(nodes.values())),
        )
        context = dict(run.context or {})
        states = dict(run.node_states or {})
        visited: set[str] = set()

        resume_node = context.pop("_resume_node", None)
        first = nodes.get(resume_node) or start

        async def visit(node_id: str) -> None:
            nonlocal context
            if time.perf_counter() - started > settings.max_agent_seconds:
                raise TimeoutError("Workflow exceeded the execution time limit")
            if node_id in visited:
                raise RuntimeError(f"Workflow loop detected at node {node_id}")
            visited.add(node_id)
            if len(visited) > 100:
                raise RuntimeError("Workflow exceeded the node limit")
            node = nodes.get(node_id)
            if not node:
                raise RuntimeError(f"Workflow node not found: {node_id}")
            node_type = node.get("type", "end")
            config = node.get("config", {})
            # 0.4.0 resume: never re-execute a completed node. Follow its
            # outgoing edges (stored branch for conditions) instead.
            existing_state = states.get(node_id) or {}
            if existing_state.get("status") == "completed":
                if node_type == "end":
                    run.status = "completed"
                    run.finished_at = run.finished_at or datetime.now(UTC)
                    run.node_states = dict(states)
                    run.context = dict(context)
                    db.commit()
                    return
                if node_type == "condition":
                    branch = existing_state.get("branch") or self._condition(config, context)
                    next_id = config.get(f"{branch}_next")
                    if next_id:
                        await visit(next_id)
                        return
                for edge in edges:
                    if edge.get("from") == node_id:
                        await visit(edge["to"])
                return
            states[node_id] = {"status": "running", "started_at": datetime.now(UTC).isoformat()}
            run.node_states = dict(states)
            db.commit()
            try:
                if node_type == "start":
                    pass
                elif node_type == "end":
                    states[node_id] = {"status": "completed"}
                    run.status = "completed"
                    run.finished_at = datetime.now(UTC)
                    run.node_states = dict(states)
                    run.context = dict(context)
                    db.commit()
                    return
                elif node_type == "agent":
                    result = await self._agent_node(db, run, workflow, node, context)
                    context[node_id] = result
                elif node_type == "command":
                    context[node_id] = await self._command_node(db, run, config)
                elif node_type == "filesystem":
                    context[node_id] = await self._filesystem_node(db, run, config, context)
                elif node_type == "condition":
                    branch = self._condition(config, context)
                    states[node_id] = {"status": "completed", "branch": branch}
                    run.node_states = dict(states)
                    run.context = dict(context)
                    db.commit()
                    next_id = config.get(f"{branch}_next")
                    if next_id:
                        await visit(next_id)
                    return
                elif node_type == "approval":
                    if context.get("_approval_decision") != "approved":
                        run.status = "waiting_approval"
                        run.context = {**context, "_resume_node": node_id}
                        run.node_states = dict(states)
                        db.commit()
                        return
                    context.pop("_approval_decision", None)
                    states[node_id] = {"status": "completed"}
                elif node_type == "loop":
                    # 0.4.0: repeat the single outgoing branch up to `times`
                    # (capped) with a fresh visited set per iteration. Body
                    # nodes use the same branch executor as parallel nodes
                    # (agent/command/filesystem).
                    try:
                        times = max(1, min(int(config.get("times") or 1), 20))
                    except (TypeError, ValueError):
                        times = 1
                    child_ids = [edge["to"] for edge in edges if edge.get("from") == node_id]
                    if not child_ids:
                        raise RuntimeError("Loop node needs an outgoing edge to its body")
                    iterations: list[dict[str, Any]] = []
                    for iteration in range(times):
                        branch_results = await asyncio.gather(
                            *(
                                self._run_branch(db, run, workflow, child, context, started)
                                for child in child_ids
                            )
                        )
                        merged: dict[str, Any] = {}
                        for branch_context in branch_results:
                            for child in child_ids:
                                if child in branch_context:
                                    merged[child] = branch_context[child]
                            context.update(branch_context)
                        iterations.append(merged)
                        context[node_id] = list(iterations)
                        states[node_id] = {
                            "status": "running",
                            "iteration": iteration + 1,
                            "iterations_total": times,
                        }
                        run.node_states = dict(states)
                        run.context = dict(context)
                        db.commit()
                    context[node_id] = iterations
                    states[node_id] = {"status": "completed", "iterations": times}
                    run.node_states = dict(states)
                    run.context = dict(context)
                    db.commit()
                    # Loop topology is loop → body → next: continue from the
                    # body's outgoing edges (excluding any back-edge to the
                    # loop), then return like a condition node.
                    exits: list[str] = []
                    for child in child_ids:
                        for edge in edges:
                            if edge.get("from") == child and edge.get("to") != node_id:
                                exits.append(edge["to"])
                    for exit_id in exits:
                        await visit(exit_id)
                    return
                elif node_type == "parallel":
                    children = [edge["to"] for edge in edges if edge.get("from") == node_id]
                    results = await asyncio.gather(
                        *(
                            self._run_branch(db, run, workflow, child, context, started)
                            for child in children
                        )
                    )
                    for result in results:
                        context.update(result)
                else:
                    raise RuntimeError(f"Unsupported workflow node type: {node_type}")
                states[node_id] = {
                    **states.get(node_id, {}),
                    "status": "completed",
                    "finished_at": datetime.now(UTC).isoformat(),
                }
                run.node_states = dict(states)
                run.context = dict(context)
                db.commit()
            except Exception as exc:
                states[node_id] = {
                    **states.get(node_id, {}),
                    "status": "failed",
                    "error": str(exc)[:1000],
                }
                run.node_states = dict(states)
                run.context = dict(context)
                db.commit()
                raise
            for edge in edges:
                if edge.get("from") == node_id:
                    await visit(edge["to"])

        await visit(first["id"])
        if run.status not in {"completed", "waiting_approval", "failed", "cancelled", "interrupted"}:
            run.status = "completed"
            run.finished_at = datetime.now(UTC)
            db.commit()

    async def _run_branch(
        self,
        db,
        run: WorkflowRun,
        workflow: Workflow,
        node_id: str,
        context: dict[str, Any],
        started: float,
    ) -> dict[str, Any]:
        branch_context = dict(context)
        node = next(
            (item for item in workflow.definition.get("nodes", []) if item.get("id") == node_id),
            None,
        )
        if not node:
            raise RuntimeError(f"Parallel branch node not found: {node_id}")
        node_type = node.get("type")
        if node_type == "agent":
            branch_context[node_id] = await self._agent_node(
                db, run, workflow, node, branch_context
            )
        elif node_type == "command":
            branch_context[node_id] = await self._command_node(db, run, node.get("config", {}))
        elif node_type == "filesystem":
            branch_context[node_id] = await self._filesystem_node(
                db, run, node.get("config", {}), branch_context
            )
        else:
            raise RuntimeError(f"Unsupported parallel node type: {node_type}")
        return branch_context

    async def _agent_node(
        self,
        db,
        run: WorkflowRun,
        workflow: Workflow,
        node: dict[str, Any],
        context: dict[str, Any],
    ) -> dict[str, Any]:
        prompt = str(
            node.get("config", {}).get("prompt")
            or workflow.description
            or "Complete this workflow step."
        )
        for key, value in context.items():
            prompt = prompt.replace("{{" + str(key) + "}}", str(value))
        session = ChatSession(
            project_id=run.context.get("project_id"),
            title=f"Workflow: {workflow.name}",
            mode="agent",
            status="running",
        )
        db.add(session)
        db.commit()
        db.refresh(session)
        db.add(Message(session_id=session.id, role="user", content=prompt))
        agent_run = AgentRun(
            session_id=session.id,
            project_id=run.context.get("project_id"),
            agent_id=node.get("config", {}).get("agent_id", "orchestrator"),
            goal=prompt,
            status="queued",
            context={"workflow_run_id": run.id},
        )
        db.add(agent_run)
        db.commit()
        db.refresh(agent_run)
        agent_id = agent_run.id
        agent_manager.start(agent_id)
        deadline = time.monotonic() + settings.max_agent_seconds
        while time.monotonic() < deadline:
            await asyncio.sleep(0.8)
            db.expire_all()
            current = db.get(AgentRun, agent_id)
            if not current:
                raise RuntimeError("Workflow agent run disappeared")
            if current.status in {"completed", "failed", "cancelled"}:
                if current.status != "completed":
                    raise RuntimeError(current.error or f"Agent run {current.status}")
                return {
                    "run_id": agent_id,
                    "status": current.status,
                    "result": current.metrics,
                }
            if current.status == "waiting_approval":
                run.status = "waiting_approval"
                run.context = {**run.context, "_resume_node": node["id"]}
                db.commit()
            elif current.status == "running" and run.status == "waiting_approval":
                run.status = "running"
                db.commit()
        raise TimeoutError("Workflow agent node timed out")

    async def _command_node(self, db, run: WorkflowRun, config: dict[str, Any]) -> dict[str, Any]:
        command = str(config.get("command", ""))
        if not command:
            raise RuntimeError("Command node has no command")
        permissions = load_permissions(db)
        decision = classify_command(command, permissions.get("command_mode", "safe"))
        if not decision.allowed:
            raise RuntimeError(decision.reason)
        project = (
            db.get(Project, run.context.get("project_id"))
            if run.context.get("project_id")
            else None
        )
        cwd = Path(project.path) if project else settings.data_dir / "projects" / "scratch"
        cwd.mkdir(parents=True, exist_ok=True)
        # Never leak the API session token to workflow commands (same rule
        # as the agent tool runner in tools.py).
        env = os.environ.copy()
        env.pop("NEXUS_API_TOKEN", None)
        process = await asyncio.create_subprocess_shell(
            command,
            cwd=str(cwd),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
            env=env,
            start_new_session=os.name != "nt",
        )
        stdout, _ = await communicate_with_timeout(process, 120)
        output = stdout.decode("utf-8", errors="replace")[:20000]
        if process.returncode != 0:
            # A failed command fails the node (and the run): silently
            # continuing used to mark workflows "completed" when their
            # commands had not actually run. Mirrors the multi-agent
            # command runner. Raises -> node state "failed" + run "failed".
            raise RuntimeError(
                f"Command exited {process.returncode}: {output[:1000]}"
            )
        return {
            "command": command,
            "exit_code": process.returncode,
            "output": output,
        }

    async def _filesystem_node(
        self,
        db,
        run: WorkflowRun,
        config: dict[str, Any],
        context: dict[str, Any],
    ) -> dict[str, Any]:
        project_id = run.context.get("project_id")
        project = db.get(Project, project_id) if project_id else None
        if not project:
            raise RuntimeError("Filesystem nodes require a project")
        guard = PathGuard(project.path)
        action = config.get("action", "write")
        path = str(config.get("path", ""))
        if action == "write":
            target = guard.validate(path, write=True)
            content = str(config.get("content", ""))
            for key, value in context.items():
                content = content.replace("{{" + str(key) + "}}", str(value))
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8")
            return {"path": path, "bytes": len(content.encode())}
        if action == "read":
            target = guard.validate(path)
            return {"path": path, "content": target.read_text(encoding="utf-8")[:50000]}
        raise RuntimeError(f"Unsupported filesystem action: {action}")

    @staticmethod
    def _condition(config: dict[str, Any], context: dict[str, Any]) -> str:
        left = str(context.get(config.get("left", ""), config.get("left", "")))
        right = str(config.get("right", ""))
        operator = config.get("operator", "equals")
        if operator == "equals":
            return "true" if left == right else "false"
        if operator == "not_equals":
            return "true" if left != right else "false"
        if operator == "contains":
            return "true" if right in left else "false"
        return "false"


workflow_manager = WorkflowManager()
