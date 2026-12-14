"""Windows Computer Use routes (Milestone 0.4.0 Phase C)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..database import get_db
from ..services.computer_use import (
    ComputerUseBlocked,
    ComputerUseError,
    computer_use_status,
    perform_action,
    set_allowed_apps,
    set_emergency_stop,
)

router = APIRouter(prefix="/api/computer-use", tags=["computer-use"])


class ActionRequest(BaseModel):
    action: str
    params: dict = Field(default_factory=dict)


class EmergencyStopRequest(BaseModel):
    engaged: bool


class AllowlistRequest(BaseModel):
    apps: list[str] = Field(default_factory=list)


@router.get("/status")
async def status(db: Session = Depends(get_db)):
    return computer_use_status(db)


@router.post("/emergency-stop")
async def emergency_stop(payload: EmergencyStopRequest, db: Session = Depends(get_db)):
    return set_emergency_stop(db, payload.engaged)


@router.post("/allowed-apps")
async def allowed_apps(payload: AllowlistRequest, db: Session = Depends(get_db)):
    return {"allowed_apps": set_allowed_apps(db, payload.apps)}


@router.post("/actions")
async def action(payload: ActionRequest, db: Session = Depends(get_db)):
    try:
        return await perform_action(db, payload.action, payload.params)
    except ComputerUseBlocked as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ComputerUseError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
