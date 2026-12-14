from __future__ import annotations

import asyncio
import json

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from ..auth import authorize_websocket
from ..services.events import event_bus

router = APIRouter(tags=["events"])


@router.websocket("/ws/events")
async def event_socket(websocket: WebSocket):
    if not await authorize_websocket(websocket):
        return
    subscriber_id, queue = event_bus.subscribe()
    try:
        while True:
            try:
                event = await asyncio.wait_for(queue.get(), timeout=25)
                await websocket.send_text(json.dumps(event, ensure_ascii=False, default=str))
            except TimeoutError:
                await websocket.send_text(json.dumps({"type": "ping"}))
    except WebSocketDisconnect:
        pass
    except RuntimeError:
        pass
    finally:
        event_bus.unsubscribe(subscriber_id)
