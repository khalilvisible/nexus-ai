from __future__ import annotations

from datetime import UTC

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from ..database import SessionLocal, get_db
from ..models import (
    AgentDefinition,
    AgentRun,
    ApprovalRequest,
    Message,
    Project,
    RunEvent,
)
from ..models import Session as ChatSession
from ..schemas import (
    AgentOut,
    AgentRunCreate,
    AgentRunOut,
    AgentUpdate,
    ApprovalDecision,
    ApprovalOut,
    RunEventOut,
)
from ..services.agent_definitions import seed_agents
from ..services.agent_executor import agent_manager
from ..services.audit import record_audit

router = APIRouter(prefix="/api/agents", tags=["agents"])


@router.get("")
async def list_agents(db: Session = Depends(get_db)):
    seed_agents(db)
    agents = list(
        db.scalars(
            select(AgentDefinition).order_by(
                AgentDefinition.is_builtin.desc(), AgentDefinition.name
            )
        )
    )
    return [AgentOut.model_validate(agent) for agent in agents]


@router.patch("/{agent_id}", response_model=AgentOut)
async def update_agent(agent_id: str, payload: AgentUpdate, db: Session = Depends(get_db)):
    agent = db.get(AgentDefinition, agent_id)
    if not agent:
        raise HTTPException(404, "Agent not found")
    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(agent, field, value)
    db.commit()
    db.refresh(agent)
    return AgentOut.model_validate(agent)


@router.post("/runs", response_model=AgentRunOut, status_code=202)
async def create_run(payload: AgentRunCreate, db: Session = Depends(get_db)):
    seed_agents(db)
    if not db.get(AgentDefinition, payload.agent_id):
        raise HTTPException(404, "Agent not found")
    session = None
    if payload.session_id:
        session = db.get(ChatSession, payload.session_id)
        if not session:
            raise HTTPException(404, "Session not found")
    if not session:
        if payload.project_id and not db.get(Project, payload.project_id):
            raise HTTPException(404, "Project not found")
        session = ChatSession(
            project_id=payload.project_id,
            title=payload.goal[:70],
            mode="agent",
            status="running",
        )
        db.add(session)
        db.commit()
        db.refresh(session)
    project_id = session.project_id or payload.project_id
    if project_id and not db.get(Project, project_id):
        raise HTTPException(404, "Project not found")
    previous = session.messages[-1] if session.messages else None
    if not previous or previous.role != "user" or previous.content != payload.goal:
        db.add(Message(session_id=session.id, role="user", content=payload.goal))
        db.commit()
    run = AgentRun(
        session_id=session.id,
        project_id=project_id,
        agent_id=payload.agent_id,
        goal=payload.goal,
        status="queued",
        model_id=payload.model_id,
        context={},
    )
    db.add(run)
    session.status = "running"
    db.commit()
    db.refresh(run)
    record_audit(
        db,
        "agent.run",
        resource=run.id,
        details={"agent": payload.agent_id, "goal": payload.goal[:300]},
    )
    run_id = run.id
    db.close()
    agent_manager.start(run_id)
    with SessionLocal() as fresh:
        fresh_run = fresh.get(AgentRun, run_id)
        return _run_out(fresh_run, include_events=False)


def _run_query(include_events: bool = True):
    query = select(AgentRun)
    if include_events:
        query = query.options(selectinload(AgentRun.events))
    return query


def _run_out(run: AgentRun, include_events: bool = True) -> AgentRunOut:
    return AgentRunOut(
        id=run.id,
        session_id=run.session_id,
        project_id=run.project_id,
        agent_id=run.agent_id,
        goal=run.goal,
        status=run.status,
        model_id=run.model_id,
        current_task=run.current_task,
        progress=run.progress,
        plan=list(run.plan or []),
        error=run.error,
        started_at=run.started_at,
        finished_at=run.finished_at,
        metrics=dict(run.metrics or {}),
        created_at=run.created_at,
        updated_at=run.updated_at,
        events=[
            RunEventOut(
                id=event.id,
                run_id=event.run_id,
                type=event.type,
                payload=dict(event.payload or {}),
                created_at=event.created_at,
            )
            for event in run.events
        ]
        if include_events
        else [],
    )


@router.get("/runs", response_model=list[AgentRunOut])
async def list_runs(
    # Query(ge=1, le=200): a negative limit must be a 422, not SQLite's
    # "LIMIT -1" (unlimited) that min(limit, 200) used to pass through.
    limit: int = Query(default=50, ge=1, le=200),
    include_events: bool = True,
    db: Session = Depends(get_db),
):
    runs = list(
        db.scalars(
            _run_query(include_events).order_by(AgentRun.created_at.desc()).limit(limit)
        )
    )
    return [_run_out(run, include_events) for run in runs]


@router.get("/runs/{run_id}", response_model=AgentRunOut)
async def get_run(
    run_id: str,
    include_events: bool = True,
    db: Session = Depends(get_db),
):
    run = db.scalar(_run_query(include_events).where(AgentRun.id == run_id))
    if not run:
        raise HTTPException(404, "Run not found")
    return _run_out(run, include_events)


@router.get("/runs/{run_id}/events", response_model=list)
async def run_events(
    run_id: str,
    limit: int = Query(default=500, ge=1, le=5000),
    db: Session = Depends(get_db),
):
    if not db.get(AgentRun, run_id):
        raise HTTPException(404, "Run not found")
    events = list(
        db.scalars(
            select(RunEvent)
            .where(RunEvent.run_id == run_id)
            .order_by(RunEvent.created_at)
            .limit(limit)
        )
    )
    return [
        {
            "id": event.id,
            "run_id": event.run_id,
            "type": event.type,
            "payload": event.payload,
            "created_at": event.created_at.isoformat(),
        }
        for event in events
    ]


@router.get("/runs/{run_id}/tree")
async def run_tree(run_id: str, db: Session = Depends(get_db)):
    root = db.get(AgentRun, run_id)
    if not root:
        raise HTTPException(404, "Run not found")
    # Breadth-first descendant walk (one indexed JSON-extract query per
    # level) instead of loading every AgentRun in the database, and an
    # explicit visited set so a corrupt parent cycle can neither loop
    # forever nor blow the recursion limit while rendering.
    nodes: dict[str, AgentRun] = {root.id: root}
    frontier = [root.id]
    while frontier and len(nodes) < 500:
        next_frontier: list[str] = []
        for parent_id in frontier:
            descendants = db.scalars(
                select(AgentRun)
                .where(AgentRun.context["parent_run_id"].as_string() == parent_id)
                .order_by(AgentRun.created_at)
            )
            for child in descendants:
                if child.id in nodes:
                    continue
                nodes[child.id] = child
                next_frontier.append(child.id)
                if len(nodes) >= 500:
                    break
        frontier = next_frontier
    children: dict[str, list[AgentRun]] = {}
    for run in sorted(nodes.values(), key=lambda item: item.created_at):
        parent_id = (run.context or {}).get("parent_run_id")
        if parent_id in nodes and parent_id != run.id:
            children.setdefault(parent_id, []).append(run)

    def node(run: AgentRun, path: frozenset[str]) -> dict:
        return {
            "id": run.id,
            "agent_id": run.agent_id,
            "goal": run.goal,
            "status": run.status,
            "progress": run.progress,
            "current_task": run.current_task,
            "depth": (run.context or {}).get("depth", 0),
            "metrics": dict(run.metrics or {}),
            "error": run.error,
            "children": [
                node(child, path | {run.id})
                for child in children.get(run.id, [])
                if child.id not in path and child.id != run.id
            ],
        }

    return node(root, frozenset())


@router.post("/runs/{run_id}/cancel")
async def cancel_run(run_id: str, db: Session = Depends(get_db)):
    run = db.get(AgentRun, run_id)
    if not run:
        raise HTTPException(404, "Run not found")
    if run.status in {"completed", "failed", "cancelled"}:
        raise HTTPException(409, f"Run is already {run.status}")
    agent_manager.cancel(run_id)
    run.status = "cancelled"
    run.current_task = "Cancelled by user"
    db.commit()
    record_audit(db, "agent.cancel", resource=run_id)
    return {"ok": True, "status": run.status}


@router.get("/approvals", response_model=list[ApprovalOut])
async def pending_approvals(
    limit: int = Query(default=100, ge=1, le=500), db: Session = Depends(get_db)
):
    approvals = list(
        db.scalars(
            select(ApprovalRequest)
            .where(ApprovalRequest.status == "pending")
            .order_by(ApprovalRequest.created_at.desc())
            .limit(limit)
        )
    )
    return [ApprovalOut.model_validate(approval) for approval in approvals]


@router.post("/approvals/{approval_id}/decision", response_model=AgentRunOut)
async def decide_approval(
    approval_id: str, payload: ApprovalDecision, db: Session = Depends(get_db)
):
    approval = db.get(ApprovalRequest, approval_id)
    if not approval:
        raise HTTPException(404, "Approval not found")
    if approval.status != "pending":
        raise HTTPException(409, f"Approval is already {approval.status}")
    run = db.get(AgentRun, approval.run_id)
    if not run:
        raise HTTPException(404, "Run not found")
    approval.status = "approved" if payload.approved else "denied"
    approval.resolved_at = approval.created_at
    from datetime import datetime

    approval.resolved_at = datetime.now(UTC)
    run.context = {
        **(run.context or {}),
        "approval_decision": "approved" if payload.approved else "denied",
    }
    run.status = "queued"
    db.commit()
    record_audit(
        db,
        "approval.decision",
        resource=approval_id,
        details={"approved": payload.approved, "reason": payload.reason},
    )
    run_id = run.id
    db.close()
    agent_manager.start(run_id)
    with SessionLocal() as fresh:
        return AgentRunOut.model_validate(fresh.get(AgentRun, run_id))
