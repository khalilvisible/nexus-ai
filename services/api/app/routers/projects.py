from __future__ import annotations

import asyncio
import mimetypes
import shutil
import subprocess
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import Project
from ..schemas import (
    FileNode,
    FileReadOut,
    FileWriteRequest,
    PathRequest,
    ProjectCreate,
    ProjectOut,
    ProjectUpdate,
    SearchRequest,
    SearchResult,
)
from ..services.audit import record_audit
from ..services.path_guard import PathGuard, PathGuardError, detect_language
from ..services.tools import ToolExecutor

router = APIRouter(prefix="/api/projects", tags=["projects"])


def _project_or_404(db: Session, project_id: str) -> Project:
    project = db.get(Project, project_id)
    if not project:
        raise HTTPException(404, "Project not found")
    return project


def _tree(root: Path, path: Path, relative: str, depth: int = 0) -> FileNode:
    stat = path.stat()
    node = FileNode(
        name=path.name or relative,
        path=relative,
        type="directory" if path.is_dir() else "file",
        size=None if path.is_dir() else stat.st_size,
        modified_at=stat.st_mtime,
    )
    if path.is_dir() and depth < 3:
        children = []
        for child in sorted(
            path.iterdir(), key=lambda item: (not item.is_dir(), item.name.lower())
        ):
            if child.name in {".git", "node_modules", "__pycache__", ".nexus"}:
                continue
            child_relative = f"{relative}/{child.name}" if relative else child.name
            try:
                children.append(_tree(root, child, child_relative, depth + 1))
            except OSError:
                continue
        node.children = children[:300]
    return node


@router.get("")
async def list_projects(db: Session = Depends(get_db)):
    projects = list(db.scalars(select(Project).order_by(Project.updated_at.desc())))
    return [ProjectOut.model_validate(project) for project in projects]


@router.post("", status_code=201)
async def create_project(payload: ProjectCreate, db: Session = Depends(get_db)):
    raw_path = Path(payload.path).expanduser()
    if not raw_path.is_absolute():
        raise HTTPException(400, "Project path must be absolute")
    path = raw_path.resolve()
    if path.exists() and not path.is_dir():
        raise HTTPException(400, "Project path points to a file")
    if not path.exists():
        if not payload.create_if_missing:
            raise HTTPException(
                400, "Directory does not exist. Enable create_if_missing to create it."
            )
        try:
            path.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise HTTPException(400, f"Could not create project directory: {exc}") from exc
    if db.scalar(select(Project).where(Project.path == str(path))):
        raise HTTPException(409, "This directory is already registered as a project")
    project = Project(
        name=payload.name.strip() or path.name,
        path=str(path),
        description=payload.description,
        settings={},
    )
    db.add(project)
    db.commit()
    db.refresh(project)
    record_audit(db, "project.create", resource=project.id, details={"path": project.path})
    return ProjectOut.model_validate(project)


@router.get("/{project_id}", response_model=ProjectOut)
async def get_project(project_id: str, db: Session = Depends(get_db)):
    return ProjectOut.model_validate(_project_or_404(db, project_id))


@router.patch("/{project_id}", response_model=ProjectOut)
async def update_project(project_id: str, payload: ProjectUpdate, db: Session = Depends(get_db)):
    project = _project_or_404(db, project_id)
    if payload.name is not None:
        project.name = payload.name
    if payload.description is not None:
        project.description = payload.description
    if payload.settings is not None:
        project.settings = payload.settings
    db.commit()
    db.refresh(project)
    return ProjectOut.model_validate(project)


@router.delete("/{project_id}", status_code=204)
async def delete_project(project_id: str, db: Session = Depends(get_db)):
    project = _project_or_404(db, project_id)
    db.delete(project)
    db.commit()
    record_audit(db, "project.remove", resource=project_id, details={"path": project.path})


@router.get("/{project_id}/files", response_model=FileNode)
async def file_tree(project_id: str, db: Session = Depends(get_db)):
    project = _project_or_404(db, project_id)
    root = Path(project.path).resolve()
    if not root.is_dir():
        raise HTTPException(410, "Project directory is no longer available")
    # Recursive stat/iterdir can take tens of ms on large repos; keep it
    # off the event loop like the git probes below.
    return await asyncio.to_thread(_tree, root, root, "")


@router.get("/{project_id}/files/read", response_model=FileReadOut)
async def read_file(project_id: str, path: str, db: Session = Depends(get_db)):
    project = _project_or_404(db, project_id)
    guard = PathGuard(project.path)
    try:
        target = guard.validate(path)
    except PathGuardError as exc:
        raise HTTPException(400, str(exc)) from exc
    if not target.is_file():
        raise HTTPException(404, "File not found")
    stat = target.stat()
    if stat.st_size > 2_000_000:
        raise HTTPException(413, "File is too large to preview")
    try:
        content = await asyncio.to_thread(target.read_text, encoding="utf-8")
    except UnicodeDecodeError:
        mime = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        raise HTTPException(415, f"Binary file cannot be previewed ({mime})") from None
    return FileReadOut(
        path=path,
        content=content,
        size=stat.st_size,
        modified_at=stat.st_mtime,
        language=detect_language(target),
    )


@router.put("/{project_id}/files/write")
async def write_file(project_id: str, payload: FileWriteRequest, db: Session = Depends(get_db)):
    project = _project_or_404(db, project_id)
    guard = PathGuard(project.path)
    try:
        target = guard.validate(payload.path, write=True)
    except PathGuardError as exc:
        raise HTTPException(400, str(exc)) from exc
    target.parent.mkdir(parents=True, exist_ok=True)
    backup = guard.backup(target) if payload.create_backup else None
    target.write_text(payload.content, encoding="utf-8", newline="\n")
    db.commit()
    record_audit(
        db,
        "file.write",
        resource=project.id,
        details={"path": payload.path, "backup": str(backup) if backup else None},
    )
    return {"ok": True, "path": payload.path, "backup": str(backup) if backup else None}


@router.post("/{project_id}/files/mkdir")
async def make_directory(project_id: str, payload: PathRequest, db: Session = Depends(get_db)):
    project = _project_or_404(db, project_id)
    guard = PathGuard(project.path)
    try:
        target = guard.validate(payload.path, write=True)
    except PathGuardError as exc:
        raise HTTPException(400, str(exc)) from exc
    target.mkdir(parents=True, exist_ok=True)
    return {"ok": True, "path": payload.path}


@router.delete("/{project_id}/files")
async def delete_path(
    project_id: str,
    payload: PathRequest,
    confirm: bool = Query(False),
    db: Session = Depends(get_db),
):
    if not confirm:
        raise HTTPException(400, "Set confirm=true to delete a project path")
    project = _project_or_404(db, project_id)
    guard = PathGuard(project.path)
    try:
        target = guard.validate(payload.path, write=True)
    except PathGuardError as exc:
        raise HTTPException(400, str(exc)) from exc
    if target == Path(project.path).resolve():
        raise HTTPException(400, "The project root cannot be deleted")
    if not target.exists():
        raise HTTPException(404, "Path not found")
    if target.is_dir():
        shutil.rmtree(target)
    else:
        target.unlink()
    record_audit(db, "file.delete", resource=project.id, details={"path": payload.path})
    return {"ok": True, "path": payload.path}


@router.post("/{project_id}/files/search", response_model=list[SearchResult])
async def search_files(project_id: str, payload: SearchRequest, db: Session = Depends(get_db)):
    project = _project_or_404(db, project_id)
    executor = ToolExecutor(
        Path(project.path),
        permissions={"allow_file_writes": True, "command_mode": "safe"},
        db=db,
        run=None,
    )
    result = await executor.execute(
        "search_files", {"query": payload.query, "max_results": payload.max_results}
    )
    if not result.ok:
        raise HTTPException(400, result.output)
    return [SearchResult(**item) for item in result.data.get("results", [])]


@router.get("/{project_id}/git")
async def git_info(project_id: str, db: Session = Depends(get_db)):
    project = _project_or_404(db, project_id)
    cwd = Path(project.path)
    if not shutil.which("git"):
        raise HTTPException(503, "Git is not installed or not on PATH")
    if not (cwd / ".git").exists():
        return {"initialized": False, "branch": None, "status": "", "diff": "", "log": []}

    def run(*args: str) -> str:
        try:
            return subprocess.check_output(
                ["git", *args],
                cwd=str(cwd),
                stderr=subprocess.STDOUT,
                text=True,
                timeout=15,
                shell=False,
            ).strip()
        except (OSError, subprocess.SubprocessError) as exc:
            return str(exc)

    def collect() -> dict:
        return {
            "initialized": True,
            "branch": run("rev-parse", "--abbrev-ref", "HEAD"),
            "status": run("status", "--porcelain=v1", "-b"),
            "diff": run("diff", "--stat"),
            "log": [
                line
                for line in run(
                    "log", "-n", "30", "--pretty=format:%h\x1f%an\x1f%ad\x1f%s", "--date=short"
                ).splitlines()
                if line
            ],
        }

    # Four git subprocesses (up to 15s each): keep them off the event loop.
    return await asyncio.to_thread(collect)
