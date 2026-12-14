from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import Project
from ..schemas import GameScaffoldRequest
from ..services.audit import record_audit
from ..services.game_studio import GAME_ENGINES, scaffold_game

router = APIRouter(prefix="/api/games", tags=["games"])


@router.get("/engines")
async def engines():
    return list(GAME_ENGINES.values())


@router.post("/scaffold")
async def scaffold(payload: GameScaffoldRequest, db: Session = Depends(get_db)):
    project = db.get(Project, payload.project_id)
    if not project:
        raise HTTPException(404, "Project not found")
    try:
        result = scaffold_game(
            project.path,
            payload.engine,
            payload.template,
            name=payload.name,
            overwrite=payload.overwrite,
        )
    except FileExistsError as exc:
        raise HTTPException(409, str(exc)) from exc
    except (ValueError, PermissionError) as exc:
        raise HTTPException(400, str(exc)) from exc
    except OSError as exc:
        raise HTTPException(400, f"Could not write game project: {exc}") from exc
    record_audit(
        db,
        "game.scaffold",
        resource=project.id,
        details={"engine": result["engine"], "template": result["template"], "files": len(result["files"])},
    )
    return {**result, "project_id": project.id, "project_path": project.path}
