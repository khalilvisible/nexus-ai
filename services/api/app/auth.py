from __future__ import annotations

import hmac

from fastapi import WebSocket

from .config import settings


async def authorize_websocket(websocket: WebSocket) -> bool:
    if not settings.api_token:
        await websocket.accept()
        return True
    cookie = websocket.cookies.get("nexus_session")
    query_token = websocket.query_params.get("token")
    # Either credential may be the valid one; a stale cookie must not
    # mask a valid query token (and vice versa).
    candidates = [value for value in (cookie, query_token) if value]
    if any(hmac.compare_digest(value, settings.api_token) for value in candidates):
        await websocket.accept()
        return True
    await websocket.close(code=4401, reason="NEXUS session required")
    return False
