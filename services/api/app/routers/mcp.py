from __future__ import annotations

import asyncio
import os
import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import AppSetting
from ..schemas import MCPConfigCreate, MCPConfigOut
from ..services.audit import record_audit
from ..services.mcp_presets import MCP_PRESETS

router = APIRouter(prefix="/api/mcp", tags=["mcp"])


def _load(db: Session) -> list[dict[str, Any]]:
    stored = db.get(AppSetting, "mcp_servers")
    if not stored or not isinstance(stored.value, dict):
        return []
    raw = stored.value.get("servers", [])
    if not isinstance(raw, list):
        return []
    # Tolerate malformed/legacy entries instead of 500ing list/delete/
    # connect (same hardening as custom slash commands).
    return [
        item
        for item in raw
        if isinstance(item, dict)
        and isinstance(item.get("id"), str)
        and isinstance(item.get("name"), str)
        and isinstance(item.get("command"), str)
    ]


def _save(db: Session, servers: list[dict[str, Any]]) -> None:
    stored = db.get(AppSetting, "mcp_servers")
    if stored:
        stored.value = {"servers": servers}
    else:
        db.add(AppSetting(key="mcp_servers", value={"servers": servers}))
    db.commit()


def _statuses(db: Session) -> dict[str, Any]:
    stored = db.get(AppSetting, "mcp_status")
    return stored.value if stored and isinstance(stored.value, dict) else {}


def _out(config: dict[str, Any], statuses: dict[str, Any]) -> MCPConfigOut:
    status = statuses.get(config["id"], {})
    return MCPConfigOut(
        id=config["id"],
        name=config["name"],
        command=config["command"],
        args=config.get("args", []),
        env_keys=list(config.get("env", {}).keys()),
        enabled=config.get("enabled", True),
        permissions=config.get("permissions", []),
        status=status.get("status", "not_connected"),
        tools=status.get("tools", []),
        last_error=status.get("last_error"),
    )


@router.get("/presets")
async def presets():
    return MCP_PRESETS


@router.get("")
async def list_servers(db: Session = Depends(get_db)):
    statuses = _statuses(db)
    return [_out(config, statuses) for config in _load(db)]


@router.post("", response_model=MCPConfigOut, status_code=201)
async def create_server(payload: MCPConfigCreate, db: Session = Depends(get_db)):
    servers = _load(db)
    config = {
        "id": uuid.uuid4().hex[:12],
        "name": payload.name,
        "command": payload.command,
        "args": payload.args,
        "env": payload.env,
        "enabled": payload.enabled,
        "permissions": payload.permissions,
    }
    servers.append(config)
    _save(db, servers)
    record_audit(
        db,
        "mcp.configure",
        resource=config["id"],
        details={"name": payload.name, "command": payload.command},
    )
    return _out(config, _statuses(db))


@router.delete("/{server_id}", status_code=204)
async def delete_server(server_id: str, db: Session = Depends(get_db)):
    servers = _load(db)
    remaining = [server for server in servers if server["id"] != server_id]
    if len(remaining) == len(servers):
        raise HTTPException(404, "MCP server not found")
    _save(db, remaining)
    record_audit(db, "mcp.remove", resource=server_id)


@router.post("/{server_id}/connect")
async def connect_server(server_id: str, db: Session = Depends(get_db)):
    config = next((server for server in _load(db) if server["id"] == server_id), None)
    if not config:
        raise HTTPException(404, "MCP server not found")
    if not config.get("enabled", True):
        raise HTTPException(409, "Enable the MCP server before connecting")
    try:
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client
    except ImportError as exc:
        raise HTTPException(503, "MCP client dependencies are not installed") from exc

    env = os.environ.copy()
    env.pop("NEXUS_API_TOKEN", None)
    env.update(config.get("env", {}))
    params = StdioServerParameters(
        command=config["command"],
        args=config.get("args", []),
        env=env,
    )
    try:
        async with asyncio.timeout(30):
            async with stdio_client(params) as (read_stream, write_stream):
                async with ClientSession(read_stream, write_stream) as session:
                    await session.initialize()
                    tools = await session.list_tools()
                    resources = await session.list_resources()
                    prompts = await session.list_prompts()
        tool_data = [
            {
                "name": tool.name,
                "description": tool.description,
                "input_schema": tool.inputSchema,
            }
            for tool in tools.tools
        ]
        status = {
            "status": "connected",
            "tools": tool_data,
            "resource_count": len(resources.resources),
            "prompt_count": len(prompts.prompts),
            "connected_at": datetime.now(UTC).isoformat(),
            "last_error": None,
        }
    except Exception as exc:
        status = {"status": "error", "tools": [], "last_error": str(exc)[:1000]}
    statuses = _statuses(db)
    statuses[server_id] = status
    stored = db.get(AppSetting, "mcp_status")
    if stored:
        stored.value = statuses
    else:
        db.add(AppSetting(key="mcp_status", value=statuses))
    db.commit()
    record_audit(db, "mcp.connect", resource=server_id, details={"status": status["status"]})
    if status["status"] == "error":
        raise HTTPException(400, status["last_error"])
    return _out(config, statuses)
