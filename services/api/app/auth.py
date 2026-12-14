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
    supplied = cookie or query_token
    if supplied and hmac.compare_digest(supplied, settings.api_token):
        await websocket.accept()
        return True
    await websocket.close(code=4401, reason="NEXUS session required")
    return False
