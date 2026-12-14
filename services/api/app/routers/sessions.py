from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from ..database import get_db
from ..models import Message, Project
from ..models import Session as ChatSession
from ..schemas import (
    MessageOut,
    ProjectOut,
    SessionCreate,
    SessionOut,
    SessionUpdate,
)
from ..services.audit import record_audit
from ..services.compaction import (
    estimate_history_tokens,
    history_token_budget,
    session_messages,
)
from ..services.discovery import resolve_model
from ..services.permissions import load_permissions

router = APIRouter(prefix="/api/sessions", tags=["sessions"])


def _message_out(message: Message) -> MessageOut:
    return MessageOut(
        id=message.id,
        session_id=message.session_id,
        role=message.role,
        content=message.content,
        reasoning=message.reasoning,
        tool_calls=list(message.tool_calls or []),
        tool_call_id=message.tool_call_id,
        model_id=message.model_id,
        provider_id=message.provider_id,
        usage=dict(message.usage or {}),
        metadata=dict(message.metadata_ or {}),
        created_at=message.created_at,
    )


def _session_out(session: ChatSession, include_messages: bool = True) -> SessionOut:
    return SessionOut(
        id=session.id,
        project_id=session.project_id,
        title=session.title,
        mode=session.mode,
        status=session.status,
        summary=session.summary,
        model_id=session.model_id,
        created_at=session.created_at,
        updated_at=session.updated_at,
        messages=[_message_out(message) for message in session.messages] if include_messages else [],
        project=ProjectOut.model_validate(session.project) if session.project else None,
    )


def _session_query():
    return select(ChatSession).options(
        selectinload(ChatSession.messages), selectinload(ChatSession.project)
    )


@router.get("")
async def list_sessions(
    project_id: str | None = None,
    include_messages: bool = True,
    # Most-recent-first page: without a bound this loaded every session
    # (and, by default, every message) on each call.
    limit: int = Query(default=100, ge=1, le=1000),
    db: Session = Depends(get_db),
):
    query = select(ChatSession).options(selectinload(ChatSession.project))
    if include_messages:
        query = query.options(selectinload(ChatSession.messages))
    query = query.order_by(ChatSession.updated_at.desc()).limit(limit)
    if project_id:
        query = query.where(ChatSession.project_id == project_id)
    sessions = list(db.scalars(query))
    return [_session_out(session, include_messages) for session in sessions]


@router.post("", response_model=SessionOut, status_code=201)
async def create_session(payload: SessionCreate, db: Session = Depends(get_db)):
    if payload.project_id and not db.get(Project, payload.project_id):
        raise HTTPException(404, "Project not found")
    session = ChatSession(
        project_id=payload.project_id,
        title=payload.title.strip() or "New session",
        mode=payload.mode,
        model_id=payload.model_id,
    )
    db.add(session)
    db.commit()
    db.refresh(session)
    return _session_out(session)


@router.get("/{session_id}", response_model=SessionOut)
async def get_session(session_id: str, db: Session = Depends(get_db)):
    session = db.scalar(_session_query().where(ChatSession.id == session_id))
    if not session:
        raise HTTPException(404, "Session not found")
    return _session_out(session)


@router.patch("/{session_id}", response_model=SessionOut)
async def update_session(session_id: str, payload: SessionUpdate, db: Session = Depends(get_db)):
    session = db.scalar(_session_query().where(ChatSession.id == session_id))
    if not session:
        raise HTTPException(404, "Session not found")
    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(session, field, value)
    db.commit()
    db.refresh(session)
    return _session_out(session)


@router.delete("/{session_id}", status_code=204)
async def delete_session(session_id: str, db: Session = Depends(get_db)):
    session = db.get(ChatSession, session_id)
    if not session:
        raise HTTPException(404, "Session not found")
    db.delete(session)
    db.commit()
    record_audit(db, "session.delete", resource=session_id)


@router.get("/{session_id}/context")
async def session_context(session_id: str, db: Session = Depends(get_db)):
    session = db.scalar(_session_query().where(ChatSession.id == session_id))
    if not session:
        raise HTTPException(404, "Session not found")
    estimated = estimate_history_tokens(session_messages(db, session.id))
    budget = history_token_budget()
    try:
        _, model = resolve_model(db, session.model_id)
        budget = history_token_budget(model)
    except LookupError:
        pass
    return {
        "session_id": session.id,
        "messages": len(session.messages),
        "estimated_tokens": estimated,
        "budget_tokens": budget,
        "over_budget": estimated > budget,
        "summary": session.summary,
        "permission_mode": load_permissions(db).get("command_mode"),
    }
