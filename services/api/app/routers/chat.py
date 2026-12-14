from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from ..database import SessionLocal, get_db
from ..models import Message, Project
from ..models import Session as ChatSession
from ..schemas import ChatRequest
from ..services.discovery import resolve_model
from ..services.providers import get_adapter

router = APIRouter(prefix="/api/chat", tags=["chat"])


def _normalise(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    normalized = []
    for message in messages:
        item = {"role": message["role"], "content": message.get("content", "")}
        if message.get("tool_call_id"):
            item["tool_call_id"] = message["tool_call_id"]
        normalized.append(item)
    return normalized


@router.post("/stream")
async def chat_stream(payload: ChatRequest, db: Session = Depends(get_db)):
    try:
        provider, model = resolve_model(db, payload.model_id)
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc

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
            title=payload.messages[-1].content[:70] or "New session",
            mode="chat",
            model_id=model.id,
        )
        db.add(session)
        db.commit()
        db.refresh(session)
    else:
        session.status = "running"
        session.model_id = model.id
        db.commit()

    last = payload.messages[-1]
    previous = session.messages[-1] if session.messages else None
    if last.role == "user" and (
        not previous or previous.role != "user" or previous.content != last.content
    ):
        db.add(Message(session_id=session.id, role="user", content=last.content))
        db.commit()

    messages = _normalise([message.model_dump() for message in payload.messages])
    session_id = session.id
    model_name = model.name
    model_id = model.id
    provider_id = provider.id
    db.close()

    async def stream():
        content_parts: list[str] = []
        usage: dict[str, Any] = {}
        completed = False
        try:
            adapter = get_adapter(provider)
            async for delta in adapter.stream_chat(
                messages,
                model_name,
                temperature=payload.temperature,
                max_tokens=payload.max_tokens,
            ):
                content_parts.append(delta)
                yield json.dumps({"type": "delta", "content": delta}, ensure_ascii=False) + "\n"
            content = "".join(content_parts)
            with SessionLocal() as save_db:
                save_db.add(
                    Message(
                        session_id=session_id,
                        role="assistant",
                        content=content,
                        model_id=model_id,
                        provider_id=provider_id,
                        usage=usage,
                    )
                )
                chat_session = save_db.get(ChatSession, session_id)
                if chat_session:
                    chat_session.status = "idle"
                save_db.commit()
            completed = True
            yield (
                json.dumps(
                    {
                        "type": "done",
                        "session_id": session_id,
                        "content": content,
                        "usage": usage,
                    },
                    ensure_ascii=False,
                )
                + "\n"
            )
        except Exception as exc:
            with SessionLocal() as error_db:
                chat_session = error_db.get(ChatSession, session_id)
                if chat_session:
                    chat_session.status = "error"
                    error_db.commit()
            yield (
                json.dumps({"type": "error", "message": str(exc)[:1000]}, ensure_ascii=False) + "\n"
            )
        finally:
            if not completed:
                with SessionLocal() as cleanup_db:
                    chat_session = cleanup_db.get(ChatSession, session_id)
                    if chat_session and chat_session.status == "running":
                        chat_session.status = "idle"
                        cleanup_db.commit()

    return StreamingResponse(
        stream(),
        media_type="application/x-ndjson",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
