from __future__ import annotations

import asyncio
import json
import re
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import settings
from ..database import SessionLocal
from ..models import (
    AgentDefinition,
    AgentRun,
    ApprovalRequest,
    MemoryEntry,
    Message,
    RunEvent,
)
from ..models import Session as ChatSession
from .agent_definitions import seed_agents
from .audit import record_audit
from .batch import BatchExecutor
from .compaction import (
    history_token_budget,
    maybe_compact_session,
    trim_history,
)
from .discovery import resolve_model
from .events import event_bus
from .mcp_manager import MCP_PREFIX, mcp_manager
from .permissions import load_permissions
from .providers import ToolCall, get_adapter
from .tools import TOOL_SCHEMAS, ToolExecutor, ToolResult


class AgentManager:
    def __init__(self) -> None:
        self.tasks: dict[str, asyncio.Task] = {}
        self.cancel_events: dict[str, asyncio.Event] = {}

    def start(self, run_id: str) -> None:
        existing = self.tasks.get(run_id)
        if existing and not existing.done():
            return
        cancel_event = asyncio.Event()
        self.cancel_events[run_id] = cancel_event
        self.tasks[run_id] = asyncio.create_task(self._execute(run_id, cancel_event))

    def cancel(self, run_id: str) -> bool:
        event = self.cancel_events.get(run_id)
        if event:
            event.set()
        task = self.tasks.get(run_id)
        if task and not task.done():
            task.cancel()
            return True
        return False

    def is_running(self, run_id: str) -> bool:
        task = self.tasks.get(run_id)
        return bool(task and not task.done())

    async def _execute(self, run_id: str, cancel_event: asyncio.Event) -> None:
        db = SessionLocal()
        started = time.perf_counter()
        try:
            run = db.get(AgentRun, run_id)
            if not run:
                return
            run.status = "running"
            run.started_at = run.started_at or datetime.now(UTC)
            run.progress = max(run.progress, 10)
            db.commit()
            self._publish(db, run, "status", {"status": "running", "phase": "starting"})

            if run.context.get("pending_approval_id") and "approval_decision" in run.context:
                await self._resolve_pending_approval(db, run)

            await self._run_loop(db, run, cancel_event, started)
        except asyncio.CancelledError:
            run = db.get(AgentRun, run_id)
            if run and run.status not in {"completed", "failed", "cancelled"}:
                run.status = "cancelled"
                run.finished_at = datetime.now(UTC)
                run.current_task = "Cancelled by user"
                db.commit()
                self._publish(db, run, "status", {"status": "cancelled"})
        except Exception as exc:
            run = db.get(AgentRun, run_id)
            if run:
                run.status = "failed"
                run.error = str(exc)[:4000]
                run.finished_at = datetime.now(UTC)
                db.commit()
                self._publish(db, run, "error", {"message": str(exc)})
        finally:
            self.tasks.pop(run_id, None)
            self.cancel_events.pop(run_id, None)
            db.close()

    async def _resolve_pending_approval(self, db: Session, run: AgentRun) -> None:
        approval = db.get(ApprovalRequest, run.context["pending_approval_id"])
        call = run.context.get("pending_tool_call") or {}
        if not approval or not call:
            return
        approved = run.context.get("approval_decision") == "approved"
        result: ToolResult
        if approved:
            project = self._project_path(db, run)
            executor = ToolExecutor(
                project,
                permissions=load_permissions(db),
                db=db,
                run=run,
            )
            result = await executor.execute(
                call.get("name", ""), call.get("arguments", {}), approved=True
            )
        else:
            result = ToolResult(False, "Command was denied by the user")
        message = Message(
            session_id=run.session_id,
            role="tool",
            content=json.dumps(
                {
                    "ok": result.ok,
                    "output": result.output,
                    "data": result.data,
                },
                ensure_ascii=False,
            ),
            tool_call_id=call.get("id"),
            metadata_={"approved": approved},
        )
        db.add(message)
        run.context = {
            key: value
            for key, value in run.context.items()
            if key not in {"pending_approval_id", "pending_tool_call", "approval_decision"}
        }
        run.status = "running"
        db.commit()
        self._publish(
            db,
            run,
            "tool_completed",
            {
                "tool": call.get("name"),
                "ok": result.ok,
                "output": result.output[:4000],
                "approved": approved,
            },
        )

    async def _run_loop(
        self,
        db: Session,
        run: AgentRun,
        cancel_event: asyncio.Event,
        started: float,
    ) -> None:
        seed_agents(db)
        agent = db.get(AgentDefinition, run.agent_id) or db.get(AgentDefinition, "orchestrator")
        if not agent or not agent.enabled:
            raise RuntimeError("Selected agent is not available")
        provider, model_record = resolve_model(db, run.model_id)
        run.model_id = model_record.id
        project = self._project_path(db, run)
        permissions = load_permissions(db)
        executor = ToolExecutor(project, permissions=permissions, db=db, run=run)
        adapter = get_adapter(provider)
        allowed_tools = set(agent.tools or [])
        schemas = [TOOL_SCHEMAS[name] for name in allowed_tools if name in TOOL_SCHEMAS]
        if not model_record.capabilities.get("tools"):
            schemas = []
        else:
            schemas.extend(await mcp_manager.tool_schemas(db))
        session = db.get(ChatSession, run.session_id) if run.session_id else None
        try:
            compaction = await maybe_compact_session(db, session, adapter, model_record)
        except Exception as exc:  # compaction is best effort; trimming is the fallback
            compaction = None
            self._publish(
                db,
                run,
                "context_compaction_failed",
                {"message": str(exc)[:1000]},
            )
        if compaction:
            record_audit(
                db,
                "session.compact",
                actor="agent",
                resource=session.id if session else "",
                details={
                    "source": "automatic",
                    "removed_messages": compaction["removed_messages"],
                    "removed_tokens": compaction["removed_tokens"],
                    "budget_tokens": compaction["budget_tokens"],
                },
            )
            self._publish(
                db,
                run,
                "context_compacted",
                {
                    "removed_messages": compaction["removed_messages"],
                    "summary_characters": len(compaction["summary"]),
                    "estimated_tokens": compaction["estimated_tokens"],
                    "budget_tokens": compaction["budget_tokens"],
                },
            )
        system_prompt = self._system_prompt(
            db, run, agent, project, model_record, permissions
        )
        budget = history_token_budget(model_record)
        payload_budget = budget - max(1, len(system_prompt) // 4)
        messages = self._history(db, run, payload_budget)
        metrics = dict(run.metrics or {})
        metrics.setdefault("iterations", 0)
        metrics.setdefault("tool_calls", 0)
        metrics.setdefault("prompt_tokens", 0)
        metrics.setdefault("completion_tokens", 0)

        for iteration in range(settings.max_agent_iterations):
            if cancel_event.is_set():
                raise asyncio.CancelledError
            if time.perf_counter() - started > settings.max_agent_seconds:
                raise TimeoutError("Agent exceeded the configured execution time")
            metrics["iterations"] = iteration + 1
            run.current_task = "Reasoning about the next action"
            db.commit()
            messages = trim_history(messages, payload_budget)
            payload = [{"role": "system", "content": system_prompt}, *messages]
            response = await adapter.chat(
                payload,
                model_record.name,
                tools=schemas or None,
                temperature=0.2,
                max_tokens=4096,
            )
            usage = response.usage or {}
            metrics["prompt_tokens"] += int(usage.get("prompt_tokens") or 0)
            metrics["completion_tokens"] += int(usage.get("completion_tokens") or 0)
            run.progress = max(run.progress, 35)
            run.metrics = dict(metrics)
            db.commit()
            if response.content:
                self._publish(
                    db,
                    run,
                    "assistant_message",
                    {"content": response.content, "iteration": iteration + 1},
                )
            if not response.tool_calls:
                assistant = Message(
                    session_id=run.session_id,
                    role="assistant",
                    content=response.content,
                    reasoning="",
                    model_id=model_record.id,
                    provider_id=provider.id,
                    usage=usage,
                )
                db.add(assistant)
                self._extract_plan(run, response.content)
                run.status = "completed"
                run.progress = 100
                run.current_task = "Completed"
                run.finished_at = datetime.now(UTC)
                metrics["elapsed_ms"] = round((time.perf_counter() - started) * 1000)
                run.metrics = dict(metrics)
                db.commit()
                self._publish(
                    db,
                    run,
                    "run_completed",
                    {"message": response.content[:4000], "model": model_record.id},
                )
                return

            assistant = Message(
                session_id=run.session_id,
                role="assistant",
                content=response.content,
                tool_calls=[self._tool_call_dict(call) for call in response.tool_calls],
                model_id=model_record.id,
                provider_id=provider.id,
                usage=usage,
            )
            db.add(assistant)
            db.commit()
            db.refresh(assistant)
            messages.append(
                {
                    "role": "assistant",
                    "content": response.content,
                    "tool_calls": [self._tool_call_dict(call) for call in response.tool_calls],
                }
            )
            self._extract_plan(run, response.content)
            for call in response.tool_calls:
                if cancel_event.is_set():
                    raise asyncio.CancelledError
                metrics["tool_calls"] += 1
                run.progress = max(run.progress, 70)
                run.current_task = f"Running {call.name}"
                db.commit()
                self._publish(
                    db,
                    run,
                    "tool_started",
                    {"tool": call.name, "arguments": call.arguments, "call_id": call.id},
                )
                if call.name.startswith(MCP_PREFIX):
                    result = await mcp_manager.call_tool(call.name, call.arguments)
                elif call.name == "run_batch":
                    batch = BatchExecutor(
                        project, permissions=permissions, db=db, run=run
                    )
                    result = await batch.execute(
                        str((call.arguments or {}).get("script", "")),
                        int((call.arguments or {}).get("timeout", 120)),
                    )
                elif call.name == "delegate_task":
                    remaining = max(
                        5, settings.max_agent_seconds - (time.perf_counter() - started)
                    )
                    result = await self._delegate(
                        db,
                        run,
                        call,
                        metrics,
                        cancel_event,
                        min(settings.sub_agent_timeout, remaining),
                    )
                else:
                    result = await executor.execute(call.name, call.arguments)
                if result.requires_approval:
                    run.status = "waiting_approval"
                    run.current_task = "Waiting for command approval"
                    run.context = {
                        **(run.context or {}),
                        "pending_approval_id": result.approval_id,
                        "pending_tool_call": self._tool_call_dict(call),
                    }
                    db.commit()
                    self._publish(
                        db,
                        run,
                        "approval_required",
                        {
                            "approval_id": result.approval_id,
                            "tool": call.name,
                            "arguments": call.arguments,
                            "reason": result.output,
                        },
                    )
                    return
                tool_message = Message(
                    session_id=run.session_id,
                    role="tool",
                    content=json.dumps(
                        {"ok": result.ok, "output": result.output, "data": result.data},
                        ensure_ascii=False,
                    ),
                    tool_call_id=call.id,
                )
                db.add(tool_message)
                db.commit()
                messages.append(
                    {
                        "role": "tool",
                        "content": tool_message.content,
                        "tool_call_id": call.id,
                    }
                )
                self._publish(
                    db,
                    run,
                    "tool_completed",
                    {
                        "tool": call.name,
                        "ok": result.ok,
                        "output": result.output[:4000],
                        "data": result.data,
                    },
                )
            run.progress = max(run.progress, 85)
            db.commit()
        raise RuntimeError("Agent reached the maximum iteration limit without completing")

    async def _delegate(
        self,
        db: Session,
        run: AgentRun,
        call: ToolCall,
        metrics: dict[str, Any],
        cancel_event: asyncio.Event,
        timeout: float,
    ) -> ToolResult:
        agent_id = str((call.arguments or {}).get("agent_id", "")).strip()
        task = str((call.arguments or {}).get("task", "")).strip()
        if not agent_id or not task:
            return ToolResult(False, "delegate_task requires agent_id and task")
        depth = int((run.context or {}).get("depth", 0))
        if depth >= settings.max_agent_depth:
            return ToolResult(
                False, f"Sub-agent depth limit of {settings.max_agent_depth} reached"
            )
        sub_agents = int(metrics.get("sub_agents", 0))
        if sub_agents >= settings.max_sub_agents:
            return ToolResult(
                False, f"Sub-agent limit of {settings.max_sub_agents} reached for this run"
            )
        if agent_id == run.agent_id:
            return ToolResult(False, "A sub-agent cannot delegate to itself")
        target = db.get(AgentDefinition, agent_id)
        if not target or not target.enabled:
            return ToolResult(False, f"Sub-agent is not available: {agent_id}")

        metrics["sub_agents"] = sub_agents + 1
        run.metrics = dict(metrics)
        child = AgentRun(
            session_id=run.session_id,
            project_id=run.project_id,
            agent_id=agent_id,
            goal=task,
            status="queued",
            model_id=run.model_id,
            context={"parent_run_id": run.id, "depth": depth + 1},
        )
        db.add(child)
        db.commit()
        db.refresh(child)
        record_audit(
            db,
            "agent.delegate",
            actor="agent",
            resource=child.id,
            details={"parent_run_id": run.id, "agent": agent_id},
        )
        self._publish(
            db,
            run,
            "subagent_started",
            {"run_id": child.id, "agent_id": agent_id, "task": task[:500]},
        )
        self.start(child.id)

        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if cancel_event.is_set():
                self.cancel(child.id)
                raise asyncio.CancelledError
            db.refresh(child)
            if child.status in {"completed", "failed", "cancelled"}:
                break
            if child.status == "waiting_approval":
                self._publish(
                    db,
                    run,
                    "subagent_waiting",
                    {"run_id": child.id, "agent_id": agent_id},
                )
                return ToolResult(
                    False,
                    "Sub-agent is waiting for command approval. Approve it in the Agents "
                    "monitor, then delegate again if needed.",
                    {"run_id": child.id, "agent_id": agent_id, "status": child.status},
                )
            await asyncio.sleep(0.1)
        else:
            self.cancel(child.id)
            return ToolResult(False, "Sub-agent timed out", {"run_id": child.id})

        db.refresh(child)
        if child.status != "completed":
            return ToolResult(
                False,
                f"Sub-agent {child.status}: {child.error or 'no result'}",
                {"run_id": child.id, "agent_id": agent_id, "status": child.status},
            )
        final = db.scalar(
            select(Message)
            .where(Message.session_id == child.session_id, Message.role == "assistant")
            .order_by(Message.created_at.desc())
            .limit(1)
        )
        content = (final.content if final else "") or ""
        self._publish(
            db,
            run,
            "subagent_completed",
            {"run_id": child.id, "agent_id": agent_id, "status": child.status},
        )
        return ToolResult(
            True,
            content or "(sub-agent returned no text)",
            {"run_id": child.id, "agent_id": agent_id, "status": child.status},
        )

    def _history(
        self, db: Session, run: AgentRun, budget_tokens: int | None = None
    ) -> list[dict[str, Any]]:
        if not run.session_id:
            history = [{"role": "user", "content": run.goal}]
        else:
            history = []
            for message in db.scalars(
                select(Message)
                .where(Message.session_id == run.session_id)
                .order_by(Message.created_at)
            ):
                if message.role == "system":
                    continue
                item: dict[str, Any] = {"role": message.role, "content": message.content}
                if message.tool_calls:
                    item["tool_calls"] = message.tool_calls
                if message.tool_call_id:
                    item["tool_call_id"] = message.tool_call_id
                history.append(item)
            if not history:
                history.append({"role": "user", "content": run.goal})
        if budget_tokens is not None:
            return trim_history(history, budget_tokens)
        return history

    def _system_prompt(
        self,
        db: Session,
        run: AgentRun,
        agent: AgentDefinition,
        project: Path,
        model_record,
        permissions: dict[str, Any] | None = None,
    ) -> str:
        memories = list(
            db.scalars(
                select(MemoryEntry)
                .where(MemoryEntry.project_id == run.project_id)
                .order_by(MemoryEntry.updated_at.desc())
                .limit(8)
            )
        )
        memory_text = "\n".join(f"- {memory.key}: {memory.content}" for memory in memories)
        session = db.get(ChatSession, run.session_id) if run.session_id else None
        summary = (session.summary or "").strip() if session else ""
        project_summary = ""
        try:
            entries = sorted(
                [path for path in project.iterdir() if path.name not in {".git", "node_modules"}],
                key=lambda path: path.name.lower(),
            )[:40]
            project_summary = ", ".join(
                f"{path.name}/" if path.is_dir() else path.name for path in entries
            )
        except OSError:
            pass
        return (
            f"{agent.system_prompt}\n\n"
            "NEXUS operating rules:\n"
            "- Use tools to inspect the real workspace before changing it.\n"
            "- Keep edits within the project directory and never touch protected paths.\n"
            "- Prefer the smallest change that solves the user's goal.\n"
            "- Run available verification commands after making changes.\n"
            "- If verification cannot be run, state that clearly instead of claiming success.\n"
            + (
                "- When visual output matters, use screenshot then analyze_screenshot to "
                "check whether the task succeeded or an error is visible; fix what you find "
                "and capture again to confirm.\n"
                if (permissions or {}).get("allow_screenshots")
                else ""
            )
            + "- A command outside the safe list will pause for user approval.\n"
            "- Return a concise completion report with changed files and verification results.\n\n"
            f"Workspace: {project}\n"
            f"Top-level entries: {project_summary or 'empty'}\n"
            f"Model: {model_record.display_name} ({model_record.id})\n"
            f"Agent: {agent.name} — {agent.role}\n"
            f"Project memory:\n{memory_text or '- none recorded'}\n"
            + (f"\nPrevious conversation summary:\n{summary}\n" if summary else "")
        )

    @staticmethod
    def _tool_call_dict(call: ToolCall) -> dict[str, Any]:
        return {"id": call.id, "name": call.name, "arguments": call.arguments}

    @staticmethod
    def _extract_plan(run: AgentRun, content: str) -> None:
        if run.plan:
            return
        plan = []
        for line in content.splitlines():
            match = re.match(r"^\s*(?:[-*]|\d+\.)\s*(?:\[[ xX]\]\s*)?(.+)$", line)
            if match and len(match.group(1)) > 4:
                plan.append({"title": match.group(1).strip()[:300], "status": "pending"})
            if len(plan) >= 12:
                break
        if len(plan) >= 2:
            run.plan = plan

    def _project_path(self, db: Session, run: AgentRun) -> Path:
        if not run.project_id:
            return settings.data_dir / "projects" / "scratch"
        from ..models import Project

        project = db.get(Project, run.project_id)
        if not project:
            raise RuntimeError("Project no longer exists")
        return Path(project.path).expanduser().resolve()

    def _publish(
        self, db: Session, run: AgentRun, event_type: str, payload: dict[str, Any]
    ) -> None:
        event = RunEvent(run_id=run.id, type=event_type, payload=payload)
        db.add(event)
        db.commit()
        db.refresh(event)
        event_bus.publish(
            {
                "id": event.id,
                "run_id": run.id,
                "type": event.type,
                "payload": event.payload,
                "created_at": event.created_at.isoformat(),
            }
        )


agent_manager = AgentManager()
