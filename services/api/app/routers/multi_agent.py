"""Advanced Multi-Agent routes (Milestone 0.3.0, pillar C)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import Project
from ..services.agent_definitions import AGENTS
from ..services.audit import record_audit
from ..services.multi_agent import MultiAgentError, multi_agent_manager

router = APIRouter(prefix="/api/multi-agent", tags=["multi-agent"])


class TaskInput(BaseModel):
    id: str
    kind: str = "agent"
    agent_id: str = "orchestrator"
    prompt: str = ""
    command: str = ""
    depends_on: list[str] = []
    requires_capabilities: list[str] = []
    max_attempts: int = 1


class PlanRequest(BaseModel):
    tasks: list[TaskInput]


class RunRequest(BaseModel):
    tasks: list[TaskInput]
    project_id: str | None = None
    synthesizer_agent_id: str | None = None
    synthesizer_prompt: str | None = None
    on_failure: str = "fail_fast"
    context: dict[str, Any] = {}


def _validate_project(db: Session, project_id: str | None) -> None:
    if project_id and not db.get(Project, project_id):
        raise HTTPException(status_code=404, detail="Project not found")


@router.get("/agents")
async def agents():
    return [{"id": item["id"], "name": item["name"], "role": item["role"]} for item in AGENTS]


@router.post("/plan")
async def plan(payload: PlanRequest):
    try:
        return multi_agent_manager.plan([task.model_dump() for task in payload.tasks])
    except MultiAgentError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/runs", status_code=202)
async def start_run(payload: RunRequest, db: Session = Depends(get_db)):
    _validate_project(db, payload.project_id)
    try:
        state = multi_agent_manager.start(
            [task.model_dump() for task in payload.tasks],
            project_id=payload.project_id,
            synthesizer_agent_id=payload.synthesizer_agent_id,
            synthesizer_prompt=payload.synthesizer_prompt,
            on_failure=payload.on_failure,
            context=payload.context,
        )
    except MultiAgentError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    record_audit(db, "multi_agent.run.start", actor="user", resource=state["id"],
                 details={"tasks": len(payload.tasks), "levels": state["levels"]})
    return state


@router.get("/runs")
async def list_runs(limit: int = 20):
    return multi_agent_manager.list_runs(limit=limit)


@router.get("/runs/{run_id}")
async def get_run(run_id: str):
    state = multi_agent_manager.get(run_id)
    if not state:
        raise HTTPException(status_code=404, detail="Multi-agent run not found")
    return state


@router.post("/runs/{run_id}/pause")
async def pause_run(run_id: str, db: Session = Depends(get_db)):
    if not multi_agent_manager.get(run_id):
        raise HTTPException(status_code=404, detail="Multi-agent run not found")
    paused = multi_agent_manager.pause(run_id)
    record_audit(db, "multi_agent.run.pause", actor="user", resource=run_id, details={"paused": paused})
    return {"run_id": run_id, "paused": paused}


@router.post("/runs/{run_id}/resume")
async def resume_run(run_id: str, db: Session = Depends(get_db)):
    try:
        state = multi_agent_manager.resume(run_id)
    except MultiAgentError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    record_audit(db, "multi_agent.run.resume", actor="user", resource=run_id, details={"status": state["status"]})
    return state


class RetryRequest(BaseModel):
    force: bool = False


@router.post("/runs/{run_id}/tasks/{task_id}/retry")
async def retry_task(run_id: str, task_id: str, payload: RetryRequest = RetryRequest(), db: Session = Depends(get_db)):
    try:
        state = multi_agent_manager.retry_task(run_id, task_id, force=payload.force)
    except MultiAgentError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    record_audit(db, "multi_agent.task.retry", actor="user", resource=run_id,
                 details={"task_id": task_id, "force": payload.force})
    return state


@router.post("/runs/{run_id}/cancel")
async def cancel_run(run_id: str, db: Session = Depends(get_db)):
    if not multi_agent_manager.get(run_id):
        raise HTTPException(status_code=404, detail="Multi-agent run not found")
    cancelled = multi_agent_manager.cancel(run_id)
    record_audit(db, "multi_agent.run.cancel", actor="user", resource=run_id, details={"cancelled": cancelled})
    return {"run_id": run_id, "cancel_requested": cancelled}
