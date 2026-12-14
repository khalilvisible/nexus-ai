from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import MemoryEntry, Project
from ..schemas import MemoryCreate, MemoryOut, MemoryUpdate
from ..services.audit import record_audit

router = APIRouter(prefix="/api/memory", tags=["memory"])


def _memory_out(entry: MemoryEntry) -> MemoryOut:
    return MemoryOut(
        id=entry.id,
        project_id=entry.project_id,
        scope=entry.scope,
        key=entry.key,
        content=entry.content,
        metadata=dict(entry.metadata_ or {}),
        created_at=entry.created_at,
        updated_at=entry.updated_at,
    )


@router.get("", response_model=list[MemoryOut])
async def list_memory(
    project_id: str | None = None,
    scope: str | None = None,
    query: str | None = None,
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
):
    statement = select(MemoryEntry)
    if project_id:
        statement = statement.where(MemoryEntry.project_id == project_id)
    if scope:
        statement = statement.where(MemoryEntry.scope == scope)
    if query:
        pattern = f"%{query}%"
        statement = statement.where(
            or_(MemoryEntry.key.ilike(pattern), MemoryEntry.content.ilike(pattern))
        )
    entries = list(
        db.scalars(statement.order_by(MemoryEntry.updated_at.desc()).limit(limit))
    )
    return [_memory_out(entry) for entry in entries]


@router.post("", response_model=MemoryOut, status_code=201)
async def create_memory(payload: MemoryCreate, db: Session = Depends(get_db)):
    if payload.project_id and not db.get(Project, payload.project_id):
        raise HTTPException(404, "Project not found")
    entry = MemoryEntry(
        project_id=payload.project_id,
        scope=payload.scope,
        key=payload.key.strip(),
        content=payload.content,
        metadata_=dict(payload.metadata),
    )
    db.add(entry)
    db.commit()
    db.refresh(entry)
    record_audit(db, "memory.create", resource=entry.id, details={"key": entry.key})
    return _memory_out(entry)


@router.patch("/{memory_id}", response_model=MemoryOut)
async def update_memory(
    memory_id: str, payload: MemoryUpdate, db: Session = Depends(get_db)
):
    entry = db.get(MemoryEntry, memory_id)
    if not entry:
        raise HTTPException(404, "Memory entry not found")
    if payload.key is not None:
        entry.key = payload.key.strip()
    if payload.content is not None:
        entry.content = payload.content
    if payload.metadata is not None:
        entry.metadata_ = dict(payload.metadata)
    db.commit()
    db.refresh(entry)
    record_audit(db, "memory.update", resource=entry.id)
    return _memory_out(entry)


@router.delete("/{memory_id}", status_code=204)
async def delete_memory(memory_id: str, db: Session = Depends(get_db)):
    entry = db.get(MemoryEntry, memory_id)
    if not entry:
        raise HTTPException(404, "Memory entry not found")
    db.delete(entry)
    db.commit()
    record_audit(db, "memory.delete", resource=memory_id)
