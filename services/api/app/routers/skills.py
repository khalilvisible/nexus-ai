from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from ..database import get_db
from ..schemas import SkillOut
from ..services.audit import record_audit
from ..services.skills import import_skill, scan_skills, set_skill_enabled

router = APIRouter(prefix="/api/skills", tags=["skills"])


@router.get("", response_model=list[SkillOut])
async def list_skills(project_id: str | None = None, db: Session = Depends(get_db)):
    return scan_skills(project_id, db)


@router.post("/{skill_id}/enable")
async def enable_skill(skill_id: str, enabled: bool = True, db: Session = Depends(get_db)):
    set_skill_enabled(db, skill_id, enabled)
    record_audit(db, "skill.toggle", resource=skill_id, details={"enabled": enabled})
    return {"ok": True}


@router.post("/import", response_model=SkillOut)
async def import_local_skill(payload: dict[str, str], db: Session = Depends(get_db)):
    source = payload.get("path", "")
    if not source:
        raise HTTPException(400, "A local skill path is required")
    try:
        skill = import_skill(db, source)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    record_audit(db, "skill.import", resource=skill.id, details={"path": source})
    return skill
