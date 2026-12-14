from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..database import SessionLocal, get_db
from ..models import Project, Workflow, WorkflowRun
from ..schemas import WorkflowCreate, WorkflowOut, WorkflowRunOut, WorkflowUpdate
from ..services.audit import record_audit
from ..services.workflow_engine import workflow_manager

router = APIRouter(prefix="/api/workflows", tags=["workflows"])


@router.get("/templates")
async def templates():
    return [
        {
            "name": "Inspect and test",
            "description": "Run a repository inspection followed by the project test command.",
            "definition": {
                "nodes": [
                    {"id": "start", "type": "start"},
                    {
                        "id": "inspect",
                        "type": "agent",
                        "config": {
                            "agent_id": "coding",
                            "prompt": "Inspect this project and summarize its architecture and test commands.",
                        },
                    },
                    {"id": "test", "type": "command", "config": {"command": "npm test"}},
                    {"id": "end", "type": "end"},
                ],
                "edges": [
                    {"from": "start", "to": "inspect"},
                    {"from": "inspect", "to": "test"},
                    {"from": "test", "to": "end"},
                ],
            },
        },
        {
            "name": "Document release notes",
            "description": "Ask the documentation agent to update release notes from recent changes.",
            "definition": {
                "nodes": [
                    {"id": "start", "type": "start"},
                    {"id": "diff", "type": "command", "config": {"command": "git diff"}},
                    {
                        "id": "notes",
                        "type": "agent",
                        "config": {
                            "agent_id": "documentation",
                            "prompt": "Update CHANGELOG.md from this diff: {{diff}}",
                        },
                    },
                    {"id": "end", "type": "end"},
                ],
                "edges": [
                    {"from": "start", "to": "diff"},
                    {"from": "diff", "to": "notes"},
                    {"from": "notes", "to": "end"},
                ],
            },
        },
    ]


@router.get("", response_model=list[WorkflowOut])
async def list_workflows(db: Session = Depends(get_db)):
    workflows = list(db.scalars(select(Workflow).order_by(Workflow.updated_at.desc())))
    return [WorkflowOut.model_validate(item) for item in workflows]


@router.post("", response_model=WorkflowOut, status_code=201)
async def create_workflow(payload: WorkflowCreate, db: Session = Depends(get_db)):
    if not payload.definition.get("nodes"):
        raise HTTPException(400, "A workflow needs at least one node")
    workflow = Workflow(
        name=payload.name,
        description=payload.description,
        definition=payload.definition,
        enabled=payload.enabled,
    )
    db.add(workflow)
    db.commit()
    db.refresh(workflow)
    record_audit(db, "workflow.create", resource=workflow.id)
    return WorkflowOut.model_validate(workflow)


@router.patch("/{workflow_id}", response_model=WorkflowOut)
async def update_workflow(workflow_id: str, payload: WorkflowUpdate, db: Session = Depends(get_db)):
    workflow = db.get(Workflow, workflow_id)
    if not workflow:
        raise HTTPException(404, "Workflow not found")
    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(workflow, field, value)
    workflow.version += 1
    db.commit()
    db.refresh(workflow)
    return WorkflowOut.model_validate(workflow)


@router.delete("/{workflow_id}", status_code=204)
async def delete_workflow(workflow_id: str, db: Session = Depends(get_db)):
    workflow = db.get(Workflow, workflow_id)
    if not workflow:
        raise HTTPException(404, "Workflow not found")
    db.delete(workflow)
    db.commit()


@router.post("/{workflow_id}/run", response_model=WorkflowRunOut, status_code=202)
async def run_workflow(
    workflow_id: str,
    payload: dict[str, Any] | None = None,
    db: Session = Depends(get_db),
):
    workflow = db.get(Workflow, workflow_id)
    if not workflow:
        raise HTTPException(404, "Workflow not found")
    if not workflow.enabled:
        raise HTTPException(409, "Workflow is disabled")
    project_id = (payload or {}).get("project_id")
    if project_id and not db.get(Project, project_id):
        raise HTTPException(404, "Project not found")
    run = WorkflowRun(
        workflow_id=workflow_id,
        status="queued",
        context={"project_id": project_id, "input": (payload or {}).get("input", "")},
        node_states={},
    )
    db.add(run)
    db.commit()
    db.refresh(run)
    run_id = run.id
    db.close()
    workflow_manager.start(run_id)
    with SessionLocal() as fresh:
        return WorkflowRunOut.model_validate(fresh.get(WorkflowRun, run_id))


@router.get("/runs", response_model=list[WorkflowRunOut])
async def list_runs(db: Session = Depends(get_db)):
    runs = list(db.scalars(select(WorkflowRun).order_by(WorkflowRun.created_at.desc()).limit(100)))
    return [WorkflowRunOut.model_validate(run) for run in runs]


@router.get("/runs/{run_id}", response_model=WorkflowRunOut)
async def get_run(run_id: str, db: Session = Depends(get_db)):
    run = db.get(WorkflowRun, run_id)
    if not run:
        raise HTTPException(404, "Workflow run not found")
    return WorkflowRunOut.model_validate(run)


@router.post("/runs/{run_id}/resume", response_model=WorkflowRunOut)
async def resume_run(run_id: str, db: Session = Depends(get_db)):
    run = db.get(WorkflowRun, run_id)
    if not run:
        raise HTTPException(404, "Workflow run not found")
    if run.status not in {"interrupted", "failed"}:
        raise HTTPException(409, f"Workflow run in status '{run.status}' cannot be resumed")
    run.status = "queued"
    run.error = None
    db.commit()
    record_audit(db, "workflow.resume", resource=run_id, details={"node_states": list((run.node_states or {}).keys())})
    db.close()
    workflow_manager.start(run_id)
    with SessionLocal() as fresh:
        return WorkflowRunOut.model_validate(fresh.get(WorkflowRun, run_id))


@router.post("/runs/{run_id}/cancel")
async def cancel_run(run_id: str, db: Session = Depends(get_db)):
    run = db.get(WorkflowRun, run_id)
    if not run:
        raise HTTPException(404, "Workflow run not found")
    workflow_manager.cancel(run_id)
    run.status = "cancelled"
    db.commit()
    return {"ok": True}


@router.post("/runs/{run_id}/approve", response_model=WorkflowRunOut)
async def approve_run(run_id: str, db: Session = Depends(get_db)):
    run = db.get(WorkflowRun, run_id)
    if not run:
        raise HTTPException(404, "Workflow run not found")
    if run.status != "waiting_approval":
        raise HTTPException(409, "Workflow is not waiting for approval")
    run.status = "queued"
    run.context = {**(run.context or {}), "_approval_decision": "approved"}
    db.commit()
    record_audit(db, "workflow.approve", resource=run_id)
    db.close()
    workflow_manager.start(run_id)
    with SessionLocal() as fresh:
        return WorkflowRunOut.model_validate(fresh.get(WorkflowRun, run_id))
