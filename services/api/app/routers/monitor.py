"""Integrated Mission Monitor routes (Milestone 0.4.0 Phase G)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from ..database import get_db
from ..services.monitor import list_missions

router = APIRouter(prefix="/api/monitor", tags=["monitor"])


@router.get("/missions")
async def missions(limit: int = Query(20, ge=1, le=100), db: Session = Depends(get_db)):
    return list_missions(db, limit=limit)
