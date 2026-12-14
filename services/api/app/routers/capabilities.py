"""Agent Capability Registry routes (Milestone 0.4.0 Phase B)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..database import get_db
from ..services.capabilities import capabilities_for_agent, check_assignable, list_capabilities

router = APIRouter(prefix="/api/capabilities", tags=["capabilities"])


class AssignCheckRequest(BaseModel):
    agent_id: str
    capabilities: list[str] = []


@router.get("")
async def all_capabilities(db: Session = Depends(get_db)):
    return list_capabilities(db)


@router.get("/agents/{agent_id}")
async def agent_capabilities(agent_id: str, db: Session = Depends(get_db)):
    entries = capabilities_for_agent(db, agent_id)
    if not entries:
        # Unknown agent (or owns nothing): distinguish via the registry of agents.
        from ..services.agent_definitions import AGENTS

        known = {item["id"] for item in AGENTS}
        if agent_id not in known:
            raise HTTPException(status_code=404, detail=f"Unknown agent: {agent_id}")
    return entries


@router.post("/assign-check")
async def assign_check(payload: AssignCheckRequest, db: Session = Depends(get_db)):
    problems = check_assignable(db, payload.agent_id, payload.capabilities)
    return {"ok": not problems, "agent_id": payload.agent_id, "capabilities": payload.capabilities, "problems": problems}
