from __future__ import annotations

import asyncio
import logging
import os
from contextlib import AsyncExitStack
from typing import Any

from sqlalchemy.orm import Session

from ..models import AppSetting
from .tools import ToolResult

logger = logging.getLogger(__name__)

MCP_PREFIX = "mcp:"


def namespace_tool(server_id: str, tool_name: str) -> str:
    return f"{MCP_PREFIX}{server_id}:{tool_name}"


def parse_tool_name(name: str) -> tuple[str, str]:
    _, server_id, tool_name = name.split(":", 2)
    return server_id, tool_name


class MCPToolSession:
    def __init__(self, config: dict[str, Any]) -> None:
        self.config = config
        self.stack = AsyncExitStack()
        self.session: Any = None
        self.tools: list[Any] = []

    async def start(self) -> None:
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client

        env = os.environ.copy()
        env.pop("NEXUS_API_TOKEN", None)
        env.update(self.config.get("env", {}))
        params = StdioServerParameters(
            command=self.config["command"],
            args=self.config.get("args", []),
            env=env,
        )
        read_stream, write_stream = await self.stack.enter_async_context(stdio_client(params))
        self.session = await self.stack.enter_async_context(
            ClientSession(read_stream, write_stream)
        )
        await self.session.initialize()
        result = await self.session.list_tools()
        self.tools = list(result.tools)

    async def call(self, tool_name: str, arguments: dict[str, Any]) -> ToolResult:
        result = await self.session.call_tool(tool_name, arguments or {})
        parts: list[str] = []
        for item in getattr(result, "content", []) or []:
            text = getattr(item, "text", None)
            if text:
                parts.append(str(text))
        output = "\n".join(parts) or "(MCP tool returned no text)"
        if getattr(result, "isError", False):
            return ToolResult(False, output, {"mcp": True})
        return ToolResult(True, output, {"mcp": True})

    async def close(self) -> None:
        await self.stack.aclose()


class MCPManager:
    def __init__(self) -> None:
        self.sessions: dict[str, MCPToolSession] = {}
        self.lock = asyncio.Lock()

    @staticmethod
    def _configs(db: Session) -> list[dict[str, Any]]:
        stored = db.get(AppSetting, "mcp_servers")
        if not stored or not isinstance(stored.value, dict):
            return []
        raw = stored.value.get("servers", [])
        if not isinstance(raw, list):
            return []
        return [
            server
            for server in raw
            if isinstance(server, dict)
            and isinstance(server.get("id"), str)
            and isinstance(server.get("command"), str)
            and server.get("enabled", True)
        ]

    async def _session(self, config: dict[str, Any]) -> MCPToolSession:
        async with self.lock:
            session = self.sessions.get(config["id"])
            if session is None:
                session = MCPToolSession(config)
                await session.start()
                self.sessions[config["id"]] = session
            return session

    async def tool_schemas(self, db: Session) -> list[dict[str, Any]]:
        schemas: list[dict[str, Any]] = []
        for config in self._configs(db):
            try:
                session = await self._session(config)
            except Exception as exc:
                logger.warning("MCP server %s is unavailable: %s", config.get("name"), exc)
                continue
            for tool in session.tools:
                schemas.append(
                    {
                        "type": "function",
                        "function": {
                            "name": namespace_tool(config["id"], tool.name),
                            "description": f"[MCP: {config['name']}] {tool.description or ''}"[
                                :1000
                            ],
                            "parameters": tool.inputSchema
                            or {"type": "object", "properties": {}},
                        },
                    }
                )
        return schemas

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> ToolResult:
        try:
            server_id, tool_name = parse_tool_name(name)
        except ValueError:
            return ToolResult(False, f"Invalid MCP tool name: {name}")
        session = self.sessions.get(server_id)
        if session is None:
            return ToolResult(False, "MCP server is not connected")
        try:
            return await session.call(tool_name, arguments)
        except Exception as exc:
            async with self.lock:
                self.sessions.pop(server_id, None)
            return ToolResult(False, f"MCP tool {tool_name} failed: {exc}")

    async def close_all(self) -> None:
        async with self.lock:
            for session in self.sessions.values():
                try:
                    await session.close()
                except Exception:
                    logger.debug("Error while closing MCP session", exc_info=True)
            self.sessions.clear()


mcp_manager = MCPManager()
