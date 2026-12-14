"""GitHub Intelligence routes (Milestone 0.3.0, pillar A)."""

from __future__ import annotations

import shutil
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import Project
from ..services.audit import record_audit
from ..services.github import (
    GitHubError,
    create_worktree,
    github_token,
    list_issues,
    list_pull_requests,
    list_worktrees,
    remove_worktree,
    repo_overview,
    review_pull_request,
)

router = APIRouter(prefix="/api/github", tags=["github"])


class WorktreeCreate(BaseModel):
    name: str
    branch: str | None = None
    create_branch: bool = False


class WorktreeRemove(BaseModel):
    path: str
    force: bool = False


def _project(db: Session, project_id: str) -> Project:
    project = db.get(Project, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    return project


def _http_error(exc: GitHubError) -> HTTPException:
    message = str(exc)
    if message.startswith("GitHub API"):
        return HTTPException(status_code=502, detail=message)
    return HTTPException(status_code=400, detail=message)


@router.get("/status")
async def status():
    return {
        "git_available": shutil.which("git") is not None,
        "token_configured": github_token() is not None,
        "token_env": "NEXUS_GITHUB_TOKEN or GITHUB_TOKEN",
    }


@router.get("/projects/{project_id}/overview")
async def overview(project_id: str, db: Session = Depends(get_db)):
    project = _project(db, project_id)
    try:
        return await repo_overview(Path(project.path))
    except GitHubError as exc:
        raise _http_error(exc) from exc


@router.get("/projects/{project_id}/worktrees")
async def worktrees(project_id: str, db: Session = Depends(get_db)):
    project = _project(db, project_id)
    try:
        return {"worktrees": await list_worktrees(Path(project.path))}
    except GitHubError as exc:
        raise _http_error(exc) from exc


@router.post("/projects/{project_id}/worktrees", status_code=201)
async def add_worktree(payload: WorktreeCreate, project_id: str, db: Session = Depends(get_db)):
    project = _project(db, project_id)
    try:
        result = await create_worktree(
            Path(project.path), payload.name, branch=payload.branch, create_branch=payload.create_branch
        )
    except GitHubError as exc:
        raise _http_error(exc) from exc
    record_audit(db, "github.worktree.create", actor="user", resource=project.id,
                 details={"path": result["path"], "branch": result["branch"]})
    return result


@router.delete("/projects/{project_id}/worktrees")
async def delete_worktree(payload: WorktreeRemove, project_id: str, db: Session = Depends(get_db)):
    project = _project(db, project_id)
    try:
        result = await remove_worktree(Path(project.path), payload.path, force=payload.force)
    except GitHubError as exc:
        raise _http_error(exc) from exc
    record_audit(db, "github.worktree.remove", actor="user", resource=project.id,
                 details={"path": result["path"], "forced": result["forced"]})
    return result


@router.get("/projects/{project_id}/issues")
async def issues(project_id: str, state: str = Query("open", pattern="^(open|closed|all)$"),
                 db: Session = Depends(get_db)):
    project = _project(db, project_id)
    try:
        return await list_issues(Path(project.path), state=state)
    except GitHubError as exc:
        raise _http_error(exc) from exc


@router.get("/projects/{project_id}/pulls")
async def pulls(project_id: str, state: str = Query("open", pattern="^(open|closed|all)$"),
                db: Session = Depends(get_db)):
    project = _project(db, project_id)
    try:
        return await list_pull_requests(Path(project.path), state=state)
    except GitHubError as exc:
        raise _http_error(exc) from exc


@router.get("/projects/{project_id}/pulls/{number}/review")
async def pull_review(project_id: str, number: int, db: Session = Depends(get_db)):
    project = _project(db, project_id)
    try:
        return await review_pull_request(Path(project.path), number)
    except GitHubError as exc:
        raise _http_error(exc) from exc
