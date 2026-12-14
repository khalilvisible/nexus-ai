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
from .gateway import GatewayError, chat_via_gateway
from .mcp_manager import MCP_PREFIX, mcp_manager
from .permissions import load_permissions
from .providers import ToolCall, get_adapter
from .router import TaskSpec
from .tools import TOOL_SCHEMAS, ToolExecutor, ToolResult

# --- Intelligence-loop constants -------------------------------------------
# Tools whose success mutates state and therefore demands verification
# before the run may finish.
EDIT_TOOLS = {"write_file", "github_write", "computer_use"}
# Tools that constitute verification when run after the last edit
# (re-reading a written file also counts — see _run_loop).
VERIFY_TOOLS = {"run_command", "run_batch"}
# After this many identical failures an identical call is blocked instead
# of being executed again.
MAX_REPEATED_FAILURES = 2
# How many times the loop may bounce a premature "done" back for
# verification before letting the model finish anyway.
MAX_VERIFICATION_REMINDERS = 2
# Hard cap on history rows loaded per run (compaction/trimming still apply).
MAX_HISTORY_MESSAGES = 400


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
        # "auto[:profile]" model ids go through the Smart Router; agents
        # need tool calling, so the task spec requires it. The initial
        # resolution pins the starting model (system prompt, capabilities,
        # compaction); each iteration then goes through the gateway, which
        # re-ranks per iteration for auto runs (with fallback) and records
        # every attempt in the usage ledger.
        requested_model_id = run.model_id or ""
        is_auto_model = requested_model_id == "auto" or requested_model_id.startswith("auto:")
        auto_profile = requested_model_id.split(":", 1)[1] if ":" in requested_model_id else "auto"
        if is_auto_model:
            provider, model_record = resolve_model(db, run.model_id, TaskSpec(need_tools=True))
        else:
            provider, model_record = resolve_model(db, run.model_id)
        run.model_id = model_record.id
        project = self._project_path(db, run)
        permissions = load_permissions(db)
        executor = ToolExecutor(project, permissions=permissions, db=db, run=run)
        adapter = get_adapter(provider)
        # Per-provider adapter cache for gateway calls: real adapters are
        # stateless, but reusing the instance the loop already resolved
        # (and caching any fallback provider's adapter on first use)
        # keeps adapter identity stable across iterations.
        _adapter_cache: dict[str, Any] = {provider.id: adapter}

        def _adapter_factory(provider_: Any) -> Any:
            if provider_.id not in _adapter_cache:
                _adapter_cache[provider_.id] = get_adapter(provider_)
            return _adapter_cache[provider_.id]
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
        metrics.setdefault("edits", 0)
        metrics.setdefault("blocked_duplicates", 0)
        metrics.setdefault("verification_reminders", 0)
        # Intelligence-loop state (this run only): identical failing calls
        # are counted and eventually blocked; edits require a verification
        # step before the model may declare completion.
        failure_counts: dict[str, int] = {}
        written_paths: set[str] = set()
        awaiting_verification = False
        verification_reminders = 0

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
            try:
                outcome = await chat_via_gateway(
                    db,
                    messages=payload,
                    model_id=None if is_auto_model else model_record.id,
                    profile=auto_profile,
                    task=TaskSpec(need_tools=True),
                    tools=schemas or None,
                    temperature=0.2,
                    max_tokens=4096,
                    project_id=run.project_id,
                    agent_id=run.agent_id,
                    session_id=run.session_id,
                    request_id=f"agent:{run.id}:{iteration + 1}",
                    adapter_factory=_adapter_factory,
                )
            except GatewayError as exc:
                raise RuntimeError(str(exc)) from exc
            response = outcome.result
            if outcome.model.id != model_record.id:
                # Auto routing/fallback selected a different model this
                # iteration; keep run attribution and message metadata
                # pointing at the model that actually answered.
                provider, model_record = outcome.provider, outcome.model
                run.model_id = model_record.id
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
                if awaiting_verification and verification_reminders < MAX_VERIFICATION_REMINDERS:
                    # Verification gate: the model wants to finish after
                    # editing files without checking anything since. Send
                    # it back once or twice with an explicit reminder
                    # instead of accepting an unverified "done".
                    verification_reminders += 1
                    metrics["verification_reminders"] = verification_reminders
                    run.metrics = dict(metrics)
                    db.commit()
                    reminder = (
                        "You are about to finish, but files were changed and no "
                        "verification has run since the last change. Before "
                        "finishing, run a verification (tests, build, or a "
                        "relevant command) or re-read the written files; fix "
                        "any failure you find and re-verify. If verification "
                        "is genuinely impossible, finish by stating that "
                        "explicitly instead of claiming success."
                    )
                    messages.append({"role": "assistant", "content": response.content})
                    messages.append({"role": "user", "content": reminder})
                    self._publish(
                        db,
                        run,
                        "verification_reminder",
                        {
                            "reminder": verification_reminders,
                            "edits": int(metrics.get("edits") or 0),
                        },
                    )
                    continue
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
                call_key = self._call_key(call)
                if failure_counts.get(call_key, 0) >= MAX_REPEATED_FAILURES:
                    # Loop breaker: this exact call already failed twice.
                    # Don't execute it a third time — tell the model so it
                    # diagnoses the error and changes approach instead of
                    # burning iterations until the run fails generically.
                    metrics["blocked_duplicates"] = int(metrics.get("blocked_duplicates") or 0) + 1
                    result = ToolResult(
                        False,
                        "Blocked: this exact tool call has already failed "
                        f"{failure_counts[call_key]} times with identical arguments. "
                        "Do not repeat it. Read the previous error output, "
                        "identify the root cause, and try a different "
                        "approach, different arguments, or inspect the "
                        "relevant files first.",
                    )
                    self._publish(
                        db,
                        run,
                        "repeated_call_blocked",
                        {"tool": call.name, "call_id": call.id, "failures": failure_counts[call_key]},
                    )
                else:
                    result = await self._execute_tool_call(
                        db, run, call, executor, permissions, metrics, cancel_event, started
                    )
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
                # --- intelligence-loop bookkeeping -------------------------
                arguments = call.arguments or {}
                if result.ok:
                    failure_counts.pop(call_key, None)
                    if call.name in EDIT_TOOLS:
                        awaiting_verification = True
                        metrics["edits"] = int(metrics.get("edits") or 0) + 1
                        if call.name == "write_file":
                            written_paths.add(str(arguments.get("path", "")))
                    if call.name in VERIFY_TOOLS or (
                        call.name == "read_file"
                        and str(arguments.get("path", "")) in written_paths
                    ):
                        awaiting_verification = False
                elif not result.requires_approval:
                    failure_counts[call_key] = failure_counts.get(call_key, 0) + 1
                run.metrics = dict(metrics)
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
                payload_content = tool_message.content
                if not result.ok and not result.requires_approval:
                    # In-memory hint only (the stored message stays clean
                    # JSON for the UI): steer the next reasoning step away
                    # from blind repetition.
                    payload_content += (
                        "\n<That tool call failed. Diagnose the error above "
                        "before retrying; change approach or arguments "
                        "instead of repeating the identical call.>"
                    )
                messages.append(
                    {
                        "role": "tool",
                        "content": payload_content,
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

    async def _execute_tool_call(
        self,
        db: Session,
        run: AgentRun,
        call: ToolCall,
        executor: ToolExecutor,
        permissions: dict[str, Any],
        metrics: dict[str, Any],
        cancel_event: asyncio.Event,
        started: float,
    ) -> ToolResult:
        """Dispatch one tool call to MCP / batch / delegate / core tools."""
        if call.name.startswith(MCP_PREFIX):
            return await mcp_manager.call_tool(call.name, call.arguments)
        if call.name == "run_batch":
            batch = BatchExecutor(executor.root, permissions=permissions, db=db, run=run)
            return await batch.execute(
                str((call.arguments or {}).get("script", "")),
                int((call.arguments or {}).get("timeout", 120)),
            )
        if call.name == "delegate_task":
            remaining = max(5, settings.max_agent_seconds - (time.perf_counter() - started))
            return await self._delegate(
                db,
                run,
                call,
                metrics,
                cancel_event,
                min(settings.sub_agent_timeout, remaining),
            )
        return await executor.execute(call.name, call.arguments)

    @staticmethod
    def _call_key(call: ToolCall) -> str:
        """Canonical identity of a tool call for repeat-failure detection."""
        return f"{call.name}:{json.dumps(call.arguments or {}, sort_keys=True, default=str)}"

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
            # Load only the most recent (bounded) slice, then restore
            # chronological order; token trimming to the model budget
            # still applies afterwards.
            recent = db.scalars(
                select(Message)
                .where(Message.session_id == run.session_id)
                .order_by(Message.created_at.desc())
                .limit(MAX_HISTORY_MESSAGES)
            )
            for message in reversed(list(recent)):
                if message.role == "system":
                    continue
                item: dict[str, Any] = {"role": message.role, "content": message.content}
                if message.tool_calls:
                    item["tool_calls"] = message.tool_calls
                if message.tool_call_id:
                    item["tool_call_id"] = message.tool_call_id
                history.append(item)
            # The slice boundary may have cut a tool result away from its
            # assistant call; drop orphaned leading tool messages.
            while history and history[0].get("role") == "tool":
                history.pop(0)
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
        # Rank memories by relevance to the goal (keyword overlap), not
        # pure recency: the facts that matter for *this* task should win
        # the 8 slots in the prompt. Falls back to recency on no overlap.
        candidates = list(
            db.scalars(
                select(MemoryEntry)
                .where(MemoryEntry.project_id == run.project_id)
                .order_by(MemoryEntry.updated_at.desc())
                .limit(200)
            )
        )
        memories = self._rank_memories(candidates, run.goal, limit=8)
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
            "How to work:\n"
            "- Start with a short numbered plan (checkbox list), then act on it step by step.\n"
            "- Inspect before you change: read/search the relevant files first; never guess "
            "file paths, APIs, or existing behaviour.\n"
            "- Batch independent tool calls into the same response instead of one at a time.\n"
            "- On a tool failure, read the error, identify the root cause, and change your "
            "approach or arguments. Never repeat an identical failing call — after two "
            "identical failures it is blocked automatically.\n"
            "- Prefer the smallest correct change; match the existing code style; keep edits "
            "within the project directory and never touch protected paths.\n"
            "- After changing files, verify (run tests/build/a relevant command, or re-read "
            "what you wrote). Fix verification failures and re-verify before finishing. "
            "If verification cannot be run, state that explicitly instead of claiming success.\n"
            "- Finish only when the goal is actually met. Your completion report lists: "
            "changed files, the plan with each step marked done, verification evidence "
            "(what you ran and its result), and any remaining risks.\n"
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
            f"Stack: {self._detect_stack(project) or 'unknown'}\n"
            f"Git branch: {self._git_branch(project) or 'not a git checkout'}\n"
            f"Top-level entries: {project_summary or 'empty'}\n"
            f"Model: {model_record.display_name} ({model_record.id})\n"
            f"Agent: {agent.name} — {agent.role}\n"
            f"Project memory:\n{memory_text or '- none recorded'}\n"
            + (f"\nPrevious conversation summary:\n{summary}\n" if summary else "")
        )

    @staticmethod
    def _rank_memories(memories: list[Any], goal: str, limit: int = 8) -> list[Any]:
        """Order memories by goal relevance (keyword overlap), then recency."""
        stopwords = {"the", "and", "for", "with", "that", "this", "from", "into", "your", "make"}
        tokens = {
            token
            for token in re.findall(r"[a-z0-9_]{3,}", (goal or "").lower())
            if token not in stopwords
        }

        def score(memory: Any) -> int:
            haystack = f"{memory.key} {memory.content}".lower()
            return sum(1 for token in tokens if token in haystack)

        return sorted(
            memories,
            key=lambda memory: (score(memory), memory.updated_at),
            reverse=True,
        )[:limit]

    @staticmethod
    def _detect_stack(project: Path) -> str:
        """Best-effort stack identification from well-known project markers."""
        try:
            names = {entry.name for entry in project.iterdir()}
        except OSError:
            return ""
        detected: list[str] = []
        markers = [
            ("package.json", "Node.js/TypeScript"),
            ("pyproject.toml", "Python"),
            ("requirements.txt", "Python"),
            ("Cargo.toml", "Rust"),
            ("go.mod", "Go"),
            ("pom.xml", "Java"),
            ("build.gradle", "Java/Kotlin"),
            ("Gemfile", "Ruby"),
            ("composer.json", "PHP"),
            ("project.godot", "Godot"),
        ]
        for name, label in markers:
            if name in names and label not in detected:
                detected.append(label)
        if any(name.endswith((".csproj", ".sln")) for name in names):
            detected.append(".NET")
        if "Assets" in names and "ProjectSettings" in names:
            detected.append("Unity")
        return ", ".join(detected)

    @staticmethod
    def _git_branch(project: Path) -> str:
        """Current branch from .git/HEAD (cheap file read; no subprocess)."""
        try:
            head = (project / ".git" / "HEAD").read_text(encoding="utf-8", errors="replace")
        except (OSError, UnicodeError):
            return ""
        head = head.strip()[:200]
        if head.startswith("ref: refs/heads/"):
            return head.removeprefix("ref: refs/heads/")
        return f"(detached {head[:8]})" if head else ""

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
