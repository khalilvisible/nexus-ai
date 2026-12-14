"""Integrated Mission Monitor aggregation (Milestone 0.4.0 Phase G).

Unifies the three long-running execution kinds — multi-agent DAG runs,
workflow runs, and single agent runs — into one mission list. Token usage
is summed from recorded AgentRun metrics; monetary cost is reported only
when NEXUS has actually recorded it (it currently does not track provider
pricing, so `estimated_cost_usd` is honestly null).
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy.orm import Session

from ..models import AgentRun, MultiAgentRun, Workflow, WorkflowRun


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def _agent_run_tokens(db: Session, agent_run_ids: list[str]) -> dict[str, Any]:
    totals = {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0, "tool_calls": 0}
    if not agent_run_ids:
        return totals
    rows = db.query(AgentRun).filter(AgentRun.id.in_(agent_run_ids)).all()
    for row in rows:
        metrics = row.metrics or {}
        totals["prompt_tokens"] += int(metrics.get("prompt_tokens") or 0)
        totals["completion_tokens"] += int(metrics.get("completion_tokens") or 0)
        totals["tool_calls"] += int(metrics.get("tool_calls") or 0)
    totals["total_tokens"] = totals["prompt_tokens"] + totals["completion_tokens"]
    return totals


def _multi_agent_missions(db: Session, limit: int) -> list[dict[str, Any]]:
    runs = db.query(MultiAgentRun).order_by(MultiAgentRun.created_at.desc()).limit(limit).all()
    missions = []
    for run in runs:
        tasks = list(run.tasks or [])
        completed = sum(1 for task in tasks if task.status == "completed")
        current = next(
            (task for task in tasks if task.status in {"running", "interrupted"}),
            None,
        )
        agent_run_ids = [task.agent_run_id for task in tasks if task.agent_run_id]
        model_id = None
        if current is not None and current.agent_run_id:
            linked = db.get(AgentRun, current.agent_run_id)
            model_id = linked.model_id if linked else None
        missions.append({
            "kind": "multi_agent",
            "id": run.id,
            "status": run.status,
            "project_id": run.project_id,
            "created_at": _iso(run.created_at),
            "started_at": _iso(run.started_at),
            "finished_at": _iso(run.finished_at),
            "current_task": (
                {"task_id": current.task_id, "status": current.status, "agent_id": current.agent_id}
                if current
                else ({"task_id": "synthesizer", "status": run.status, "agent_id": run.synthesizer_agent_id}
                      if run.status == "synthesizing" else None)
            ),
            "owner_agent": current.agent_id if current else run.synthesizer_agent_id,
            "model_id": model_id,
            "progress": {"completed": completed, "total": len(tasks)},
            "retries": sum(max(0, task.attempts - 1) for task in tasks),
            "errors": [
                {"task_id": task.task_id, "error": task.error}
                for task in tasks if task.error
            ] + ([{"task_id": None, "error": run.error}] if run.error else []),
            "checkpoints": sum(1 for task in tasks if task.checkpoint),
            "token_usage": _agent_run_tokens(db, agent_run_ids),
            "estimated_cost_usd": None,
        })
    return missions


def _workflow_missions(db: Session, limit: int) -> list[dict[str, Any]]:
    runs = db.query(WorkflowRun).order_by(WorkflowRun.created_at.desc()).limit(limit).all()
    missions = []
    for run in runs:
        workflow = db.get(Workflow, run.workflow_id)
        definition = (workflow.definition or {}) if workflow else {}
        nodes = definition.get("nodes") if isinstance(definition.get("nodes"), list) else []
        states = run.node_states or {}
        completed = sum(1 for state in states.values() if isinstance(state, dict) and state.get("status") == "completed")
        current_id = next(
            (node_id for node_id, state in states.items()
             if isinstance(state, dict) and state.get("status") == "running"),
            None,
        )
        current_node = next((node for node in nodes if node.get("id") == current_id), None)
        missions.append({
            "kind": "workflow",
            "id": run.id,
            "workflow_id": run.workflow_id,
            "name": workflow.name if workflow else None,
            "status": run.status,
            "project_id": (run.context or {}).get("project_id"),
            "created_at": _iso(run.created_at),
            "started_at": _iso(run.started_at),
            "finished_at": _iso(run.finished_at),
            "current_task": (
                {"task_id": current_id, "status": "running", "agent_id": (current_node or {}).get("agent_id")}
                if current_id else None
            ),
            "owner_agent": (current_node or {}).get("agent_id"),
            "model_id": None,
            "progress": {"completed": completed, "total": len(nodes)},
            "retries": 0,
            "errors": [{"task_id": None, "error": run.error}] if run.error else [],
            "checkpoints": completed,
            "token_usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0, "tool_calls": 0},
            "estimated_cost_usd": None,
        })
    return missions


def _agent_missions(db: Session, limit: int) -> list[dict[str, Any]]:
    runs = db.query(AgentRun).order_by(AgentRun.created_at.desc()).limit(limit).all()
    missions = []
    for run in runs:
        metrics = run.metrics or {}
        missions.append({
            "kind": "agent",
            "id": run.id,
            "status": run.status,
            "project_id": run.project_id,
            "created_at": _iso(run.created_at),
            "started_at": _iso(run.started_at),
            "finished_at": _iso(run.finished_at),
            "current_task": (
                {"task_id": run.current_task, "status": run.status, "agent_id": run.agent_id}
                if run.current_task else None
            ),
            "owner_agent": run.agent_id,
            "model_id": run.model_id,
            "progress": {"completed": run.progress or 0, "total": None},
            "retries": 0,
            "errors": [{"task_id": None, "error": run.error}] if run.error else [],
            "checkpoints": 0,
            "token_usage": {
                "prompt_tokens": int(metrics.get("prompt_tokens") or 0),
                "completion_tokens": int(metrics.get("completion_tokens") or 0),
                "total_tokens": int(metrics.get("prompt_tokens") or 0) + int(metrics.get("completion_tokens") or 0),
                "tool_calls": int(metrics.get("tool_calls") or 0),
            },
            "estimated_cost_usd": None,
        })
    return missions


def list_missions(db: Session, *, limit: int = 20) -> dict[str, Any]:
    limit = max(1, min(int(limit), 100))
    missions = (
        _multi_agent_missions(db, limit)
        + _workflow_missions(db, limit)
        + _agent_missions(db, limit)
    )
    missions.sort(key=lambda item: item["created_at"] or "", reverse=True)
    return {"missions": missions[:limit], "count": min(len(missions), limit),
            "cost_note": "estimated_cost_usd is null until provider pricing is recorded by NEXUS"}
